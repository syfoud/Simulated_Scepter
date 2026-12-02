"""收集发现目录中的 Python；模块资源由构建脚本复制到外部 core 目录。"""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = [name for name in collect_submodules("core") if ".tests" not in name]
