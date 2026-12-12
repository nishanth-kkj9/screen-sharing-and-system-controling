"""v7 audit regressions: the Viewer frame loop survives one bad frame, and the Viewer only
ever runs Pillow's JPEG decoder on a type-2 payload (each was red on the base commit)."""
import gc
import io
import os
import tempfile
import unittest

from PIL import Image

from screenshare import screen_capture
from screenshare.latest_slot import LatestSlot
from tests.test_robustness import HAVE_TK
from tests.test_telemetry_wire import FakeCollector

if HAVE_TK:
    import tkinter as tk


def encoded(fmt, **kw):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 10, 10)).save(buf, format=fmt, **kw)
    return buf.getvalue()


class OnlyJpegIsDecoded(unittest.TestCase):
    def test_jpeg_still_decodes(self):
        self.assertEqual(screen_capture.decode_jpeg_image(encoded("JPEG")).size, (64, 48))

    def test_other_formats_are_refused_as_capture_error(self):
        for fmt in ("PNG", "GIF", "TIFF", "BMP"):
            with self.subTest(fmt=fmt):
                with self.assertRaises(screen_capture.CaptureError):
                    screen_capture.decode_jpeg_image(encoded(fmt))

    def test_garbage_is_refused(self):
        with self.assertRaises(screen_capture.CaptureError):
            screen_capture.decode_jpeg_image(b"\x00" * 64)


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class ViewerFrameLoop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SCREENSHARE_SETTINGS"] = os.path.join(self.tmp.name, "s.json")
        self.root = tk.Tk()
        self.root.withdraw()
        from screenshare import gui
        from screenshare.client import ViewerClient
        self.w = gui.ViewerWindow(self.root, lambda ev: ViewerClient(ev, "t"))
        self.w.stack.collector = FakeCollector()

    def tearDown(self):
        w = self.w
        w._alive = False
        w.stack.shutdown()
        for name in ("_after_id", "_frames_after_id"):
            after_id = getattr(w, name, None)
            if after_id is not None:
                self.root.after_cancel(after_id)
        w.big_font = None
        self.w = w = None
        gc.collect()
        self.root.destroy()
        del os.environ["SCREENSHARE_SETTINGS"]
        self.tmp.cleanup()

    def test_frame_loop_rearms_after_a_bad_frame(self):
        w = self.w
        w.client.image_slot = LatestSlot()
        w.client.image_slot.put(object())
        calls = []

        def bad(img):
            calls.append(img)
            raise RuntimeError("bad frame")
        w.screen.set_image = bad
        w._frames_after_id = None
        w._poll_frames()                                  # must not raise
        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(w._frames_after_id)          # the next poll is scheduled
