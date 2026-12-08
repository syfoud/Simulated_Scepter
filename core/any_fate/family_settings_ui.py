"""寰宇命途家族（AnyFate 及其子内核）共享的运行参数界面。"""

from pathlib import Path

from PyQt5 import uic
from PyQt5.QtWidgets import QCheckBox, QWidget

from route import PATHS
from tool.gui.advanced_features import show_unlock_dialog
from tool.storage import resource_path


def advanced_user_file_exists():
    """高级用户文件（kesln.onnx）存在时才允许开启录像。"""
    return (Path(PATHS["user"]) / "kesln.onnx").is_file()


class AnyFateFamilySettings(QWidget):

    def __init__(self, data, parent=None):
        super().__init__(parent)
        uic.loadUi(str(resource_path(__file__, "ui/AnyFateFamilySettings.ui")), self)
        self.early_stop_checkbox.setChecked(data.get("early_stop", False))
        authorized = advanced_user_file_exists()
        self.early_stop_checkbox.setEnabled(authorized)
        self.Aboutupdatelock.setVisible(not authorized)
        self.Aboutupdatelock.clicked.connect(lambda: show_unlock_dialog(self))
        self.Iron_blood_max_run_input.setText(str(data.get("max_run_time", 0)))
        self.Iron_blood_interact_time_input.setText(str(data.get("max_interact_time", 40)))
        for key in ("pig_switch_2_role", "silver_wolf_enable", "auto_attack_breakable"):
            getattr(self, key).setChecked(data.get(key, False))
        for slot in range(1, 5):
            self.silver_wolf_switch_combo.addItem(f"{slot}号位", slot)
        slot = data.get("silver_wolf_switch", 1)
        self.silver_wolf_switch_combo.setCurrentIndex(max(0, self.silver_wolf_switch_combo.findData(slot)))
        self.pig_switch_2_role.toggled.connect(self.update_controls)
        self.silver_wolf_enable.toggled.connect(self.update_controls)
        self.record_add_label = bool(data.get("record_add_label", False))
        self.update_controls()

    def update_controls(self):
        self.silver_wolf_switch_combo.setEnabled(
            self.pig_switch_2_role.isChecked() or self.silver_wolf_enable.isChecked())

    def early_stop_enabled(self):
        return self.early_stop_checkbox.isEnabled() and self.early_stop_checkbox.isChecked()

    def add_record_controls(self, text):
        """在高级用户功能区域内追加录像开关和共用的信息标签开关。"""
        authorized = advanced_user_file_exists()
        self.record_checkbox = QCheckBox(text)
        self.record_checkbox.setEnabled(authorized)
        self.layout().addWidget(self.record_checkbox)
        self.record_label_checkbox = QCheckBox("录制视频时添加信息标签")
        self.record_label_checkbox.setChecked(self.record_add_label)
        self.record_label_checkbox.setEnabled(authorized)
        self.layout().addWidget(self.record_label_checkbox)
        return self.record_checkbox

    def collect(self):
        return {
            "early_stop": self.early_stop_checkbox.isChecked(),
            "max_run_time": int(self.Iron_blood_max_run_input.text()),
            "max_interact_time": int(self.Iron_blood_interact_time_input.text()),
            "pig_switch_2_role": self.pig_switch_2_role.isChecked(),
            "silver_wolf_enable": self.silver_wolf_enable.isChecked(),
            "silver_wolf_switch": self.silver_wolf_switch_combo.currentData(),
            "auto_attack_breakable": self.auto_attack_breakable.isChecked(),
            "record_add_label": self.record_label_checkbox.isChecked(),
        }
