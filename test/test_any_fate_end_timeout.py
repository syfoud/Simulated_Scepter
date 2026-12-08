"""终点交互迟迟不出现时，应继续转圈寻找「觐见装置」而不是交回地图寻路。"""

import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tool.utils.image_tool import load_all_images_from_directory

ROOT = Path(__file__).resolve().parents[1]
load_all_images_from_directory(str(ROOT / "resource" / "imgs"))

from core.any_fate.utils import FateUtils  # noqa: E402


class EndInteractionRetryTest(unittest.TestCase):

    def make_utils(self):
        utils = FateUtils.__new__(FateUtils)
        utils._stop = False
        utils.debug = 0
        utils.trust_annotated_attack_targets = True
        utils.now_loc = (0, 0)
        utils.target_loc = (0, 0)
        utils.target = set()
        utils.target_type = 3
        utils.skill_num = 5
        utils.bai_e = 0
        utils.quan = 0
        utils.is_sprinting = 0
        utils.get_screen = Mock(return_value="frame")
        utils.get_loc = Mock(return_value=True)
        utils.get_recent_target = Mock(return_value=((0, 0), 3))
        utils.update_direction_data = Mock(return_value=5)
        utils.check = Mock(return_value=False)
        utils.is_run = Mock(return_value=True)
        utils.move_to_end = Mock(return_value=1)
        return utils

    def test_no_interact_keeps_searching_end_text(self):
        """三轮都没出现交互按钮：每轮都重新寻找终点文字，共按 27 次 w。"""
        utils = self.make_utils()
        manager = Mock()
        logger = Mock()
        with (
            patch("core.any_fate.utils.key_mouse_manager", manager),
            patch("core.any_fate.utils.CUS_LOGGER", logger),
            patch("core.any_fate.utils.sprint"),
            patch("core.any_fate.utils.match_skill_numbers_in_region", return_value=None),
        ):
            utils.get_path_with_big_map()

        move_w = [call for call in manager.press.call_args_list if call.args[0] == "move_w"]
        self.assertEqual(27, len(move_w))
        # 每轮的 i=0、i=4 各找一次终点文字
        self.assertEqual(6, utils.move_to_end.call_count)
        self.assertTrue(
            any("重新寻找觐见装置" in str(call) for call in logger.warning.call_args_list)
        )


if __name__ == "__main__":
    unittest.main()
