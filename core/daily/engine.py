"""日常内核：日常遗器本 JSON 脚本调用的界面动作。"""

import re

import cv2 as cv
import numpy as np

from core.common.runtime import ScriptKernel
from core.daily.targets import INNER_TARGETS, OUTER_TARGETS, RUN_LIMITS
from tool.key_mouse_manager import key_mouse_manager
from tool.log import CUS_LOGGER
from tool.public_ocr import clean_text
from tool.storage import load_module_settings
from tool.utils.minimap_util import MINIMAP_RADIUS, get_minimap
from tool.utils.mminimap import correct_rotation

# 运行模式 → 生存索引菜单分类名、该分类页面的标志文字、每次消耗的开拓力。
# 分类名是 clean_text 之后的形式（括号与空格会被去掉），顺序即菜单自顶向下的顺序。
MODES = {
    "training": ("培养目标", "培养设置", 40),
    "inner": ("饰品提取", "位面饰品快速提取", 40),
    "calyx_gold": ("拟造花萼金", "基础掉落", 10),
    "calyx_red": ("拟造花萼赤", "命途", 10),
    "stagnant": ("凝滞虚影", "材料属性", 30),
    "outer": ("侵蚀隧洞", "", 40),
    "echo": ("历战余响", "历战余响合计", 30),
}


class DailyKernel(ScriptKernel):
    """日常任务内核。

    窗口、截图与 OCR 来自通用内核；各模式（遗器本、花萼、凝滞虚影、历战余响、
    培养目标）的流程由 core/daily/actions/daily_relic.json 里的界面标志逐帧驱动，
    本类只提供脚本里需要读配置或按行定位的那几步，每次调用只处理当前这一帧的界面。
    """

    def __init__(self):
        super().__init__()
        self.setting = load_module_settings(__file__)["daily_relic"]
        # 副本列表连续滚动仍没看到配置的副本的次数，用于打断无效滚动
        self.list_miss = 0
        # 每次挑战的开拓力消耗：培养目标各行不同，点「进入」时按那一行重新读
        self.run_cost = MODES[self.setting["module"]][2]
        # 关卡内是否正按着前进键；停止任务时要松开
        self.moving = False

    def esc_end(self):
        """按 ESC 退出当前界面并结束任务。"""
        key_mouse_manager.press("esc")
        key_mouse_manager.wait()
        self.stop()

    def select_category(self):
        """生存索引左侧菜单：点开配置的副本分类；已经在这个分类的页面上就不再点。"""
        # 左侧菜单在所有分类页上都显示「生存索引」，靠页面内容判断当前是不是目标分类
        marker = MODES[self.setting["module"]][1]
        if marker and any(marker in item["raw_text"] for item in
                          self.ts.find_with_box(box=[686, 280, 1667, 962], redundancy=20)):
            self.update_state("待进入")
            return
        # 运行模式 → 左侧菜单里的分类名；菜单自顶向下的固定顺序，用来判断该往哪边滚
        target = MODES[self.setting["module"]][0]
        menu_items = tuple(mode[0] for mode in MODES.values())
        target_index = menu_items.index(target)
        seen = []
        texts = []
        # 左侧分类菜单的识别区域
        for item in self.ts.find_with_box(box=[240, 270, 700, 890], redundancy=20):
            text = clean_text(item["raw_text"])
            texts.append(text)
            for index, name in enumerate(menu_items):
                # 用前缀匹配：「更换培养目标」不能被当成「培养目标」
                if not text.startswith(name):
                    continue
                if name == target:
                    CUS_LOGGER.debug("找到分类：%s", target)
                    self.click_box(item["box"])
                    key_mouse_manager.wait()
                    return
                seen.append(index)
        # 界面还在加载时一个分类都认不到，这一帧不做任何操作，等主循环下一帧
        if not seen:
            CUS_LOGGER.debug("左侧菜单还没认到分类，本帧不动：%s", texts)
            return
        # 目标分类不在可见范围：朝它所在的顺序方向滚 3 格
        nearest = min(seen, key=lambda index: abs(index - target_index))
        direct = 3 if nearest > target_index else -3
        CUS_LOGGER.debug("分类 %s 不在可见范围，向%s滚 %d 格", target, "上" if direct > 0 else "下", abs(direct))
        key_mouse_manager.scroll_point(470, 580, direct)
        key_mouse_manager.wait()

    def enter_dungeon(self):
        """关卡列表：点配置关卡同行的「进入」；没配关卡时直接进第一个。"""
        target = self.setting["target"]
        enter = self._find_enter(target, self.setting.get("scene")) if target else self._find_first_enter()
        if enter is not None:
            self.list_miss = 0
            self.run_cost = self._row_cost(enter)
            key_mouse_manager.click_point(*enter)
            key_mouse_manager.wait()
            # 点了「进入」就会进准备页：开启支援时先把「待支援」挂上，脚本据此先开支援；
            # 未开启支援就清掉上一轮的界面状态，避免残留的「次数就绪」跳过调次数
            self.update_state("待支援" if self.setting["support"] else None)
            return
        # 16 屏足够翻完整个副本列表，还没找到就是配置里的名字不对，不再空转
        if self.list_miss >= 16:
            raise RuntimeError(f"副本列表里没有找到「{target}」，请核对日常内核的副本配置")
        self.list_miss += 1
        # 按配置的副本顺序判断目标在可见行的上面还是下面，往对应方向滚一屏；
        # 主循环下一帧的整屏识别在滚动动画之后，不需要另外插等待
        key_mouse_manager.scroll_point(1455, 628, self._list_direction(target) * 5)
        key_mouse_manager.wait()

    def set_runs(self):
        """副本详情页把「挑战次数」调到本次要刷的次数：一帧最多点一次加号。

        次数和开拓力都取本帧的识别结果，所以不能在同一个动作里连点——下一帧才认得到
        新次数。调到目标后把状态置成「次数就绪」，脚本看到这个状态才去点开始挑战，
        避免次数没调好就开打、或者连点把次数顶到上限吃补充道具。
        """
        stamina = self._digits(r"(\d+)\s*/\s*\d{3}") or self.run_cost  # 读不到开拓力就按一次的量
        # 选择器上限：培养目标按「240 / 单次消耗」动态算，其余副本类型固定；实际次数再按开拓力收窄
        limit = (240 // self.run_cost if self.setting["module"] == "training"
                 else RUN_LIMITS[self.setting["module"]])
        target = max(1, min(int(self.setting["runs"]), limit, stamina // self.run_cost))
        current = self._digits(r"挑战次数\D*(\d)")  # 只认这一行，别读成「本周可领取奖励次数」
        if current is not None and current >= target:
            self.update_state("次数就绪")
            return
        self.update_state(None)
        plus = self._find_runs_plus()
        if plus is not None:
            key_mouse_manager.click_point(*plus)
            key_mouse_manager.wait()

    def release_technique(self):
        """关卡内按配置的槽位顺序释放秘技；顺序为空时不释放。"""
        order = self.setting["skill_order"]
        if not order:
            return
        for index, slot in enumerate(order):
            if self._stop:
                return
            CUS_LOGGER.debug("释放秘技：%s 号位", slot)
            key_mouse_manager.press(slot)
            key_mouse_manager.wait()
            # 等切人动作结束再放秘技，单位为秒
            key_mouse_manager.sleep(0.3)
            key_mouse_manager.wait()
            key_mouse_manager.press("technique")
            key_mouse_manager.wait()
            if index < len(order) - 1:
                # 等这一名角色的秘技动作放完再切下一名，单位为秒
                key_mouse_manager.sleep(1.5)
                key_mouse_manager.wait()

    def select_support_slot(self):
        """支援列表里点配置的替换位置，选支援角色与确认交给脚本的后续界面处理。"""
        # 队伍页上 1~4 号位（角色名牌）的坐标，内圈、外圈队伍页各一套
        slots = (
            ([631, 805, 684, 831], [720, 803, 777, 832],
             [821, 805, 873, 834], [908, 802, 959, 833])
            if self.setting["module"] == "inner" else
            ([745, 497, 791, 522], [1056, 529, 1108, 559],
             [1357, 496, 1439, 537], [1671, 524, 1740, 570])
        )
        self.click_box(slots[self.setting["support_slot"] - 1])
        key_mouse_manager.wait()

    def on_stop(self):
        """任务停止时松开前进键（没按着也无害），避免角色一直往前走。"""
        key_mouse_manager.keyUp("move_w")

    def approach_enemy(self):
        """关卡内每帧一步：还远就按住前进，进入攻击范围就停步并点画面中心出手。

        由脚本的关卡内事件逐帧调用；前方没有怪物（已进战/已结算）时那条事件不再命中，
        所以这里不用自己判断战斗状态。
        """
        distance = self._enemy_distance()
        if distance is None:
            return
        moving = distance > 18   # 小地图红点进入该像素距离内即视为可以攻击，单位为像素
        if moving != self.moving:
            self.moving = moving
            if moving:
                key_mouse_manager.keyDown("move_w")
            else:
                key_mouse_manager.keyUp("move_w")
        if not moving:
            key_mouse_manager.click_point(self.xx // 2, self.yy // 2)  # 点画面中心出手
        key_mouse_manager.wait()

    def _list_direction(self, target):
        """目标副本在可见行的上方返回 1（向上滚），下方返回 -1；认不出时先往下。

        副本列表的顺序来自 core/daily/targets.py 的配置清单，列表滚过头时也要
        能往回调，不能一直往下滚到看不见目标。
        """
        order = [name for name, _ in
                 (INNER_TARGETS if self.setting["module"] == "inner" else OUTER_TARGETS)]
        # 配置里的副本名可能带「-位置」，列表里只显示短名，两边都按短名比
        short = target.split("-", 1)[0]
        target_index = next((index for index, name in enumerate(order)
                             if name.split("-", 1)[0] == short), None)
        seen = [index for item in self.ts.find_with_box(box=[660, 260, 1700, 990], redundancy=20)
                for index, name in enumerate(order)
                if name.split("-", 1)[0] in clean_text(item["raw_text"])]
        if target_index is None or not seen:
            return -1
        nearest = min(seen, key=lambda index: abs(index - target_index))
        return 1 if nearest > target_index else -1

    def _digits(self, pattern):
        """在本帧识别到的文字里找第一个匹配 pattern 的数字；没有返回 None。"""
        for item in self.ts.res:
            match = re.search(pattern, item["raw_text"])
            if match:
                return int(match.group(1))
        return None

    def _find_runs_plus(self):
        """找「挑战次数」那一行最右的浅色按钮（加号）；找不到返回 None。

        内圈、外圈详情页排布不同、开拓力用超时整行还会上移，所以用识别到的文字行
        当锚点，只看这一行左右两侧的窄带。
        """
        rows = [item["box"] for item in self.ts.res if "次数" in item["raw_text"]]
        if not rows:
            return None
        left, center_y = max(0, rows[0][0] - 320), (rows[0][1] + rows[0][3]) // 2
        top = max(0, center_y - 45)
        mask = (cv.cvtColor(self.screen[top:center_y + 45, left:], cv.COLOR_BGR2GRAY) > 200)
        found = [(left + x + w // 2, top + y + h // 2)
                 for x, y, w, h, area in
                 cv.connectedComponentsWithStats(mask.astype(np.uint8), 8)[2][1:]
                 if w >= 18 and h >= 18 and area >= 260]
        return max(found) if found else None

    def _enemy_distance(self):
        """返回小地图红点距中心的最小像素距离；未检测到红点时返回 None。"""
        local = correct_rotation(get_minimap(self.screen, radius=MINIMAP_RADIUS,
                                             copy=True))
        # 红点的 BGR 颜色；容差用于吸收渲染差异
        mask = np.sum((local - np.array((47, 47, 232))) ** 2, axis=-1) <= 5000
        ys, xs = np.where(mask)
        if len(ys) == 0:
            return None
        distances = np.sqrt((xs - MINIMAP_RADIUS) ** 2 + (ys - MINIMAP_RADIUS) ** 2)
        return float(distances.min())

    def _find_first_enter(self):
        """列表页里最上面那个「进入」按钮的中心，用作非遗器本模式的入口。"""
        for item in self.ts.find_with_box(box=[600, 200, 1920, 1010], redundancy=20):
            if "进入" in item["raw_text"]:
                box = item["box"]
                return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        return None

    def _find_enter(self, target, scene=None):
        """找配置关卡对应的「进入」按钮中心；找不到返回 None。

        列表有两种版式：遗器本、花萼的「进入」与名字同一行；历战余响是卡片，
        「进入」在名字右下方。所以先按名字定位，再取它右侧最近的「进入」——
        同一行算最近，卡片式会落到卡片右下角那个。
        """
        parts = [part for part in target.split("-") if part]
        names = [item for item in self.ts.res
                 if any(part in clean_text(item["raw_text"]) for part in parts)]
        buttons = [item for item in self.ts.res if "进入" in clean_text(item["raw_text"])]
        for name in names:
            box = name["box"]
            name_y = (box[1] + box[3]) / 2
            # 花萼要求副本场景出现在名字下面那一行，区分同一材料的不同大区
            if scene and not any(scene in clean_text(other["raw_text"]) for other in self.ts.res
                                 if 0 < (other["box"][1] + other["box"][3]) / 2 - name_y <= 80):
                continue
            best = None
            for item in buttons:
                b = item["box"]
                dy = (b[1] + b[3]) / 2 - name_y
                if b[0] <= box[0] or not -30 <= dy <= 150:
                    continue
                if best is None or dy < best[0]:
                    best = (dy, ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2))
            if best is not None:
                return best[1]
        return None

    def _row_cost(self, enter):
        """「进入」同行最近的那个数字就是这一关每次消耗的开拓力；没显示就沿用上次的值。"""
        near = [item for item in self.ts.res
                if item["raw_text"].strip().isdigit() and item["box"][2] < enter[0]
                and abs((item["box"][1] + item["box"][3]) / 2 - enter[1]) <= 30]
        return self.run_cost if not near else int(max(near, key=lambda item: item["box"][2])["raw_text"])


def create_engine(*, script=False):
    return DailyKernel()
