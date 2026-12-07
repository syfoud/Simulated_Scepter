"""窗口位置记录：主界面、控制台和 Map 的配置读写。"""

import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import win32con

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from load_ui import QMainWindowLoadUI  # noqa: E402
from route import PATHS  # noqa: E402
from tool.gui.window_state import (  # noqa: E402
    load_console_state,
    load_window_position,
    restore_console_window,
    save_console_window,
    save_window_position,
)
from tool.settings import load_settings, write_json  # noqa: E402


class WindowStateStoreTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.user = folder.name
        self.enterContext(patch.dict(PATHS, {"user": self.user}))

    def write_state(self, state):
        data = load_settings()
        data["window_state"] = state
        write_json(os.path.join(self.user, "gui_settings.json"), data)

    def test_positions_are_saved_separately(self):
        save_window_position("main", 120, 80)
        save_window_position("map", -40, 30)
        self.assertEqual(load_window_position("main"), (120, 80))
        self.assertEqual(load_window_position("map"), (-40, 30))

    def test_missing_or_malformed_position_returns_none(self):
        self.assertIsNone(load_window_position("main"))
        self.write_state({"main": ["bad"], "map": ["x", 20]})
        self.assertIsNone(load_window_position("main"))
        self.assertIsNone(load_window_position("map"))

    def test_console_state_round_trip(self):
        self.write_state({"console": {"rect": [10, 20, 800, 600], "maximized": True}})
        self.assertEqual(
            load_console_state(),
            {"rect": (10, 20, 800, 600), "maximized": True},
        )

    def test_invalid_console_state_is_ignored(self):
        for state in ({}, {"rect": [1, 2, 3]}, {"rect": [1, 2, 0, 600]}):
            with self.subTest(state=state):
                self.write_state({"console": state})
                self.assertIsNone(load_console_state())


class ConsoleWindowStateTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(PATHS, {"user": folder.name}))

    def test_save_uses_normal_rect_and_maximized_flag(self):
        placement = (0, win32con.SW_SHOWMAXIMIZED, (-1, -1), (-1, -1),
                     (10, 20, 810, 620))
        with patch("tool.gui.window_state._console_hwnd", return_value=123), \
                patch("win32gui.GetWindowPlacement", return_value=placement):
            save_console_window(True)
        self.assertEqual(load_console_state(),
                         {"rect": (10, 20, 800, 600), "maximized": True})

    def test_restore_maximized_and_normal(self):
        with patch("tool.gui.window_state._console_hwnd", return_value=123), \
                patch("tool.gui.window_state.load_console_state",
                      return_value={"rect": (10, 20, 800, 600), "maximized": True}), \
                patch("win32gui.ShowWindow") as show, \
                patch("win32gui.MoveWindow") as move:
            restore_console_window(True)
        show.assert_called_once_with(123, win32con.SW_SHOWMAXIMIZED)
        move.assert_not_called()

        with patch("tool.gui.window_state._console_hwnd", return_value=123), \
                patch("tool.gui.window_state.load_console_state",
                      return_value={"rect": (10, 20, 800, 600), "maximized": False}), \
                patch("win32gui.ShowWindow") as show, \
                patch("win32gui.MoveWindow") as move:
            restore_console_window(True)
        show.assert_called_once_with(123, win32con.SW_RESTORE)
        move.assert_called_once_with(123, 10, 20, 800, 600, True)

    def test_disabled_persistence_does_not_touch_console(self):
        with patch("tool.gui.window_state._console_hwnd", return_value=123), \
                patch("win32gui.ShowWindow") as show, \
                patch("win32gui.MoveWindow") as move:
            restore_console_window(False)
            save_console_window(False)
        show.assert_not_called()
        move.assert_not_called()


class CloseEventConsoleStateTests(unittest.TestCase):

    def test_close_event_passes_console_persistence_flag(self):
        for persist in (True, False):
            with self.subTest(persist=persist):
                window = Mock()
                window.persist_console_state = persist
                window._position_timer = Mock()
                window.tray_icon = Mock()
                with patch("load_ui.save_console_window") as save_console, \
                        patch("load_ui.os._exit"):
                    QMainWindowLoadUI.closeEvent(window, Mock())
                save_console.assert_called_once_with(persist)


if __name__ == "__main__":
    unittest.main()
