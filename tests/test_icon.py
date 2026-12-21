"""The window icon asset and the SVG-driven tile (stdlib only; skipped without Tk)."""
import os
import unittest

from screenshare import icon

try:
    import tkinter as tk
    _root = tk.Tk()
    _root.destroy()
    HAVE_TK = True
except Exception:                       # no tkinter, or no display
    HAVE_TK = False


class IconAsset(unittest.TestCase):
    def test_svg_is_bundled_next_to_the_module(self):
        self.assertTrue(os.path.isfile(icon._SVG))

    def test_colours_come_from_the_svg_not_the_fallback(self):
        face, chrome, pointer = icon._tile_colours()
        self.assertNotEqual(face, icon._FACE)
        self.assertNotEqual(chrome, icon._GLOW)
        self.assertNotEqual(pointer, icon._POINTER)

    @unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
    def test_apply_sets_a_32_pixel_icon_and_keeps_it_alive(self):
        root = tk.Tk()
        root.withdraw()
        try:
            image = icon.apply(root)
            self.assertIsNotNone(image)
            self.assertEqual((image.width(), image.height()), (32, 32))
            self.assertNotEqual(image.get(0, 0), (0, 0, 0))
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
