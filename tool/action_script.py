"""装载选定的 JSON 脚本，并交由内核自身的运行入口执行。"""

import json
from collections import defaultdict

from tool.stop import stop_requested


def load_actions(json_path):
    """读取动作脚本，按事件名分组；同名事件保留脚本中的顺序。"""
    res = defaultdict(list)
    with open(json_path, encoding="utf-8") as file:
        for item in json.load(file):
            res[item["name"]].append(item)
    return res


def run_script(engine, json_path):
    """替换内核的动作脚本后启动其主循环，结束或失败时释放运行资源。

    Args:
        engine: 已初始化的游戏内核，提供 start() 主循环及 stop() 清理接口。
        json_path: JSON 动作脚本的路径。
    """
    try:
        engine.default_json = load_actions(json_path)
        if not engine.default_json:
            raise ValueError("动作脚本为空，无法运行")
        engine.default_json_path = json_path
        if stop_requested():
            return
        engine._stop = False
        # 业务内核在主循环中推进寻路、战斗和状态；不能以 run_static 代替。
        engine.start()
    finally:
        if not engine._stop:
            engine.stop()
