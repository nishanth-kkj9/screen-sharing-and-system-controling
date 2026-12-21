"""Window icon for the ScreenShare windows (standard library only, no new dependency).

Tkinter cannot load SVG, and adding Pillow to every window's import path would
break the "run before PIL" start-up order. So the tile's two key colours are
read from the bundled screenshare.svg and drawn as a few flat tiles, giving
each window a recognisable taskbar icon without an image dependency.
"""
import os
import tkinter as tk
import xml.etree.ElementTree as ET

_SVG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "screenshare.svg")

# Fallback colours (the SVG's face centre, outer glow and pointer accent).
_FACE, _GLOW, _POINTER = "#2a4f92", "#5b8ad6", "#47cdca"


def _tile_colours():
    """Read two stop colours and the pointer colour from the SVG; fall back on any error."""
    try:
        root = ET.parse(_SVG).getroot()
        ns = "{http://www.w3.org/2000/svg}"
        face = root.find(".//%slinearGradient[@id='iconFace']/%sstop" % (ns, ns))
        glow = root.find(".//%slinearGradient[@id='monMetal']/%sstop" % (ns, ns))
        pointer = root.find(".//%slinearGradient[@id='pointerMetal']/%sstop[last()]" % (ns, ns))
        return (face.get("stop-color") or _FACE,
                glow.get("stop-color") or _GLOW,
                pointer.get("stop-color") or _POINTER)
    except Exception:
        return _FACE, _GLOW, _POINTER


def icon_image(size=32, master=None):
    """Return a Tk PhotoImage of the ScreenShare tile, or None if Tk cannot draw it."""
    face, chrome, pointer = _tile_colours()
    try:
        image = tk.PhotoImage(master=master, width=size, height=size)
        q = max(size // 8, 1)
        image.put(face, to=(0, 0, size, size))
        image.put(chrome, to=(q, q, size - q, size - q))
        image.put(face, to=(2 * q, 2 * q, size - 2 * q, size - 2 * q))
        cx = size // 2
        image.put(pointer, to=(cx, cx + q, cx + 2 * q, size - q))
        image.put(pointer, to=(cx, cx + q, cx + q, size - 2 * q))
        return image
    except Exception:
        return None


def apply(root, size=32):
    """Set the taskbar icon on a Tk root; silently does nothing if the SVG is absent."""
    image = icon_image(size, master=root)
    if image is None:
        return None
    try:
        root.iconphoto(True, image)
    except Exception:
        return None
    return image   # keep a reference so Tk does not garbage-collect the image
