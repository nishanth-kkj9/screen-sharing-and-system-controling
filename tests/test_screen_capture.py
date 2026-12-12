"""Viewer-side JPEG guard: the wire format caps the compressed bytes, not the pixels a
tiny JPEG can declare, so a frame that would decode larger than any frame this project
can produce is refused before Pillow allocates it (audit finding, memory DoS)."""
import io
import unittest

from PIL import Image

from screenshare import screen_capture, settings


def jpeg(width, height):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buf, format="JPEG", quality=30)
    return buf.getvalue()


class DecodeJpegImage(unittest.TestCase):
    def test_normal_frame_decodes_to_rgb(self):
        img = screen_capture.decode_jpeg_image(jpeg(640, 360))
        self.assertEqual(img.mode, "RGB")
        self.assertEqual(img.size, (640, 360))

    def test_oversize_frame_is_refused(self):
        data = jpeg(4000, 3000)
        self.assertLess(len(data), 200000)       # small on the wire, 12 MP when decoded
        with self.assertRaises(screen_capture.CaptureError):
            screen_capture.decode_jpeg_image(data)

    def test_limit_covers_every_frame_the_settings_allow(self):
        widest = settings.LIMITS["max_width"][1] * settings.LIMITS["max_height"][1]
        self.assertEqual(screen_capture.MAX_FRAME_PIXELS, widest)


if __name__ == "__main__":
    unittest.main()
