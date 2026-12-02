"""日常内核：界面识别与流程推进由 `actions/` 下的脚本完成，本内核只提供脚本能调用的方法。

内核负责两类事：需要读配置或读数值的判断，以及同一画面上无法用锚点区分的连续几步
（支援替换、消耗品合成这类按钮固定、页面不换的操作，靠内核里的阶段号一步步推进）。


- `daily_relic.json`：生存索引 → 进副本 → 秘技 → 接敌 → 退出关卡；
- `daily_reward.json`：委托 → 每日实训领奖，领满后结束任务；
- `daily_snack.json`：活跃度卡在 400 时合成奇巧零食，合成完切回收尾脚本。

每个方法处理当前画面的一个判断与一个动作：不循环、不睡眠、不重试，做完立即返回，
由状态机的下一轮轮询重新识别画面。
"""

import logging
import re
import time
from pathlib import Path

import numpy as np

from core.common.ocr import is_edit_distance_at_most_one
from core.common.runtime import ScriptKernel, set_forground
from core.daily.relic_targets import (
    INNER_TARGETS,
    OUTER_TARGETS,
    RUNS_CHOICES,
    SUPPORT_ROLE_CHOICES,
    SUPPORT_SLOT_CHOICES,
)
from tool.GLOBAL import get_global_stop_flag, key_mouse_manager
from tool.log import CUS_LOGGER
from tool.public_ocr import clean_text, load_actions
from tool.storage import load_module_settings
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
# 副本列表的识别区域：副本名与同一行的「进入」都落在这一块里。
LIST_BOX = [660, 260, 1700, 990]
# 消耗品列表的格子中心：列 x、行 y（数量标签在格子底部，实测列距 133、行距 157）。
SNACK_GRID_X = (158, 291, 424)
SNACK_GRID_Y = (168, 325, 482, 639, 796)
# 运行模式 → 左侧菜单里要点击的分类名。
MODULE_CATEGORY = {"inner": "饰品提取", "outer": "侵蚀隧洞"}
# 「开始挑战」按钮的识别区域：准备页、队伍页、支援页里它都落在右下角这一带，
# 用一个框覆盖住，按按钮本身识别，不依赖各页标题。
START_BOX = [1450, 935, 1900, 1040]
# 支援角色页「替换几号位」四个位置的落框，按号位顺序；两边的页面布局不同：
# 内圈是页面底部一排小按钮，外圈是页面中部一排角色位。
SUPPORT_SLOTS = {
    "inner": ([631, 805, 684, 831], [720, 803, 777, 832],
              [821, 805, 873, 834], [908, 802, 959, 833]),
    "outer": ([745, 497, 791, 522], [1056, 529, 1108, 559],
              [1357, 496, 1439, 537], [1671, 524, 1740, 570]),
}
# 按下「开始挑战 / 挑战」后留给画面切换的秒数：这段时间内不再点第二下，
# 超时还没切走就说明这一下没生效，允许再点。
START_GAP = 5
# 兜底脚本事件的名字：判断「是不是连续认不出来」时要用它，见 recover()。
RECOVER_EVENT = "未知界面"
# 连续认不出任何已知画面超过这么久才允许按 ESC：页面切换的那一两帧不算。
UNKNOWN_DWELL = 15
# 准备页读不到关键数值（副本名、开拓力、挑战次数）时最多等多久，超过就按失败处理。
READ_TIMEOUT = 10
# 任务阶段 → 动作脚本：三份脚本按阶段接力，主循环始终跑当前这一份。
SCRIPTS = {
    "relic": "daily_relic.json",
    "reward": "daily_reward.json",
    "snack": "daily_snack.json",
}


class DailyKernel(ScriptKernel):
    """日常内核。"""

    def __init__(self):
        super().__init__()
        self.config = load_module_settings(__file__)["daily_relic"]
        self._validate_config()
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
        # 上一次按下「开始挑战 / 挑战」的时间：START_GAP 内不重复点，避免同一页连点第二下。
        self.start_time = None
        # 本次挑战是否已经放完秘技：放完就只走接敌，不再重复按键。
        self.skill_done = False
        # 本次运行是否认到过任何一页：开局还没认到时兜底按 4 秒一次的短间隔退回。
        self.page_seen = False
        # 准备页副本不符时已经刷新列表的次数，避免无限刷新。
        self.refresh_count = 0
        # 上一次原地攻击的时间。
        self.attack_time = None
        # 开始读不到副本名的时间：一直读不到就当成走错了本，退回复位而不是卡在准备页。
        self.prepare_time = None
        # 开始读不到开拓力、挑战次数的时间：读不到不等于 0，等不到就按失败处理。
        self.stamina_time = None
        self.count_time = None
        # 进入「整屏都认不出来」的时间：连续超过 UNKNOWN_DWELL 才按 ESC。
        self.unknown_time = None
        # 上一次状态机命中的事件名，用于只在变化时打一条日志。
        self.last_action = None
        # 委托页连续没认出可领奖励的帧数，用于区分「没奖励」与「页面还没渲染」。
        self.commission_misses = 0
        # 每日实训已点击「领取」的次数与上一次落框，避免对同一张卡片连点。
        self.claim_clicks = 0
        self.claimed_box = None
        self.claim_waits = 0
        # 活跃度连续读不到的次数，用于区分被提示挡住和真读不出来。
        self.progress_retries = 0
        # 消耗品合成的阶段：0 万能合成、1 前往、2 筛选、3 筛选规则、4 筛选项、5 确认筛选、
        # 6 逐格点开找奇珍零食、7 合成、8 确认合成、9 关闭结果、10 已结束（准备退回）。
        # 另有已点格数与上一次读到的物品名，用来判断列表是否已经点到底。
        self.snack_phase = 0
        self.snack_index = 0
        self.snack_last_name = None
        self.snack_same = 0
        # 本次运行是否已经合成过奇巧零食：合过之后不再重进合成流程。
        self.snack_done = False
        # 每类「只在内容变化时打一条」的 debug 上次内容。
        self.last_debug = {}
        # 上一轮算出的「进入」落框，用来判断列表是否已经停止滚动。
        self.enter_box = None
        # 上一轮算出的分类落框，同样用来跳过滚动途中那一帧的坐标。
        self.category_box = None
        # 初始状态：还没认出任何已知界面，第一轮由脚本自己认。
        self.update_state("relic_entry")
        # 普通模式的模块按钮直接启动本内核：装载遗器本主流程的脚本；
        # 调试模式里选了别的脚本时由运行入口覆盖。
        self._load_script("relic")

    def _validate_config(self):
        """启动前校验运行模式与支援相关配置，非法值直接报中文错误。

        界面上这些都只能在合法范围里选，但配置文件能手改；不校验的话会跑到一半才
        抛 KeyError / IndexError，现场看不出是哪个配置写错了。

        Raises:
            ValueError: 运行模式、支援替换位置、支援角色序号或秘技顺序不合法。
        """
        module = self.config["module"]
        if module not in MODULE_CATEGORY:
            raise ValueError(f"运行模式只能是 inner 或 outer，当前配置为 {module!r}")
        # 两种模式的支援配置都校验：现在用不到的那份也可能被手改，切模式时才炸更难看。
        for mode in MODULE_CATEGORY:
            slot = int(self.config[f"{mode}_support_slot"])
            if slot not in SUPPORT_SLOT_CHOICES:
                raise ValueError(f"{mode} 的支援替换位置只能是 {SUPPORT_SLOT_CHOICES}，当前配置为 {slot}")
            index = int(self.config[f"{mode}_support_index"])
            if index not in SUPPORT_ROLE_CHOICES:
                raise ValueError(f"{mode} 的支援角色序号只能是 {SUPPORT_ROLE_CHOICES}，当前配置为 {index}")
        order = str(self.config["inner_skill_order"])
        if not set(order) <= {"1", "2", "3", "4"}:
            raise ValueError(f"秘技顺序只能包含 1~4，当前配置为 {order!r}")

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

    def _load_script(self, stage):
        """换成下一阶段的动作脚本，主循环下一轮就按新脚本识别画面。

        Args:
            stage: relic（遗器本主流程）、reward（收尾领奖）或 snack（消耗品合成）。
        """
        path = Path(__file__).parent / "actions" / SCRIPTS[stage]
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

    def _match_box(self, text, box):
        """返回区域里第一条含指定文字的识别框。

        Args:
            text: 要匹配的文字。
            box: 识别区域 [左, 上, 右, 下]。

        Returns:
            [左, 上, 右, 下]；没有命中时返回 None。
        """
        for item in self.ts.find_with_box(box=box, redundancy=20):
            if text in clean_text(item["raw_text"]):
                return [int(value) for value in item["box"]]
        return None

    def _page_texts(self, box=None):
        """整页（或指定区域）识别到的文字与坐标，用于落点不对时定位。

        Args:
            box: 识别区域 [左, 上, 右, 下]；不传时取整个画面。

        Returns:
            [(文字, [左, 上, 右, 下]), ...]
        """
        items = self.ts.find_with_box(box=box or [0, 0, self.xx, self.yy], redundancy=0)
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
        return any(text in clean_text(item["raw_text"])
                   for item in self.ts.find_with_box(box=box, redundancy=20))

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
        """每轮记录一次状态机结果，识别不到时明确提示是加载中或未知页面。

        Returns:
            (命中的事件名, 动作结果)；收到停止请求时返回空事件名。
        """
        # 一轮要按顺序识别十几处界面，每处一次 OCR，这段时间里可能已经收到停止请求；
        # 主循环只在进入本方法前查过一次，所以在下发动作前补最后一次，其余方法不再各自重复。
        if self._stopped():
            return "", 0
        name, result = super().run_static(*args, **kwargs)
        if name and name != RECOVER_EVENT:
            self.page_seen = True
        if name != self.last_action:
            self.last_action = name
            if name:
                CUS_LOGGER.debug("状态机执行「%s」，当前状态 %s", name, self.state)
            else:
                CUS_LOGGER.debug(
                    "状态机本轮没有命中任何已知界面（加载中或未知页面），不执行任何动作，当前状态 %s",
                    self.state,
                )
                # 兜底按 ESC 之前先把这一帧认到了什么记下来：下一份日志才能看出是哪一页没认出来。
                if CUS_LOGGER.isEnabledFor(logging.DEBUG):
                    CUS_LOGGER.debug("未知界面本帧识别到：%s", self._page_texts())
        return name, result

    def index_page(self):
        """生存索引页：先点配置的副本分类，再定位副本点「进入」。

        分类只点一次：点过之后右侧就是副本列表，用 category_clicked 记住，免得整页都
        可见的「生存索引」每轮都把分类再点一遍。分类没认到、但右侧已经在列本模式的
        副本时（手动点过分类、刚刷新完列表），直接去定位副本。
        """
        if self.category_clicked:
            self.enter_dungeon()
            return
        self.category_clicked = self.select_category()
        if not self.category_clicked and self._target_listed():
            self.category_clicked = True
            self.enter_dungeon()

    def _target_listed(self):
        """副本列表里是否已经出现本模式的副本名。

        Returns:
            True 表示右侧已经是本模式的副本列表，可以跳过点分类直接定位副本。
        """
        targets = INNER_TARGETS if self._module() == "inner" else OUTER_TARGETS
        texts = [clean_text(item["raw_text"])
                 for item in self.ts.find_with_box(box=LIST_BOX, redundancy=20)]
        return any(self._name_matches(item.split("-", 1)[0], text)
                   for item, _ in targets for text in texts)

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
        items = self.ts.find_with_box(box=box, redundancy=20)
        texts = [clean_text(item["raw_text"]) for item in items]
        hits = [(item, text) for item, text in zip(items, texts) if target in text]
        if hits:
            # 菜单项挨得很近，OCR 有时会把相邻两行并成一个高框：优先选最矮的（单行）。
            item, text = min(hits, key=lambda hit: hit[0]["box"][3] - hit[0]["box"][1])
            # 菜单滚动带惯性：滚动途中截到的框，下一帧已经偏移了整行，照它点就会点到
            # 滚上来占住这个位置的别的分类。两轮算出的落框一致才点，否则等下一轮。
            if not self._box_steady(item["box"], self.category_box):
                self.category_box = item["box"]
                self._log_once("category_box", "分类 %s 的落框还在变化，本轮不点击：%s", target, item["box"])
                return False
            CUS_LOGGER.debug("点击分类 %s：识别内容 %s 识别框 %s", target, text, item["box"])
            self.category_box = None
            self.click_box(item["box"])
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

    def enter_dungeon(self):
        """点击配置副本同一行的「进入」，点中后进入副本准备页。

        Raises:
            RuntimeError: 列表滚到底仍未找到配置的副本。
        """
        module = self._module()
        name = str(self.config[module]).split("-", 1)[0]
        box = LIST_BOX
        items = self.ts.find_with_box(box=box, redundancy=20)
        texts = [clean_text(item["raw_text"]) for item in items]
        if not texts:
            # 刚切到这一页时列表还没渲染出来：先把这一帧等过去再判方向，
            # 否则会对着空列表滚一屏，把本来就在最上方的副本滚走。
            self._log_once("list_loading", "副本列表还没识别出文字（可能在加载），本轮不滚动")
            return
        named = [item for item, match in zip(items, texts) if self._name_matches(name, match)]
        if named and not any(name in match for match in texts):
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
        name_box = named[0]["box"]
        row_y = (name_box[1] + name_box[3]) / 2
        for item in items:
            enter_box = item["box"]
            if "进入" not in clean_text(item["raw_text"]) or enter_box[0] <= name_box[2]:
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
        """点「开始挑战 / 挑战」并记下时间，START_GAP 秒内不重复点。

        按钮点下去之后画面要过一会儿才切走，这段时间里同一颗按钮再点一次会重复进关；
        反过来，超时还没切走说明这一下没生效，允许重试。

        Args:
            text: 按钮文字，外圈准备页上是「挑战」，其余都是「开始挑战」。
            box: 按钮的识别区域 [左, 上, 右, 下]。

        Returns:
            True 表示这一轮点到了。
        """
        if self.start_time is not None and time.monotonic() - self.start_time < START_GAP:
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
            "outer": ([1640, 53, 1739, 80], [1491, 850, 1601, 879], [1223, 876, 1276, 906]),
        }[module]
        loaded = self._dungeon_name_visible()
        if loaded is None:
            # 读不到副本名：多半是还在加载，也可能是识别区域和当前版式不符。
            # 一直读不到就按「不是配置的副本」退回复位，别在这里静默卡死。
            if self.prepare_time is None:
                self.prepare_time = time.monotonic()
            elif time.monotonic() - self.prepare_time < READ_TIMEOUT:
                return
            else:
                CUS_LOGGER.warning(
                    "准备页连续 %s 秒读不到副本名，按「不是配置的副本」退回复位（配置 %s）",
                    READ_TIMEOUT,
                    self.config[module],
                )
                loaded = False
        else:
            self.prepare_time = None
        if loaded is False:
            if self.state == "relic_refresh":
                # 已经发出刷新请求，这一帧只是还没退出去：等画面走了再判，不要再按一次 ESC。
                return
            # 准备页不是配置的副本：ESC 退回生存索引，脚本会把页签切到每日实训再切回来刷新列表。
            # 连续刷新两次仍不符说明配置或界面有问题。
            self.refresh_count += 1
            if self.refresh_count > 2:
                raise RuntimeError(
                    f"准备页副本名读不到或与配置（{self.config[module]}）不符，刷新列表后仍不对，"
                    "请检查配置的副本名与识别区域")
            CUS_LOGGER.debug("准备页副本与配置不符，退回生存索引刷新列表（第 %s 次）", self.refresh_count)
            # 每次退回都重新计时：下一次准备页照样先给 10 秒渲染时间。
            self.prepare_time = None
            key_mouse_manager.press("esc")
            self.category_clicked = False
            self.update_state("relic_refresh")
            return
        self.refresh_count = 0
        # 单次挑战最多设定 6 次；目标次数只算一次，不随每次点击重算。
        if self.count_target is None:
            planned = self._planned_runs(stamina_box)
            if planned is None:
                # 读不到开拓力不等于没有开拓力：等页面渲染，等不到就按失败停下，
                # 不能像以前那样当成 0 次把整轮刷本跳过。
                if self.stamina_time is None:
                    self.stamina_time = time.monotonic()
                    self._log_once("stamina_wait", "准备页还没读到开拓力（%s），等界面刷新", stamina_box)
                    return
                if time.monotonic() - self.stamina_time < READ_TIMEOUT:
                    return
                raise RuntimeError(
                    f"准备页连续 {READ_TIMEOUT} 秒读不到开拓力（识别区域 {stamina_box}），"
                    "无法判断本次刷几次，请检查开拓力显示位置")
            self.stamina_time = None
            if planned <= 0:
                CUS_LOGGER.info("开拓力不足以再刷一次 %s，直接进入收尾", MODULE_CATEGORY[module])
                self.finish_relic()
                return
            self.count_target = min(max(RUNS_CHOICES), planned)
        want = self.count_target
        current = self._read_number(count_box)
        if current is None:
            # 读不到挑战次数同样不等于 0：等渲染，超时就停下来说清楚，不静默停在准备页。
            if self.count_time is None:
                self.count_time = time.monotonic()
                self._log_once("count_wait", "准备页还没读到挑战次数（%s），等界面刷新", count_box)
                return
            if time.monotonic() - self.count_time < READ_TIMEOUT:
                return
            raise RuntimeError(
                f"准备页连续 {READ_TIMEOUT} 秒读不到挑战次数（识别区域 {count_box}），"
                "请检查挑战次数显示位置")
        if current != want:
            # 一次把差值点完，下一轮只核对一次结果；连续三轮仍不对再报错。
            self.count_clicks += 1
            if self.count_clicks > 3:
                raise RuntimeError(f"挑战次数连续 {self.count_clicks} 轮仍停在 {current}，无法调整到 {want}")
            for _ in range(abs(want - current)):
                self.click_box([1816, 873, 1876, 911] if want > current else minus_box)
            return
        self.count_clicks = 0
        if module == "inner" and self._support_on() and not self.support_done:
            # 支援入口本身是开关，隔一帧就点会把刚打开的浮层关掉：等一轮轮询的量级
            # 还认得到支援（没点开）才重试。上一轮执行的就是本事件，action_time 是那一下的时间。
            if time.time() - self.action_time < 3:
                self._log_once("support_wait", "刚点过支援入口，等「支援列表」出现，本轮不重复点")
                return
            # 内圈支援入口在准备页右下角；认不到入口就等下一轮，不盲点。
            self.support_phase = 0
            if not self._click_text_in("支援", [682, 870, 745, 918]):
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
        外圈最后还要点一次「确认」；内圈选完浮层不自动关，就在这一页点右下角「开始挑战」。
        """
        if self.support_done:
            # 支援选完了，但内圈这块浮层选完不会自动关：右下角就是「开始挑战」，
            # 直接点它把这一页推过去，否则这条事件会一直命中、什么也不做，就此卡住。
            self._start_challenge("开始挑战", START_BOX)
            return
        module = self._module()
        if self.support_phase == 0:
            # 支援角色页的布局每轮都要核对：落点不对时能直接从日志看出按钮和角色列表在哪。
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
            rows = ([72, 248], [71, 384], [70, 521], [71, 660], [70, 797], [70, 934])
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
        """外圈队伍页：按配置先点「支援」进支援角色页，支援选完再点开始挑战。"""
        if self._support_on() and not self.support_done:
            self.support_phase = 0
            self.click_box([1053, 969, 1104, 999])
            key_mouse_manager.wait()
            return
        self._start_challenge("开始挑战", START_BOX)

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

    def count_run(self):
        """退出关卡后结束本张挑战：清掉本次运行的临时状态，进入收尾。"""
        self.approach_time = None
        self.list_texts = {}
        self.list_misses = {}
        self.list_direction = None
        self.list_settle = 0
        self.count_target = None
        self.category_clicked = False
        self.support_done = False
        self.skill_done = False
        self.start_time = None
        self.finish_relic()

    def finish_relic(self):
        """遗器本轮数刷完：按配置去领每日奖励，或直接结束任务。"""
        self.list_texts = {}
        self.list_misses = {}
        self.claim_clicks = 0
        self.claimed_box = None
        self.claim_waits = 0
        self.commission_misses = 0
        self.progress_retries = 0
        self.snack_phase = 0
        self.snack_index = 0
        self.snack_last_name = None
        self.snack_same = 0
        self.snack_done = False
        if not self.config["daily_reward"]:
            self.finish_task()
            return
        self._load_script("reward")
        self.update_state("reward_commission")

    def claim_commission(self):
        """委托页：等页面渲染出来再点右下角那颗「领取奖励」，确认真的没得领才退出。

        只认右下角那颗：委托列表每行也有「领取奖励」字样，点行内那颗只会选中委托、
        领不到东西，于是同一颗按钮被反复点。刚点进委托页的几帧按钮还没画出来，
        单帧认不到不等于没有奖励，要连等几帧并认到「委托」标题才判定没得领。
        """
        # 只认下方那颗黄色领取按钮（实测文字框 [1425,911,1577,944]）：
        # 页面上方的提示语「委托奖励已满，赶紧领取奖励帕！」也含「领取奖励」，
        # 按整页去找就会反复点那句提示语，什么都领不到。
        claim_box = self._match_box("领取奖励", [1400, 900, 1600, 955])
        if claim_box is not None:
            self.commission_misses = 0
            CUS_LOGGER.debug("委托页：领取奖励 %s", claim_box)
            self.click_box(claim_box)
            key_mouse_manager.wait()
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
        # 委托领完了：脚本下一轮按这个状态先退出委托页，再去每日实训领奖。
        self.update_state("reward_commission_done")

    def claim_training(self):
        """每日实训页：逐个领奖，再按活跃度决定合成奇巧零食或结束收尾。

        整块实训页正文按文字找「领取」，不写死单个按钮的坐标；点过的按钮还没消失时
        只等不点，避免对同一张卡片连点。
        """
        matched = self._match_box("领取", [150, 120, 1900, 1050])
        if self.claim_clicks < 20 and matched is not None:
            if self._box_steady(matched, self.claimed_box):
                # 还是上一次点过的那个按钮：界面还没刷新，这一轮只等不点。
                self.claim_waits += 1
                if self.claim_waits <= 3:
                    CUS_LOGGER.debug("「领取」还在上次点过的位置，等界面刷新（%s/3）", self.claim_waits)
                    return
            self.claimed_box = matched
            self.claim_waits = 0
            self.claim_clicks += 1
            self.click_box(matched)
            # 点完等这一下真正执行完：点击是入队执行的，不等的话下一帧还是点之前的画面。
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
            self.snack_last_name = None
            self.snack_same = 0
            self._load_script("snack")
            return
        CUS_LOGGER.warning("每日实训活跃度读到 %s，没能确认已满 500，500 里程碑奖励可能没领；本次收尾继续",
                           progress)
        self.finish_task()

    def craft_snack(self):
        """消耗品合成：按界面顺序点开筛选与格子，合成奇巧零食后退回每日实训。

        合成界面是同一页上的多步操作，靠 snack_phase 记住走到第几步：按钮认不到就停在
        当前阶段等下一帧，不盲目推进。阶段 3、4 的筛选项本身没有文字，只能按旧脚本实测
        位置点击。找到奇巧零食后点合成，最后逐级退出并把脚本切回收尾。
        """
        if self.snack_phase == 0:
            if not self._click_text_in("万能合成", [970, 478, 1203, 512]):
                self._log_once("snack_entry", "还没认出「万能合成」入口，等界面刷新")
                return
            self.snack_phase = 1
            CUS_LOGGER.debug("消耗品合成：打开万能合成")
            return
        if self.snack_phase == 1:
            if not self._click_text_in("前往", [1081, 811, 1133, 841]):
                self._log_once("snack_goto", "还没认出「前往」，等界面刷新")
                return
            self.snack_phase = 2
            CUS_LOGGER.debug("消耗品合成：前往消耗品合成")
            return
        if self.snack_phase == 2:
            if not self._click_text_in("筛选", [140, 960, 240, 1010]):
                self._log_once("snack_filter", "还没认出「筛选」，等界面刷新")
                return
            self.snack_phase = 3
            CUS_LOGGER.debug("消耗品合成：打开筛选")
            return
        if self.snack_phase == 3:
            # 筛选面板里的「筛选规则」。
            self.click_box([398, 251, 530, 286])
            self.snack_phase = 4
            CUS_LOGGER.debug("消耗品合成：打开筛选规则")
            return
        if self.snack_phase == 4:
            # 要勾选的那一类筛选项。
            self.click_position([918, 519])
            self.snack_phase = 5
            CUS_LOGGER.debug("消耗品合成：选中筛选项")
            return
        if self.snack_phase == 5:
            if not self._click_text_in("确认", [1159, 794, 1213, 825]):
                self._log_once("snack_confirm_filter", "还没认出筛选的「确认」，等界面刷新")
                return
            self.snack_phase = 6
            CUS_LOGGER.debug("消耗品合成：确认筛选")
            return
        if self.snack_phase == 6:
            # 右侧详情里的物品名：格子本身只有图标和数量。
            name = (self.ts.ocr_one_row(self.screen, [960, 150, 1400, 215]) or "").strip()
            if "奇巧零食" in name:
                self.snack_phase = 7
                CUS_LOGGER.debug("消耗品合成：找到奇巧零食，准备合成")
                return
            same = self.snack_same + 1 if name and name == self.snack_last_name else 0
            self.snack_same = same
            self.snack_last_name = name
            total = len(SNACK_GRID_X) * len(SNACK_GRID_Y)
            if same >= 3:
                CUS_LOGGER.warning("消耗品列表点到底也没找到奇巧零食，跳过本次合成")
                self.snack_phase = 10
                return
            if self.snack_index >= total:
                CUS_LOGGER.warning("消耗品列表点满 %s 格也没找到奇巧零食，跳过本次合成", total)
                self.snack_phase = 10
                return
            x = SNACK_GRID_X[self.snack_index % len(SNACK_GRID_X)]
            y = SNACK_GRID_Y[self.snack_index // len(SNACK_GRID_X)]
            self.snack_index += 1
            CUS_LOGGER.debug("点开消耗品第 %s/%s 格 (%s, %s)", self.snack_index, total, x, y)
            key_mouse_manager.click_point(x, y)
            key_mouse_manager.wait()
            return
        if self.snack_phase == 7:
            if not self._click_text_in("合成", [1157, 965, 1213, 1000]):
                self._log_once("snack_craft", "还没认出「合成」，等界面刷新")
                return
            self.snack_phase = 8
            CUS_LOGGER.debug("消耗品合成：合成奇巧零食")
            return
        if self.snack_phase == 8:
            if not self._click_text_in("确认", [1160, 683, 1212, 714]):
                self._log_once("snack_confirm_craft", "还没认出合成的「确认」，等界面刷新")
                return
            self.snack_phase = 9
            CUS_LOGGER.debug("消耗品合成：确认合成")
            return
        if self.snack_phase == 9:
            if not self._click_text_in("点击空白处关闭", [875, 775, 1045, 806]):
                self._log_once("snack_close", "合成结果还没消失，等界面刷新")
                return
            self.snack_phase = 10
            CUS_LOGGER.debug("消耗品合成：关闭合成结果")
            return
        # 合成结束（或放弃）：消耗品合成 → 万能合成 → 每日实训，逐级退出后交回收尾脚本。
        for _ in range(2):
            key_mouse_manager.press("esc")
            key_mouse_manager.wait()
        self.snack_done = True
        self._load_script("reward")

    def recover(self):
        """整屏认不出任何已知界面：连续等满一段时间才退回上一级。

        认到过画面之后等 UNKNOWN_DWELL 秒；开局还没认到过任何一页时只等 4 秒。
        换页途中的一两帧、黑屏加载、刚点完开始挑战的入场过程、战斗界面都不算「迷路」，
        不能按 ESC。退回时只作废页面级的进度：支援已经选好、秘技已经放完这些事实要保留，
        否则退回以后会把已经做完的事再做一遍。
        """
        if self.state == "black":
            # 画面正在黑屏加载：这一帧什么都认不出来是正常的，按 ESC 只会把加载打断。
            return
        # 刚点过开始挑战：入场加载与开场动画期间整屏都可能认不出来，20 秒内不要按 ESC，
        # 否则会把刚开的一局打断。
        if self.start_time is not None and time.monotonic() - self.start_time < 20:
            self._log_once("entry_wait", "刚进入副本，画面还在过渡，本轮不按 ESC")
            return
        # 开局还没认到过任何画面时用短间隔，先把界面退到能认的地方；认到过就慢慢等。
        # 还没认到过任何一页时用短间隔（4 秒）先把界面退到能认的地方，认到过就慢慢等。
        dwell = UNKNOWN_DWELL if self.page_seen else 4
        if self._in_battle():
            # 命中战斗标志就说明在战斗中：不按 ESC，退出战斗由脚本里的「退出关卡」负责。
            self.unknown_time = None
            self._log_once("battle_wait", "正在战斗中，本轮不按 ESC")
            return
        if self.last_action != RECOVER_EVENT:
            # 上一轮还有别的画面命中：这次只是换页途中的一两帧，先记下时间，等一等再判断。
            self.unknown_time = time.monotonic()
            CUS_LOGGER.debug("本轮没认出任何已知界面，先等 %s 秒再决定是否退回", dwell)
            if CUS_LOGGER.isEnabledFor(logging.DEBUG):
                CUS_LOGGER.debug("未知界面本帧识别到：%s", self._page_texts())
            return
        if self.unknown_time is not None and time.monotonic() - self.unknown_time < dwell:
            return
        self.category_clicked = False
        self.prepare_time = None
        self.start_time = None
        CUS_LOGGER.debug("连续 %s 秒没认出任何已知界面，按 ESC 退回上一级（当前状态 %s）",
                       dwell, self.state)
        key_mouse_manager.press("esc")
        # 下一次退回同样要再等满 UNKNOWN_DWELL，避免每帧都按一次 ESC。
        self.unknown_time = time.monotonic()

    def finish_task(self):
        """结束本次任务：停止状态机，由运行入口释放截图与输入资源。"""
        CUS_LOGGER.info("日常任务完成")
        self.stop()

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
        module = self._module()
        order = [item.split("-", 1)[0] for item, _ in (INNER_TARGETS if module == "inner" else OUTER_TARGETS)]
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
        texts = [clean_text(item["raw_text"])
                 for item in self.ts.find_with_box(box=[400, 90, 1600, 200], redundancy=20)]
        if not texts:
            return None
        name = str(self.config[self._module()]).split("-", 1)[0]
        if any(self._name_matches(name, text) for text in texts):
            return True
        if any("难度" in text for text in texts):
            return False
        return None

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
            本张挑战的轮数；开拓力不足一次挑战时返回 0，读不到开拓力时返回 None。
        """
        module = self._module()
        if not self.config[f"{module}_auto"]:
            return int(self.config[f"{module}_runs"])
        # 开拓力写作「当前值/上限」，取斜杠前的当前值。
        raw = self.ts.ocr_one_row(self.screen, stamina_box) or ""
        match = re.search(r"(\d+)\s*/", raw)
        if match is None:
            CUS_LOGGER.debug("开拓力识别：%r → 读不到「当前值/上限」，本轮不判断能刷几次", raw)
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
