"""Present desktop layout changes after their geometry has settled."""
import ctypes
from functools import wraps
import sys


def batched_paint(function):
    @wraps(function)
    def change(owner, *args, **kwargs):
        root = getattr(owner, 'root', None)
        if root is None:
            root = owner.app.root
        if (sys.platform != 'win32' or not root.winfo_ismapped()
                or getattr(root, '_sumuww_paint_batch', False)):
            return function(owner, *args, **kwargs)
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                     ctypes.c_size_t, ctypes.c_ssize_t]
        user.SendMessageW.restype = ctypes.c_ssize_t
        user.RedrawWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_void_p, ctypes.c_uint]
        user.RedrawWindow.restype = ctypes.c_int
        window = root.winfo_id()
        root._sumuww_paint_batch = True
        user.SendMessageW(window, 0x000B, 0, 0)  # WM_SETREDRAW
        try:
            result = function(owner, *args, **kwargs)
            # Drain only geometry/paint work, never user input or timer actions.
            root.update_idletasks()
            return result
        finally:
            root._sumuww_paint_batch = False
            if root.winfo_exists():
                user.SendMessageW(window, 0x000B, 1, 0)
                # Repaint the completed client area and its controls. Erasing
                # the background or redrawing the window frame exposes blank
                # pixels before the newly positioned controls are painted.
                user.RedrawWindow(window, None, None, 0x00A1)  # INVALIDATE | NOERASE | ALLCHILDREN
    return change
