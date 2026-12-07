"""界面缩放系数的读取与取值范围；启动阶段必须在创建 QApplication 前使用。"""

import json
import math
import os

from route import PATHS

UI_SCALE_MIN = 0.5
UI_SCALE_MAX = 2.0
UI_SCALE_DEFAULT = 1.0


def _read_config(path):
    """读取一个 JSON 配置对象；仅供启动阶段避开 settings 的初始化依赖。"""
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def load_ui_scale():
    """读取用户配置的界面缩放系数；缺失、损坏或越界时返回合法值。

    启动阶段 `tool.settings` 仍依赖 `tool.log`，不能反向导入；这里直接读取用户
    配置（不存在时读默认配置）的单个字段。

    Returns:
        用于乘以系统缩放系数的系数，范围 UI_SCALE_MIN～UI_SCALE_MAX。
    """
    path = os.path.join(PATHS["user"], "gui_settings.json")
    try:
        try:
            data = _read_config(path)
        except FileNotFoundError:
            data = _read_config(
                os.path.join(PATHS["root"], "resource", "gui_settings_default.json")
            )
        value = float(data.get("ui_scale", UI_SCALE_DEFAULT))
    except (OSError, TypeError, ValueError):
        return UI_SCALE_DEFAULT
    if not math.isfinite(value):
        return UI_SCALE_DEFAULT
    return min(max(value, UI_SCALE_MIN), UI_SCALE_MAX)
