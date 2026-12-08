"""界面缩放系数：配置读取校验与启动时的实际倍率。"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from route import PATHS  # noqa: E402
from tool.gui.ui_scale import load_ui_scale  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# 子进程里先写入只含 ui_scale 的用户配置，再导入入口模块触发 QApplication 创建。
PROBE = """
import json
import os
import sys

sys.path.insert(0, {root!r})
import route

scratch = {scratch!r}
route.PATHS["user"] = scratch
os.makedirs(scratch, exist_ok=True)
with open(os.path.join(scratch, "gui_settings.json"), "w", encoding="utf-8") as file:
    json.dump({{"ui_scale": {scale}}}, file)

import new_gui  # 导入即创建启用高 DPI 与用户倍率的 QApplication
from PyQt5.QtWidgets import QApplication

print("DPR", QApplication.instance().primaryScreen().devicePixelRatio())
print("SCALE_ENV", os.environ["QT_SCALE_FACTOR"])
"""


class UiScaleValueTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.user = folder.name
        self.enterContext(patch.dict(PATHS, {"user": self.user}))
        self.path = Path(self.user) / "gui_settings.json"

    def read(self, value):
        self.path.write_text(json.dumps({"ui_scale": value}), encoding="utf-8")
        return load_ui_scale()

    def test_missing_or_invalid_value_falls_back_to_one(self):
        self.assertFalse(self.path.exists())
        self.assertEqual(load_ui_scale(), 1.0)
        for value in ("bad", None, float("nan"), float("inf")):
            with self.subTest(value=value):
                self.assertEqual(self.read(value), 1.0)

    def test_valid_value_is_kept(self):
        self.assertEqual(self.read(1.25), 1.25)
        self.assertEqual(self.read("0.9"), 0.9)

    def test_out_of_range_value_is_clamped(self):
        self.assertEqual(self.read(0.3), 0.5)
        self.assertEqual(self.read(3.0), 2.0)

    def test_settings_read_failure_falls_back_to_one(self):
        with patch("tool.gui.ui_scale._read_config", side_effect=OSError("无法读取")):
            self.assertEqual(load_ui_scale(), 1.0)


class UiScaleStartupTests(unittest.TestCase):

    def test_user_scale_multiplies_system_scale(self):
        """系统 200% 配 1.25 倍，窗口应按 250% 缩放。"""
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
                       QT_SCREEN_SCALE_FACTORS="2", SIMS_TEST_LOG_PREFIX="test_")
            env.pop("QT_SCALE_FACTOR", None)
            completed = subprocess.run(
                [sys.executable, "-c", PROBE.format(root=str(ROOT), scratch=folder, scale=1.25)],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        values = {}
        for line in completed.stdout.splitlines():
            key, _, value = line.partition(" ")
            values[key] = value
        self.assertEqual(values["SCALE_ENV"], "1.25")
        self.assertAlmostEqual(float(values["DPR"]), 2.5, delta=0.01)


if __name__ == "__main__":
    unittest.main()
