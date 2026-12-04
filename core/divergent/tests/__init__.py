"""神赐珍宝测试包；不参与 test/ 的全量发现，保留本目录内模块的顶层导入名。"""

import sys
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parents[1]
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))
