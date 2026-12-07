"""日常内核配置界面：日常遗器本的运行模式、副本、支援、秘技与次数。"""

from pathlib import Path

from PyQt5 import uic
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QButtonGroup, QScrollArea, QWidget

from core.daily.targets import (
    CALYX_GOLD_TARGETS,
    CALYX_RED_TARGETS,
    ECHO_TARGETS,
    INNER_TARGETS,
    OUTER_TARGETS,
    STAGNANT_TARGETS,
)
from tool.gui.settings_dialog import SettingsDialog as BaseDialog
from tool.storage import load_module_settings, save_json_values

# 运行模式 → 界面显示名；顺序与生存索引左侧菜单一致。
MODES = (
    ("training", "培养目标"),
    ("inner", "饰品提取（内圈）"),
    ("calyx_gold", "拟造花萼（金）"),
    ("calyx_red", "拟造花萼（赤）"),
    ("stagnant", "凝滞虚影"),
    ("outer", "侵蚀隧洞（外圈）"),
    ("echo", "历战余响"),
)
# 每种模式可选的关卡：元素为 (展示名, 说明, 存进配置的值)。
# 花萼按大区 + 材料给出，值里同时带材料与副本场景（场景在列表的下一行）。
TARGETS = {
    "inner": [(name, detail, name) for name, detail in INNER_TARGETS],
    "outer": [(name, detail, name) for name, detail in OUTER_TARGETS],
    "calyx_gold": [(display, scene, (material, scene))
                   for display, material, scene in CALYX_GOLD_TARGETS],
    "calyx_red": [(display, scene, (material, scene))
                  for display, material, scene in CALYX_RED_TARGETS],
    "stagnant": [(name, detail, name) for name, detail in STAGNANT_TARGETS],
    "echo": [(name, detail, name) for name, detail in ECHO_TARGETS],
}
# 布局放在模块自己的 ui 目录，改外观不需要动本文件。
UI_FILE = Path(__file__).resolve().parent / "ui" / "DailyRelicSection.ui"


class DailyRelicSection(QWidget):
    """日常遗器本主配置区：运行模式 + 该模式的副本、支援、秘技与次数。"""

    def __init__(self, data, parent=None):
        super().__init__(parent)
        uic.loadUi(str(UI_FILE), self)
        self.details = {}
        self.slots = (self.slot_1, self.slot_2, self.slot_3, self.slot_4)
        self.runs = (self.runs_1, self.runs_2, self.runs_3,
                     self.runs_4, self.runs_5, self.runs_6)
        for mode, label in MODES:
            self.mode_combo.addItem(label, mode)
        self.slot_group = QButtonGroup(self)
        for radio in self.slots:
            self.slot_group.addButton(radio)
        self.runs_group = QButtonGroup(self)
        for radio in self.runs:
            self.runs_group.addButton(radio)

        self.support_check.setChecked(bool(data.get("support", False)))
        self.skill_input.setText(str(data.get("skill_order", "")))
        self._select(self.slots, data.get("support_slot", 1))
        self._select(self.runs, data.get("runs", 1))
        self._show_mode(data.get("module", "inner"), data.get("target"), data.get("scene"))
        self._apply_support(self.support_check.isChecked())

        self.target_combo.currentIndexChanged.connect(self._sync_detail)
        self.support_check.toggled.connect(self._apply_support)
        # 先恢复上次的模式再接管切换事件，避免初始化时把已选副本重置掉
        self.mode_combo.currentIndexChanged.connect(self._switch_mode)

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

    def _show_mode(self, module, target=None, scene=None):
        """恢复上次的运行模式，并刷新关卡清单。"""
        index = self.mode_combo.findData(module)
        self.mode_combo.setCurrentIndex(index if index >= 0 else 0)
        value = (target, scene) if scene else target
        self._fill_targets(module if module in TARGETS else None, value)

    def _fill_targets(self, module, selected=None):
        """换成指定模式的副本清单；不是遗器本模式时只留一句说明。"""
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        self.details.clear()
        if module is None:
            # 培养目标模式直接进页面上的第一个「进入」，不需要选关卡
            self.target_combo.addItem("该模式直接进入第一个「进入」按钮", None)
            self.target_combo.setEnabled(False)
            self.detail_label.setText("")
            self.target_combo.blockSignals(False)
            return
        self.target_combo.setEnabled(True)
        for display, detail, value in TARGETS[module]:
            self.target_combo.addItem(display, value)
            self.details[display] = detail
            self.target_combo.setItemData(self.target_combo.count() - 1, detail, Qt.ToolTipRole)
        index = -1
        if selected is not None:
            index = next((i for i in range(self.target_combo.count())
                          if self.target_combo.itemData(i) == selected), -1)
        self.target_combo.setCurrentIndex(index if index >= 0 else 0)
        self.target_combo.blockSignals(False)
        self._sync_detail()

    def _sync_detail(self, *_):
        text = self.target_combo.currentText()
        if self.target_combo.currentData() is None:
            self.detail_label.setText("")
            return
        detail = self.details.get(text, "")
        self.detail_label.setText("位置/掉落：" + detail)
        self.target_combo.setToolTip(detail)

    def _switch_mode(self, *_):
        module = self.mode_combo.currentData()
        self._fill_targets(module if module in TARGETS else None)

    def _apply_support(self, enabled):
        for radio in self.slots:
            radio.setEnabled(bool(enabled))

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
        value = self.target_combo.currentData()
        target, scene = value if isinstance(value, tuple) else (value, "")
        return {
            "module": self.mode_combo.currentData(),
            "target": target,
            "scene": scene,
            "support": self.support_check.isChecked(),
            "support_slot": self._checked_index(self.slots) + 1,
            "skill_order": self._skill_order(),
            "runs": self._checked_index(self.runs) + 1,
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
