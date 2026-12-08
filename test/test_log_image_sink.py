"""日志图片出口：没有界面时静默忽略，注册后原样转发。"""

import unittest
from unittest.mock import Mock

from tool import log


class LogImageSinkTests(unittest.TestCase):

    def setUp(self):
        self.addCleanup(log.set_image_sink, None)

    def test_print_image_is_noop_without_sink(self):
        log.set_image_sink(None)
        log.print_image(object())
        self.assertIsNone(log.image_sink())

    def test_print_image_forwards_the_same_object_to_registered_sink(self):
        sink = Mock()
        log.set_image_sink(sink)
        image = object()
        log.print_image(image)
        sink.emit.assert_called_once_with(image)
        self.assertIs(log.image_sink(), sink)


if __name__ == "__main__":
    unittest.main()
