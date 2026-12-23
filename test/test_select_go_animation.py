"""「被动效果」界面选择移动目标的顺序：先识别节点图，等数值动画播完再读击杀数，最后确认移动。

旧实现先读击杀数、固定 ``time.sleep(2)`` 等动画播完、再读一次校验，最后才识别节点图。
节点图本身不随数值动画变化，识别耗时通常还超过动画的 1.5 s（45 帧），那段固定等待纯属白等。
现在把节点图识别提到读数之前，只在识别用时不足 1.5 s 时补等剩余部分；动画播完后识别或校验
失败会在限时内重复读取，不因偶发失败丢掉这次移动。
"""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tool.utils.image_tool import load_all_images_from_directory

ROOT = Path(__file__).resolve().parents[1]
# 内核在导入期就会读图像记忆切片，需要先装载图像缓存
load_all_images_from_directory(str(ROOT / "resource" / "imgs"))

from core.iron_blood.engine import IronBloodUniverse  # noqa: E402

SCREEN = np.zeros((1080, 1920, 3), dtype=np.uint8)
# 数值动画从界面出现到播完的时长（秒），与实现同值：改实现时这里要跟着改
ANIMATION_SECONDS = 1.5


class FakeClock:
    """推进式假时钟：sleep 推进时间并记录，测试不会真的等。"""

    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def spend(self, seconds):
        """模拟一次耗时操作，例如节点图识别。"""
        self.now += seconds


class SelectGoOrderTest(unittest.TestCase):
    """击杀数必须在节点图识别之后读、在确认移动之前校验。"""

    def setUp(self):
        self.order = []
        self.number = "40"
        self.clock = FakeClock()
        self.manager = Mock()
        self.manager.click_point = Mock(side_effect=self.record_click)
        self.enterContext(
            patch("core.any_fate.engine.key_mouse_manager", self.manager))
        clock = SimpleNamespace(time=self.clock.time, sleep=self.clock.sleep)
        self.enterContext(patch("core.iron_blood.engine.time", clock))
        self.enterContext(patch("core.any_fate.engine.CUS_LOGGER", Mock()))
        self.enterContext(patch("core.iron_blood.engine.CUS_LOGGER", Mock()))
        self.enterContext(patch(
            "core.iron_blood.engine.match_numbers_in_region", Mock(return_value="+40%")))
        self.enterContext(patch(
            "core.iron_blood.engine.extract_number", side_effect=self.read_number))

    def record_click(self, x, y):
        self.order.append("click")

    def read_number(self, text):
        self.order.append("read")
        if isinstance(self.number, list):
            return self.number.pop(0)
        return self.number

    def analyze_map(self, **kwargs):
        self.order.append("map")
        self.clock.spend(self.analysis_seconds)
        return True

    def click_text(self, text=None, **kwargs):
        if text == "确认移动":
            self.order.append("confirm")
        # 只有「点击空白处关闭」不命中，表示没进入下一世对话
        return text != "点击空白处关闭"

    def make_engine(self, analysis_seconds=0.2):
        self.analysis_seconds = analysis_seconds
        engine = IronBloodUniverse.__new__(IronBloodUniverse)
        engine._stop = False
        engine.area = "战斗"
        engine.now_map = 1
        engine.new_node = False
        engine.fail_count = 0
        engine.kill_count = 0
        engine.max_limited = 0
        engine.plane_floor = 2
        engine.early_stop = False
        engine.boss_before_pause_count = 0
        engine.next_node = {"cx": 100, "cy": 200, "name": "event"}
        engine.start_nodes = None
        engine.screen = SCREEN
        engine.get_screen = Mock(return_value=SCREEN)
        engine.set_kill_num = Mock()
        engine.record_map_visit = Mock(return_value=1)
        engine.click_text = Mock(side_effect=self.click_text)
        engine.try_analysis_map = Mock(side_effect=self.analyze_map)
        return engine

    def test_kill_count_is_read_after_the_map_and_before_the_confirm(self):
        engine = self.make_engine()

        engine.select_go()

        self.assertEqual(["map", "read", "click", "confirm"], self.order)
        self.assertEqual(5, engine.kill_count)
        engine.set_kill_num.assert_called_once_with("5")

    def test_fast_analysis_only_waits_for_the_rest_of_the_animation(self):
        engine = self.make_engine(analysis_seconds=0.2)

        engine.select_go()

        self.assertAlmostEqual(ANIMATION_SECONDS - 0.2, self.clock.sleeps[0])
        self.assertIn("confirm", self.order)

    def test_slow_analysis_does_not_wait_again(self):
        engine = self.make_engine(analysis_seconds=2)

        engine.select_go()

        self.assertEqual([], self.clock.sleeps)
        self.assertIn("confirm", self.order)

    def test_unexpected_number_keeps_the_target_unconfirmed(self):
        """限时内读数一直不合法：不点节点、不确认移动，等下一轮重试。"""
        self.number = "42"
        engine = self.make_engine()

        engine.select_go()

        self.assertEqual("map", self.order[0])
        self.assertGreaterEqual(self.order.count("read"), 2)
        self.assertNotIn("click", self.order)
        self.assertNotIn("confirm", self.order)
        self.assertEqual(0, engine.kill_count)
        engine.set_kill_num.assert_not_called()

    def test_retry_reads_until_a_valid_number_appears(self):
        """动画播完后识别失败或读到不合法的值，会在限时内继续重读。"""
        self.number = ["42", None, "40"]
        engine = self.make_engine()

        engine.select_go()

        self.assertEqual(["map", "read", "read", "read", "click", "confirm"], self.order)
        self.assertEqual(5, engine.kill_count)
        engine.set_kill_num.assert_called_once_with("5")


if __name__ == "__main__":
    unittest.main()
