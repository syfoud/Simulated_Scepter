"""记录主界面、控制台和 Map 调试窗口的屏幕位置。"""

import ctypes
import os

import win32con
import win32gui

from route import PATHS
from tool.settings import load_settings, write_json
from tool.storage import FILE_LOCK

WINDOW_STATE_KEY = "window_state"


def _settings_path():
    return os.path.join(PATHS["user"], "gui_settings.json")


def _read_state():
    data = load_settings()
    state = data.get(WINDOW_STATE_KEY)
    return state if isinstance(state, dict) else {}


def _write_state(name, value):
    with FILE_LOCK:
        data = load_settings()
        state = data.get(WINDOW_STATE_KEY)
        if not isinstance(state, dict):
            state = {}
        state[name] = value
        data[WINDOW_STATE_KEY] = state
        write_json(_settings_path(), data)


def _warn(message):
    from tool.log import CUS_LOGGER

    CUS_LOGGER.warning(message)


def _valid_rect(value):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        left, top, width, height = (int(item) for item in value)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return left, top, width, height


def load_window_position(name):
    """读取某个窗口的屏幕位置；缺失或损坏时返回 None。"""
    try:
        value = _read_state().get(name)
    except (OSError, ValueError):
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        return int(value[0]), int(value[1])
    except (TypeError, ValueError):
        return None


def save_window_position(name, x, y):
    """保存某个窗口的屏幕位置；写入失败只记录警告，不影响退出流程。"""
    try:
        _write_state(name, [int(x), int(y)])
    except (OSError, ValueError) as error:
        _warn(f"保存窗口位置失败：{name}（{error}）")


def load_console_state():
    """读取控制台窗口矩形与最大化状态；缺失或损坏时返回 None。"""
    try:
        value = _read_state().get("console")
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    rect = _valid_rect(value.get("rect"))
    if rect is None:
        return None
    return {"rect": rect, "maximized": bool(value.get("maximized"))}


def _save_console_state(rect, maximized):
    _write_state("console", {"rect": list(rect), "maximized": bool(maximized)})


def _console_hwnd():
    return ctypes.windll.kernel32.GetConsoleWindow()


def restore_console_window(persist):
    """按上次关闭时的位置和状态恢复控制台；persist 为 False 时不处理。"""
    if not persist:
        return
    hwnd = _console_hwnd()
    state = load_console_state()
    if not hwnd or state is None:
        return
    try:
        if state["maximized"]:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOWMAXIMIZED)
        else:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.MoveWindow(hwnd, *state["rect"], True)
    except Exception as error:  # 窗口状态只影响观感，失败不能阻止程序启动
        _warn(f"恢复控制台窗口位置失败：{error}")


def save_console_window(persist):
    """保存控制台普通窗口矩形与最大化状态；persist 为 False 时不处理。"""
    if not persist:
        return
    hwnd = _console_hwnd()
    if not hwnd:
        return
    try:
        placement = win32gui.GetWindowPlacement(hwnd)
        show_cmd = placement[1]
        left, top, right, bottom = placement[4]
        _save_console_state((left, top, right - left, bottom - top),
                            show_cmd == win32con.SW_SHOWMAXIMIZED)
    except Exception as error:  # 退出时保持静默失败，避免阻碍进程结束
        _warn(f"保存控制台窗口状态失败：{error}")


def native_window_rect(title):
    """返回指定标题窗口的屏幕矩形；窗口不存在时返回 None。"""
    hwnd = win32gui.FindWindow(None, title)
    if not hwnd:
        return None
    return win32gui.GetWindowRect(hwnd)


def lock_window_size(title):
    """移除窗口的可调整边框与最大化按钮，只保留程序设定的尺寸。"""
    hwnd = win32gui.FindWindow(None, title)
    if not hwnd:
        return False
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
    style &= ~(win32con.WS_THICKFRAME | win32con.WS_MAXIMIZEBOX)
    win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, style)
    win32gui.SetWindowPos(
        hwnd, 0, 0, 0, 0, 0,
        win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOZORDER
        | win32con.SWP_NOACTIVATE | win32con.SWP_FRAMECHANGED,
    )
    return True
