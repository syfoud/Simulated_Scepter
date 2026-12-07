"""验证 tool 层日志自动补充 core 调用位置，以及队列上下文。"""

import io
import logging
import unittest
from pathlib import Path

from route import PATHS
from tool.log import CusLogFormatter, ToolCallerFilter, caller_context


class ToolCallerFilterTests(unittest.TestCase):
    FORMAT = "%(levelname)s [%(relpath)s:%(lineno)d] %(message)s%(caller_suffix)s"

    def setUp(self):
        self.stream = io.StringIO()
        self.logger = logging.getLogger(f"tool-caller-test-{id(self)}")
        self.logger.handlers.clear()
        self.logger.filters.clear()
        self.logger.propagate = False
        self.logger.setLevel(logging.DEBUG)
        self.logger.addFilter(ToolCallerFilter())
        handler = logging.StreamHandler(self.stream)
        handler.setFormatter(CusLogFormatter(self.FORMAT))
        self.logger.addHandler(handler)
        self.tool_path = Path(__file__).resolve().parents[1] / "tool" / "utils" / "fake_tool.py"
        self.core_path = Path(PATHS["core"]) / "any_fate" / "fake_engine.py"

    def make_tool(self, source):
        namespace = {"logger": self.logger, "caller_context": caller_context}
        exec(compile(source, str(self.tool_path), "exec"), namespace)
        return namespace

    def call_from_core(self, function):
        namespace = {"tool_fn": function}
        exec(compile("def kernel_site():\n    tool_fn()\n", str(self.core_path), "exec"),
             namespace)
        namespace["kernel_site"]()

    def test_tool_warning_appends_core_caller(self):
        """同步 warning 沿调用栈找到最近的 core 帧。"""
        tool = self.make_tool("def tool_fn():\n    logger.warning('工具告警')\n")
        self.call_from_core(tool["tool_fn"])
        output = self.stream.getvalue()
        self.assertIn("[tool/utils/fake_tool.py:2]", output)
        self.assertIn("调用者[core/any_fate/fake_engine.py:2]", output)

    def test_non_tool_warning_is_unchanged(self):
        """非 tool 层日志不补充调用位置，避免业务日志变样。"""
        self.logger.warning("业务告警")
        self.assertNotIn("调用者", self.stream.getvalue())

    def test_tool_warning_without_core_has_no_caller(self):
        """tool 告警由根入口触发时没有 core 帧，不硬塞错误位置。"""
        tool = self.make_tool("def tool_fn():\n    logger.warning('工具告警')\n")
        namespace = {"tool_fn": tool["tool_fn"]}
        exec(compile("def gui_site():\n    tool_fn()\n",
                     str(Path(PATHS["root"]) / "new_gui.py"), "exec"), namespace)
        namespace["gui_site"]()
        self.assertNotIn("调用者", self.stream.getvalue())

    def test_caller_context_supplies_worker_caller(self):
        """worker 线程里没有 core 栈时，由 caller_context 提供入队位置。"""
        tool = self.make_tool(
            "def tool_fn():\n"
            "    with caller_context('core/any_fate/engine.py:42'):\n"
            "        logger.debug('队列执行')\n")
        tool["tool_fn"]()
        output = self.stream.getvalue()
        self.assertIn("[tool/utils/fake_tool.py:3]", output)
        self.assertIn("调用者[core/any_fate/engine.py:42]", output)


if __name__ == "__main__":
    unittest.main()
