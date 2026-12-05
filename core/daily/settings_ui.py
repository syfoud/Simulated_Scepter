"""日常内核的配置窗口：静态布局在 `ui/settings.ui`，带逻辑的分区类留在这里。

下拉框、单选组、校验都依赖配置与取值范围，无法用 .ui 表达，所以按分区做成自定义控件，
运行时塞进 .ui 里预留的两个页签。
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
)

from core.daily.relic_targets import (
    check_skill_order,
    INNER_TARGETS,
    OUTER_TARGETS,
    RUNS_AUTO,
    RUNS_CHOICES,
    SUPPORT_ROLE_CHOICES,
    SUPPORT_SLOT_CHOICES,
)
from tool.gui.settings_dialog import SettingsDialog as BaseDialog
from tool.storage import load_module_settings, resource_path, save_json_values


def _select_button(group, prop, value):
    """按属性值选中组里的单选项；配置值不在可选范围时选中第一项。

    手改出来的越界值无法在单选里表达，只能先显示第一项——内核启动校验会拦住它，
    这里不静默改写配置（保存仍要用户自己点）。

    Args:
        group: QButtonGroup。
        prop: 按钮上用来比对的属性名。
        value: 配置里的值。
    """
    selected = next((button for button in group.buttons() if button.property(prop) == value), None)
    (selected or group.buttons()[0]).setChecked(True)


class RunsSection(QGroupBox):
    """挑战次数区：1~6 单选 + 按开拓力自动推算开关（配置里 RUNS_AUTO 表示自动）。"""

    def __init__(self, runs, parent=None):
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
        self.auto_check.setChecked(runs == RUNS_AUTO)

        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.auto_check)

        _select_button(self.group, "runs", runs)

        self.auto_check.toggled.connect(self._apply_auto_state)
        self._apply_auto_state(self.auto_check.isChecked())

    def _apply_auto_state(self, auto):
        for button in self.group.buttons():
            button.setEnabled(not auto)

    def collect(self):
        """收集挑战次数区的选择。

        Returns:
            挑战次数；RUNS_AUTO 表示按开拓力自动推算。
        """
        if self.auto_check.isChecked():
            return RUNS_AUTO
        return self.group.checkedButton().property("runs")


class SupportSection(QGroupBox):
    """支援区：开关 + 替换位置。"""

    def __init__(self, enabled, slot, parent=None):
        super().__init__("支援", parent)
        self.check = QCheckBox("开启支援")
        self.check.setChecked(bool(enabled))

        self.group = QButtonGroup(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("替换位置："))
        for choice in SUPPORT_SLOT_CHOICES:
            button = QRadioButton(f"{choice}号位")
            button.setProperty("slot", choice)
            self.group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)

        _select_button(self.group, "slot", slot)

        layout = QVBoxLayout(self)
        layout.addWidget(self.check)
        layout.addLayout(row)

        self.check.toggled.connect(self._apply_enabled)
        self._apply_enabled(self.check.isChecked())

    def _apply_enabled(self, enabled):
        for button in self.group.buttons():
            button.setEnabled(enabled)

    def collect(self):
        """收集支援区的选择。

        Returns:
            (是否开启支援, 支援角色要替换的槽位)。
        """
        return self.check.isChecked(), self.group.checkedButton().property("slot")


class SupportPickSection(QGroupBox):
    """支援角色区：用列表里第几个支援角色，以及是否只挑好友；内外圈各有一份。"""

    def __init__(self, index, friend_only, parent=None):
        super().__init__("支援角色", parent)
        self.group = QButtonGroup(self)

        row = QHBoxLayout()
        row.addWidget(QLabel("列表第几个："))
        for choice in SUPPORT_ROLE_CHOICES:
            button = QRadioButton(str(choice))
            button.setProperty("index", choice)
            self.group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)

        _select_button(self.group, "index", index)

        self.friend_check = QCheckBox("仅好友支援")
        self.friend_check.setChecked(bool(friend_only))

        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.friend_check)

    def collect(self):
        """收集支援角色区的选择。

        Returns:
            (支援角色列表里用第几个角色, 是否只挑好友支援)。
        """
        return self.group.checkedButton().property("index"), self.friend_check.isChecked()


class SkillOrderSection(QGroupBox):
    """秘技顺序区：输入 1~4 号位的释放顺序，并设置释放节奏。"""

    def __init__(self, order, delay, switch_delay, parent=None):
        super().__init__("秘技顺序", parent)

        hint = QLabel(
            "按队伍槽位输入 1~4 的顺序，例如 1342 表示依次用 1、3、4、2 号位施放秘技。"
            "数字不可重复，留空表示不释放秘技。「释放延迟」是放完秘技到切下一名角色的等待，"
            "「切换间隔」是切到新角色到按秘技的等待。"
        )
        hint.setWordWrap(True)

        self.input = QLineEdit()
        self.input.setText(str(order or ""))
        self.input.setPlaceholderText("例如：1342；留空表示不释放")

        self.delay_input = QDoubleSpinBox()
        self.delay_input.setRange(0.1, 3.0)
        self.delay_input.setSingleStep(0.1)
        self.delay_input.setValue(float(delay))

        self.switch_input = QDoubleSpinBox()
        self.switch_input.setRange(0.0, 2.0)
        self.switch_input.setSingleStep(0.1)
        self.switch_input.setValue(float(switch_delay))

        form = QHBoxLayout()
        form.addWidget(QLabel("释放延迟："))
        form.addWidget(self.delay_input)
        form.addWidget(QLabel("切换间隔："))
        form.addWidget(self.switch_input)
        form.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.input)
        layout.addLayout(form)

    def collect(self):
        """收集秘技顺序与释放节奏。

        Returns:
            (1~4 号位的释放顺序, 释放延迟秒, 切换间隔秒)；顺序留空表示不释放秘技。

        Raises:
            ValueError: 秘技顺序包含 1~4 以外的字符，或有重复数字。
        """
        raw = self.input.text().strip()
        check_skill_order(raw)
        return raw, self.delay_input.value(), self.switch_input.value()


class RelicSelectSection(QGroupBox):
    """副本选择区：下拉选择，下方显示所选副本掉落的两件套装。"""

    def __init__(self, targets, selected, parent=None):
        super().__init__("副本选择", parent)

        self.combo = QComboBox()
        self.combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(14)
        self.combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.combo.setMaxVisibleItems(16)
        for name, detail in targets:
            self.combo.addItem(name, name)
            # 掉落套装跟着条目走，不另存一份字典，避免两处各维护一次。
            self.combo.setItemData(self.combo.count() - 1, detail, Qt.ToolTipRole)

        self.detail_label = QLabel()
        self.detail_label.setWordWrap(True)

        self.combo.currentIndexChanged.connect(self._sync_detail)

        layout = QVBoxLayout(self)
        layout.addWidget(self.combo)
        layout.addWidget(self.detail_label)

        self._select_or_default(selected)

    def _select_or_default(self, name):
        """按配置选中副本，配置里的名字不在本版本清单时照样保留。

        手改或旧版本留下的名字如果被静默换成第一项，用户点一次保存就把原值覆盖了；
        这里插一条「已失效」项并选中，保存时原值写回，由内核启动校验去报错。

        Args:
            name: 配置里的副本展示名。
        """
        index = self.combo.findData(name) if name else -1
        if index < 0 and name:
            self.combo.addItem(f"{name}（配置里已失效）", name)
            index = self.combo.count() - 1
        self.combo.setCurrentIndex(index if index >= 0 else 0)
        self._sync_detail()

    def _sync_detail(self, *_):
        if self.combo.currentData() is None:
            return
        detail = self.combo.currentData(Qt.ToolTipRole) or "本版本清单里没有这个副本，请重新选择"
        self.detail_label.setText("掉落套装：" + detail)
        self.combo.setToolTip(detail)

    def collect(self):
        """收集副本选择区的选择。

        Returns:
            下拉框当前选中的副本展示名。
        """
        return self.combo.currentData()


class SettingsDialog(BaseDialog):
    """日常内核的独立配置窗口：外壳与页签来自 ui/settings.ui，分区控件在这里构建。"""

    def __init__(self, parent=None):
        super().__init__("日常内核配置", parent)
        # 页签里的分区都按单列排，不需要横向滚动条。
        scroll = self.findChild(QScrollArea)
        if scroll is not None:
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)

        data = load_module_settings(__file__)["daily_relic"]
        ui = self.ui = self.add_section(resource_path(__file__, "ui/settings.ui"))

        self.mode_group = QButtonGroup(self)
        for button, value in ((ui.Daily_mode_inner, "inner"), (ui.Daily_mode_outer, "outer")):
            button.setProperty("module", value)
            self.mode_group.addButton(button)

        self.inner_list = RelicSelectSection(INNER_TARGETS, data["inner"])
        self.inner_support = SupportSection(data["inner_support"], data["inner_support_slot"])
        self.inner_pick = SupportPickSection(data["inner_support_index"], data["inner_support_friend"])
        self.inner_runs = RunsSection(data["inner_runs"])
        self.inner_skill = SkillOrderSection(
            data["inner_skill_order"], data["inner_skill_delay"], data["inner_skill_switch_delay"])

        self.outer_list = RelicSelectSection(OUTER_TARGETS, data["outer"])
        self.outer_support = SupportSection(data["outer_support"], data["outer_support_slot"])
        self.outer_pick = SupportPickSection(data["outer_support_index"], data["outer_support_friend"])
        self.outer_runs = RunsSection(data["outer_runs"])

        self._fill(ui.Daily_inner_tab.layout(), [
            self.inner_list, self.inner_support, self.inner_pick, self.inner_runs, self.inner_skill,
        ])
        self._fill(ui.Daily_outer_tab.layout(), [
            self.outer_list, self.outer_support, self.outer_pick, self.outer_runs,
        ])

        _select_button(self.mode_group, "module", data["module"])

    @staticmethod
    def _fill(layout, widgets):
        """把分区按单列放进页签，末尾留弹性空间。

        Args:
            layout: 页签里的竖向布局。
            widgets: 要放进去的分区控件。
        """
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch(1)

    def collect(self):
        """收集整个配置页的选择。

        Returns:
            可直接写入模块配置的扁平字典，键名与 config/default.json 一致。

        Raises:
            ValueError: 秘技顺序输入不合法。
        """
        inner_support, inner_slot = self.inner_support.collect()
        inner_index, inner_friend = self.inner_pick.collect()
        outer_support, outer_slot = self.outer_support.collect()
        outer_index, outer_friend = self.outer_pick.collect()
        inner_runs = self.inner_runs.collect()
        outer_runs = self.outer_runs.collect()
        skill_order, skill_delay, skill_switch_delay = self.inner_skill.collect()
        return {
            "module": self.mode_group.checkedButton().property("module"),
            "inner": self.inner_list.collect(),
            "outer": self.outer_list.collect(),
            "inner_runs": inner_runs,
            "outer_runs": outer_runs,
            "inner_skill_order": skill_order,
            "inner_skill_delay": skill_delay,
            "inner_skill_switch_delay": skill_switch_delay,
            "inner_support": inner_support,
            "outer_support": outer_support,
            "inner_support_slot": inner_slot,
            "inner_support_index": inner_index,
            "inner_support_friend": inner_friend,
            "outer_support_slot": outer_slot,
            "outer_support_index": outer_index,
            "outer_support_friend": outer_friend,
        }

    def persist(self):
        """把整页选择写回模块配置。"""
        save_json_values(__file__, {"daily_relic": self.collect()})
