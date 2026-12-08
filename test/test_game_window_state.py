"""游戏窗口状态判定：前台、后台、最小化、窗口已消失。"""

import unittest
from unittest.mock import patch

from tool.utils import game_window


class GameWindowStateTests(unittest.TestCase):

    def state(self, kind="local", window=True, iconic=False, visible=True, foreground=100):
        with patch.object(game_window, "get_window_kind", return_value=kind), \
                patch.object(game_window.win32gui, "IsWindow", return_value=window), \
                patch.object(game_window.win32gui, "IsIconic", return_value=iconic), \
                patch.object(game_window.win32gui, "IsWindowVisible", return_value=visible), \
                patch.object(game_window.win32gui, "GetForegroundWindow", return_value=foreground):
            return game_window.get_game_window_state(100)

    def test_missing_when_handle_invalid(self):
        self.assertEqual(self.state(window=False), "missing")

    def test_missing_when_not_a_game_window(self):
        self.assertEqual(self.state(kind=None), "missing")

    def test_minimized_even_if_window_is_still_visible(self):
        # 最小化窗口的 IsWindowVisible 仍为真，必须先判 IsIconic
        self.assertEqual(self.state(iconic=True, foreground=999), "minimized")

    def test_hidden_window_is_treated_as_minimized(self):
        self.assertEqual(self.state(visible=False, foreground=999), "minimized")

    def test_foreground_game_window(self):
        self.assertEqual(self.state(foreground=100), "foreground")

    def test_background_game_window(self):
        self.assertEqual(self.state(foreground=999), "background")


if __name__ == "__main__":
    unittest.main()
