"""日常内核配置界面：日常遗器本的模式、副本、次数与支援。"""

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.daily.relic_targets import INNER_TARGETS, OUTER_TARGETS
from tool.gui.settings_dialog import SettingsDialog as BaseDialog
from tool.storage import load_module_settings, save_json_values

RUNS_CHOICES = (1, 2, 3, 4, 5, 6)
SLOT_CHOICES = (1, 2, 3, 4)
# 运行模式 → 可选副本清单；两种模式互斥，界面只展示当前模式的一份设置。
TARGETS = {"inner": INNER_TARGETS, "outer": OUTER_TARGETS}


class RunsSection(QGroupBox):
    """挑战次数区：1~6 单选 + 自动判断开关。"""

    def __init__(self, auto, runs, parent=None):
        super().__init__("挑战次数", parent)
        self.group = QButtonGroup(self)

        row = QHBoxLayout()
        for choice in RUNS_CHOICES:
            button = QRadioButton(str(choice))
            button.setProperty("runs", choice)
            self.group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)

        self.auto_check = QCheckBox("自动判断（按开拓力推算）")
        self.auto_check.setChecked(bool(auto))

        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.auto_check)

        selected = next(
            (button for button in self.group.buttons()
             if button.property("runs") == runs),
            None,
        )
        (selected or self.group.buttons()[0]).setChecked(True)

        self.auto_check.toggled.connect(self._apply_auto_state)
        self._apply_auto_state(self.auto_check.isChecked())

    def _apply_auto_state(self, auto):
        for button in self.group.buttons():
            button.setEnabled(not auto)

    def collect(self):
        """返回 (auto, runs)，供保存层写入模块配置。"""
        return self.auto_check.isChecked(), self.group.checkedButton().property("runs")


class SupportSection(QGroupBox):
    """支援区：开关 + 替换位置。"""

    def __init__(self, enabled, slot, parent=None):
        super().__init__("支援", parent)
        self.check = QCheckBox("开启支援")
        self.check.setChecked(bool(enabled))

        self.group = QButtonGroup(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("替换位置："))
        for choice in SLOT_CHOICES:
            button = QRadioButton(f"{choice}号位")
            button.setProperty("slot", choice)
            self.group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)

        selected = next(
            (button for button in self.group.buttons()
             if button.property("slot") == slot),
            None,
        )
        (selected or self.group.buttons()[0]).setChecked(True)

        layout = QVBoxLayout(self)
        layout.addWidget(self.check)
        layout.addLayout(row)

        self.check.toggled.connect(self._apply_enabled)
        self._apply_enabled(self.check.isChecked())

    def _apply_enabled(self, enabled):
        for button in self.group.buttons():
            button.setEnabled(enabled)

    def collect(self):
        """返回 (是否开启支援, 替换槽位)。"""
        return self.check.isChecked(), self.group.checkedButton().property("slot")


class SkillOrderSection(QGroupBox):
    """秘技顺序区：输入 1~4 号位的释放顺序。"""

    def __init__(self, order, parent=None):
        super().__init__("秘技顺序", parent)

        hint = QLabel(
            "按队伍槽位输入 1~4 的顺序，例如 1342 表示先按 1 号位施放秘技，"
            "再按 3、4、2 号位。数字不可重复，留空表示不释放秘技。"
            "切人与释放之间的间隔由内核固定，不在这里配置。"
        )
        hint.setWordWrap(True)

        self.input = QLineEdit()
        self.input.setText(str(order or ""))
        self.input.setPlaceholderText("例如：1342；留空表示不释放")

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.input)

    def collect(self):
        """返回秘技顺序。

        Raises:
            ValueError: 秘技顺序包含 1~4 以外的字符或有重复数字。
        """
        raw = self.input.text().strip()
        if raw:
            if not all(c in "1234" for c in raw):
                raise ValueError("秘技顺序只能包含 1/2/3/4")
            if len(set(raw)) != len(raw):
                raise ValueError("秘技顺序不能有重复数字")
        return raw


class RelicSelectSection(QGroupBox):
    """副本选择区：下拉选择当前模式的副本，下方显示位置/掉落。"""

    def __init__(self, module, selected, parent=None):
        super().__init__("副本选择", parent)
        self.details = {}

        self.combo = QComboBox()
        self.combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(14)
        self.combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.combo.setMaxVisibleItems(16)
        self.combo.currentIndexChanged.connect(self._sync_detail)

        self.detail_label = QLabel()
        self.detail_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(self.combo)
        layout.addWidget(self.detail_label)

        self.set_targets(module, selected)

    def set_targets(self, module, selected=None):
        """换成指定模式的副本清单；已选副本不在清单里时退回第一个。"""
        self.combo.blockSignals(True)
        self.combo.clear()
        self.details.clear()
        for name, detail in TARGETS[module]:
            self.combo.addItem(name, name)
            self.details[name] = detail
            self.combo.setItemData(self.combo.count() - 1, detail, Qt.ToolTipRole)
        index = self.combo.findData(selected) if selected else -1
        self.combo.setCurrentIndex(index if index >= 0 else 0)
        self.combo.blockSignals(False)
        self._sync_detail()

    def _sync_detail(self, *_):
        name = self.combo.currentData()
        if name is None:
            return
        detail = self.details[name]
        self.detail_label.setText("位置/掉落：" + detail)
        self.combo.setToolTip(detail)

    def collect(self):
        """返回当前选中的副本名。"""
        return self.combo.currentData()


class DailyRelicSection(QWidget):
    """日常遗器本主配置区：运行模式 + 该模式的副本、支援与次数。"""

    def __init__(self, data, parent=None):
        super().__init__(parent)
        module = data.get("module", "inner")

        header = QLabel("日常遗器本")
        font = QFont()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 2)
        header.setFont(font)

        hint = QLabel("选择刷取副本与战斗参数；内圈、外圈共用一份设置，切换模式即切换副本清单。")
        hint.setWordWrap(True)

        self.mode_group = QButtonGroup(self)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("当前运行模式："))
        for label, value in (("内圈", "inner"), ("外圈", "outer")):
            button = QRadioButton(label)
            button.setProperty("module", value)
            self.mode_group.addButton(button)
            mode_row.addWidget(button)
        mode_row.addStretch(1)

        self.target = RelicSelectSection(module, data.get("target"))
        self.support = SupportSection(
            data.get("support", False), data.get("support_slot", 1))
        self.skill = SkillOrderSection(data.get("skill_order", ""))
        self.runs = RunsSection(data.get("auto", False), data.get("runs", RUNS_CHOICES[0]))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(header)
        layout.addWidget(hint)
        layout.addLayout(mode_row)
        layout.addWidget(self.target)
        layout.addWidget(self.support)
        layout.addWidget(self.skill)
        layout.addWidget(self.runs)
        layout.addStretch(1)

        self._select_mode(module)
        # 先恢复上次的模式再接管切换事件，避免初始化时把已选副本重置掉
        self.mode_group.buttonToggled.connect(self._switch_mode)

    def _select_mode(self, module):
        for button in self.mode_group.buttons():
            if button.property("module") == module:
                button.setChecked(True)
                return
        self.mode_group.buttons()[0].setChecked(True)

    def _switch_mode(self, button, checked):
        if checked:
            self.target.set_targets(button.property("module"))

    def collect(self):
        """收集当前选择，返回可写入 daily_relic 配置段的字典。"""
        support, slot = self.support.collect()
        auto, runs = self.runs.collect()
        order = self.skill.collect()
        return {
            "module": self.mode_group.checkedButton().property("module"),
            "target": self.target.collect(),
            "support": support,
            "support_slot": slot,
            "skill_order": order,
            "runs": runs,
            "auto": auto,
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
