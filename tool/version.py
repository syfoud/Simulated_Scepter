"""读取项目版本号，供界面与录像信息使用。"""

import sys
import tomllib
from pathlib import Path


def project_root() -> Path:
    """返回 pyproject.toml 所在目录：源码运行时是仓库根，冻结时是打包资源目录。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[1]


def get_version() -> str:
    """读取 pyproject.toml 的 project.version；读取失败时返回 unknown，不向界面抛错。"""
    try:
        with (project_root() / "pyproject.toml").open("rb") as file:
            return str(tomllib.load(file)["project"]["version"])
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError):
        return "unknown"
