import threading
import time

from tool.key_mouse_manager import key_mouse_manager


def keyDown(x):
    """按下逻辑键名对应的按键；实际注入由键鼠管理器线程执行。"""
    key_mouse_manager.keyDown(x)


def keyUp(x):
    """释放逻辑键名对应的按键。"""
    key_mouse_manager.keyUp(x)


class KeyController:

    def __init__(self, father):
        self.events = []
        self.fff = 0
        self.father = father
        threading.Thread(target=self.loop).start()

    def loop(self):
        while not self.father._stop:
            if self.fff:
                keyDown('interact')
                time.sleep(0.02)
                keyUp('interact')
            else:
                time.sleep(0.1)
            for event in self.events:
                if event['type']=='down':
                    keyDown(event['key'])
                elif event['type']=='up':
                    keyUp(event['key'])
