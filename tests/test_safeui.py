"""Crash-safety around the Tk event loop (safeui.py)."""
import unittest
from unittest import mock

from screenshare import safeui


class _FakeRoot:
    def __init__(self, on_mainloop=None):
        self._on_mainloop = on_mainloop
        self.report_callback_exception = None
        self.destroyed = 0

    def mainloop(self):
        if self._on_mainloop:
            self._on_mainloop()

    def destroy(self):
        self.destroyed += 1


class SafeRunGui(unittest.TestCase):
    def test_build_failure_is_reported_not_swallowed(self):
        root = _FakeRoot()

        def build(_root):
            raise RuntimeError("bad widget")

        with mock.patch.object(safeui.traceback, "print_exc"):
            code = safeui.run_gui(build, make_root=lambda: root)
        self.assertEqual(code, 1)
        self.assertEqual(root.destroyed, 1)          # half-built root is torn down

    def test_normal_close_returns_zero(self):
        root = _FakeRoot()
        code = safeui.run_gui(lambda r: None, make_root=lambda: root)
        self.assertEqual(code, 0)
        self.assertEqual(root.destroyed, 1)

    def test_callback_exception_is_reported(self):
        root = _FakeRoot()
        safeui.install_report_callback_exception(root)
        self.assertTrue(callable(root.report_callback_exception))
        with mock.patch.object(safeui.logger, "error") as err:
            root.report_callback_exception(ValueError, ValueError("x"), None)
        err.assert_called_once()


if __name__ == "__main__":
    unittest.main()
