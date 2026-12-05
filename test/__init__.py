"""测试包：隔离测试副作用，并让测试写入的日志与正常运行区分开。

本包只放自动测试与测试 fixture；手动调试脚本位于 ``scripts/manual/``。
"""

import atexit
import os
import shutil
import tempfile
from pathlib import Path

# 必须在任何模块 import tool.log 之前设置：日志文件名在 import tool.log 时就已确定。
# tool.log 据此给测试日志加 test_ 前缀，避免测试产物混进正常运行产生的日志。
os.environ.setdefault("SIMS_TEST_LOG_PREFIX", "test_")

# 测试专用的用户目录：避免 config_path()、load_settings() 之类的写入落到真实 user 目录。
TEST_USER_DIR = Path(tempfile.mkdtemp(prefix="simsce-test-user-")).resolve()

from route import PATHS

PATHS["user"] = str(TEST_USER_DIR)
PATHS["backup"] = str(TEST_USER_DIR / "backup")


def _cleanup_test_user_dir():
    shutil.rmtree(TEST_USER_DIR, ignore_errors=True)


atexit.register(_cleanup_test_user_dir)
