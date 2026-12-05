"""每个任务独立的停止请求，避免进程级布尔在任务之间串用。

任务线程启动时用 install() 绑定自己的 StopToken；任务内部只读取当前线程的
token，界面停止任务时直接对该任务的 token 调用 request()。没有绑定 token 的
线程（例如主线程或测试代码）读取为未请求。
"""

import threading


class StopToken:
    """一次任务的停止请求：只能置位，不能复位。"""

    def __init__(self):
        self._event = threading.Event()

    def request(self):
        """记录停止请求；重复调用无副作用。"""
        self._event.set()

    def requested(self):
        """是否已收到停止请求。"""
        return self._event.is_set()


_local = threading.local()


def install(token):
    """把任务 token 绑定到当前线程；由任务线程入口在创建内核前调用。"""
    _local.token = token


def stop_requested():
    """当前线程所属任务是否收到停止请求；未绑定 token 时为 False。"""
    token = getattr(_local, "token", None)
    return token is not None and token.requested()
