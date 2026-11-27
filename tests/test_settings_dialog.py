"""Settings dialog redesign: grouped fields, inline errors, modal behaviour, Enter/Esc,
Restore defaults. Skipped when Tk or a display is missing."""
import gc
import os
import tempfile
import unittest

try:
    import tkinter as tk
    _root = tk.Tk()
    _root.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

from screenshare import config, settings


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class SettingsDialogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SCREENSHARE_SETTINGS"] = os.path.join(self.tmp.name, "s.json")
        self.saved_cfg = {k: getattr(config, k) for k in (
            "PORT", "TARGET_FPS", "JPEG_QUALITY", "MAX_SCREEN_WIDTH", "MAX_SCREEN_HEIGHT",
            "MAX_VIEWERS", "DEMO_SLOW_VIEWER_MS")}
        self.root = tk.Tk()
        self.root.withdraw()
        self.saved = []

    def tearDown(self):
        self.root.destroy()
        for k, v in self.saved_cfg.items():
            setattr(config, k, v)
        os.environ.pop("SCREENSHARE_SETTINGS", None)
        self.tmp.cleanup()
        gc.collect()

    def host_dialog(self):
        from screenshare import gui
        return gui.SettingsDialog(self.root, "Host settings", gui.HOST_SETTING_FIELDS,
                                  self.saved.append, groups=gui.HOST_SETTING_GROUPS,
                                  note=gui.HOST_SETTINGS_NOTE)

    def viewer_dialog(self):
        from screenshare import gui
        return gui.SettingsDialog(self.root, "Viewer settings", gui.VIEWER_SETTING_FIELDS,
                                  self.saved.append, groups=gui.VIEWER_SETTING_GROUPS,
                                  note=gui.VIEWER_SETTINGS_NOTE)

    @staticmethod
    def put(dialog, key, text):
        dialog.entries[key].delete(0, "end")
        dialog.entries[key].insert(0, text)

    def test_every_field_is_in_exactly_one_group(self):
        from screenshare import gui
        for fields, groups in ((gui.HOST_SETTING_FIELDS, gui.HOST_SETTING_GROUPS),
                               (gui.VIEWER_SETTING_FIELDS, gui.VIEWER_SETTING_GROUPS)):
            keys = [k for k, _l, _h in fields]
            grouped = [k for _t, ks in groups for k in ks]
            self.assertEqual(sorted(keys), sorted(grouped))

    def test_numeric_host_fields_are_spinboxes_with_the_validator_limits(self):
        dialog = self.host_dialog()
        for key in ("fps", "jpeg_quality", "max_width", "max_height", "max_viewers"):
            entry = dialog.entries[key]
            self.assertEqual(entry.winfo_class(), "TSpinbox", key)
            low, high = settings.LIMITS[key]
            self.assertEqual((int(float(entry.cget("from"))), int(float(entry.cget("to")))),
                             (low, high), key)

    def test_bad_values_mark_each_field_and_focus_the_first(self):
        dialog = self.host_dialog()
        self.put(dialog, "fps", "99")
        self.put(dialog, "port", "80")
        dialog.on_save()
        self.assertTrue(dialog.winfo_exists())
        self.assertEqual(self.saved, [])
        for key in ("port", "fps"):
            self.assertTrue(dialog._hints[key][0].cget("text").startswith("!"), key)
        self.assertFalse(dialog._hints["jpeg_quality"][0].cget("text").startswith("!"))
        self.assertEqual(dialog._order[0], "port")
        self.assertIn("fps", dialog.message.cget("text"))
        self.assertLess(dialog.message.cget("text").index("port"),
                        dialog.message.cget("text").index("fps"))   # field order, not A-Z

    def test_typing_in_a_bad_field_clears_its_error(self):
        dialog = self.host_dialog()
        self.put(dialog, "fps", "99")
        dialog.on_save()
        self.assertTrue(dialog.entries["fps"].bind("<KeyRelease>"))   # wired to the field
        self.put(dialog, "fps", "9")                # a keystroke changes the text
        dialog._clear_error("fps")                  # what that binding calls
        self.assertFalse(dialog._hints["fps"][0].cget("text").startswith("!"))

    def test_enter_key_release_keeps_the_new_error(self):
        dialog = self.host_dialog()
        self.put(dialog, "fps", "99")
        dialog.on_save()
        dialog._clear_error("fps")      # the key release of the Enter that saved arrives next
        self.assertTrue(dialog._hints["fps"][0].cget("text").startswith("!"))

    def test_restore_defaults_fills_fields_but_does_not_save(self):
        dialog = self.host_dialog()
        self.put(dialog, "fps", "9")
        dialog.on_defaults()
        self.assertEqual(dialog.entries["fps"].get(), str(settings.DEFAULTS["fps"]))
        self.assertEqual(self.saved, [])
        self.assertFalse(os.path.exists(settings.settings_path()))
        self.assertIn("Save", dialog.message.cget("text"))

    def test_enter_saves_and_escape_cancels(self):
        dialog = self.host_dialog()
        self.put(dialog, "fps", "7")
        self.assertTrue(dialog.bind("<Return>"))
        self.assertTrue(dialog.bind("<Escape>"))
        dialog._on_return()
        self.assertEqual(self.saved[0]["fps"], 7)
        self.assertFalse(dialog.winfo_exists())
        other = self.host_dialog()
        other._on_escape()
        self.assertFalse(other.winfo_exists())
        self.assertEqual(len(self.saved), 1)

    def test_save_is_the_default_button(self):
        dialog = self.host_dialog()
        self.assertEqual(str(dialog.save_button.cget("default")), "active")
        self.assertEqual(dialog.save_button.cget("text"), "Save")

    def test_first_field_has_focus_when_shown(self):
        dialog = self.host_dialog()
        self.root.deiconify()        # a transient child of a withdrawn window may never
        dialog.deiconify()           # be mapped, and wait_visibility() then hangs
        dialog.update()
        if dialog.focus_get() is None:
            self.skipTest("no keyboard focus in this environment")
        self.assertIs(dialog.focus_get(), dialog.entries["port"])

    def test_slow_viewer_checkbox_replaces_the_zero_magic_value(self):
        dialog = self.viewer_dialog()
        self.assertFalse(dialog.slow_var.get())
        self.assertEqual(str(dialog.entries["slow_viewer_ms"].cget("state")), "disabled")
        dialog.slow_var.set(True)
        dialog._slow_toggled()
        self.assertEqual(dialog.entries["slow_viewer_ms"].get(), "300")
        dialog.on_save()
        self.assertEqual(self.saved[0]["slow_viewer_ms"], 300)

    def test_slow_viewer_off_saves_zero(self):
        dialog = self.viewer_dialog()
        dialog.on_save()
        self.assertEqual(self.saved[0]["slow_viewer_ms"], 0)

    def test_modal_grab_is_taken_and_released(self):
        dialog = self.host_dialog()
        dialog.deiconify()
        self.root.deiconify()
        dialog.wait_visibility()
        dialog.update()
        if not dialog._grabbed:
            self.skipTest("window manager refused the grab in this environment")
        self.assertEqual(str(self.root.grab_current()), str(dialog))
        dialog.destroy()
        self.assertIsNone(self.root.grab_current())


if __name__ == "__main__":
    unittest.main()
