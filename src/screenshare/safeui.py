"""Crash-safety helpers for the GUI event loop.

A Tkinter exception inside a callback is printed by Tk but does not stop the
app; a Python exception escaping `mainloop()` (or raised by the OS level
window manager) can close the program. These helpers keep the message loop
alive and report the problem on the console instead of vanishing.
"""
import logging
import sys
import traceback

logger = logging.getLogger("screenshare.gui")


def install_report_callback_exception(root):
    """Send Tk callback tracebacks to the console/log instead of stderr noise only."""
    def report(exc, val, tb):
        logger.error("unhandled error in a Tk callback:\n%s",
                     "".join(traceback.format_exception(exc, val, tb)))
    try:
        root.report_callback_exception = report
    except Exception:
        pass


def run_gui(build, make_root=None):
    """Create the Tk root, build the window, and run the message loop.

    Returns the process exit code. An unexpected failure before or during the
    loop is logged with a traceback (never an empty silent exit), and the
    half-built window is torn down so no timer or worker is left behind.
    """
    if make_root is None:
        import tkinter
        make_root = tkinter.Tk
    root = None
    try:
        root = make_root()
        install_report_callback_exception(root)
        build(root)
        root.mainloop()
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception:
        logger.exception("the Screen Share window closed because of an error")
        traceback.print_exc(file=sys.stderr)
        return 1
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
