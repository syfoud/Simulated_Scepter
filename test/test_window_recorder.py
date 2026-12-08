"""隔离窗口与编码依赖，验证录制停止请求、录制文件处置与写入器协作。"""

import glob
import importlib.util
import os
import sys
import time
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tool.window_recorder.recorder_writer import RecorderWriter as RealRecorderWriter

FAKE_WINDOW_RECT = (623, 5, 2565, 1141)
TEMP_PREFIX = ".recorder-test-"

# 分片 MP4 的最小可播放前缀：moov 在文件开头，之后是分片。
FTYP_BOX = b"\x00\x00\x00\x0cftypisom"
MOOV_BOX = b"\x00\x00\x00\x0cmoovmvhd"
MOOF_BOX = b"\x00\x00\x00\x0cmoofmfhd"
MDAT_BOX = b"\x00\x00\x00\x0cmdat\x00\x00\x00\x00"


class FakeRecorderWriter:
    """写入器替身：记录调用，并按需把文件写成“已写入分片”的样子。"""

    instances = []

    def __init__(self, path, width, height, fps):
        self.path = path
        self.width = width
        self.height = height
        self.fps = fps
        self.frames_written = 0
        self.frames_dropped = 0
        self.failed = False
        self.stop_calls = 0
        self.stop_ok = True
        with open(path, "wb") as file:
            file.write(FTYP_BOX)
            file.write(MOOV_BOX)
        FakeRecorderWriter.instances.append(self)

    def write(self, _frame):
        self.frames_written += 1
        with open(self.path, "ab") as file:
            file.write(MOOF_BOX)
            file.write(MDAT_BOX)

    def stop(self):
        self.stop_calls += 1
        return self.stop_ok


class FakeWgcCapture:
    """采集替身：把 frame_reader 当成窗口画面来源，记录启动与停止次数。"""

    instances = []
    # 与真实采集一致：尺寸由采集会话决定，录制器据此创建写入器
    width = 1942
    height = 1136
    frame_reader = None
    start_error = None
    # 距上一帧新画面的秒数；0 表示画面持续在更新
    frame_age = 0.0

    def __init__(self, hwnd, region, interval):
        self.hwnd = hwnd
        self.region = region
        self.interval = interval
        self.start_calls = 0
        self.stop_calls = 0
        self.read_calls = 0
        FakeWgcCapture.instances.append(self)

    def start(self):
        self.start_calls += 1
        if FakeWgcCapture.start_error is not None:
            raise FakeWgcCapture.start_error

    def read(self):
        self.read_calls += 1
        return FakeWgcCapture.frame_reader()

    def stop(self):
        self.stop_calls += 1


def load_recorder_module(stubs):
    """加载录制器模块，用替身隔离 OpenCV、截图、线程与写入器实现。"""
    stub_names = {
        "cv2": stubs["cv2"],
        "numpy": stubs["numpy"],
        "win32gui": stubs["win32gui"],
        "win32ui": Mock(),
        "route": stubs["route"],
        "tool.version": stubs["version"],
        "tool.log": stubs["logger"],
        "tool.thread": stubs["thread"],
        "tool.window_recorder.recorder_writer": stubs["writer"],
        "tool.window_recorder.wgc_capture": stubs["wgc"],
        "tool.utils.game_window": stubs["game_window"],
        "tool.window_recorder.video_remux": stubs["remux"],
    }
    # time 需要真实模块（采集节拍会调用 time.sleep），但允许替换以便观测节奏
    if "time" in stubs:
        stub_names["time"] = stubs["time"]
    saved = {name: sys.modules.get(name) for name in stub_names}

    # 这里可能新建 tool / tool.utils 两个包壳（真实运行时它们来自项目）。
    # 必须一并记录：否则空壳会留在 sys.modules 里，导致后续测试
    # import tool.action_script 之类的子模块全部失败。
    for name in ("tool", "tool.utils", "tool.window_recorder"):
        saved.setdefault(name, sys.modules.get(name))

    # 注意：saved 里存的是模块对象本身，而下面会把 __path__ 改掉——
    # 那是对同一个对象的原地修改，所以 __path__ 必须单独留底，否则恢复等于没恢复。
    missing = object()
    saved_paths = {
        name: (module, getattr(module, "__path__", missing))
        for name, module in saved.items()
        if module is not None
    }

    for name in ("tool", "tool.utils"):
        module = sys.modules.setdefault(name, types.ModuleType(name))
        module.__path__ = []
    # 这些属性是挂在真实模块对象上的，恢复 sys.modules 不足以还原，需要逐个记下原值
    attached = (
        ("tool", "log"),
        ("tool", "thread"),
        ("tool.window_recorder", "recorder_writer"),
        ("tool.window_recorder", "wgc_capture"),
        ("tool.window_recorder", "video_remux"),
        ("tool.utils", "game_window"),
    )
    previous_attrs = {}
    for module_name, attr in attached:
        module = sys.modules.get(module_name)
        if module is not None:
            previous_attrs[(module_name, attr)] = getattr(module, attr, None)

    sys.modules["tool"].log = stubs["logger"]
    sys.modules["tool"].thread = stubs["thread"]
    sys.modules["tool.window_recorder"].recorder_writer = stubs["writer"]
    sys.modules["tool.window_recorder"].wgc_capture = stubs["wgc"]
    sys.modules["tool.window_recorder"].video_remux = stubs["remux"]
    sys.modules["tool.utils"].game_window = stubs["game_window"]
    sys.modules.update(stub_names)

    try:
        path = Path(__file__).resolve().parents[1] / "tool" / "window_recorder" / "window_recorder.py"
        spec = importlib.util.spec_from_file_location("window_recorder_under_test", path)
        recorder_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(recorder_module)
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
        # 还原被原地改掉的 __path__
        for module, previous_path in saved_paths.values():
            if previous_path is missing:
                if hasattr(module, "__path__"):
                    del module.__path__
            else:
                module.__path__ = previous_path
        for (module_name, attr), previous in previous_attrs.items():
            module = sys.modules.get(module_name)
            if module is None:
                continue
            if previous is None:
                if hasattr(module, attr):
                    delattr(module, attr)
            else:
                setattr(module, attr, previous)

    return recorder_module


class WindowRecorderTests(unittest.TestCase):

    def setUp(self):
        # 录制文件写到工作区根目录：新建子目录在部分环境下不可写，测试只需唯一前缀。
        self.test_dir = Path(__file__).resolve().parents[1]
        self.output_path = str(self.test_dir)
        FakeRecorderWriter.instances = []
        FakeWgcCapture.instances = []
        FakeWgcCapture.start_error = None
        FakeWgcCapture.frame_age = 0.0

        import numpy as np

        def default_frame():
            return np.zeros((FakeWgcCapture.height, FakeWgcCapture.width, 3), dtype=np.uint8)

        FakeWgcCapture.frame_reader = default_frame

        cv2_stub = types.ModuleType("cv2")
        wgc = types.ModuleType("tool.window_recorder.wgc_capture")
        wgc.WgcCapture = FakeWgcCapture

        win32gui = types.ModuleType("win32gui")
        win32gui.FindWindow = lambda *args: 1234
        win32gui.GetWindowRect = lambda hwnd: FAKE_WINDOW_RECT
        win32gui.IsWindow = lambda hwnd: True
        win32gui.IsWindowVisible = lambda hwnd: True
        win32gui.ReleaseDC = lambda hwnd, dc: None
        win32gui.DeleteObject = lambda handle: None

        game_window = types.ModuleType("tool.utils.game_window")
        game_window.CLOUD_WINDOW_KIND = "cloud"
        game_window.LOCAL_GAME_TITLE = "崩坏：星穹铁道"
        game_window.find_game_window = lambda **kwargs: None
        game_window.get_client_screen_rect = lambda hwnd: FAKE_WINDOW_RECT
        game_window.get_window_kind = lambda hwnd: "local"
        game_window.is_usable_game_window = lambda hwnd: True
        game_window.get_game_window_state = lambda hwnd: "foreground"

        logger = types.ModuleType("tool.log")
        logger.CUS_LOGGER = Mock()

        # 录制线程替身不执行线程体，is_alive 默认返回 False，启动后即视为已结束。
        self.thread_class = Mock(
            side_effect=lambda **kwargs: Mock(is_alive=Mock(return_value=False)))

        writer = types.ModuleType("tool.window_recorder.recorder_writer")
        writer.RecorderWriter = FakeRecorderWriter

        # 转封装在后台线程里跑；测试里替换掉，只观察是否被正确调用
        self.remux_calls = []
        remux = types.ModuleType("tool.window_recorder.video_remux")
        remux.convert_in_background = lambda path, **kwargs: self.remux_calls.append(path)

        route = types.ModuleType("route")
        route.PATHS = {"video": self.output_path}

        version = types.ModuleType("tool.version")
        version.get_version = lambda: "test"

        self.stubs = {
            "cv2": cv2_stub,
            # numpy 是本项目依赖且导入无副作用，直接用真实实现，避免替身缺函数掩盖问题
            "numpy": __import__("numpy"),
            "wgc": wgc,
            "win32gui": win32gui,
            "game_window": game_window,
            "logger": logger,
            "thread": types.ModuleType("tool.thread"),
            "writer": writer,
            "remux": remux,
            "route": route,
            "version": version,
        }
        self.stubs["thread"].ThreadWithException = self.thread_class
        self.module = load_recorder_module(self.stubs)
        self.recorder = self.module.WindowRecorder(
            output_path=self.output_path,
            window_title="崩坏：星穹铁道",
            window_class_name="UnityWndClass",
        )

    def tearDown(self):
        # 录制文件由录像器按「第N次轮回-时间戳.mp4」命名并写在 output_path（工作区根目录），
        # 这里统一清理；只匹配该命名格式，不触碰其它文件。
        # 收尾单独容错：清理失败不应盖住真正导致失败的断言。
        for pattern in ("第*次轮回-*.mp4", f"{TEMP_PREFIX}*"):
            for path in glob.glob(str(self.test_dir / pattern)):
                try:
                    os.remove(path)
                except OSError:
                    pass

    @property
    def output_file(self):
        return self.recorder.output_file

    @property
    def writer(self):
        """最近一次创建出来的写入器替身。"""
        return FakeRecorderWriter.instances[-1]

    def test_idle_stop_does_not_block_next_start(self):
        # restart_recording 的写法是「停止 → 0.8s → 启动」。空闲时的停止若留下
        # 停止意图，配对的启动会被自己拒绝，此后本次运行再也不录制。
        self.recorder.stop_recording(delete_video=True)

        self.assertFalse(self.recorder.stop_event.is_set())

        self.recorder.start_recording(1)

        self.assertTrue(self.recorder.recording)
        self.assertEqual(len(FakeRecorderWriter.instances), 1)

    def test_running_stop_still_allows_paired_restart(self):
        # 会话正在运行时的停止同样不得毒化配对的下一次启动
        self.write_recording()
        self.recorder.stop_recording()

        self.recorder.start_recording(2)

        self.assertTrue(self.recorder.recording)
        self.assertEqual(len(FakeRecorderWriter.instances), 2)

    def test_stop_during_initialization_discards_writer_and_file(self):
        original = FakeRecorderWriter.__init__

        def stop_after_open(writer_self, *args):
            original(writer_self, *args)
            self.recorder.stop_event.set()

        FakeRecorderWriter.__init__ = stop_after_open
        self.addCleanup(setattr, FakeRecorderWriter, "__init__", original)

        self.recorder.start_recording(2)

        self.assertFalse(self.recorder.recording)
        self.assertIsNone(self.recorder.out)
        self.assertEqual(self.writer.stop_calls, 1)
        self.assertFalse(os.path.exists(self.output_file))

    def test_remote_session_is_reported_when_recording_starts(self):
        # 远程桌面下图形捕获明显更慢，且常驻采集会让远程端持续合成而变卡，开录时要提示一次。
        original = self.module.is_remote_session
        self.module.is_remote_session = lambda: True
        self.addCleanup(setattr, self.module, "is_remote_session", original)

        self.recorder.start_recording(1)

        self.module.CUS_LOGGER.warning.assert_any_call(
            "当前处于远程桌面会话：画面采集更慢，录像期间远程桌面会明显变卡")

    def test_stop_removes_recording_when_requested(self):
        self.recorder.stop_event.clear()
        self.write_recording()
        self.recorder.recording = True

        self.recorder.stop_recording(delete_video=True)

        self.assertFalse(os.path.exists(self.output_file))

    def test_stop_removes_recording_when_write_failed(self):
        # 写入线程已失败（例如编码器不可用），文件里没有可用内容，保留只会留下空文件。
        self.write_recording()
        self.writer.failed = True

        self.recorder.stop_recording()

        self.assertFalse(os.path.exists(self.output_file))

    def test_stop_keeps_partial_recording_when_writer_hangs(self):
        # 写入线程未能结束，但已写入的分片是完整可播的，不能删掉它。
        self.write_recording()
        self.writer.stop_ok = False

        self.recorder.stop_recording()

        self.assertTrue(os.path.exists(self.output_file))

    def test_stop_keeps_recording_and_updates_filename(self):
        self.write_recording()

        self.recorder.stop_recording(battle_count=2)

        self.assertTrue(os.path.exists(self.output_file))
        self.assertIn("2战-", self.output_file)

    def test_stopping_thread_leaves_recording_untouched_and_continues(self):
        # 录制线程卡在无法中断的调用里时，不能强行终止它，也不能去删或重命名一个
        # 仍在写入的文件；本次录制按失败处理，任务本身继续运行。
        self.write_recording(thread_alive=True)

        self.recorder.stop_recording(delete_video=True, battle_count=2)

        self.recorder.recording_thread.join.assert_called_once_with(timeout=3.0)
        self.assertTrue(os.path.exists(self.output_file))
        self.assertNotIn("2战-", self.output_file)

    def test_thread_not_stopped_blocks_further_recording(self):
        # 线程仍在运行时不得启动新会话：启动前会清除停止意图，此时唯一能拦住它的是
        # 「线程仍存活」这一条；否则旧线程退出会释放新会话的写入器。
        self.write_recording(thread_alive=True)
        self.recorder.stop_recording()

        self.recorder.start_recording(9)

        self.assertFalse(self.recorder.recording)
        self.assertEqual(len(FakeRecorderWriter.instances), 1)
        # 没有为第 9 次创建新的录制文件
        self.assertNotIn("第9次轮回", self.recorder.output_file)

    def test_recording_uses_writer_with_capture_size(self):
        self.recorder.start_recording(3)
        writer = self.writer

        # 尺寸由采集会话决定（替身 1942x1136，宽高均为偶数）
        self.assertEqual((writer.width, writer.height), (1942, 1136))
        self.assertEqual(writer.fps, self.recorder.fps)
        self.assertEqual(writer.path, self.output_file)

    def test_start_recording_aborts_when_capture_fails(self):
        # 采集会话起不来（窗口最小化/已关闭）时必须快速失败：不留写入器、不留空文件
        FakeWgcCapture.start_error = ValueError("等待窗口画面超时（5 秒）")

        with self.assertRaises(ValueError):
            self.recorder.start_recording(1)

        self.assertFalse(self.recorder.recording)
        self.assertIsNone(self.recorder.out)
        # 写入器还没创建，失败路径只须回收采集会话
        self.assertEqual(FakeRecorderWriter.instances, [])
        self.assertEqual(FakeWgcCapture.instances[-1].stop_calls, 1)
        self.assertFalse(os.path.exists(self.output_file))

    def test_capture_window_background_releases_borrowed_window_dc(self):
        # GetWindowDC 借来的窗口 DC 只能 ReleaseDC；对它 DeleteDC 是错的，窗口
        # 在采集途中关闭时还会稳定抛出“DeleteDC failed”。
        win32gui = self.stubs["win32gui"]
        win32gui.GetWindowDC = Mock(return_value=4321)
        win32gui.ReleaseDC = Mock(return_value=1)
        mfc_dc = Mock()
        self.module.win32ui.CreateDCFromHandle = Mock(return_value=mfc_dc)
        self.module.windll = types.SimpleNamespace(
            user32=types.SimpleNamespace(PrintWindow=lambda *args: 0))

        self.recorder.capture_window_background(1234)

        mfc_dc.DeleteDC.assert_not_called()
        win32gui.ReleaseDC.assert_called_once_with(1234, 4321)

    def test_info_label_text_reports_runtime_state(self):
        class FakeInstance:
            count = 7
            state = "battle"
            now_map = 2
            default_json_path = r"C:\actions\insect.json"

        FakeInstance.__module__ = "core.iron_blood.engine"
        recorder = self.module.WindowRecorder(simul_instance=FakeInstance())

        text = recorder._label_text()

        self.assertIn("Simulated Scepter, version: vtest", text)
        self.assertIn("runtime_env: Source", text)
        self.assertIn("count: 7", text)
        self.assertIn("kernel: iron_blood", text)
        self.assertIn("script: insect.json", text)
        self.assertIn("state: battle", text)

    def test_info_label_draws_two_lines_on_frame(self):
        import cv2 as real_cv2
        import numpy as np

        class FakeInstance:
            count = 1
            state = "ui"
            now_map = None
            default_json_path = r"C:\actions\insect.json"

        recorder = self.module.WindowRecorder(simul_instance=FakeInstance())
        self.module.cv2 = real_cv2
        self.addCleanup(setattr, self.module, "cv2", self.stubs["cv2"])
        frame = np.zeros((240, 640, 3), dtype=np.uint8)

        height = recorder._draw_label(frame)

        self.assertGreater(height, 0)
        self.assertGreater(int(frame.sum()), 0)

    def test_minimized_window_pauses_frame_writes(self):
        # 最小化时 WGC 不送帧，主程序会等待；录像应暂停写入，而不是每拍报错或补帧
        self.recorder.start_recording(1)
        capture = FakeWgcCapture.instances[-1]
        calls = []

        def state(_hwnd):
            calls.append(True)
            if len(calls) >= 3:
                self.recorder.stop_event.set()
            return "minimized"

        self.module.get_game_window_state = state

        self.recorder._record_window()

        self.assertEqual(capture.read_calls, 0)
        self.assertEqual(self.writer.frames_written, 0)
        self.module.CUS_LOGGER.info.assert_any_call(
            "游戏窗口已最小化，录像暂停写入画面，等待恢复")

    def test_probe_window_change_detects_motion(self):
        import numpy as np

        self.recorder.capture = types.SimpleNamespace(frame_age=6.0)
        first = np.zeros((10, 10, 3), np.uint8)
        second = np.full((10, 10, 3), 200, np.uint8)
        self.recorder.capture_window_background = Mock(side_effect=[first, second])
        self.module.cv2 = types.SimpleNamespace(
            COLOR_BGR2GRAY=0,
            cvtColor=lambda image, _code: image.mean(axis=2).astype(np.uint8),
            resize=lambda image, size: np.resize(image, (size[1], size[0])),
        )

        with patch.object(self.module.time, "sleep"):
            self.assertTrue(self.recorder._probe_window_change())

    def test_probe_window_change_reports_static_when_frames_match(self):
        import numpy as np

        self.recorder.capture = types.SimpleNamespace(frame_age=6.0)
        frame = np.full((10, 10, 3), 100, np.uint8)
        self.recorder.capture_window_background = Mock(
            side_effect=[frame, frame.copy()])
        self.module.cv2 = types.SimpleNamespace(
            COLOR_BGR2GRAY=0,
            cvtColor=lambda image, _code: image.mean(axis=2).astype(np.uint8),
            resize=lambda image, size: np.resize(image, (size[1], size[0])),
        )

        with patch.object(self.module.time, "sleep"):
            self.assertFalse(self.recorder._probe_window_change())

    def test_stalled_capture_probe_warns_once(self):
        # 连续 5 秒没有新画面、但 PrintWindow 证明画面仍在变化：只告警一次并退避
        fake_time = types.ModuleType("time")
        clock = [100.0]
        ticks = [0]
        recorder_ref = []
        fake_time.monotonic = lambda: clock[0]

        def sleep(seconds):
            clock[0] += seconds
            ticks[0] += 1
            if ticks[0] >= 4 and recorder_ref:
                recorder_ref[0].stop_event.set()

        fake_time.sleep = sleep
        self.stubs["time"] = fake_time
        module = load_recorder_module(self.stubs)
        recorder = module.WindowRecorder(
            output_path=self.output_path,
            window_title="崩坏：星穹铁道",
            window_class_name="UnityWndClass",
        )
        recorder_ref.append(recorder)
        module.get_game_window_state = lambda hwnd: "foreground"
        FakeWgcCapture.frame_age = 6.0
        detector = Mock(return_value=True)
        recorder._probe_window_change = detector

        recorder.start_recording(1)
        recorder.stop_event.clear()
        recorder._record_window()

        self.assertEqual(detector.call_count, 1)
        module.CUS_LOGGER.warning.assert_any_call(
            "连续 6.0 秒没有新画面，但 PrintWindow 显示游戏画面仍在变化，"
            "WGC 捕获可能已停滞（窗口状态: foreground）")

    def test_stop_releases_capture_even_when_thread_stuck(self):
        # 录制线程卡在取帧里时，停止流程仍须释放采集会话，否则窗口被一直占用
        self.write_recording(thread_alive=True)

        self.recorder.stop_recording()

        self.assertEqual(FakeWgcCapture.instances[-1].stop_calls, 1)
        self.assertIsNone(self.recorder.capture)

    def test_recording_loop_produces_playable_fragmented_mp4(self):
        """用真实写入器跑一遍采集循环，确认整条链路产出可播放的分片 MP4。"""
        import av
        import numpy as np

        # 本用例用真实写入器，其余依赖仍用替身
        self.stubs["writer"].RecorderWriter = RealRecorderWriter

        # 同步执行线程体，让采集循环在测试线程里真实运行
        inline_thread = type("InlineThread", (), {
            "__init__": lambda self, target, **kwargs: setattr(self, "target", target),
            "start": lambda self: self.target(),
            "is_alive": lambda self: False,
            "join": lambda self, timeout=None: None,
        })
        self.stubs["thread"].ThreadWithException = inline_thread
        module = load_recorder_module(self.stubs)

        recorder = module.WindowRecorder(
            output_path=self.output_path,
            window_title="崩坏：星穹铁道",
            window_class_name="UnityWndClass",
            fps=30,
        )

        captured = []

        def read_frame():
            captured.append(True)
            # 取到若干帧后请求停止，让采集循环自行退出
            if len(captured) >= 12:
                recorder.stop_event.set()
            pixels = np.zeros((FakeWgcCapture.height, FakeWgcCapture.width, 3), dtype=np.uint8)
            pixels[:] = (len(captured) * 7) % 256
            return pixels

        FakeWgcCapture.frame_reader = read_frame
        recorder.start_recording(5)

        # 采集循环在测试线程里同步跑完；这里显式走一次停止流程，让写入器收尾
        self.assertGreater(len(captured), 0, "采集循环没有取到任何帧")
        recorder.stop_recording()

        path = recorder.output_file
        self.assertTrue(os.path.exists(path), f"录制文件未生成: {path}")
        self.assertGreater(os.path.getsize(path), 0)

        # moov 必须在前部（崩溃后可播的前提）
        with open(path, "rb") as file:
            self.assertIn(b"moov", file.read(4096))

        # 文件能被真实解码出画面
        with av.open(path) as container:
            frames = sum(1 for _ in container.decode(video=0))
        self.assertGreater(frames, 0)

    def test_capture_cadence_and_timeline_produce_fast_motion(self):
        """采集按固定间隔取帧，成片时间轴按同一间隔计时。

        一个捕获帧就是成片的一帧；采集间隔 0.1 秒、成片 30fps 时，真实 3 秒的
        采集内容只占成片 1 秒，即 3 倍速。
        """
        import av
        import numpy as np

        self.stubs["writer"].RecorderWriter = RealRecorderWriter

        inline_thread = type("InlineThread", (), {
            "__init__": lambda self, target, **kwargs: setattr(self, "target", target),
            "start": lambda self: self.target(),
            "is_alive": lambda self: False,
            "join": lambda self, timeout=None: None,
        })
        self.stubs["thread"].ThreadWithException = inline_thread

        intervals = []
        clock = [time.monotonic()]

        # 虚拟时钟：既记录节拍，又让循环按节拍推进而不用真的等待
        fake_time = types.ModuleType("time")
        fake_time.monotonic = lambda: clock[0]

        def sleep(seconds):
            intervals.append(seconds)
            clock[0] += seconds

        fake_time.sleep = sleep
        self.stubs["time"] = fake_time
        module = load_recorder_module(self.stubs)

        fps = 30.0
        recorder = module.WindowRecorder(
            output_path=self.output_path,
            window_title="崩坏：星穹铁道",
            window_class_name="UnityWndClass",
            fps=fps,
        )
        captured = []

        def read_frame():
            captured.append(True)
            if len(captured) >= 30:
                recorder.stop_event.set()
            stride = 4
            pixels = np.zeros((FakeWgcCapture.height, FakeWgcCapture.width, 3), dtype=np.uint8)
            # 逐帧平移，避免相邻帧完全相同而影响关键帧判断
            pixels[:, (len(captured) * stride) % pixels.shape[1]:, :] = 200
            return pixels

        FakeWgcCapture.frame_reader = read_frame
        recorder.start_recording(1)
        # 显式停止，确保写入器收尾并把帧全部写出
        recorder.stop_recording()

        # 1) 采集节拍固定 0.1 秒（成片按 fps 播放，30fps 时即 3 倍速），
        #    且按绝对时刻对齐，不随单帧处理耗时累积漂移。
        self.assertTrue(intervals, "采集循环没有执行节拍控制")
        for value in intervals:
            self.assertAlmostEqual(value, 0.1, places=6)

        # 2) 时间轴：捕获帧按 fps 逐帧播放，所以成片时长 = 帧数 / fps。
        #    采集间隔 0.1 秒、成片 30fps 时，这正好是 3 倍速（3 秒采集 → 1 秒成片）。
        path = recorder.output_file
        with av.open(path) as container:
            decoded = [frame for frame in container.decode(video=0)]
            # container.duration 以 av.time_base（微秒）为单位
            duration = container.duration / av.time_base

        self.assertGreater(len(decoded), 10)
        self.assertLessEqual(len(decoded), len(captured))
        self.assertAlmostEqual(duration, len(decoded) / fps, places=2)

    def test_stop_converts_recording_for_seeking(self):
        # 分片 MP4 无法被部分播放器拖动进度条；停止后应在后台转封装成标准 MP4，
        # 且使用重命名后的最终文件名。
        self.write_recording()

        self.recorder.stop_recording(battle_count=2)

        self.assertEqual(self.remux_calls, [self.output_file])
        self.assertIn("2战-", self.output_file)

    def test_no_conversion_when_recording_deleted(self):
        self.write_recording()

        self.recorder.stop_recording(delete_video=True)

        self.assertEqual(self.remux_calls, [])

    def test_no_conversion_when_writer_failed(self):
        self.write_recording()
        self.writer.failed = True

        self.recorder.stop_recording()

        self.assertEqual(self.remux_calls, [])

    def test_no_conversion_when_recording_thread_stuck(self):
        # 线程未退出时文件仍在写入，绝不能交给转封装去动
        self.write_recording(thread_alive=True)

        self.recorder.stop_recording()

        self.assertEqual(self.remux_calls, [])

    def test_recording_stops_when_owning_task_ends(self):
        """任务结束（正常退出或异常终止）时，录制必须跟着停止。

        否则录制线程会作为孤儿一直写盘，表现为「任务早就停了，录像文件却一直在长大」。
        """
        import av
        import numpy as np

        self.stubs["writer"].RecorderWriter = RealRecorderWriter

        inline_thread = type("InlineThread", (), {
            "__init__": lambda self, target, **kwargs: setattr(self, "target", target),
            "start": lambda self: self.target(),
            "is_alive": lambda self: False,
            "join": lambda self, timeout=None: None,
        })
        self.stubs["thread"].ThreadWithException = inline_thread
        module = load_recorder_module(self.stubs)

        recorder = module.WindowRecorder(
            output_path=self.output_path,
            window_title="崩坏：星穹铁道",
            window_class_name="UnityWndClass",
            fps=30,
        )
        # 任务从一开始是活的，取到 6 帧后结束
        alive = {"value": True}
        task_thread = types.SimpleNamespace(is_alive=lambda: alive["value"])
        reads = []

        def read_frame():
            reads.append(True)
            if len(reads) >= 6:
                alive["value"] = False
            return np.zeros((FakeWgcCapture.height, FakeWgcCapture.width, 3), dtype=np.uint8)

        FakeWgcCapture.frame_reader = read_frame
        recorder.task_owner = task_thread

        recorder.start_recording(1)
        recorder.stop_recording()

        # 任务结束后只允许再多取一帧（死亡与检查之间的那一帧）
        self.assertLessEqual(len(reads), 7, f"任务结束后仍在继续取帧: {len(reads)} 次")
        self.assertFalse(recorder.recording)
        self.assertTrue(os.path.exists(recorder.output_file))
        with av.open(recorder.output_file) as container:
            self.assertGreater(sum(1 for _ in container.decode(video=0)), 0)

    def test_stuck_thread_still_releases_writer(self):
        """线程卡住时也必须释放写入器——那是唯一能止住文件增长的动作。"""
        self.write_recording(thread_alive=True)
        self.assertIsNotNone(self.recorder.out)

        self.recorder.stop_recording()

        # 不再持有写入器，也不去处置仍在写入的文件
        self.assertIsNone(self.recorder.out)
        self.assertEqual(self.writer.stop_calls, 1)
        self.assertTrue(os.path.exists(self.output_file))
        self.assertEqual(self.remux_calls, [])

    def write_recording(self, thread_alive=False):
        """造出一次已开始的录制：创建写入器、写一帧，并固定录制线程的存活状态。

        不直接置 recording：那会让 stop_recording 跳过线程等待，留下一个仍显示存活的
        线程，与真实停止流程不一致。
        """
        self.recorder.stop_event.clear()
        self.recorder.start_recording(1)
        self.writer.write(None)
        self.recorder.recording_thread.is_alive.return_value = thread_alive
