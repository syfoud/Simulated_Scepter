"""日常内核：界面识别与流程推进由 `actions/` 下的脚本完成，本内核只提供脚本能调用的方法。

内核负责两类事：需要读配置或读数值的判断，以及同一画面上无法用锚点区分的连续几步
（支援替换、消耗品合成这类按钮固定、页面不换的操作，靠内核里的阶段号一步步推进）。


- `daily_relic.json`：生存索引 → 进副本 → 秘技 → 接敌 → 退出关卡；
- `daily_commission.json`：手机页面 → 委托页领奖，领完切实训；
- `daily_train.json`：每日实训领奖，领满结束任务，卡 400 切零食；
- `daily_snack.json`：消耗品合成奇巧零食，合成完切回实训。

每个方法只处理当前画面的一个判断与一个动作，做完立即返回，由状态机的下一轮轮询重新识别。
必要的固定等待是允许的：放秘技要按号位依次按下并在两次之间等间隔，领取与合成点完要等
画面刷新；但都不做跨阶段轮询，也不在这里重试整段流程。
"""

import logging
import re
import time

import numpy as np

from core.common.ocr import is_edit_distance_at_most_one
from core.common.runtime import ScriptKernel, set_forground
from core.daily.relic_targets import (
    check_skill_order,
    INNER_TARGETS,
    OUTER_TARGETS,
    RUNS_AUTO,
    RUNS_CHOICES,
    SUPPORT_ROLE_CHOICES,
    SUPPORT_ROLE_ROWS,
    SUPPORT_SLOT_CHOICES,
)
from tool.GLOBAL import get_global_stop_flag, key_mouse_manager
from tool.log import CUS_LOGGER
from tool.public_ocr import clean_text, load_actions
from tool.storage import load_module_settings, resource_path
from tool.utils.minimap_util import MINIMAP_RADIUS, get_minimap

# 生存索引左侧菜单的固定顺序，从上到下；用目标与可见分类的相对位置判断滚动方向。
MENU_ITEMS = (
    "培养目标",
    "饰品提取",
    "拟造花萼",
    "凝滞虚影",
    "侵蚀隧洞",
    "历战余响",
)
# 消耗品列表的格子中心：列 x、行 y。列距 135、行距 157；前三行是验收时逐格点过的实测值，
# 后两行按同一间隔外推（界面可见五行，点空格不会改变右侧详情，只会继续找下一格）。
SNACK_GRID_X = (110, 245, 380)
SNACK_GRID_Y = (141, 299, 456, 613, 771)
# 运行模式 → 左侧菜单里要点击的分类名。
MODULE_CATEGORY = {"inner": "饰品提取", "outer": "侵蚀隧洞"}

# 支援角色页「替换几号位」四个位置的落框，按号位顺序；两边的页面布局不同：
# 内圈是页面底部一排小按钮，外圈是页面中部一排角色位。
SUPPORT_SLOTS = {
    "inner": ([631, 805, 684, 831], [720, 803, 777, 832],
              [821, 805, 873, 834], [908, 802, 959, 833]),
    "outer": ([745, 497, 791, 522], [1056, 529, 1108, 559],
              [1357, 496, 1439, 537], [1671, 524, 1740, 570]),
}


# 准备页读不到关键数值（副本名、开拓力、挑战次数）时最多等多久，超过就按失败处理。
READ_TIMEOUT = 10



class DailyKernel(ScriptKernel):
    """日常内核。"""

    def __init__(self):
        """读配置并校验，再等游戏窗口就绪。

        先校验再等窗口：配置写错时应当立刻报出原因，而不是先等满 300 秒的窗口超时。

        Raises:
            ValueError: 运行模式、副本名、挑战次数、支援参数、秘技顺序或释放节奏不合法。
            TimeoutError: 300 秒内没有等到可用的游戏窗口。
        """
        self.config = load_module_settings(__file__)["daily_relic"]
        self._validate_config()
        super().__init__()
        # 本张挑战在准备页设定的次数；None 表示还没按配置与开拓力算过。
        self.count_target = None
        # 列表滚动的固定方向（-8 向下、8 向上），一次挑战内不再翻转。
        self.list_direction = None
        # 刚切到副本列表时已经观察过的帧数：先确认列表换过来了再决定滚动方向。
        self.list_settle = 0
        # 开始接敌的时间；超过 180 秒还没进战斗就报错停下。
        self.approach_time = None
        # 各识别区域上次滚动后的文字与连续未变化的帧数，用于判断列表是否已经滚到底。
        self.list_texts = {}
        self.list_misses = {}
        # 挑战次数已经点过几轮，用于判断点按是否失效。
        self.count_clicks = 0
        # 支援角色页内的点击阶段：0 仅好友开关、1 替换位置、2 支援角色、3 外圈确认。
        self.support_phase = 0
        # 生存索引页是否已经点过配置的分类：分类点一次右侧就是副本列表，不必每轮再点。
        self.category_clicked = False
        # 本次挑战是否已经选好支援：选完回到准备页/队伍页时不再点支援入口。
        self.support_done = False
        # 上一次按下「开始挑战 / 挑战」的时间：静默期内不重复点，避免同一页连点第二下。
        self.start_time = None
        # 上一次点「支援」入口的时间：入口是开关，静默期内不重复点，避免把刚开的浮层关掉。
        self.support_time = None
        # 上一次按 ESC 的时间：副本不符退回、支援浮层收尾、委托领完退出、开局兜底共用。
        self.esc_time = None
        # 本次挑战是否已经放完秘技：放完就只走接敌，不再重复按键。
        self.skill_done = False

        # 准备页副本不符时已经刷新列表的次数，避免无限刷新。
        self.refresh_count = 0
        # 上一次原地攻击的时间。
        self.attack_time = None
        # 准备页上某项数值（副本名 / 开拓力 / 挑战次数）开始读不到的时间。三项按顺序读，
        # 同一时刻只会有一项在等，所以共用一个字段；读到就把时间清掉重新计时。
        self.wait_time = None
        # 上一次状态机命中的事件名，用于只在变化时打一条日志。它比框架的 action_history[-1]
        # 多记一个「本轮什么都没命中」（空串）——那个信息框架侧不保存，所以不能合并。
        self.last_action = None
        # 委托页连续没认出可领奖励的帧数，用于区分「没奖励」与「页面还没渲染」。
        self.commission_misses = 0
        # 每日实训已点击「领取」的次数，用来兜住「领取」二字被反复命中的情形。
        self.claim_clicks = 0
        # 活跃度连续读不到的次数，用于区分被提示挡住和真读不出来。
        self.progress_retries = 0
        # 消耗品合成的阶段。进入页面与筛选弹窗里的勾选由脚本事件负责，这里从「点筛选」开始：
        # 0 点筛选 → 1 等筛选弹窗关闭 → 2 点开下一格 → 3 读右侧物品名（3 不命中回 2）
        # → 4 点「合成」→ 5 等确认弹窗、点确认、两次 ESC 后切回每日实训。
        # 6 是放弃出口（没找到奇巧零食时跳到），同样两级退出后切脚本。
        # snack_index 是当前要点开的格子序号，从 0 开始按行列顺序递增。
        self.snack_phase = 0
        self.snack_index = 0
        # 本次运行是否已经合成过奇巧零食：合过之后不再重进合成流程。
        self.snack_done = False
        # 每类「只在内容变化时打一条」的 debug 上次内容。
        self.last_debug = {}
        # 上一轮算出的「进入」落框，用来判断列表是否已经停止滚动。
        self.enter_box = None
        # 上一轮算出的分类落框，同样用来跳过滚动途中那一帧的坐标。
        self.category_box = None
        # 初始状态：还没认出任何已知界面，第一轮由脚本自己认。状态会显示在界面上，
        # 用游戏里的分类名（饰品提取 / 侵蚀隧洞），与界面其它文案一致。
        self.update_state(MODULE_CATEGORY[self._module()])
        # 本模块没有模块按钮（module.ini 的 button 为空），不会走「只建内核不给脚本」的启动路径：
        # 定时计划与调试模式都会先装载脚本再 start，所以这里不硬编码首份脚本，
        # 内核只负责收尾阶段之间的交接。若以后给本模块加上按钮，需要在按入口补一份默认脚本，
        # 否则 ScriptKernel.start 会因为 default_json 为空直接返回。

    def _validate_config(self):
        """启动前校验运行模式与支援相关配置，非法值直接报中文错误。

        界面上这些都只能在合法范围里选，但配置文件能手改；不校验的话会跑到一半才
        抛 KeyError / IndexError，现场看不出是哪个配置写错了。

        Raises:
            ValueError: 运行模式、副本名、挑战次数、支援替换位置、支援角色序号、秘技顺序或释放节奏不合法。
        """
        module = self.config["module"]
        if module not in MODULE_CATEGORY:
            raise ValueError(f"运行模式只能是 inner 或 outer，当前配置为 {module!r}")
        # 两种模式的支援配置都校验：现在用不到的那份也可能被手改，切模式时才炸更难看。
        for mode in MODULE_CATEGORY:
            runs = self._config_number(f"{mode}_runs")
            if runs != RUNS_AUTO and runs not in RUNS_CHOICES:
                raise ValueError(
                    f"{mode} 的挑战次数只能是 {RUNS_AUTO}（按开拓力推算）或 {RUNS_CHOICES}，"
                    f"当前配置为 {runs}")
            targets = INNER_TARGETS if mode == "inner" else OUTER_TARGETS
            name = str(self.config[mode])
            if name not in [item for item, _ in targets]:
                raise ValueError(f"{mode} 的副本名 {name!r} 不在本模式的副本清单里，请重新选择")
            slot = self._config_number(f"{mode}_support_slot")
            if slot not in SUPPORT_SLOT_CHOICES:
                raise ValueError(f"{mode} 的支援替换位置只能是 {SUPPORT_SLOT_CHOICES}，当前配置为 {slot}")
            index = self._config_number(f"{mode}_support_index")
            if index not in SUPPORT_ROLE_CHOICES:
                raise ValueError(f"{mode} 的支援角色序号只能是 {SUPPORT_ROLE_CHOICES}，当前配置为 {index}")
        check_skill_order(str(self.config["inner_skill_order"]))
        # 上界与配置界面里两个输入框的范围一致：放秘技的等待再长就是卡死，不是慢。
        for key, upper in (("inner_skill_delay", 3.0), ("inner_skill_switch_delay", 2.0)):
            delay = self._config_number(key, cast=float)
            if delay < 0 or delay > upper:
                raise ValueError(f"配置项 {key} 只能在 0 ~ {upper} 秒之间，当前为 {self.config[key]!r}")

    def _wait_or_timeout(self, message):
        """某项数值读不到时继续等，等满 READ_TIMEOUT 就报错。

        Args:
            message: 超时报错的完整文案，要说清哪个值、识别区域在哪。

        Returns:
            True 表示本轮先返回、继续等。

        Raises:
            RuntimeError: 连续 READ_TIMEOUT 秒都读不到。
        """
        if self.wait_time is None:
            self.wait_time = time.monotonic()
            return True
        if time.monotonic() - self.wait_time < READ_TIMEOUT:
            return True
        raise RuntimeError(message)

    def _config_number(self, key, cast=int):
        """按数值读取一个配置键；手改成非数字时给出中文错误并指出键名。

        Args:
            key: 配置键名。
            cast: 转换函数，int 或 float。

        Returns:
            转换后的数值。

        Raises:
            ValueError: 该键不是合法数值。
        """
        try:
            return cast(self.config[key])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"配置项 {key} 必须是数值，当前为 {self.config.get(key)!r}") from None

    def _cooling(self, stamp):
        """上一次同类动作是否还在静默期内（静默期 4 秒）。

        点击与 ESC 都是入队执行的，连着下发会把刚打开的界面又关掉；同一动作之间
        至少隔 4 秒，够画面响应一次，也不会让重试变得太慢。

        Args:
            stamp: 上次动作的时间 time.monotonic()，None 表示还没做过。

        Returns:
            True 表示还在静默期，这一轮不要重复同一个动作。
        """
        return stamp is not None and time.monotonic() - stamp < 4

    def prepare_script(self):
        """运行前把游戏窗口切到前台，再启动键鼠线程。

        后台模式截图不抢焦点，但鼠标点击仍落在最前面的窗口上，
        所以在真正下发输入前必须先让游戏回到前台。
        """
        set_forground()
        super().prepare_script()

    def _stopped(self):
        """是否已经收到停止任务或停止内核的信号。

        Returns:
            True 表示不应再下发任何输入。
        """
        return self._stop or get_global_stop_flag()

    def _press(self, key):
        """按一个键并等这一下真正执行完。

        按键是入队执行的：不等队列跑完就继续，下一轮截到的还是按之前的画面。

        Args:
            key: 按键名。
        """
        key_mouse_manager.press(key)
        key_mouse_manager.wait()

    def _state_label(self):
        """返回状态的中文显示名。

        框架在黑屏加载时写入英文 `black`，直接打进日志会露出内部标识。

        Returns:
            中文阶段名。
        """
        return "加载黑屏" if self.state == "black" else self.state

    def _switch_stage(self, label, script):
        """切到收尾链的下一阶段：先更新界面状态，再换动作脚本。

        两件事固定在这一处按同一顺序做，避免某处先换脚本导致界面显示的阶段
        与实际在跑脚本不一致。

        Args:
            label: 显示在界面上的阶段名。
            script: `actions/` 下要装载的脚本文件名。
        """
        self.update_state(label)
        self._load_script(script)

    def _load_script(self, name):
        """换成下一阶段的动作脚本，主循环下一轮就按新脚本识别画面。

        Args:
            name: `actions/` 下要装载的脚本文件名。
        """
        path = resource_path(__file__, f"actions/{name}")
        CUS_LOGGER.debug("动作脚本切换为 %s", path.name)
        self.default_json_path = str(path)
        self.default_json = load_actions(path)

    def _log_once(self, tag, message, *args):
        """同类提示只在内容变化时打一条，避免每轮轮询刷同一条 debug。

        Args:
            tag: 这条提示的类别，同一类别共用一份上次内容。
            message: 带占位符的日志文本。
            *args: 占位符参数。
        """
        text = message % args if args else message
        if self.last_debug.get(tag) == text:
            return
        self.last_debug[tag] = text
        CUS_LOGGER.debug(text)

    def _region_texts(self, box):
        """识别一块区域，返回其中的文字与落框。

        按区域识别时的容错值只在这里出现一次：认字、取框、判是否存在都走它。

        Args:
            box: 识别区域 [左, 上, 右, 下]。

        Returns:
            [(文字, [左, 上, 右, 下]), ...]，按识别顺序。
        """
        return [(clean_text(item["raw_text"]), [int(value) for value in item["box"]])
                for item in self.ts.find_with_box(box=box, redundancy=20)]

    def _match_box(self, text, box):
        """返回区域里第一条含指定文字的识别框。

        Args:
            text: 要匹配的文字。
            box: 识别区域 [左, 上, 右, 下]。

        Returns:
            [左, 上, 右, 下]；没有命中时返回 None。
        """
        for item_text, item_box in self._region_texts(box):
            if text in item_text:
                return item_box
        return None

    def _page_texts(self):
        """整页识别到的文字与坐标，用于落点不对时定位。

        整页转储不放大识别框（redundancy=0），与按区域匹配的容错不同，所以单独实现。

        Returns:
            [(文字, [左, 上, 右, 下]), ...]
        """
        items = self.ts.find_with_box(box=[0, 0, self.xx, self.yy], redundancy=0)
        return [(clean_text(item["raw_text"]), [int(value) for value in item["box"]])
                for item in items]

    def _text_visible(self, text, box):
        """区域里是否出现指定文字。

        Args:
            text: 要识别的文字。
            box: 识别区域 [左, 上, 右, 下]。

        Returns:
            True 表示该文字在当前画面里。
        """
        return self._match_box(text, box) is not None

    def _click_text_in(self, text, box):
        """在区域里认出文字才点它；认不到就什么都不做，绝不点区域中心。

        盲点区域中心会落到框里其它按钮或角色卡上（准备页的支援入口框就压在队伍卡位上方），
        一旦点错会把队伍里的角色下掉，所以这里只认字、不兜底。

        Args:
            text: 要识别的文字。
            box: 识别区域 [左, 上, 右, 下]。

        Returns:
            True 表示认到并点了一次。
        """
        found = self._match_box(text, box)
        if found is None:
            return False
        self.click_box(found)
        # 点击是入队执行的：等这一下真正点完，下一轮截到的才是点过之后的画面，
        # 慢机器上也不会拿点击前的画面去判下一步。
        key_mouse_manager.wait()
        return True

    def run_static(self, *args, **kwargs):
        """每轮记录一次状态机结果；什么都没命中就是未知状态，不单独设事件。

        未知状态下只有「开局还没认到过任何已知页面」时按 ESC 把界面退到能认的地方；
        认到过之后一律不动——推进几乎都有标识，乱按 ESC 只会打断正在进行的流程
        （进场加载、战斗结算都属于这种）。

        Returns:
            (命中的事件名, 动作结果)；收到停止请求时返回空事件名。
        """
        # 一轮要按顺序识别十几处界面，每处一次 OCR，这段时间里可能已经收到停止请求；
        # 主循环只在进入本方法前查过一次，所以在下发动作前补最后一次，其余方法不再各自重复。
        if self._stopped():
            return "", 0
        name, result = super().run_static(*args, **kwargs)
        if name != self.last_action:
            self.last_action = name
            if name:
                CUS_LOGGER.debug("状态机执行「%s」，当前状态 %s", name, self._state_label())
            else:
                CUS_LOGGER.debug(
                    "状态机本轮没有命中任何已知界面（加载中或未知页面），不执行任何动作，当前状态 %s",
                    self._state_label(),
                )
                # 这一帧认到了什么记下来，下一份日志才能看出是哪一页没认出来。
                if CUS_LOGGER.isEnabledFor(logging.DEBUG):
                    CUS_LOGGER.debug("未知界面本帧识别到：%s", self._page_texts())
        if not name:
            # 兜底按 ESC 不放在上面的日志分支里：未知页面连续多帧时 name 一直是空串，
            # 写进去就只会在第一帧执行一次。限速由 _esc_initial 自己按 esc_time 管。
            self._esc_initial()
        return name, result

    def index_page(self):
        """生存索引页：先点配置的副本分类，再定位副本点「进入」。

        分类只点一次：点过之后右侧就是副本列表，用 category_clicked 记住，免得整页都
        可见的「生存索引」每轮都把分类再点一遍。分类没认到、但右侧已经在列本模式的
        副本时（手动点过分类、刚刷新完列表），直接去定位副本。
        """
        # 副本列表区域：副本名与同一行的「进入」都落在这一块里，这一页只识别这一次。
        box = [660, 260, 1700, 990]
        pairs = self._region_texts(box)
        if self.category_clicked or self._target_listed([text for text, _ in pairs]):
            self.category_clicked = True
            self.enter_dungeon(box, pairs)
            return
        self.category_clicked = self.select_category()

    def _target_listed(self, texts):
        """副本列表里是否已经出现本模式的副本名。

        Args:
            texts: 本帧副本列表区域识别到的文字。

        Returns:
            True 表示右侧已经是本模式的副本列表，可以跳过点分类直接定位副本。
        """
        return any(self._name_matches(item.split("-", 1)[0], text)
                   for item, _ in self._targets() for text in texts)

    def _box_steady(self, box, previous):
        """两个落框是否足够接近，可以直接拿去点击。

        列表带惯性滚动时，滚动途中截到的框下一帧已经偏移了整行，照它点会点到滚上来的
        别的行；连续两帧都落在同一处（8 像素以内）才认为它已经停稳。

        Args:
            box: 本帧识别到的落框 [左, 上, 右, 下]。
            previous: 上一次的落框；None 表示还没有上一帧。

        Returns:
            True 表示落框已经稳定，这一帧可以直接点击。
        """
        if previous is None:
            return False
        return all(abs(now_value - old_value) <= 8
                   for now_value, old_value in zip(box, previous))

    def select_category(self):
        """点击配置的副本分类；分类不在左侧菜单可见范围时滚动一屏。

        Returns:
            True 表示这一轮点到了分类，右侧接下来就是副本列表。

        Raises:
            RuntimeError: 菜单滚到底仍看不到配置的分类。
        """
        target = MODULE_CATEGORY[self._module()]
        box = [240, 270, 700, 890]
        pairs = self._region_texts(box)
        texts = [text for text, _ in pairs]
        hits = [pair for pair in pairs if target in pair[0]]
        if hits:
            # 菜单项挨得很近，OCR 有时会把相邻两行并成一个高框：优先选最矮的（单行）。
            text, item_box = min(hits, key=lambda pair: pair[1][3] - pair[1][1])
            # 菜单滚动带惯性：滚动途中截到的框，下一帧已经偏移了整行，照它点就会点到
            # 滚上来占住这个位置的别的分类。两轮算出的落框一致才点，否则等下一轮。
            if not self._box_steady(item_box, self.category_box):
                self.category_box = item_box
                self._log_once("category_box", "分类 %s 的落框还在变化，本轮不点击：%s", target, item_box)
                return False
            CUS_LOGGER.debug("点击分类 %s：识别内容 %s 识别框 %s", target, text, item_box)
            self.category_box = None
            self.click_box(item_box)
            key_mouse_manager.wait()
            # 点中分类后同一页面右侧就是副本列表，交给下一步定位目标副本；
            # 上一页的静止判断与方向全部作废，否则会拿旧列表的结论去滚新列表。
            self.list_direction = None
            self.list_settle = 0
            self.list_texts = {}
            self.list_misses = {}
            return True
        visible = [index for index, name in enumerate(MENU_ITEMS)
                   if any(name in text for text in texts)]
        if not visible:
            self._log_once("menu_miss", "左侧菜单没认出分类 %s，本帧识别到：%s", target, texts)
            return False
        target_index = MENU_ITEMS.index(target)
        nearest = min(visible, key=lambda index: abs(index - target_index))
        # 正数向上滚动：目标在可见项下方时向下滚，一次四格。
        self._scroll_once(box, (470, 580), -4 if nearest < target_index else 4,
                          texts, f"左侧菜单滚到底仍找不到分类：{target}")
        return False

    def enter_dungeon(self, box, pairs):
        """点击配置副本同一行的「进入」，点中后进入副本准备页。

        Args:
            box: 副本列表的识别区域 [左, 上, 右, 下]，滚动判断复用同一块区域。
            pairs: 本帧列表区域识别到的 (文字, 落框) 列表。

        Raises:
            RuntimeError: 列表滚到底仍未找到配置的副本。
        """
        name = self._short_name()
        texts = [text for text, _ in pairs]
        if not pairs:
            # 刚切到这一页时列表还没渲染出来：先把这一帧等过去再判方向，
            # 否则会对着空列表滚一屏，把本来就在最上方的副本滚走。
            self._log_once("list_loading", "副本列表还没识别出文字（可能在加载），本轮不滚动")
            return
        named = [item_box for text, item_box in pairs if self._name_matches(name, text)]
        if named and not any(name in text for text in texts):
            self._log_once("name_fuzzy", "副本名与配置有一字误差，按 %s 处理：%s", name, texts)
        if not named:
            self._log_once("list_miss", "副本列表没找到 %s，本帧识别到：%s", name, texts)
            # 滚动后列表位置会变，之前记下的落框作废。
            self.enter_box = None
            # 刚切到这一页时右侧列表还在换内容：先空看两帧，确认新列表已经渲染出来，
            # 免得对着上一页的列表先滚一屏，把本来就在最上方的副本滚走又滚回来。
            if self.list_settle < 2:
                self.list_settle += 1
                CUS_LOGGER.debug("刚切到副本列表，先观察一帧再决定是否滚动（%s/2）", self.list_settle)
                return
            # 每次滚 8 格，滚完下一轮再判断一次副本名，命中就停；
            # 方向按配置里录入的先后顺序判断（目标在可见副本下方就向下滚）。
            ticks = self._list_ticks(name, texts)
            self._scroll_once(box, (1358, 698), ticks, texts, f"副本列表滚到底仍找不到：{name}")
            return
        name_box = named[0]
        row_y = (name_box[1] + name_box[3]) / 2
        for text, enter_box in pairs:
            if "进入" not in text or enter_box[0] <= name_box[2]:
                continue
            # 「进入」必须与副本名同一行，允许 40 像素的纵向偏差。
            if abs((enter_box[1] + enter_box[3]) / 2 - row_y) > 40:
                continue
            # 列表可能还在滚动：两轮算出的落框一致才点，否则等下一轮，
            # 避免用滚动前的旧坐标点到别的行。
            if not self._box_steady(enter_box, self.enter_box):
                self.enter_box = enter_box
                return
            self.enter_box = None
            self.click_box(enter_box)
            key_mouse_manager.wait()
            # 离开生存索引页了：下次回来要重新点一次分类，才能拿到刷新过的副本列表。
            self.category_clicked = False
            return
        self._log_once("enter_miss", "已识别到副本 %s，但没找到同一行的「进入」，本轮不动作", name)

    def _start_challenge(self, text, box):
        """点「开始挑战 / 挑战」并记下时间，静默期内不重复点。

        按钮点下去之后画面要过几秒才切走，这段时间里同一颗按钮再点一次会重复进关；
        反过来，超时还没切走说明这一下没生效，允许重试。

        Args:
            text: 按钮文字，外圈准备页上是「挑战」，其余都是「开始挑战」。
            box: 按钮的识别区域 [左, 上, 右, 下]。

        Returns:
            True 表示这一轮点到了。
        """
        if self._cooling(self.start_time):
            return False
        if not self._click_text_in(text, box):
            self._log_once("start_miss", "还没认出「%s」，等界面刷新", text)
            return False
        self.start_time = time.monotonic()
        return True

    def prepare_page(self):
        """准备页：确认是配置的副本，调好挑战次数，再按配置推进到支援页或挑战。

        Raises:
            RuntimeError: 挑战次数连续多轮停在同一个值，点按没有生效；
                或开拓力、挑战次数连续读不到，无法判断该刷几次。
        """
        module = self._module()
        # 内外圈准备页的开拓力、次数、减号位置各自不同；加号两边在同一个位置。
        stamina_box, count_box, minus_box = {
            "inner": ([1505, 51, 1597, 78], [1600, 857, 1711, 883], [1447, 882, 1497, 911]),
            "outer": ([1652, 53, 1739, 80], [1491, 850, 1601, 879], [1223, 876, 1276, 906]),
        }[module]
        loaded = self._dungeon_name_visible()
        if loaded is None:
            # 读不到副本名：多半是还在加载，也可能是识别区域和当前版式不符。
            # 一直读不到就按「不是配置的副本」退回复位，别在这里静默卡死。
            if self.wait_time is None:
                self.wait_time = time.monotonic()
            elif time.monotonic() - self.wait_time < READ_TIMEOUT:
                return
            else:
                CUS_LOGGER.warning(
                    "准备页连续 %s 秒读不到副本名，按「不是配置的副本」退回复位（配置 %s）",
                    READ_TIMEOUT,
                    self.config[module],
                )
                loaded = False
        else:
            self.wait_time = None
        if loaded is False:
            # 准备页不是配置的副本：退回生存索引重新点一次分类即可，列表即使被滚过也没关系，
            # 进列表时按滚动判断能把目标找回来。连续退回两次仍不符说明配置或界面有问题。
            # 静默期内先等：这几帧只是同一个「不符」画面，不能算成一次新的退回。
            if self._cooling(self.esc_time):
                return
            self.refresh_count += 1
            if self.refresh_count > 2:
                raise RuntimeError(
                    f"准备页副本名读不到或与配置（{self.config[module]}）不符，退回重选后仍不对，"
                    "请检查配置的副本名与识别区域")
            CUS_LOGGER.debug("准备页副本与配置不符，退回生存索引重选（第 %s 次）", self.refresh_count)
            # 每次退回都重新计时：下一次准备页照样先给 10 秒渲染时间。
            self.wait_time = None
            self.category_clicked = False
            self._press("esc")
            self.esc_time = time.monotonic()
            return
        self.refresh_count = 0
        # 单次挑战最多设定 6 次；目标次数只算一次，不随每次点击重算。
        if self.count_target is None:
            planned = self._planned_runs(stamina_box)
            if planned is None:
                # 读不到开拓力不等于没有开拓力：等页面渲染，等不到就按失败停下，
                # 不能像以前那样当成 0 次把整轮刷本跳过。
                self._log_once("stamina_wait", "准备页还没读到开拓力（%s），等界面刷新", stamina_box)
                if self._wait_or_timeout(
                        f"准备页连续 {READ_TIMEOUT} 秒读不到开拓力（识别区域 {stamina_box}），"
                        "无法判断本次刷几次，请检查开拓力显示位置"):
                    return
            self.wait_time = None
            if planned <= 0:
                CUS_LOGGER.info("开拓力不足以再刷一次 %s，直接进入收尾", MODULE_CATEGORY[module])
                self._reset_challenge()
                self.finish_relic()
                return
            self.count_target = min(max(RUNS_CHOICES), planned)
        want = self.count_target
        current = self._read_number(count_box)
        if current is None:
            # 读不到挑战次数同样不等于 0：等渲染，超时就停下来说清楚，不静默停在准备页。
            self._log_once("count_wait", "准备页还没读到挑战次数（%s），等界面刷新", count_box)
            if self._wait_or_timeout(
                    f"准备页连续 {READ_TIMEOUT} 秒读不到挑战次数（识别区域 {count_box}），"
                    "请检查挑战次数显示位置"):
                return
        # 读到了就不再保留等待时间：下一项数值读不到时重新计时。
        self.wait_time = None
        if current != want:
            # 一次把差值点完，下一轮只核对一次结果；连续四轮仍不对再报错。
            self.count_clicks += 1
            if self.count_clicks > 3:
                raise RuntimeError(f"挑战次数连续 {self.count_clicks} 轮仍停在 {current}，无法调整到 {want}")
            for _ in range(abs(want - current)):
                self.click_box([1816, 873, 1876, 911] if want > current else minus_box)
            # 点击是入队执行的：不等它点完，下一轮可能读到还没变过来的旧次数，
            # 于是反复加次数并误报「连续 N 轮仍停在 X」。
            key_mouse_manager.wait()
            return
        self.count_clicks = 0
        if module == "inner" and self._support_on() and not self.support_done:
            # 支援入口本身是开关，隔一帧就点会把刚打开的浮层关掉：点过之后先等静默期
            # （_cooling 的 4 秒），还认得到支援（说明没点开）才重试。
            if self._cooling(self.support_time):
                self._log_once("support_wait", "刚点过支援入口，等「支援列表」出现，本轮不重复点")
                return
            # 内圈支援入口在准备页右下角；认不到入口就等下一轮，不盲点。
            self.support_phase = 0
            if self._click_text_in("支援", [682, 870, 745, 918]):
                self.support_time = time.monotonic()
            else:
                self._log_once("support_entry_miss", "准备页还没认出「支援」入口，等界面刷新")
            return
        # 内圈点「开始挑战」直接进副本，外圈点「挑战」先去队伍页（支援在队伍页处理）。
        text, box = (("开始挑战", [1656, 968, 1759, 1000]) if module == "inner"
                     else ("挑战", [1616, 967, 1673, 1002]))
        self._start_challenge(text, box)

    def pick_support_slot(self):
        """支援角色页：按界面顺序选替换位置和支援角色，内外圈各用自己的配置。

        内圈是盖在准备页左上的一块浮层（标题「支援列表」），外圈是单独的支援角色页
        （顶部页签「支援角色」）；「替换几号位」的落框两边不同，见 SUPPORT_SLOTS。
        每轮只点一下：先按配置打开「仅好友支援」，再点替换几号位，再点列表第 N 个角色，
        外圈最后还要点一次「确认」；内圈选完浮层不自动关，按一次 ESC 退回准备页，
        由准备页那条流程去点「开始挑战」。
        """
        if self.support_done:
            # 支援选完了，但内圈这块浮层选完不会自动关：按一次 ESC 退回准备页，
            # 由准备页那条流程去点「开始挑战」。按过之后静默期内不再重复按。
            if self._cooling(self.esc_time):
                return
            self._press("esc")
            self.esc_time = time.monotonic()
            return
        module = self._module()
        if self.support_phase == 0:
            # 支援角色页的布局只在进页第一轮（阶段 0）转储一次：落点不对时能从日志看出按钮与角色列表在哪。
            # 整页 OCR 很贵，只有真的打开 debug 时才做。
            if CUS_LOGGER.isEnabledFor(logging.DEBUG):
                CUS_LOGGER.debug("支援角色页本帧识别到：%s", self._page_texts())
            self.support_phase = 1
            if self.config[f"{module}_support_friend"]:
                # 「仅好友支援」开关在支援角色页左上角；ON 图认得到说明它已经开着，
                # 这时再点一下反而会把它关掉，所以先判图再决定要不要点。内外圈同一处。
                if self.check("ON", 76, 142, threshold=0.995):
                    CUS_LOGGER.debug("「仅好友支援」已经是开启状态，本轮不点（相似度 %s）", self.tm)
                else:
                    CUS_LOGGER.debug("「仅好友支援」没开，点开关打开（相似度 %s）", self.tm)
                    self.click_position([71, 145])
            return
        if self.support_phase == 1:
            # 先点配置的替换几号位，界面才会把角色列表切到该位置。
            slot = int(self.config[f"{module}_support_slot"])
            CUS_LOGGER.debug("支援角色页：点 %s 号位 %s", slot, SUPPORT_SLOTS[module][slot - 1])
            self.click_box(SUPPORT_SLOTS[module][slot - 1])
            key_mouse_manager.wait()
            self.support_phase = 2
            return
        if self.support_phase == 2:
            # 支援角色页左侧可选角色位置，从上到下最多 6 个。
            rows = SUPPORT_ROLE_ROWS
            index = int(self.config[f"{module}_support_index"])
            CUS_LOGGER.debug("支援角色页：选第 %s 个支援角色", index)
            self.click_position(rows[index - 1])
            key_mouse_manager.wait()
            if module == "outer":
                # 外圈支援页多一个「确认」，点完才回到队伍页。
                self.support_phase = 3
                return
            self.support_phase = 0
            self.support_done = True
            return
        # 外圈：确认支援，回到队伍页后再点开始挑战。
        if not self._click_text_in("确认", [1656, 973, 1713, 1008]):
            self._log_once("support_confirm_miss", "支援角色页还没认出「确认」，等界面刷新")
            return
        CUS_LOGGER.debug("支援角色页：确认外圈支援")
        self.support_phase = 0
        self.support_done = True

    def team_page(self):
        """外圈队伍页：按配置点「支援」进支援角色页，支援选完再点右下角「开始挑战」。"""
        if self._support_on() and not self.support_done:
            self.support_phase = 0
            self.click_box([1053, 969, 1104, 999])
            key_mouse_manager.wait()
            return
        self._start_challenge("开始挑战", [1450, 935, 1900, 1040])

    def in_dungeon(self):
        """副本内：内圈先按配置放完秘技再接敌；外圈不用走动接敌，只等自动战斗。"""
        if self._module() != "inner":
            # 外圈进本后直接开打，没有需要走过去的敌人，也没有放秘技的时机。
            return
        if not self.skill_done:
            self.release_skill()
            self.skill_done = True
            return
        self.approach_enemy()

    def release_skill(self):
        """按配置的顺序放完秘技：切号位 → 等换人 → 放秘技 → 等下一轮。

        两个键都走 game_keys 里的逻辑键名，不写死物理键；两档延时来自配置，
        换人动画和秘技动画各留够时间，比靠轮询间隔凑节奏稳得多。
        """
        order = str(self.config["inner_skill_order"])
        if not order:
            return
        switch_delay = float(self.config["inner_skill_switch_delay"])
        delay = float(self.config["inner_skill_delay"])
        for index, slot in enumerate(order):
            # 这一段连续下发按键、中间还有换人动画的等待，停止请求要在这里再查一次。
            if self._stopped():
                return
            key_mouse_manager.press(f"role_{slot}")
            key_mouse_manager.wait()
            key_mouse_manager.sleep(switch_delay)
            key_mouse_manager.wait()
            key_mouse_manager.press("technique")
            key_mouse_manager.wait()
            if index < len(order) - 1:
                key_mouse_manager.sleep(delay)
                key_mouse_manager.wait()

    def _in_battle(self):
        """画面上是否有战斗标志：命中就说明在战斗中。

        两处位置都来自项目已有判定：本内核的 (1842,1056)，以及 any_fate 脚本里
        「战斗状态检测」的 (78,24)（`core/any_fate/actions/insect.json`），命中任一即可。

        Returns:
            True 表示在战斗中：兜底不按 ESC，接敌也停手，退出战斗交给「退出关卡」。
        """
        return (self.check("battle", 1842, 1056)
                or self.check("battle", 78, 24)
                or self.check("auto_2", 112, 83))

    def approach_enemy(self):
        """向小地图红点靠近并攻击：一次轮询只走一步或砍一刀。

        Raises:
            RuntimeError: 接敌超过 180 秒仍没进战斗（卡墙、队伍没进场等）。
        """
        if self._in_battle():
            # 已经进入战斗：自动战斗由脚本里的按键事件负责，这里停手即可。
            self.approach_time = None
            return
        if self.approach_time is None:
            self.approach_time = time.monotonic()
        elif time.monotonic() - self.approach_time > 180:
            raise RuntimeError("接敌超时：180 秒内没有进入战斗，请检查队伍与路线")
        distance = self._enemy_distance()
        if distance is not None and distance > 18:  # 距小地图中心 18 像素内即视为进入攻击范围
            key_mouse_manager.press("move_w", 0.3)
            return
        # 看不到红点（多半已经和敌人贴在一起）或已进入攻击范围：原地砍一刀。
        # 2 秒内只砍一次，避免每轮都点鼠标。
        now = time.monotonic()
        if self.attack_time is not None and now - self.attack_time < 2:
            return
        self.attack_time = now
        key_mouse_manager.click_point(self.xx // 2, self.yy // 2)

    def _reset_challenge(self):
        """清掉「本张挑战」范围内的临时状态，供刷完与刷不了两个出口共用。"""
        self.approach_time = None
        self.list_texts = {}
        self.list_misses = {}
        self.list_direction = None
        self.list_settle = 0
        self.count_target = None
        self.count_clicks = 0
        self.category_clicked = False
        self.support_done = False
        self.skill_done = False
        self.start_time = None

    def count_run(self):
        """退出关卡后结束本张挑战：清掉本次运行的临时状态，进入收尾。"""
        self._reset_challenge()
        self.finish_relic()

    def finish_relic(self):
        """遗器本轮数刷完：清掉收尾链的临时状态，交给收尾链去领每日奖励。

        本张挑战自己的状态（列表滚动、次数、支援、秘技）由 `_reset_challenge` 清，
        这里只管收尾链用到的字段，两个出口（刷完 / 刷不了）都先调 `_reset_challenge`。
        """
        self.claim_clicks = 0
        self.commission_misses = 0
        self.progress_retries = 0
        self.snack_phase = 0
        self.snack_index = 0
        self.snack_done = False
        # 遗器本轮数刷完，固定走收尾链：委托 → 每日实训 → 满 500 收尾或卡 400 合成零食。
        self._switch_stage("委托", "daily_commission.json")

    def claim_commission(self):
        """委托页：等页面渲染出来再点右下角那颗「领取奖励」，确认真没得领就退出去切实训。

        只认右下角那颗：委托列表每行也有「领取奖励」字样，点行内那颗只会选中委托、
        领不到东西，于是同一颗按钮被反复点。刚点进委托页的几帧按钮还没画出来，
        单帧认不到不等于没有奖励，要连等几帧并认到「委托」标题才判定没得领。
        """
        # 只认下方那颗黄色领取按钮（实测文字框 [1425,911,1577,944]）：
        # 页面上方的提示语「委托奖励已满，赶紧领取奖励帕！」也含「领取奖励」，
        # 按整页去找就会反复点那句提示语，什么都领不到。
        # 认到就点、认不到什么都不做：点击与「点完等队列执行完」都交给 _click_text_in。
        if self._click_text_in("领取奖励", [1400, 900, 1600, 955]):
            self.commission_misses = 0
            return
        self.commission_misses += 1
        if self.commission_misses < 3:
            CUS_LOGGER.debug("委托页还没认出「领取奖励」，再等一帧（%s/3）", self.commission_misses)
            return
        # 委托页左上角标题实测 委托 [101,50,157,85]，放宽一点再用。
        if not self._text_visible("委托", [90, 40, 200, 100]):
            self._log_once("commission_wait", "委托页还没出现，继续等")
            return
        self.commission_misses = 0
        # 委托领完了：按一次 ESC 退回手机页面，再把脚本切成每日实训继续收尾。
        if self._cooling(self.esc_time):
            return
        self._press("esc")
        self.esc_time = time.monotonic()
        self._switch_stage("每日实训", "daily_train.json")

    def claim_training(self):
        """每日实训页：逐个领奖，再按活跃度决定合成奇巧零食或结束收尾。

        整块实训页正文按文字找「领取」，不写死单个按钮的坐标；每次点完都点一下左上角
        空白并等 2 秒，避免「获得物品」提示一直盖着还没领的「领取」键。
        """
        matched = self._match_box("领取", [150, 120, 1900, 1050])
        if self.claim_clicks < 20 and matched is not None:
            # 上限 20：防御「领取」二字被反复命中导致无限点击，正常一页的卡片远少于 20 张。
            self.claim_clicks += 1
            self.click_box(matched)
            # 领完鼠标会停留在原地，正好盖住下面那张卡上的「领取」键；点一下左上角
            # 那块空白（0,0 附近没有按钮）把提示关掉，再等 2 秒让提示消失、卡片刷新。
            key_mouse_manager.click_point(0, 0)
            # sleep 是入队执行的，必须等它执行完（wait）才真的等了 2 秒。
            key_mouse_manager.sleep(2)
            key_mouse_manager.wait()
            return
        # 进度条上那一排刻度数字，用来判断是否已满 500、是否卡在 400。
        progress = self._read_number([316, 344, 368, 370])
        if progress is None:
            # 领奖的获得物品提示可能压住进度条：连读三帧都读不到再往下判。
            self.progress_retries += 1
            if self.progress_retries <= 3:
                CUS_LOGGER.debug("每日实训页没读到活跃度，先等一帧（%s/3）", self.progress_retries)
                return
        else:
            self.progress_retries = 0
        if progress == 500:
            # 活跃度满 500：点进度条末尾那颗带红点的礼物（实测图标中心 1612,313）。
            self.click_box([1583, 283, 1643, 343])
            # 点击是入队执行的，而 finish_task 里的 stop() 会清空键鼠队列：
            # 不等这一下真正点完就停任务，500 里程碑的奖励永远领不到。
            key_mouse_manager.wait()
            self.finish_task()
            return
        if progress == 400:
            if self.snack_done:
                # 合过一次还是 400，再合也没有意义，直接收尾并说明原因。
                CUS_LOGGER.warning("合成奇巧零食后活跃度仍读到 400，本次收尾继续")
                self.finish_task()
                return
            # 活跃度卡在 400：合成奇巧零食补满，合成完再由 craft_snack 切回本脚本重判一次。
            self.snack_phase = 0
            self.snack_index = 0
            self._switch_stage("合成零食", "daily_snack.json")
            return
        if progress is None:
            CUS_LOGGER.warning(
                "每日实训连读 3 帧都读不到活跃度（识别区域 [316, 344, 368, 370]），"
                "没能确认已满 500，500 里程碑奖励可能没领；本次收尾继续")
            self.finish_task("活跃度读不到，500 里程碑奖励可能没领")
            return
        CUS_LOGGER.warning("每日实训活跃度读到 %s，不是 500，500 里程碑奖励可能没领；本次收尾继续",
                           progress)
        self.finish_task(f"活跃度读到 {progress}")

    def craft_snack(self):
        """消耗品合成：点开筛选，逐格找到奇巧零食，合成后退回每日实训。

        由两条脚本事件调用：`消耗品合成页`（点筛选、扫描、点合成）与 `确认合成弹窗`
        （弹窗会盖住页面标题，那时只有它命中）。进入页面与筛选弹窗里的勾选全由脚本点击，
        这里只做脚本表达不了的部分：按序号遍历格子、读右侧物品名再决定下一步，
        以及点完确认后连按两次 ESC 切回收尾脚本。
        """
        if self.snack_phase == 0:
            # 脚本点完筛选弹窗的「确认」这里才继续：弹窗还开着就等，别去点它背后的格子。
            if self._text_visible("筛选规则", [399, 252, 530, 288]):
                self._log_once("snack_dialog", "筛选规则页还开着，等脚本关掉它")
                return
            # 识别框只盖住「筛选」两个字，可点区域在它左边（含漏斗图标），实测点框中心点不到。
            if not self._text_visible("筛选", [161, 973, 216, 1004]):
                self._log_once("snack_filter", "还没认出「筛选」，等界面刷新")
                return
            key_mouse_manager.click_point(124, 990)
            key_mouse_manager.wait()
            self.snack_phase = 1
            CUS_LOGGER.debug("消耗品合成：打开筛选")
            return
        if self.snack_phase == 1:
            # 等脚本把弹窗勾完并确认关掉，再开始逐格扫描。
            if self._text_visible("筛选规则", [399, 252, 530, 288]):
                self._log_once("snack_back", "筛选规则页还没关，等脚本确认")
                return
            self.snack_index = 0
            self.snack_phase = 2
            return
        if self.snack_phase == 2:
            total = len(SNACK_GRID_X) * len(SNACK_GRID_Y)
            if self.snack_index >= total:
                self._snack_abort(f"{total} 个格子里没有找到奇巧零食")
                return
            x = SNACK_GRID_X[self.snack_index % len(SNACK_GRID_X)]
            y = SNACK_GRID_Y[self.snack_index // len(SNACK_GRID_X)]
            self.snack_index += 1
            CUS_LOGGER.debug("消耗品合成：点开第 %s/%s 格 (%s, %s)", self.snack_index, total, x, y)
            key_mouse_manager.click_point(x, y)
            # 等这一下点完，再等 2 秒让右侧物品名刷新：名字没变会误判成「不是奇巧零食」。
            key_mouse_manager.sleep(2)
            key_mouse_manager.wait()
            self.snack_phase = 3
            return
        if self.snack_phase == 3:
            # 格子本身只有图标和数量，物品名在右侧详情里。
            name = (self.ts.ocr_one_row(self.screen, [1025, 162, 1174, 207]) or "").replace(" ", "")
            if "奇巧" in name and "零食" in name:
                CUS_LOGGER.debug("消耗品合成：找到%s，准备合成", name)
                self.snack_phase = 4
                return
            CUS_LOGGER.debug("消耗品合成：第 %s 格是 %r，继续找", self.snack_index, name)
            self.snack_phase = 2
            return
        if self.snack_phase == 4:
            if not self._click_text_in("合成", [1159, 969, 1212, 999]):
                self._log_once("snack_craft", "还没认出「合成」，等界面刷新")
                return
            self.snack_phase = 5
            CUS_LOGGER.debug("消耗品合成：合成奇巧零食")
            return
        if self.snack_phase == 5:
            # 弹窗出现后页面标题会被遮住，这条流程靠 `确认合成弹窗` 事件继续进来。
            if not self._text_visible("确认合成", [890, 360, 1032, 420]):
                self._log_once("snack_dialog_wait", "合成数量弹窗还没出现，等界面刷新")
                return
            CUS_LOGGER.debug("消耗品合成：点确认，随后连按两次 ESC 退回每日实训")
            key_mouse_manager.click_point(1188, 703)
            key_mouse_manager.wait()
            # 点确认之后不再依赖任何锚点：结果提示、合成页、万能合成页逐级退出，一次做完。
            key_mouse_manager.sleep(1)
            key_mouse_manager.wait()
            self._press("esc")
            self._press("esc")
            self.snack_done = True
            self._switch_stage("每日实训", "daily_train.json")
            return
        # 阶段 6：放弃合成后的退出出口。阶段号没有别的取值，越界说明状态被写坏了，
        # 记一条日志再按放弃处理，不静默走退出流程。
        if self.snack_phase != 6:
            self._log_once("snack_phase_odd", f"消耗品合成遇到未定义的阶段 {self.snack_phase}，按放弃退出")
        self._press("esc")
        self._press("esc")
        self.snack_done = True
        self._switch_stage("每日实训", "daily_train.json")

    def _snack_abort(self, reason):
        """放弃本次合成：记一条 warning 说明原因，跳到退出阶段。

        Args:
            reason: 放弃的原因，写进日志给用户看。
        """
        CUS_LOGGER.warning("消耗品合成：%s，跳过本次合成直接退回每日实训", reason)
        self.snack_phase = 6
    def _esc_initial(self):
        """开局还没认到过任何已知页面时，按 ESC 把界面退到能认的地方。

        只在开局用：认到过任何一页之后就不再按 ESC，推进几乎都有标识，乱按只会把
        正在进行的流程打断（进场加载、战斗、结算都属于这种）。静默期内不重复按，
        免得同一页连按。
        """
        # 命中过任一事件就说明已经认到过页面（action_history 由框架每次命中追加，只截断不清空），
        # 不再另存一个镜像布尔。
        if self.action_history:
            return
        if self.state == "black":
            # 黑屏加载里按 ESC 只会把加载打断，等画面出来再判断。
            return
        if self._cooling(self.esc_time):
            return
        CUS_LOGGER.debug("开局还没认出任何已知页面，按 ESC 退回上一级（当前状态 %s）", self._state_label())
        self._press("esc")
        self.esc_time = time.monotonic()

    def finish_task(self, note=None):
        """结束本次任务：停止状态机并释放截图与输入资源，最后才记完成。

        Args:
            note: 收尾不完整时的补充说明；给了它就按「流程结束」记，不宣称任务完成。
        """
        self.update_state("收尾完成")
        self.stop()
        # stop() 之后才记结果：先宣称完成再释放资源会把失败路径也说成成功。
        if note:
            CUS_LOGGER.info("日常流程结束（%s）", note)
        else:
            CUS_LOGGER.info("日常任务完成")

    def _name_matches(self, name, text):
        """识别到的文字里是否有配置的副本名，允许一个字以内的识别误差。

        OCR 会把生僻字认错（例如「蠹役饥肠」认成「蠢役饥肠」），这里逐窗口允许一次
        替换或插入，只用来确认目标副本名本身。

        Args:
            name: 配置的副本短名。
            text: 单条识别结果。

        Returns:
            True 表示这条识别结果就是配置的副本。
        """
        if name in text:
            return True
        padded = text + chr(32)
        return any(is_edit_distance_at_most_one(name, padded[index:index + len(name)],
                                           padded[index + len(name)])
                   for index in range(len(padded) - len(name)))

    def _list_ticks(self, name, texts):
        """按录入顺序判断目标副本在可见副本的上方还是下方。

        Args:
            name: 配置的副本短名。
            texts: 本帧列表区域识别到的文字。

        Returns:
            滚动格数：目标在下方为 -8（向下），在上方为 8（向上）；无法判断时向下。
        """
        if self.list_direction is not None:
            return self.list_direction
        order = [item.split("-", 1)[0] for item, _ in self._targets()]
        target = next((index for index, item in enumerate(order) if item.startswith(name)), None)
        visible = [index for index, item in enumerate(order)
                   if any(self._name_matches(item, text) for text in texts)]
        if target is None or not visible:
            return -8
        nearest = min(visible, key=lambda index: abs(index - target))
        self.list_direction = -8 if nearest < target else 8
        return self.list_direction

    def _dungeon_name_visible(self):
        """读取准备页中央的副本名，判断是否是配置的那个副本。

        只有认到完整的「副本名|难度」那一行且名字对不上时才判定走错副本；
        认到的是别的东西或还没渲染出来时返回 None，避免把正确的准备页踢掉。

        Returns:
            True 是配置的副本；False 明确是别的副本；None 无法判断。
        """
        # 内圈与外圈准备页的副本名位置不同，取一个两边都覆盖的区域，避免换模式就认不到。
        texts = [text for text, _ in self._region_texts([400, 90, 1600, 200])]
        if not texts:
            return None
        name = self._short_name()
        if any(self._name_matches(name, text) for text in texts):
            return True
        if any("难度" in text for text in texts):
            return False
        return None

    def _targets(self):
        """返回本模式的副本清单。

        Returns:
            [(展示名, 套装说明), ...]，顺序即游戏内副本列表从上到下的顺序。
        """
        return INNER_TARGETS if self._module() == "inner" else OUTER_TARGETS

    def _short_name(self):
        """返回配置副本的短名（「展示名-套装」里破折号前的部分）。

        Returns:
            用于在副本列表里匹配的名字。
        """
        return str(self.config[self._module()]).split("-", 1)[0]

    def _module(self):
        """返回配置的运行模式。

        Returns:
            inner 表示饰品提取，outer 表示侵蚀隧洞。
        """
        return str(self.config["module"])

    def _support_on(self):
        """返回当前运行模式是否开启支援。

        Returns:
            True 表示需要替换支援角色。
        """
        return bool(self.config[f"{self._module()}_support"])

    def _planned_runs(self, stamina_box):
        """按配置的次数或当前开拓力算出本张挑战要刷的轮数。

        Args:
            stamina_box: 开拓力数字的识别区域 [左, 上, 右, 下]，仅自动推算时读取。

        Returns:
            本张挑战的轮数；配置里选了固定次数就直接用它，
            RUNS_AUTO 时按开拓力推算，不足一次挑战返回 0，读不到开拓力返回 None。
        """
        module = self._module()
        runs = int(self.config[f"{module}_runs"])
        if runs != RUNS_AUTO:
            return runs
        # 开拓力写作「当前值/上限」，取斜杠前的当前值。
        raw = self.ts.ocr_one_row(self.screen, stamina_box) or ""
        match = re.search(r"(\d+)\s*/", raw)
        if match is None:
            self._log_once("stamina_read", "开拓力识别：%r → 读不到「当前值/上限」，本轮不判断能刷几次", raw)
            return None
        stamina = int(match.group(1))
        # 每次挑战固定消耗 40 点开拓力，能刷的次数就是「当前值 // 40」。
        planned = stamina // 40
        CUS_LOGGER.debug("开拓力识别：%r → 当前 %s，本次计划刷 %s 次", raw, stamina, planned)
        return planned

    def _read_number(self, box):
        """返回识别区域内的第一个数字。

        Args:
            box: 识别区域 [左, 上, 右, 下]。

        Returns:
            识别到的整数；没有数字时返回 None。
        """
        match = re.search(r"(\d+)", self.ts.ocr_one_row(self.screen, box) or "")
        return int(match.group(1)) if match else None

    def _settled(self, box, texts):
        """同一识别区域连续两轮识别到相同内容，说明列表已经停止滚动。

        Args:
            box: 识别区域 [左, 上, 右, 下]。
            texts: 本帧该区域识别到的文字。

        Returns:
            True 表示这一帧的坐标可以直接拿去点击。
        """
        key = tuple(box)
        signature = "".join(texts)
        previous = self.list_texts.get(key)
        self.list_texts[key] = signature
        return previous == signature

    def _scroll_once(self, box, point, ticks, texts, message):
        """列表静止时才滚一屏；连续多帧静止仍没命中说明已经滚到底。

        每次滚动后列表要过一会儿才落定，落定前那一帧的识别结果不可信——
        所以只在「这一帧和上一帧内容完全一致」时才滚，避免刚滚过就把还看得见的目标翻走。

        Args:
            box: 判断内容是否变化的识别区域 [左, 上, 右, 下]。
            point: 滚动时鼠标悬停位置 (x, y)，沿用旧版实测位置。
            ticks: 滚动格数，正数向上、负数向下。
            texts: 本帧该区域识别到的文字，按识别顺序拼接后作为页面标识。
            message: 已经滚到底仍不满足条件时抛出的说明。

        Raises:
            RuntimeError: 该区域连续多帧没有变化，滚动不再生效。
        """
        key = tuple(box)
        if not self._settled(box, texts):
            # 内容还在变化：刚滚过或仍在滚动，这一轮只观察不动作。
            self.list_misses[key] = 0
            return
        still = self.list_misses.get(key, 0) + 1
        self.list_misses[key] = still
        if still >= 3:
            raise RuntimeError(message)
        key_mouse_manager.scroll_point(*point, ticks)
        # 滚轮是入队执行的：等这一下真正滚完，下一轮截到的画面才是滚过之后的画面；
        # 否则会拿着滚动前的那一帧去算落点，点到的就是滚上来的别的行。
        key_mouse_manager.wait()

    def _enemy_distance(self):
        """返回小地图红点距小地图中心的最小像素距离。

        Returns:
            距离（像素）；小地图上没有红点时返回 None。
        """
        local = get_minimap(self.screen, radius=MINIMAP_RADIUS, copy=True, rotation=True)
        # 红点颜色为 (47, 47, 232)，容差 5000 用于吸收渲染差异。
        mask = np.sum((local - np.array((47, 47, 232))) ** 2, axis=-1) <= 5000
        rows, cols = np.where(mask)
        if not len(rows):
            return None
        distances = np.sqrt((cols - MINIMAP_RADIUS) ** 2 + (rows - MINIMAP_RADIUS) ** 2)
        return float(distances.min())


def create_engine(*, script=False):
    """按注册表约定创建内核实例。

    Args:
        script: 由注册表传入的运行形态标记；本内核只按 JSON 脚本运行，不使用该标记。

    Returns:
        已加载模块配置的日常内核。
    """
    return DailyKernel()
