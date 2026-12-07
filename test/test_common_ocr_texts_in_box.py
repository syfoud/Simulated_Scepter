"""find_texts_in_box：mask 内单行 OCR 元素按 x 从左到右返回。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from core.common.ocr import My_TS


def quad(x, y, w=30, h=20):
    return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]])


def row(x, text, y=10):
    return {"raw_text": text, "box": [x, y, x + 30, y + 20], "score": 0.9}


class FindTextsInBoxTest(unittest.TestCase):

    def ts(self, rows):
        instance = My_TS.__new__(My_TS)
        instance.res = rows
        return instance

    def test_returns_texts_left_to_right_regardless_of_ocr_order(self):
        ts = self.ts([row(200, "CD"), row(10, "AB"), row(100, "BC")])

        result = ts.find_texts_in_box([0, 0, 300, 50])

        self.assertEqual([item["raw_text"] for item in result], ["AB", "BC", "CD"])
        self.assertEqual([item["box"][0] for item in result], [10, 100, 200])

    def test_excludes_boxes_outside_the_mask(self):
        ts = self.ts([row(10, "AB"), row(100, "BC"), row(200, "CD")])

        result = ts.find_texts_in_box([0, 0, 150, 50])

        self.assertEqual([item["raw_text"] for item in result], ["AB", "BC"])

    def test_no_match_returns_empty_list(self):
        ts = self.ts([row(10, "AB")])

        self.assertEqual(ts.find_texts_in_box([400, 400, 500, 500]), [])

    def test_multiple_rows_are_still_ordered_by_x_not_by_line(self):
        # 文档约定只对单行生效：两行混在一个 mask 里时按 x 交错，不做分行。
        ts = self.ts([row(10, "下一行", y=100), row(50, "上一行", y=10)])

        result = ts.find_texts_in_box([0, 0, 300, 200])

        self.assertEqual([item["raw_text"] for item in result], ["下一行", "上一行"])

    def test_forward_recognition_reads_only_the_mask_and_offsets_boxes(self):
        ts = My_TS.__new__(My_TS)
        ts.res = []
        ts.forward_img = None
        ts.nothing = 1
        ts._ts = Mock()
        ts._ts.ocr = Mock(return_value=[
            (quad(10, 10), ("AB", 0.9)),
            (quad(140, 10), ("BC", 0.9)),
        ])
        ts.father = SimpleNamespace(screen=np.zeros((60, 300, 3), dtype=np.uint8))

        result = ts.find_texts_in_box([0, 0, 300, 60], forward=1)

        self.assertEqual([item["raw_text"] for item in result], ["AB", "BC"])
        self.assertEqual([item["box"][0] for item in result], [10, 140])


if __name__ == "__main__":
    unittest.main()
