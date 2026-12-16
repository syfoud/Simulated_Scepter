"""使用真实地图标注离线验证穿门路线的加载、顺序和失效。"""

import unittest
from pathlib import Path

from test.test_special_map_navigation import AnyFateUniverse


class OrderedRouteTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1] / "resource/imgs/nmaps"
        self.runner = AnyFateUniverse.__new__(AnyFateUniverse)
        self.runner.trust_annotated_attack_targets = True

    def load_map(self, name, x, y):
        path = next((self.root / name).glob("target*"))
        self.runner.target = self.runner.get_target(str(path), x, y)

    def test_door_route_is_centered_and_preserves_targets(self):
        self.load_map("6969", 60, 44)
        points = self.runner.route_points
        self.assertEqual(3, len(points))
        self.assertEqual(1, len({point[0] for point in points}))
        self.assertLess(points[0][1], points[1][1])
        self.assertLess(points[1][1], points[2][1])
        self.assertEqual(3, self.runner.route_radius)
        self.assertIn(1, {kind for _, kind in self.runner.target})
        self.assertIn(3, {kind for _, kind in self.runner.target})

    def test_jitter_cannot_skip_alignment_point(self):
        self.load_map("6969", 60, 44)
        self.runner.target = {p for p in self.runner.target if p[1] != 1}
        # 日志中位置跳到门内、出口附近时，门前点尚未到达，仍需先对齐。
        for pos in ((74.4, 96), (77, 101), (80.3, 113)):
            self.runner.now_loc = pos
            self.assertEqual((self.runner.route_points[0], 0), self.runner.get_recent_target())
        for point in self.runner.route_points:
            self.assertEqual((point, 0), self.runner.get_recent_target())
            self.runner.target.remove((point, 0))
        self.assertEqual(3, self.runner.get_recent_target()[1])

    def test_next_map_does_not_inherit_route(self):
        self.load_map("6969", 60, 44)
        self.load_map("98278", 209, 95)
        self.assertEqual((), self.runner.route_points)
        self.assertEqual(13, self.runner.route_radius)


if __name__ == "__main__":
    unittest.main()
