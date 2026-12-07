"""日常内核：日常遗器本 JSON 脚本调用的界面动作。"""

import numpy as np

from core.common.runtime import ScriptKernel
from tool.key_mouse_manager import key_mouse_manager
from tool.log import CUS_LOGGER
from tool.public_ocr import clean_text
from tool.storage import load_module_settings
from tool.utils.minimap_util import MINIMAP_RADIUS, get_minimap
from tool.utils.mminimap import correct_rotation


class DailyKernel(ScriptKernel):
    """日常任务内核。

    窗口、截图与 OCR 来自通用内核；遗器本的流程由
    core/daily/actions/daily_relic.json 里的界面标志逐帧驱动，本类只提供脚本里
    需要读配置或按行定位的那几步，每次调用只处理当前这一帧的界面。
    """

    def __init__(self):
        super().__init__()
        self.relic = load_module_settings(__file__)["daily_relic"]
        # 副本列表连续滚动仍没看到配置的副本的次数，用于打断无效滚动
        self.list_miss = 0
        # 关卡内是否正按着前进键；停止任务时要松开
        self.moving = False

    def esc_end(self):
        """按 ESC 退出当前界面并结束任务。"""
        key_mouse_manager.press("esc")
        key_mouse_manager.wait()
        self.stop()

    def select_category(self):
        """生存索引左侧菜单：点开配置的副本分类；菜单还没渲染完就等下一帧。"""
        # 运行模式 → 左侧菜单里的分类名；菜单自顶向下的固定顺序，用来判断该往哪边滚
        target = {"inner": "饰品提取", "outer": "侵蚀隧洞"}[self.relic["module"]]
        menu_items = ("培养目标", "饰品提取", "拟造花萼", "凝滞虚影", "侵蚀隧洞", "历战余响")
        target_index = menu_items.index(target)
        seen = []
        # 左侧分类菜单的识别区域
        for item in self.ts.find_with_box(box=[240, 270, 700, 890], redundancy=20):
            text = clean_text(item["raw_text"])
            for index, name in enumerate(menu_items):
                if name not in text:
                    continue
                if name == target:
                    CUS_LOGGER.debug("找到分类：%s", target)
                    self.click_box(item["box"])
                    key_mouse_manager.wait()
                    return
                seen.append(index)
        # 界面还在加载时一个分类都认不到，这一帧不做任何操作，等主循环下一帧
        if not seen:
            return
        # 目标分类不在可见范围：朝它所在的顺序方向滚 3 格
        nearest = min(seen, key=lambda index: abs(index - target_index))
        key_mouse_manager.scroll_point(470, 580, 3 if nearest > target_index else -3)
        key_mouse_manager.wait()

    def enter_dungeon(self):
        """副本列表：看到配置的副本就点它同行的「进入」，否则向下滚一屏。"""
        target = self.relic["target"]
        enter = self._find_enter(target)
        if enter is not None:
            self.list_miss = 0
            key_mouse_manager.click_point(*enter)
            key_mouse_manager.wait()
            # 点了「进入」就会进准备页：开启支援时先把「待支援」挂上，脚本据此先开支援
            if self.relic["support"]:
                self.update_state("待支援")
            return
        # 16 屏足够翻完整个副本列表，还没找到就是配置里的名字不对，不再空转
        if self.list_miss >= 16:
            raise RuntimeError(f"副本列表里没有找到「{target}」，请核对日常内核的副本配置")
        self.list_miss += 1
        # 鼠标悬停在副本列表上向下滚一屏；主循环下一帧的整屏识别在滚动动画之后，
        # 不需要另外插等待
        key_mouse_manager.scroll_point(1358, 698, -5)
        key_mouse_manager.wait()

    def release_technique(self):
        """关卡内按配置的槽位顺序释放秘技；顺序为空时不释放。"""
        order = self.relic["skill_order"]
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
            if self.relic["module"] == "inner" else
            ([745, 497, 791, 522], [1056, 529, 1108, 559],
             [1357, 496, 1439, 537], [1671, 524, 1740, 570])
        )
        self.click_box(slots[self.relic["support_slot"] - 1])
        key_mouse_manager.wait()


    def on_stop(self):
        """任务停止时松开前进键（没按着也无害），避免角色一直往前走。"""
        key_mouse_manager.keyUp("move_w")

    def approach_enemy(self):
        """关卡内每帧一步：还远就按住前进，进入攻击范围就停步并点画面中心出手。

        由脚本的关卡内事件逐帧调用：前方没有怪物（已进战/已结算）时那条事件不再命中，
        所以这里不需要自己判断是否在战斗中。
        """
        distance = self._enemy_distance()
        if distance is None:
            return
        # 小地图红点进入该像素距离内即视为可以攻击，单位为像素
        if distance > 18:
            if not self.moving:
                key_mouse_manager.keyDown("move_w")
                self.moving = True
            return
        if self.moving:
            key_mouse_manager.keyUp("move_w")
            self.moving = False
        key_mouse_manager.click_point(self.xx // 2, self.yy // 2)  # 点画面中心出手
        key_mouse_manager.wait()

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

    def _find_enter(self, target):
        """返回目标副本同一行右侧「进入」按钮的中心坐标，未找到返回 None。"""
        # 配置里的副本名可能带「-位置」，列表里只显示短名
        name = target.split("-", 1)[0]
        # 用主循环本帧已识别的结果，不再重复截屏；副本列表的识别区域如下
        named = [item for item in self.ts.find_with_box(
                     box=[660, 260, 1700, 990], redundancy=20)
                 if name in clean_text(item["raw_text"])]
        if not named:
            return None
        name_box = named[0]["box"]
        name_y = (name_box[1] + name_box[3]) / 2
        best = None
        for item in self.ts.res:
            box = item["box"]
            if box[0] <= name_box[2] or "进入" not in clean_text(item["raw_text"]):
                continue
            dy = abs((box[1] + box[3]) / 2 - name_y)
            # 「进入」必须与副本名同一行，允许 40px 内的纵向偏差
            if dy <= 40.0 and (best is None or dy < best[0]):
                best = (dy, ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2))
        return None if best is None else best[1]


def create_engine(*, script=False):
    return DailyKernel()
