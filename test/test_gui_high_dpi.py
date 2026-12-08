"""验证高 DPI 下界面整体按系统缩放放大，逻辑布局仍能完整显示。

界面布局与字号都按逻辑像素设计，开启 Qt 高 DPI 缩放后，窗口、控件和文字会一起
乘以缩放系数（Windows 200% 时全部放大 2 倍）；逻辑像素里的栏宽仍是 264，字号仍
是 13px。检查放在全新进程里用 QT_SCREEN_SCALE_FACTORS=2 模拟 200% 缩放，确认缩放
确实生效、逻辑布局未被放大后的字体撑破，空间不足时侧栏还能水平滚动。
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PyQt5.QtCore import Qt

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]

# 子进程里先把日志与图片目录改到临时位置，再导入 new_gui 并加载真实 UI.ui 量尺寸。
PROBE = """
import json
import os

import route

scratch = {scratch!r}
route.PATHS["logs"] = os.path.join(scratch, "logs")
images = os.path.join(scratch, "imgs")
os.makedirs(images, exist_ok=True)
route.PATHS["image"] = images
# 隔离真实用户配置：界面缩放系数固定为 1.0，避免本机设置改变测试期望的 DPR。
user = os.path.join(scratch, "user")
os.makedirs(user, exist_ok=True)
route.PATHS["user"] = user
with open(os.path.join(user, "gui_settings.json"), "w", encoding="utf-8") as file:
    json.dump({{"ui_scale": 1.0}}, file)

import new_gui  # 导入入口模块并初始化界面资源

from PyQt5 import uic
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMainWindow

from tool.gui.appearance import apply_appearance

app = QApplication.instance()
apply_appearance("dark")
window = QMainWindow()
uic.loadUi(os.path.join(route.PATHS["ui"], "UI.ui"), window)
window.resize(1240, 760)
window.show()
app.processEvents()

print("HIGH_DPI_ATTRIBUTE", app.testAttribute(Qt.AA_EnableHighDpiScaling))
print("ROUNDING_POLICY", int(app.highDpiScaleFactorRoundingPolicy()))
print("SCREEN_DPR", app.primaryScreen().devicePixelRatio())
print("FONT_PIXEL_SIZE", app.font().pixelSize())
print("HEADING_WIDTH", window.Label_BaseConfig.sizeHint().width())
print("SIDE_WIDTH", window.side_panel.width())
print("SIDE_MIN_WIDTH", window.sidebar_contents.minimumSizeHint().width())
print("RESOURCE_MIN_WIDTH", window.resource_panel.minimumSizeHint().width())
print("WINDOW_WIDTH", window.width())
print("WINDOW_DPR", window.devicePixelRatioF())
print("GRAB_WIDTH", window.grab().width())
scroll = window.control_scroll
print("HSCROLL_AS_NEEDED", scroll.horizontalScrollBarPolicy() == Qt.ScrollBarAsNeeded)

# 模拟字号放大后内容超宽：应能水平滚动，而不是把右侧文字直接裁掉。
scroll.widget().setMinimumWidth(600)
app.processEvents()
print("HSCROLL_VISIBLE", scroll.horizontalScrollBar().isVisible())
window.close()
"""


class HighDpiLayoutTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "probe.txt"
            env = dict(
                os.environ,
                QT_QPA_PLATFORM="offscreen",
                QT_SCREEN_SCALE_FACTORS="2",
                SIMS_TEST_LOG_PREFIX="test_",
            )
            with output.open("w", encoding="utf-8") as sink:
                cls.completed = subprocess.run(
                    [sys.executable, "-c", PROBE.format(scratch=folder)],
                    cwd=ROOT,
                    env=env,
                    stdout=sink,
                    stderr=subprocess.STDOUT,
                    timeout=180,
                )
            text = output.read_text(encoding="utf-8", errors="replace")
        cls.values = {}
        for line in text.splitlines():
            key, _, value = line.partition(" ")
            if value in ("True", "False"):
                cls.values[key] = value == "True"
                continue
            try:
                cls.values[key] = float(value)
            except ValueError:
                continue
        cls.output = text

    def value(self, key):
        self.assertEqual(self.completed.returncode, 0, self.output)
        self.assertIn(key, self.values, self.output)
        return self.values[key]

    def test_high_dpi_scaling_is_enabled_before_application_creation(self):
        """必须启用 Qt 高 DPI 缩放，否则 Windows 150%/200% 下界面文字会过小。"""
        self.assertTrue(self.value("HIGH_DPI_ATTRIBUTE"))
        self.assertEqual(self.value("ROUNDING_POLICY"),
                         int(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough))
        self.assertAlmostEqual(self.value("SCREEN_DPR"), 2.0, delta=0.01)
        self.assertAlmostEqual(self.value("WINDOW_DPR"), 2.0, delta=0.01)

    def test_window_paints_at_scaled_physical_size(self):
        """逻辑宽度不变，抓取结果按缩放系数放大，证明整个界面真的跟系统缩放。"""
        self.assertAlmostEqual(self.value("WINDOW_WIDTH"), 1240, delta=1)
        self.assertGreaterEqual(self.value("GRAB_WIDTH"), self.value("WINDOW_WIDTH") * 1.9)

    def test_font_stays_pixel_based_in_logical_coordinates(self):
        """字号仍是 13px 逻辑像素，物理尺寸由缩放系数放大，不再出现 2 倍错配。"""
        self.assertGreater(self.value("FONT_PIXEL_SIZE"), 0)
        self.assertLessEqual(self.value("HEADING_WIDTH"), 100)

    def test_side_panels_fit_fixed_width_on_high_dpi(self):
        """逻辑栏宽仍是 264，放大后的字体不会撑破两栏内容。"""
        self.assertLessEqual(self.value("SIDE_MIN_WIDTH"), self.value("SIDE_WIDTH"))
        self.assertLessEqual(self.value("RESOURCE_MIN_WIDTH"), self.value("SIDE_WIDTH"))

    def test_sidebar_allows_horizontal_scroll_when_content_overflows(self):
        """侧栏内容超宽时应出现水平滚动条，而不是把右侧文字直接裁掉。"""
        self.assertTrue(self.value("HSCROLL_AS_NEEDED"))
        self.assertTrue(self.value("HSCROLL_VISIBLE"))
