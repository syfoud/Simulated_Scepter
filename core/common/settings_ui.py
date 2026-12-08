"""通用内核的配置窗口：运行参数已迁到 AnyFate，这里只说明配置归属。"""

from PyQt5.QtWidgets import QLabel

from tool.gui.settings_dialog import SettingsDialog as BaseDialog


class SettingsDialog(BaseDialog):

    def __init__(self, parent=None):
        super().__init__("通用内核配置", parent)
        self.section = QLabel(
            "通用内核作为所有其他内核的父内核，没有独立的运行参数。",
            self,
        )
        self.section.setWordWrap(True)
        self.content_layout.addWidget(self.section)

    def persist(self):
        """通用内核没有专属配置项，保存时不做写入。"""
