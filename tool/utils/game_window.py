"""Shared Star Rail window discovery and validation helpers."""

from __future__ import annotations

import ctypes
from contextlib import contextmanager
from dataclasses import dataclass

import win32con
import win32gui


@contextmanager
def _physical_pixel_context():
    """Temporarily disable DPI virtualization for Win32 geometry calls."""
    setter = getattr(ctypes.windll.user32, "SetThreadDpiAwarenessContext", None)
    previous = None
    if setter is not None:
        setter.argtypes = (ctypes.c_void_p,)
        setter.restype = ctypes.c_void_p
        try:
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == (HANDLE)-4
            previous = setter(ctypes.c_void_p(-4))
        except OSError:
            previous = None
    try:
        yield
    finally:
        if setter is not None and previous:
            try:
                setter(previous)
            except OSError:
                pass


def _get_client_rect(hwnd: int) -> tuple[int, int, int, int]:
    with _physical_pixel_context():
        return win32gui.GetClientRect(hwnd)


@dataclass(frozen=True)
class GameWindow:
    hwnd: int
    kind: str
    title: str
    class_name: str
    client_width: int
    client_height: int


def get_window_kind(hwnd: int) -> str | None:
    """Return ``local``/``cloud`` only for real game host windows.

    Matching the class is intentional: Windows 11 creates an Explorer-owned
    ``Windows.Internal.Shell.TabProxyWindow`` with the exact cloud-game title.
    Its client area can be 152x0 and must never be treated as the game.
    """
    if not hwnd or not win32gui.IsWindow(hwnd):
        return None
    title = win32gui.GetWindowText(hwnd)
    class_name = win32gui.GetClassName(hwnd)
    if class_name == "UnityWndClass" and title == "崩坏：星穹铁道":
        return "local"
    if class_name == "Chrome_WidgetWin_1" and title.startswith("云·星穹铁道"):
        return "cloud"
    return None


def is_usable_game_window(hwnd: int) -> bool:
    if get_window_kind(hwnd) is None:
        return False
    if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        return False
    left, top, right, bottom = _get_client_rect(hwnd)
    return right > left and bottom > top


def get_game_window_state(hwnd: int) -> str:
    """返回游戏窗口当前是前台、后台、最小化还是已消失。

    状态按“能否取到窗口画面”划分。最小化窗口即使 IsWindowVisible 仍为真，也不会
    被合成；被隐藏的窗口同样取不到画面，因此一并按 minimized 处理。

    Args:
        hwnd: 候选游戏窗口句柄。

    Returns:
        ``foreground`` / ``background`` / ``minimized`` / ``missing`` 之一。
    """
    if not hwnd or not win32gui.IsWindow(hwnd) or get_window_kind(hwnd) is None:
        return "missing"
    # 先判最小化/隐藏：最小化时 IsWindowVisible 仍为 True
    if win32gui.IsIconic(hwnd) or not win32gui.IsWindowVisible(hwnd):
        return "minimized"
    if win32gui.GetForegroundWindow() == hwnd:
        return "foreground"
    return "background"


def inspect_game_window(hwnd: int) -> GameWindow | None:
    kind = get_window_kind(hwnd)
    if kind is None:
        return None
    left, top, right, bottom = _get_client_rect(hwnd)
    return GameWindow(
        hwnd=hwnd,
        kind=kind,
        title=win32gui.GetWindowText(hwnd),
        class_name=win32gui.GetClassName(hwnd),
        client_width=max(0, right - left),
        client_height=max(0, bottom - top),
    )


def is_supported_resolution(kind: str, width: int, height: int) -> bool:
    """Validate local strictly and cloud with a small browser-frame tolerance."""
    if kind == "local":
        return width == 1920 and height == 1080
    if kind == "cloud":
        return (
            abs(width - 1920) <= 8
            and abs(height - 1080) <= 8
        )
    return False


def get_client_screen_rect(hwnd: int) -> tuple[int, int, int, int]:
    """Return the client rectangle in physical screen coordinates."""
    with _physical_pixel_context():
        left, top, right, bottom = win32gui.GetClientRect(hwnd)
        screen_left, screen_top = win32gui.ClientToScreen(hwnd, (left, top))
        screen_right, screen_bottom = win32gui.ClientToScreen(hwnd, (right, bottom))
    return screen_left, screen_top, screen_right, screen_bottom


def get_client_size(hwnd: int) -> tuple[int, int]:
    """Return the client size in physical pixels."""
    with _physical_pixel_context():
        left, top, right, bottom = win32gui.GetClientRect(hwnd)
    return right - left, bottom - top


def _candidate_score(window: GameWindow, z_order: int) -> tuple[int, int, int]:
    supported = int(
        is_supported_resolution(
            window.kind,
            window.client_width,
            window.client_height,
        )
    )
    area = window.client_width * window.client_height
    return supported, area, -z_order


def find_game_window(prefer_foreground: bool = True) -> GameWindow | None:
    """Find the real local or cloud game host, excluding shell proxy windows."""
    if prefer_foreground:
        foreground = win32gui.GetForegroundWindow()
        if is_usable_game_window(foreground):
            return inspect_game_window(foreground)

    candidates: list[GameWindow] = []

    def callback(hwnd: int, _extra: object) -> bool:
        if is_usable_game_window(hwnd):
            window = inspect_game_window(hwnd)
            if window is not None:
                candidates.append(window)
        return True

    win32gui.EnumWindows(callback, None)
    if not candidates:
        return None
    return max(
        enumerate(candidates),
        key=lambda item: _candidate_score(item[1], item[0]),
    )[1]


def set_game_foreground() -> GameWindow | None:
    window = find_game_window(prefer_foreground=True)
    if window is None:
        return None
    try:
        if win32gui.IsIconic(window.hwnd):
            win32gui.ShowWindow(window.hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(window.hwnd)
    except Exception:
        # Windows can deny focus stealing. The caller will keep waiting until
        # the user activates the selected game window.
        pass
    return window


def get_foreground_game_window() -> GameWindow | None:
    hwnd = win32gui.GetForegroundWindow()
    if not is_usable_game_window(hwnd):
        return None
    return inspect_game_window(hwnd)


def canonical_game_title(hwnd: int) -> str | None:
    kind = get_window_kind(hwnd)
    if kind == "local":
        return "崩坏：星穹铁道"
    if kind == "cloud":
        return "云·星穹铁道"
    return None
