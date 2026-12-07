"""寰宇命途系 OCR 包装：单行 mask 的 box 版祝福/奇物识别。"""

import unittest
from pathlib import Path
from unittest.mock import Mock

from core.any_fate.ocr import AnyFateTS
from core.common.ocr import My_TS
from tool.utils.image_tool import load_all_images_from_directory

# 内核在导入期就会读图像记忆切片（例如 core/any_fate/predict.py），需要先装载图像缓存。
ROOT = Path(__file__).resolve().parents[1]
load_all_images_from_directory(str(ROOT / "resource" / "imgs"))

from core.any_fate.engine import AnyFateUniverse

MASK = [0, 0, 400, 50]


def row(x, text, width=60):
    return {"raw_text": text, "box": [x, 10, x + width, 30], "score": 0.9}


class AnyFateOcrTest(unittest.TestCase):

    def test_kernel_creates_any_fate_ocr(self):
        ts = AnyFateUniverse.create_ts(Mock())

        self.assertIsInstance(ts, AnyFateTS)
        self.assertIsInstance(ts, My_TS)

    def ts(self, rows):
        ts = AnyFateTS()
        ts.find_with_box = Mock(return_value=rows)
        return ts

    def test_and_find_reads_the_mask_through_fresh_ocr(self):
        ts = self.ts([row(100, "他人即地狱")])

        ts.split_and_find(["不存在"], MASK)

        ts.find_with_box.assert_called_once_with(
            box=MASK, redundancy=10, forward=1, mode=0, re_screen=True
        )

    def test_and_find_sorts_rows_by_x_and_fallback_is_last_candidate(self):
        ts = self.ts([row(300, "乙二"), row(100, "甲一")])

        point, state = ts.split_and_find([], MASK)

        self.assertEqual(state, 1)
        # 旧逻辑在未匹配时把候选点更新到最后一个；按 x 排序后是右边界「乙二」。
        self.assertEqual(point, (130, -5))

    def test_and_find_keeps_key_list_priority(self):
        # 左到右先遇到「后项」（优先级 1），再遇到「先项」（优先级 0），最终要选「先项」。
        ts = self.ts([row(100, "后项"), row(300, "先项")])

        point, state = ts.split_and_find(["先项", "后项"], MASK)

        self.assertEqual(state, 2)
        # 「先项」中心 x=330，相对 mask 中心 200 为 +130。
        self.assertEqual(point, (130, -5))

    def test_and_find_black_list_adds_black_to_state(self):
        ts = self.ts([row(100, "黑名单")])

        point, state = ts.split_and_find(["不存在"], MASK, black_list=["黑名单"])

        self.assertEqual(state, 4)
        self.assertEqual(point, (-70, -5))

    def test_and_find_bless_skip_only_applies_when_enabled(self):
        ts = self.ts([row(100, "回归不等式")])

        self.assertEqual(ts.split_and_find(["不存在"], MASK)[1], 4)
        self.assertEqual(ts.split_and_find(["不存在"], MASK, bless_skip=0)[1], 1)

    def test_and_find_matched_plus_black_returns_state_three(self):
        ts = self.ts([row(100, "目标"), row(300, "黑名单")])

        point, state = ts.split_and_find(["目标"], MASK, black_list=["黑名单"])

        self.assertEqual(state, 3)
        self.assertEqual(point, (-70, -5))

    def test_and_find_empty_mask_returns_empty_point(self):
        ts = self.ts([])

        point, state = ts.split_and_find(["目标"], MASK)

        self.assertEqual(state, 0)
        self.assertEqual(point, (-201, -26))

    def test_strange_returns_points_and_texts_left_to_right(self):
        ts = self.ts([row(300, "乙二"), row(100, "甲一")])

        points, texts = ts.split_strange(MASK)

        self.assertEqual(texts, ["甲一", "乙二"])
        self.assertEqual(points, [(-70, -5), (130, -5)])

    def test_strange_skips_single_character_rows(self):
        ts = self.ts([row(100, "×")])

        self.assertEqual(ts.split_strange(MASK), ([], []))

    def test_and_find_skips_boxes_narrower_than_the_old_contour_filter(self):
        # 旧颜色版会丢弃宽度 <55 的图标/装饰点，box 版保持同样过滤。
        ts = self.ts([row(100, "甲乙", width=40)])

        self.assertEqual(ts.split_strange(MASK), ([], []))
        self.assertEqual(ts.split_and_find(["甲乙"], MASK)[1], 0)

    def test_strange_empty_mask_returns_empty_lists(self):
        ts = self.ts([])

        self.assertEqual(ts.split_strange(MASK), ([], []))


if __name__ == "__main__":
    unittest.main()
