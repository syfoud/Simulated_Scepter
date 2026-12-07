"""验证 daily_relic.json 的界面状态机按各自标志分发，不需要游戏窗口和键鼠。"""

import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from core.daily.engine import MODES, DailyKernel
from tool.action_script import load_actions
from tool.key_mouse_manager import key_mouse_manager
from tool.public_ocr import box_contain, sort_text

ROOT = Path(__file__).resolve().parents[1]
GROUPS = load_actions(ROOT / "core/daily/actions/daily_relic.json")

GUIDE = [("每日实训", [103, 65, 203, 93])]
INDEX = [("生存索引", [101, 63, 203, 99]), ("饰品提取", [300, 330, 400, 360])]
INDEX_LOADING = [("生存索引", [101, 63, 203, 99])]
INNER_LIST = [("位面饰品快速提取", [900, 317, 1189, 354]),
              ("虫虫来袭", [1000, 400, 1100, 430]), ("进入", [1650, 395, 1700, 425])]
OUTER_LIST = [("密伶之径", [1000, 500, 1100, 530]), ("进入", [1650, 495, 1700, 525])]
OUTER_CHALLENGE = [("挑战", [1616, 967, 1673, 1002])]
READY = [("快速编队", [1230, 965, 1400, 995]), ("开始挑战", [1600, 968, 1720, 998])]
SUPPORTED = READY + [("解除支援", [1010, 965, 1100, 1000])]
SUPPORT_DIALOG = [("支援角色", [300, 70, 500, 105])]
INNER_PAGE = [("位面饰品提取", [100, 45, 250, 72]), ("开始挑战", [1620, 985, 1760, 1015])]
DUNGEON = [("等级90", [700, 20, 800, 60])]
CONFIRM = [("确认", [1657, 975, 1712, 1006])]
SETTLE = [("退出关卡", [665, 960, 765, 988])]

RELIC = {
    "module": "inner", "target": "虫虫来袭", "support": False, "support_slot": 1,
    "skill_order": "",
    "runs": 1,
}


class FakeTS:
    """按给定画面文字回答 OCR 查询，代替真实识别器。"""

    def __init__(self, texts):
        self.res = [{"raw_text": text, "box": list(box), "score": 1.0}
                    for text, box in texts]
        # 单行识别的返回值，覆盖「挑战次数」「开拓力」这类界面读数
        self.row = ""

    def forward(self, img):
        pass

    def ocr_one_row(self, img, box=None):
        return self.row if box is None or True else ""

    def find_with_box(self, box=None, redundancy=10, forward=0, mode=0, re_screen=False):
        if box is None:
            return sort_text(self.res)
        return sort_text([row for row in self.res
                          if box_contain(box, row["box"], redundancy)])


class DailyRelicScriptTests(unittest.TestCase):
    def setUp(self):
        self.log = []
        for name in ("click_point", "scroll_point", "press", "sleep", "keyDown", "keyUp"):
            patcher = patch.object(key_mouse_manager, name, self.record(name))
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(key_mouse_manager, "wait", Mock())
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, name):
        def recorder(*args, **kwargs):
            self.log.append((name,) + args)
        return recorder

    def kernel(self, texts=(), photos=(), state=None, **setting):
        kernel = object.__new__(DailyKernel)
        # 跳过 ScriptKernel.__init__：测试不等待游戏窗口、不创建截图器
        kernel._stop = False
        kernel._screen_lock = threading.Lock()
        kernel.sct = None
        kernel.ts = FakeTS(texts)
        kernel.ts.row = "挑战次数1"
        kernel.screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        kernel.xx, kernel.yy = 1920, 1080
        kernel.threshold = 0.97
        kernel.state = state
        kernel.last_state = None
        kernel.tb = kernel.last_info = None
        kernel.latched_events = set()
        kernel.action_history = []
        kernel.action_time = 0
        kernel.list_miss = 0
        kernel.moving = False
        kernel.setting = dict(RELIC, **setting)
        kernel.run_cost = MODES[kernel.setting["module"]][2]
        visible = set(photos)
        kernel.check = Mock(side_effect=lambda name, *a, **kw: name in visible)
        kernel.click_box = lambda box: self.log.append(("click_box", list(box)))
        kernel.click_position = lambda position, box=None: self.log.append(("click_position", list(position)))
        kernel.action_press = lambda key, seconds: self.log.append(("key", key))
        kernel.stop = lambda *a, **kw: self.log.append(("stop",))
        kernel.get_screen = lambda: kernel.screen
        kernel._enemy_distance = Mock(return_value=None)
        return kernel

    def dispatch(self, kernel, clear=True):
        if clear:
            kernel.latched_events.clear()
            kernel.action_history.clear()
        self.log.clear()
        name, _ = kernel.match_actions(json_file=GROUPS)
        return name, list(self.log)

    def test_each_interface_marker_dispatches_its_own_step(self):
        cases = [
            ("大世界", dict(photos={"smartphone"}), [("key", "interastral_peace_guide")]),
            ("星际和平指南", dict(texts=GUIDE), [("click_position", [482, 215])]),
            ("生存索引分类", dict(texts=INDEX), [("click_box", [300, 330, 400, 360])]),
            ("内圈副本列表", dict(texts=INNER_LIST, state=None), [("click_point", 1675, 410)]),
            ("外圈副本列表", dict(texts=OUTER_LIST, photos={"relic"}, module="outer",
                              target="密伶之径-生研院", state=None),
             [("click_point", 1675, 510)]),
            ("外圈挑战页", dict(texts=OUTER_CHALLENGE, state="次数就绪"),
             [("click_box", [1616, 967, 1673, 1002])]),
            ("外圈详情页调次数", dict(texts=OUTER_CHALLENGE), []),
            ("准备页开支援", dict(texts=READY + [("支援", [1030, 968, 1070, 996])], module="outer",
                          state="待支援"), [("click_box", [1030, 968, 1070, 996])]),
            ("内圈详情页开支援", dict(texts=INNER_PAGE + [("支援", [700, 905, 740, 933])], state="待支援"),
             [("click_box", [700, 905, 740, 933])]),
            ("内圈详情页调次数", dict(texts=INNER_PAGE), []),
            ("内圈详情页开挑战", dict(texts=INNER_PAGE, state="次数就绪"),
             [("click_box", [1620, 985, 1760, 1015])]),
            ("准备页开挑战", dict(texts=READY), [("click_box", [1600, 968, 1720, 998])]),
            ("支援列表", dict(texts=SUPPORT_DIALOG, module="outer", support=True, support_slot=1,
                          state="待支援"),
             [("click_box", [745, 497, 791, 522]), ("click_position", [215, 220])]),
            ("确认支援", dict(texts=CONFIRM, state="待支援"),
             [("click_box", [1657, 975, 1712, 1006])]),
            ("关卡内秘技", dict(texts=DUNGEON), []),
            ("退出关卡", dict(texts=SETTLE),
             [("click_box", [665, 960, 765, 988]), ("press", "esc"), ("stop",)]),
        ]
        for expected, kwargs, log in cases:
            with self.subTest(窗口=expected):
                kernel = self.kernel(**kwargs)
                name, actual = self.dispatch(kernel)
                self.assertEqual(name, expected)
                self.assertEqual(actual, log)

    def test_ready_page_branches_on_support_state(self):
        # 同一个准备页：待支援时只开支援，不点开始挑战
        kernel = self.kernel(texts=READY + [("支援", [1030, 968, 1070, 996])],
                             support=True, module="outer", state="待支援")
        name, log = self.dispatch(kernel)
        self.assertEqual(name, "准备页开支援")
        self.assertEqual(log, [("click_box", [1030, 968, 1070, 996])])
        # 状态被清掉（没开支援或支援已做完）时点开始挑战
        kernel = self.kernel(texts=READY, support=True, module="outer")
        name, log = self.dispatch(kernel)
        self.assertEqual(name, "准备页开挑战")
        self.assertEqual(log, [("click_box", [1600, 968, 1720, 998])])

    def test_entering_dungeon_sets_support_state(self):
        """状态跟着「点进入」出现：开启支援才挂「待支援」，关掉就不挂。"""
        kernel = self.kernel(texts=OUTER_LIST, photos={"relic"}, module="outer",
                             target="密伶之径-生研院", support=True)
        self.assertIsNone(kernel.state)
        self.dispatch(kernel)
        self.assertEqual(kernel.state, "待支援")
        kernel = self.kernel(texts=OUTER_LIST, photos={"relic"}, module="outer",
                             target="密伶之径-生研院", support=False)
        self.dispatch(kernel)
        self.assertIsNone(kernel.state)

    def test_picking_support_clears_state(self):
        """在支援列表里选完位置和人就把「待支援」清掉，回到准备页即改点开始挑战。"""
        kernel = self.kernel(texts=SUPPORT_DIALOG, module="outer", support_slot=1, state="待支援")
        name, log = self.dispatch(kernel)
        self.assertEqual(name, "支援列表")
        self.assertEqual(log, [("click_box", [745, 497, 791, 522]), ("click_position", [215, 220])])
        self.assertIsNone(kernel.state)
        # 状态清掉后，同一个准备页由无条件的「开挑战」处理
        kernel.ts = FakeTS(READY)
        name, log = self.dispatch(kernel, clear=False)
        self.assertEqual(name, "准备页开挑战")
        self.assertEqual(log, [("click_box", [1600, 968, 1720, 998])])

    def test_script_has_no_state_only_or_sleep_padding(self):
        for events in GROUPS.values():
            for event in events:
                # 只允许本轮初始化这一条纯状态事件，其余界面必须靠自己的标志
                if event["name"] != "本轮待支援":
                    self.assertFalse(event["trigger"].get("state_only"), event["name"])
                for step in event["actions"]:
                    if isinstance(step, dict):
                        self.assertNotIn("sleep", step, event["name"])
                        self.assertNotIn("real_sleep", step, event["name"])

    def test_set_runs_clicks_once_per_frame(self):
        """一帧最多点一次加号：次数没到位就不置「次数就绪」，到位后不再点。"""
        kernel = self.kernel(runs=3)
        kernel._digits = Mock(side_effect=[200, 1])   # 开拓力 200、当前次数 1
        kernel._find_runs_plus = Mock(return_value=(1840, 890))
        kernel.set_runs()
        self.assertEqual(self.log, [("click_point", 1840, 890)])
        self.assertIsNone(kernel.state)
        # 次数到位：不再点，置「次数就绪」让脚本去点开始挑战
        kernel._digits = Mock(side_effect=[200, 3])
        self.log.clear()
        kernel.set_runs()
        self.assertEqual(self.log, [])
        self.assertEqual(kernel.state, "次数就绪")
        # 加号找不到时一次都不点（位置随开拓力用超上移，不能拿旧坐标硬点）
        kernel = self.kernel(runs=4)
        kernel._digits = Mock(side_effect=[200, 1])
        kernel._find_runs_plus = Mock(return_value=None)
        self.log.clear()
        kernel.set_runs()
        self.assertEqual(self.log, [])

    def test_reads_runs_and_stamina_from_screen_text(self):
        """次数与开拓力都从本帧识别结果里读，不依赖内圈/外圈的具体位置。"""
        kernel = self.kernel(texts=[("挑战次数2", [900, 500, 1010, 530]),
                                    ("44/300", [1507, 53, 1599, 80])])
        self.assertEqual(kernel._digits(r"次数\D*(\d)"), 2)
        self.assertEqual(kernel._digits(r"(\d+)\s*/\s*\d{3}"), 44)
        kernel.ts = FakeTS([])
        self.assertIsNone(kernel._digits(r"次数\D*(\d)"))


    def test_find_runs_plus_locates_button_by_image(self):
        """加号靠图像定位：以「挑战次数」文字行为锚点，取右侧最亮的按钮块。"""
        import numpy as np
        kernel = self.kernel()
        screen = np.zeros((1080, 1920, 3), dtype=np.uint8)
        # 模拟一行「挑战次数1」和第 1760~1800、y 850~890 的加号按钮
        screen[845:895, 1700:1800, :] = 120
        screen[850:890, 1760:1800, :] = 250
        kernel.screen = screen
        kernel.ts = FakeTS([("挑战次数1", [1600, 854, 1712, 886])])
        plus = kernel._find_runs_plus()
        self.assertIsNotNone(plus)
        self.assertTrue(1770 <= plus[0] <= 1790, plus)
        self.assertTrue(860 <= plus[1] <= 880, plus)
        # 没有「挑战次数」这一行时返回 None
        kernel.ts = FakeTS([])
        self.assertIsNone(kernel._find_runs_plus())

    def test_runs_capped_by_stamina(self):
        """次数由开拓力封顶（每次 40，最多 6）：开拓力不够就少打几次。"""
        kernel = self.kernel(runs=5)
        kernel._digits = Mock(side_effect=[120, 1])   # 开拓力 120 → 只能打 3 次
        kernel._find_runs_plus = Mock(return_value=(1, 2))
        kernel.set_runs()
        self.assertEqual(self.log, [("click_point", 1, 2)])
        kernel = self.kernel(runs=5)
        kernel._digits = Mock(side_effect=[120, 3])   # 已到 3 次：就绪
        kernel.set_runs()
        self.assertEqual(kernel.state, "次数就绪")
        kernel = self.kernel(runs=6)
        kernel._digits = Mock(side_effect=[400, 1])   # 开拓力再多也只到 6 次
        kernel._find_runs_plus = Mock(return_value=(1, 2))
        self.log.clear()
        kernel.set_runs()
        self.assertEqual(self.log, [("click_point", 1, 2)])

    def test_run_limit_follows_mode_cap(self):
        """选择器上限按模式：内外圈 6、花萼 24、凝滞虚影 8、历战余响 3。"""
        for module, limit in (("inner", 6), ("outer", 6), ("calyx_gold", 24),
                              ("stagnant", 8), ("echo", 3)):
            kernel = self.kernel(module=module, runs=60)
            kernel._digits = Mock(side_effect=[400, limit])
            kernel.set_runs()
            self.assertEqual(kernel.state, "次数就绪", module)
            kernel = self.kernel(module=module, runs=60)
            kernel._find_runs_plus = Mock(return_value=(1, 2))
            kernel._digits = Mock(side_effect=[400, limit - 1])
            self.log.clear()
            kernel.set_runs()
            self.assertEqual(self.log, [("click_point", 1, 2)], module)

    def test_training_limit_follows_row_cost(self):
        """培养目标没有固定上限：上限 = 240 / 该行消耗（10→24、30→8、40→6）。"""
        for cost, limit in ((10, 24), (30, 8), (40, 6)):
            kernel = self.kernel(module="training", runs=60)
            kernel.run_cost = cost
            kernel._digits = Mock(side_effect=[400, limit])
            kernel.set_runs()
            self.assertEqual(kernel.state, "次数就绪", cost)
            kernel = self.kernel(module="training", runs=60)
            kernel.run_cost = cost
            kernel._find_runs_plus = Mock(return_value=(1, 2))
            kernel._digits = Mock(side_effect=[400, limit - 1])
            self.log.clear()
            kernel.set_runs()
            self.assertEqual(self.log, [("click_point", 1, 2)], cost)

    def test_non_relic_mode_clicks_first_enter(self):
        """培养目标没有副本清单，直接点列表里第一个「进入」。"""
        kernel = self.kernel(module="training", target=None, runs=1, state="待进入",
                             texts=[("生存索引", [101, 63, 203, 99]),
                                    ("回忆之蕾", [900, 300, 1010, 330]),
                                    ("10", [1300, 305, 1340, 330]),
                                    ("进入", [1530, 300, 1585, 330])])
        self.dispatch(kernel)
        self.assertEqual(self.log, [("click_point", 1557, 315)])

    def test_row_cost_is_read_from_the_entered_row(self):
        """培养目标各行消耗不同：进入时按那一行的开拓力换算次数。"""
        kernel = self.kernel(module="training", target=None, runs=6, state="待进入",
                             texts=[("生存索引", [101, 63, 203, 99]),
                                    ("进入", [1490, 300, 1530, 330]),
                                    ("10", [1280, 305, 1310, 330])])
        self.dispatch(kernel)
        self.assertEqual(kernel.run_cost, 10)
        kernel._digits = Mock(side_effect=[100, 1])   # 100 开拓力按 10 一次能打 10 次，封顶 6
        kernel._find_runs_plus = Mock(return_value=(1, 2))
        self.log.clear()
        kernel.set_runs()
        self.assertEqual(self.log, [("click_point", 1, 2)])

    def test_run_cost_differs_per_mode(self):
        """每个模式单价不同：花萼 10、凝滞虚影 30、遗器本 40。"""
        for module, cost in (("calyx_gold", 10), ("stagnant", 30), ("inner", 40)):
            kernel = self.kernel(module=module, runs=6)
            kernel._digits = Mock(side_effect=[100, 1])   # 100 开拓力 → 按单价能打几次
            kernel._find_runs_plus = Mock(return_value=(1, 2))
            self.log.clear()
            kernel.set_runs()
            # 次数没到目标时点一次加号；到目标就置「次数就绪」
            expected_ready = 100 // cost <= 1
            if expected_ready:
                self.assertEqual(kernel.state, "次数就绪", module)
            else:
                self.assertEqual(self.log, [("click_point", 1, 2)], module)

    def test_approach_enemy_holds_key_then_attacks(self):
        """接敌是一帧一步：远则按住前进（不重复按），到位松手并点画面中心。"""
        kernel = self.kernel(texts=DUNGEON)
        kernel._enemy_distance = Mock(return_value=999)
        kernel.approach_enemy()
        self.assertEqual(self.log, [("keyDown", "move_w")])
        self.log.clear()
        kernel.approach_enemy()   # 已经按着，不再重复按下
        self.assertEqual(self.log, [])
        kernel._enemy_distance = Mock(return_value=5)
        self.log.clear()
        kernel.approach_enemy()
        self.assertEqual(self.log, [("keyUp", "move_w"), ("click_point", 960, 540)])
        self.log.clear()
        kernel.approach_enemy()   # 还在范围内就继续补点击出手
        self.assertEqual(self.log, [("click_point", 960, 540)])

    def test_technique_follows_configured_order(self):
        """秘技是内核方法：按配置顺序切人→放秘技，顺序为空就不放。"""
        kernel = self.kernel(texts=DUNGEON)
        kernel.release_technique()
        self.assertEqual(self.log, [])
        kernel = self.kernel(texts=DUNGEON, skill_order="13")
        kernel.release_technique()
        self.assertEqual(self.log, [
            ("press", "1"), ("sleep", 0.3), ("press", "technique"), ("sleep", 1.5),
            ("press", "3"), ("sleep", 0.3), ("press", "technique"),
        ])

    def test_category_menu_waits_while_loading(self):
        kernel = self.kernel(texts=INDEX_LOADING)
        name, log = self.dispatch(kernel)
        self.assertEqual(name, "生存索引分类")
        self.assertEqual(log, [])

    def test_category_menu_scrolls_toward_target(self):
        kernel = self.kernel(texts=[("生存索引", [101, 63, 203, 99]),
                                    ("培养目标", [300, 300, 400, 330])],
                             module="outer")
        _, log = self.dispatch(kernel)
        self.assertEqual(log, [("scroll_point", 470, 580, -3)])

    def test_enter_dungeon_scrolls_then_fails_at_bound(self):
        kernel = self.kernel(texts=[("位面饰品快速提取", [900, 317, 1189, 354])])
        name, log = self.dispatch(kernel)
        self.assertEqual(name, "内圈副本列表")
        self.assertEqual(log, [("scroll_point", 1455, 628, -5)])
        kernel.list_miss = 16
        with self.assertRaises(RuntimeError):
            kernel.enter_dungeon()

    def test_category_not_skipped_by_menu_text(self):
        """左菜单里的分类名不算“已在目标页”：没选到就继续点/滚。"""
        kernel = self.kernel(module="stagnant", target="",
                             texts=[("生存索引", [101, 62, 203, 99]),
                                    ("饰品提取", [303, 439, 428, 471]),
                                    ("拟造花萼 (金)", [303, 570, 505, 602]),
                                    ("凝滞虚影", [303, 833, 429, 869])])
        self.dispatch(kernel)
        self.assertEqual(self.log, [("click_box", [303, 833, 429, 869])])

    def test_bottom_button_is_not_taken_as_menu_item(self):
        """「更换培养目标」在菜单下方，不能被当成「培养目标」菜单项点掉。"""
        kernel = self.kernel(module="training",
                             texts=[("生存索引", [101, 62, 203, 99]),
                                    ("培养目标", [306, 301, 436, 342]),
                                    ("更换培养目标", [391, 911, 536, 942])])
        self.dispatch(kernel)
        self.assertEqual(self.log, [("click_box", [306, 301, 436, 342])])

    def test_list_direction_follows_configured_order(self):
        """列表滚动按配置清单的顺序判断方向：目标在上面就往回滚，不无脑往下。"""
        # 目标是第一个「虫虫来袭」，可见行是第三个「西风丛中」→ 目标在上面，往上滚
        kernel = self.kernel(texts=[("西风丛中", [1000, 400, 1100, 430])], target="虫虫来袭")
        self.assertEqual(kernel._list_direction("虫虫来袭"), 1)
        # 目标是第三个，可见行是第一个 → 往下滚
        kernel = self.kernel(texts=[("虫虫来袭", [1000, 400, 1100, 430])], target="西风丛中")
        self.assertEqual(kernel._list_direction("西风丛中"), -1)
        # 配置名带「-位置」时按短名匹配
        kernel = self.kernel(texts=[("隐救之径", [1000, 700, 1100, 730])], module="outer",
                             target="隐救之径-[全世矩阵]无名泰坦大墓")
        self.assertEqual(kernel._list_direction("密伶之径-生研院"), 1)
        # 一屏都认不到、或配置名对不上清单时先往下
        kernel = self.kernel(texts=[], target="虫虫来袭")
        self.assertEqual(kernel._list_direction("虫虫来袭"), -1)
        self.assertEqual(kernel._list_direction("不存在的副本"), -1)

    def test_found_dungeon_resets_scroll_count(self):
        kernel = self.kernel(texts=INNER_LIST)
        kernel.list_miss = 7
        kernel.enter_dungeon()
        self.assertEqual(kernel.list_miss, 0)


if __name__ == "__main__":
    unittest.main()
