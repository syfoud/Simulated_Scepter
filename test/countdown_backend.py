"""测试小程序兼容入口；模型名称来自 ``countdown_model``，评估后端来自 ``countdown_evaluator``。"""

import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from core.finger_snap.countdown_model import *  # noqa: F401,F403
from core.finger_snap.countdown_model import __all__ as _model_all
from core.finger_snap.countdown_evaluator import *  # noqa: F401,F403
from core.finger_snap.countdown_evaluator import __all__ as _evaluator_all

__all__ = list(dict.fromkeys([*_model_all, *_evaluator_all]))  # noqa: F401
