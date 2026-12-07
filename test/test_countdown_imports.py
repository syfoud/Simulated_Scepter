"""倒计时四模块的依赖方向与无环回归测试。"""

import ast
import unittest
from pathlib import Path

MODULE_DIR = Path(__file__).parents[1] / "core" / "finger_snap"
MODULES = ("countdown_model", "countdown_native", "countdown_dp", "countdown_evaluator")


def internal_imports(module):
    """返回模块在任意嵌套层级导入的 ``core.finger_snap`` 子模块名。"""
    source = (MODULE_DIR / f"{module}.py").read_text(encoding="utf-8")
    graph = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == "core.finger_snap":
            graph.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            prefix = "core.finger_snap."
            if node.module.startswith(prefix):
                graph.add(node.module[len(prefix):])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                prefix = "core.finger_snap."
                if alias.name.startswith(prefix):
                    graph.add(alias.name[len(prefix):])
    return graph


def has_cycle(graph):
    """按 DFS 检查有向图是否存在环。"""
    visiting, finished = set(), set()

    def visit(node):
        if node in visiting:
            return True
        if node in finished:
            return False
        visiting.add(node)
        for target in graph[node]:
            if target in graph and visit(target):
                return True
        visiting.remove(node)
        finished.add(node)
        return False

    return any(visit(node) for node in graph)


class CountdownImportTests(unittest.TestCase):

    def test_dependency_direction_is_single_way(self):
        graph = {module: internal_imports(module) for module in MODULES}
        self.assertEqual(set(), graph["countdown_model"])
        self.assertEqual({"countdown_model"}, graph["countdown_native"])
        self.assertEqual({"countdown_model"}, graph["countdown_dp"])
        self.assertEqual(
            {"countdown_model", "countdown_native", "countdown_dp"},
            graph["countdown_evaluator"])

    def test_four_modules_have_no_import_cycle(self):
        graph = {module: internal_imports(module) for module in MODULES}
        self.assertFalse(has_cycle(graph), graph)
