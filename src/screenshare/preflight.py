"""Start-up check: find missing Python packages and tools, and offer to install them.

Runs before tkinter/PIL/mss/pyautogui are imported (see app.main). Standard library only,
so it adds no dependency. It never installs anything without a Yes from the user, uses the
same Python that runs the program (`sys.executable -m pip`), and installs only the packages
named in REQUIRED (the same list as pyproject.toml; a test keeps them equal).
Set SCREENSHARE_NO_PREFLIGHT=1 to skip it (tests, offline demos)."""
import importlib.util
import os
import shutil
import subprocess
import sys

# (import name, pip name, version spec) - must equal pyproject.toml [project].dependencies
REQUIRED = (
    ("mss", "mss", "mss>=10.2,<11"),
    ("PIL", "Pillow", "Pillow>=10.3.0,<14"),
    ("pyautogui", "PyAutoGUI", "PyAutoGUI>=0.9.54,<1"),
)
_PIP_NAMES = {mod: pip for mod, pip, _spec in REQUIRED}


def _split(spec_with_name, pip):
    return spec_with_name[len(pip):]


def installed_version(module):
    """Version string of the installed distribution, '' if installed but unversioned, None if absent."""
    if importlib.util.find_spec(module) is None:
        return None
    try:
        from importlib import metadata
        return metadata.version(_PIP_NAMES.get(module, module))
    except Exception:
        return ""


def _vtuple(text):
    out = []
    for part in text.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        if not digits:
            break
        out.append(int(digits))
    return tuple(out)


def _acceptable(version, spec):
    """Checks the two forms used here: '>=A' and '<B' joined by commas. Unknown version = accept."""
    if not version:
        return True
    have = _vtuple(version)
    for clause in spec.split(","):
        clause = clause.strip()
        if clause.startswith(">="):
            if have < _vtuple(clause[2:]):
                return False
        elif clause.startswith("<"):
            if have >= _vtuple(clause[1:]):
                return False
    return True


def missing_packages(version_of=installed_version):
    """Packages that are absent or outside the allowed version range."""
    out = []
    for module, pip, full in REQUIRED:
        spec = _split(full, pip)
        have = version_of(module)
        if have is None:
            out.append({"pip": pip, "spec": spec, "why": "not installed"})
        elif not _acceptable(have, spec):
            out.append({"pip": pip, "spec": spec, "why": "installed version %s, needed %s" % (have, spec)})
    return out


def missing_tools(platform=None, which=shutil.which):
    """External tools the dashboard uses. Only PowerShell, only on Windows; the program still
    runs without it (those dashboard values then show N/A with a reason)."""
    platform = sys.platform if platform is None else platform
    if platform.startswith("win") and not (which("powershell") or which("pwsh")):
        return [{"name": "PowerShell", "why": "network details (addresses, routes, adapters) will show N/A"}]
    return []


def install(items, runner=subprocess.run):
    """pip install the given items with this interpreter. Returns (ok, last output lines)."""
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"] + [i["pip"] + i["spec"] for i in items]
    try:
        done = runner(cmd, capture_output=True, text=True, timeout=600)
    except Exception as exc:                          # no pip, no permission, timeout
        return False, str(exc)
    text = ((done.stdout or "") + (done.stderr or "")).strip().splitlines()[-6:]
    return done.returncode == 0, "\n".join(text)


def _gui_ask(text):
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        try:
            return bool(messagebox.askyesno("Screen Share - missing packages", text, parent=root))
        finally:
            root.destroy()
    except Exception:
        return _console_ask(text)


def _console_ask(text):
    if not sys.stdin or not sys.stdin.isatty():
        print(text)
        return False
    return input(text + " [y/N] ").strip().lower() in ("y", "yes")


def _gui_say(text):
    print(text)
    root = None
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        messagebox.showwarning("Screen Share", text, parent=root)
    except Exception:
        pass
    finally:
        # Close the hidden root even when the dialog failed, so a refused dialog
        # does not leave a Tk window blocking the rest of start-up.
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def ensure(check=missing_packages, ask=_gui_ask, install_fn=install, say=_gui_say, tools=missing_tools):
    """True when the program can start. Offers to install what is missing (asks first)."""
    if os.environ.get("SCREENSHARE_NO_PREFLIGHT"):
        return True
    if sys.version_info < (3, 10):
        say("Screen Share needs Python 3.10 or newer (this is %d.%d)." % sys.version_info[:2])
        return False
    if importlib.util.find_spec("tkinter") is None:
        say("Python was installed without tkinter. Re-run the Python installer, choose Modify, and tick "
            "'tcl/tk and IDLE'.")
        return False
    problems = check()
    if problems:
        listing = "\n".join("  - %s%s: %s" % (p["pip"], p["spec"], p["why"]) for p in problems)
        if not ask("These packages are needed but missing or too old:\n%s\n\nInstall them now with pip?" % listing):
            say("Not installed. To install later run:\n  %s -m pip install %s" % (
                sys.executable, " ".join('"%s%s"' % (p["pip"], p["spec"]) for p in problems)))
            return False
        ok, output = install_fn(problems)
        importlib.invalidate_caches()
        if not ok or check():
            say("The installation did not finish:\n%s" % output)
            return False
    for tool in tools():
        print("Note: %s not found - %s." % (tool["name"], tool["why"]))
    return True
