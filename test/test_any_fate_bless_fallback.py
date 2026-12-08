"""连续祝福界面的兜底：匹配不到具体祝福时要真的点一个祝福，不能只点确认。"""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tool.mask import MASK
from tool.utils.image_tool import load_all_images_from_directory

# core.any_fate.engine 在导入期会读图像记忆切片（predict 模块），先装载资源。
ROOT = Path(__file__).resolve().parents[1]
load_all_images_from_directory(str(ROOT / "resource" / "imgs"))

from core.any_fate.engine import AnyFateUniverse


class BlessFallbackTests(unittest.TestCase):

    def make_engine(self, calls):
        engine = object.__new__(AnyFateUniverse)
        engine._stop = False
        engine.tk = SimpleNamespace(
            fates=["存护"], prior_bless=["目标祝福"], secondary=["目标命途"], skip=0
        )
        engine.ts = Mock()
        engine.ts.split_and_find.side_effect = calls
        # 真实 click_text 在标题框含两行文字时，allow_fail=True 会跳过整屏回退；
        # 这里用同样的契约：带 allow_fail 的单行识别失败，不带时整屏回退成功。
        engine.click_text = Mock(
            side_effect=lambda *_args, **kwargs: not kwargs.get("allow_fail", False)
        )
        engine.calc_point = Mock(return_value=(960, 490))
        return engine

    def test_missing_specific_bless_still_clicks_a_bless_then_confirm(self):
        engine = self.make_engine([
            ((-1, -1), 2),   # 命途行命中，进入祝福选择
            ((-120, 0), 1),  # 祝福名都没有命中具体列表
            ((-80, 0), 1),   # 命途行也没命中具体列表
        ])

        with patch("core.any_fate.engine.key_mouse_manager") as manager:
            self.assertEqual(engine.choose_bless(), 1)

        engine.calc_point.assert_any_call(MASK["bless_name"], (-120, 0))
        manager.click_point.assert_any_call(960, 490)
        engine.click_text.assert_any_call(
            text="确认", box=[1663, 949, 1719, 979],
            need_fresh=False, ocr_line=True, warning=True,
        )


if __name__ == "__main__":
    unittest.main()
