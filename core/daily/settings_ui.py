"""日常内核配置界面：日常遗器本的运行模式、副本、支援、秘技与次数。"""

from pathlib import Path

from PyQt5 import uic
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QButtonGroup, QScrollArea, QWidget

from core.daily.relic_targets import INNER_TARGETS, OUTER_TARGETS
from tool.gui.settings_dialog import SettingsDialog as BaseDialog
from tool.storage import load_module_settings, save_json_values

# 运行模式 → 可选副本清单；两种模式互斥，界面只展示当前模式的一份设置。
TARGETS = {"inner": INNER_TARGETS, "outer": OUTER_TARGETS}
# 布局放在模块自己的 ui 目录，改外观不需要动本文件。
UI_FILE = Path(__file__).resolve().parent / "ui" / "DailyRelicSection.ui"


class DailyRelicSection(QWidget):
    """日常遗器本主配置区：运行模式 + 该模式的副本、支援、秘技与次数。"""

    def __init__(self, data, parent=None):
        super().__init__(parent)
        uic.loadUi(str(UI_FILE), self)
        self.details = {}
        self.modes = (self.inner_radio, self.outer_radio)
        self.slots = (self.slot_1, self.slot_2, self.slot_3, self.slot_4)
        self.runs = (self.runs_1, self.runs_2, self.runs_3,
                     self.runs_4, self.runs_5, self.runs_6)
        self.mode_group = QButtonGroup(self)
        for radio in self.modes:
            self.mode_group.addButton(radio)
        self.slot_group = QButtonGroup(self)
        for radio in self.slots:
            self.slot_group.addButton(radio)
        self.runs_group = QButtonGroup(self)
        for radio in self.runs:
            self.runs_group.addButton(radio)

        self.support_check.setChecked(bool(data.get("support", False)))
        self.skill_input.setText(str(data.get("skill_order", "")))
        self.runs_auto.setChecked(bool(data.get("auto", False)))
        self._select(self.slots, data.get("support_slot", 1))
        self._select(self.runs, data.get("runs", 1))
        self._show_mode(data.get("module", "inner"), data.get("target"))
        self._apply_support(self.support_check.isChecked())
        self._apply_auto(self.runs_auto.isChecked())

        self.target_combo.currentIndexChanged.connect(self._sync_detail)
        self.support_check.toggled.connect(self._apply_support)
        self.runs_auto.toggled.connect(self._apply_auto)
        # 先恢复上次的模式再接管切换事件，避免初始化时把已选副本重置掉
        self.mode_group.buttonToggled.connect(self._switch_mode)

    # ---------- 界面状态 ----------

    @staticmethod
    def _select(radios, value):
        """按 1 基序号选中单选框，越界时退回第一个。"""
        index = int(value) - 1
        radios[index if 0 <= index < len(radios) else 0].setChecked(True)

    @staticmethod
    def _checked_index(radios):
        """返回选中的单选框下标（0 基）。"""
        for index, radio in enumerate(radios):
            if radio.isChecked():
                return index
        return 0

    def _show_mode(self, module, target=None):
        """按运行模式刷新模式单选与副本清单。"""
        inner = module != "outer"
        self.inner_radio.setChecked(inner)
        self.outer_radio.setChecked(not inner)
        self._fill_targets("inner" if inner else "outer", target)

    def _fill_targets(self, module, selected=None):
        """换成指定模式的副本清单；已选副本不在清单里时退回第一个。"""
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        self.details.clear()
        for name, detail in TARGETS[module]:
            self.target_combo.addItem(name, name)
            self.details[name] = detail
            self.target_combo.setItemData(self.target_combo.count() - 1, detail, Qt.ToolTipRole)
        index = self.target_combo.findData(selected) if selected else -1
        self.target_combo.setCurrentIndex(index if index >= 0 else 0)
        self.target_combo.blockSignals(False)
        self._sync_detail()

    def _sync_detail(self, *_):
        name = self.target_combo.currentData()
        if name is None:
            return
        detail = self.details[name]
        self.detail_label.setText("位置/掉落：" + detail)
        self.target_combo.setToolTip(detail)

    def _switch_mode(self, button, checked):
        if checked:
            self._fill_targets("inner" if button is self.inner_radio else "outer")

    def _apply_support(self, enabled):
        for radio in self.slots:
            radio.setEnabled(bool(enabled))

    def _apply_auto(self, enabled):
        for radio in self.runs:
            radio.setEnabled(not enabled)

    # ---------- 读取 ----------

    def _skill_order(self):
        """返回秘技顺序；非法输入抛 ValueError 交给保存层提示。

        Raises:
            ValueError: 顺序包含 1~4 以外的字符或有重复数字。
        """
        raw = self.skill_input.text().strip()
        if not raw:
            return ""
        if not all(c in "1234" for c in raw):
            raise ValueError("秘技顺序只能包含 1/2/3/4")
        if len(set(raw)) != len(raw):
            raise ValueError("秘技顺序不能有重复数字")
        return raw

    def collect(self):
        """收集当前选择，返回可写入 daily_relic 配置段的字典。"""
        return {
            "module": "inner" if self.inner_radio.isChecked() else "outer",
            "target": self.target_combo.currentData(),
            "support": self.support_check.isChecked(),
            "support_slot": self._checked_index(self.slots) + 1,
            "skill_order": self._skill_order(),
            "runs": self._checked_index(self.runs) + 1,
            "auto": self.runs_auto.isChecked(),
        }


class SettingsDialog(BaseDialog):
    """日常内核的独立配置窗口。"""

    def __init__(self, parent=None):
        super().__init__("日常内核配置", parent)
        # 整页按单列排版，宽度自适应窗口；这里兜底关掉外层横向滚动条。
        scroll = self.findChild(QScrollArea)
        if scroll is not None:
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        data = load_module_settings(__file__).get("daily_relic", {})
        self.section = DailyRelicSection(data, self)
        self.content_layout.addWidget(self.section)

    def persist(self):
        save_json_values(__file__, {"daily_relic": self.section.collect()})
