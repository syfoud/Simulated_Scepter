"""寰宇命途及其子内核共享的运行参数，统一保存在 AnyFate 的用户配置中。"""

from tool.storage import load_module_settings


def load_runtime_settings():
    """读取 AnyFate 配置；其中包含三个寰宇内核共享的运行参数。"""
    return load_module_settings(__file__)
