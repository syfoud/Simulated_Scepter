"""寰宇命途系 OCR 包装：颜色分割识别随内核创建，迁移后仍能工作。"""

import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from core.any_fate.ocr import AnyFateTS
from core.common.ocr import My_TS
from tool.utils.image_tool import load_all_images_from_directory

# 内核在导入期就会读图像记忆切片（例如 core/any_fate/predict.py），需要先装载图像缓存。
ROOT = Path(__file__).resolve().parents[1]
load_all_images_from_directory(str(ROOT / "resource" / "imgs"))

from core.any_fate.engine import AnyFateUniverse

YELLOW = [126, 162, 180]
WHITE = [255, 255, 255]


def image_with_blocks(color):
    # 两块宽 70 px 的色块，模拟同一行里两段被颜色阈值分出来的文字。
    img = np.zeros((60, 300, 3), dtype=np.uint8)
    img[10:30, 10:80] = color
    img[10:30, 200:270] = color
    return img


class AnyFateOcrTest(unittest.TestCase):
    def test_kernel_creates_any_fate_ocr(self):
        ts = AnyFateUniverse.create_ts(Mock())

        self.assertIsInstance(ts, AnyFateTS)
        self.assertIsInstance(ts, My_TS)

    def test_split_strange_keeps_color_region_recognition(self):
        ts = AnyFateTS()
        ts.ocr_one_row_and_save = Mock(side_effect=lambda roi: setattr(ts, "text", "奇物"))

        points, texts = ts.split_strange(image_with_blocks(YELLOW))

        self.assertEqual(texts, ["奇物", "奇物"])
        self.assertEqual(len(points), 2)

    def test_split_and_find_keeps_state_and_match_point(self):
        ts = AnyFateTS()
        ts.ocr_one_row_and_save = Mock(side_effect=lambda roi: setattr(ts, "text", "命途"))

        point, state = ts.split_and_find(["命途"], image_with_blocks(WHITE), bless_skip=0)

        self.assertEqual(state, 2)
        self.assertEqual(len(point), 2)


if __name__ == "__main__":
    unittest.main()
