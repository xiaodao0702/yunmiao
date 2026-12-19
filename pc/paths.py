"""Path helpers that work both from source and from a PyInstaller build."""

import os
import sys


def resource_dir():
    """Directory that holds bundled resources (models/)."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.abspath(__file__))


def writable_dir():
    """Directory for config.json / logs (next to the exe when frozen)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))
