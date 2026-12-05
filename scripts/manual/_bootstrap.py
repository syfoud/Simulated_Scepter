"""手工具共用的导入路径准备。"""

import sys
from pathlib import Path


def ensure_project_root() -> Path:
    """把仓库根目录放到 sys.path 最前，并返回该目录。

    Returns:
        仓库根目录，便于脚本拼接资源路径。
    """
    root = Path(__file__).resolve().parents[2]
    path = str(root)
    if path not in sys.path:
        sys.path.insert(0, path)
    return root
