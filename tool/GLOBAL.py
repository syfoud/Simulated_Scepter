# 全局停止标志（用于__init__中的阻塞等待）
_global_stop_flag = False


def set_global_stop_flag(value: bool):
    """设置全局停止标志"""
    global _global_stop_flag
    _global_stop_flag = value

def get_global_stop_flag() -> bool:
    """获取全局停止标志"""
    global _global_stop_flag
    return _global_stop_flag
