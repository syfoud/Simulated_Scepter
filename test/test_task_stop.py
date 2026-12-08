"""每个任务独立的停止请求：token 隔离与内核构造期停止。"""

import threading
import unittest
from unittest.mock import Mock, patch

from core.common import runtime
from tool.stop import StopToken, install, stop_requested


class StopTokenTests(unittest.TestCase):

    def test_token_belongs_to_the_thread_that_installed_it(self):
        token = StopToken()
        seen = []

        def worker():
            install(token)
            seen.append(stop_requested())
            token.request()
            seen.append(stop_requested())

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, [False, True])
        # 主线程没有绑定 token，任务线程的请求不会外溢。
        self.assertFalse(stop_requested())

    def test_start_does_not_run_after_token_is_requested(self):
        engine = runtime.RouteKernel.__new__(runtime.RouteKernel)
        engine._stop = False
        engine.route = Mock()
        token = StopToken()
        token.request()
        install(token)
        self.addCleanup(install, None)
        engine.start()
        engine.route.assert_not_called()
        self.assertTrue(engine._stop)


class ConstructionStopTests(unittest.TestCase):

    def test_requested_token_stops_window_wait_before_capture_is_created(self):
        token = StopToken()
        token.request()
        created = []

        def worker():
            install(token)
            with patch.object(runtime, "load_settings", return_value={}), \
                    patch.object(runtime, "get_global_my_ts", return_value=Mock()), \
                    patch.object(runtime, "set_forground"), \
                    patch.object(runtime, "get_foreground_game_window", return_value=None):
                created.append(runtime.ScriptKernel())

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        engine = created[0]
        self.assertTrue(engine._stop)
        self.assertIsNone(engine.sct)


if __name__ == "__main__":
    unittest.main()
