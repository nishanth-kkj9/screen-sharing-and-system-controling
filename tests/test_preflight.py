"""Start-up check: finds missing packages/tools and offers to install them (stdlib only)."""
import os
import re
import unittest

from screenshare import preflight as pf


class Preflight(unittest.TestCase):
    def test_required_list_matches_pyproject(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "pyproject.toml"), encoding="utf-8") as fh:
            text = fh.read()
        block = re.search(r"dependencies\s*=\s*\[(.*?)\]", text, re.S).group(1)
        declared = sorted(re.findall(r'"([^"]+)"', block))
        self.assertEqual(sorted(spec for _mod, _pip, spec in pf.REQUIRED), declared)

    def test_nothing_missing_when_everything_is_importable(self):
        found = {"mss": "10.2.0", "PIL": "10.3.0", "pyautogui": "0.9.54"}
        self.assertEqual(pf.missing_packages(version_of=lambda mod: found.get(mod)), [])

    def test_missing_and_too_old_packages_are_reported(self):
        found = {"mss": "9.0.1", "PIL": None, "pyautogui": "0.9.54"}
        names = [m["pip"] for m in pf.missing_packages(version_of=lambda mod: found.get(mod))]
        self.assertEqual(names, ["mss", "Pillow"])                   # mss is below >=10.2; Pillow is absent
        reasons = {m["pip"]: m["why"] for m in pf.missing_packages(version_of=lambda mod: found.get(mod))}
        self.assertIn("not installed", reasons["Pillow"])
        self.assertIn("9.0.1", reasons["mss"])

    def test_upper_bound_is_respected(self):
        found = {"mss": "11.0.0", "PIL": "10.3.0", "pyautogui": "0.9.54"}
        self.assertEqual([m["pip"] for m in pf.missing_packages(version_of=lambda mod: found.get(mod))], ["mss"])

    def test_install_command_uses_this_python_and_exact_specs(self):
        calls = []

        class Done:
            returncode, stdout, stderr = 0, "ok", ""

        def runner(cmd, **kw):
            calls.append(cmd)
            return Done()

        ok, _out = pf.install([{"pip": "Pillow", "spec": ">=10.3.0"}, {"pip": "mss", "spec": ">=10.2,<11"}], runner=runner)
        self.assertTrue(ok)
        import sys
        self.assertEqual(calls[0][:5], [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"])
        self.assertEqual(calls[0][5:], ["Pillow>=10.3.0", "mss>=10.2,<11"])

    def test_ensure_asks_first_and_installs_only_on_yes(self):
        state = {"missing": True, "asked": 0, "installed": 0}

        def check():
            return [{"pip": "mss", "spec": ">=10.2,<11", "why": "not installed"}] if state["missing"] else []

        def ask(text):
            state["asked"] += 1
            return True

        def install(items):
            state["installed"] += 1
            state["missing"] = False
            return True, "done"

        self.assertTrue(pf.ensure(check=check, ask=ask, install_fn=install, say=lambda t: None))
        self.assertEqual((state["asked"], state["installed"]), (1, 1))

    def test_ensure_does_nothing_when_user_says_no(self):
        installed = []
        ok = pf.ensure(check=lambda: [{"pip": "mss", "spec": "", "why": "not installed"}], ask=lambda t: False,
                       install_fn=lambda items: installed.append(1) or (True, ""), say=lambda t: None)
        self.assertFalse(ok)
        self.assertEqual(installed, [])

    def test_ensure_fails_clearly_when_install_does_not_fix_it(self):
        said = []
        ok = pf.ensure(check=lambda: [{"pip": "mss", "spec": "", "why": "not installed"}], ask=lambda t: True,
                       install_fn=lambda items: (False, "no network"), say=said.append)
        self.assertFalse(ok)
        self.assertTrue(any("no network" in t for t in said))

    def test_ensure_is_silent_when_all_is_present(self):
        asked = []
        self.assertTrue(pf.ensure(check=lambda: [], ask=lambda t: asked.append(1), say=lambda t: None))
        self.assertEqual(asked, [])

    def test_tools_report_powershell_only_on_windows(self):
        self.assertEqual(pf.missing_tools(platform="linux", which=lambda n: None), [])
        self.assertEqual([t["name"] for t in pf.missing_tools(platform="win32", which=lambda n: None)], ["PowerShell"])
        self.assertEqual(pf.missing_tools(platform="win32", which=lambda n: "C:/ps.exe"), [])

    def test_skip_switch(self):
        os.environ["SCREENSHARE_NO_PREFLIGHT"] = "1"
        try:
            self.assertTrue(pf.ensure(check=lambda: 1 / 0, say=lambda t: None))
        finally:
            del os.environ["SCREENSHARE_NO_PREFLIGHT"]


if __name__ == "__main__":
    unittest.main()
