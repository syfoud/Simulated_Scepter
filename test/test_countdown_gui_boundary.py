"""倒计时纯后端边界回归测试；不启动 GUI，也不导入 scripts/manual。"""

import inspect
import unittest

import core.finger_snap.countdown_dp as dp
import core.finger_snap.countdown_evaluator as backend
import core.finger_snap.countdown_model as model


class CountdownBackendBoundaryTests(unittest.TestCase):

    def test_dp_implementation_is_separate_from_mc_backend(self):
        self.assertNotIn("class ExactCountdownDP", inspect.getsource(backend))
        self.assertNotIn("class MonteCarloController", inspect.getsource(dp))
        self.assertNotIn("MonteCarloController", inspect.getsource(dp))

    def test_backend_keeps_heavy_dependencies_out_of_startup(self):
        source = inspect.getsource(backend) + inspect.getsource(model)
        self.assertNotIn("PyQt", source)
        self.assertNotRegex(source, r"(?m)^\s*(?:from|import)\s+cv2")


if __name__ == "__main__":
    unittest.main()
