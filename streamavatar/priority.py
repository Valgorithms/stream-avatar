"""Asks the network to pass this program's own link on first, and Windows not to slow this program down while no window is in front.

Both are asked for this program alone and end with it. No setting of the computer or the router is touched, and no administrator is needed."""
import socket
import sys

DSCP = 40  # the mark for live video. Wi-Fi with WMM puts it in its video queue.


class Mark:
    """The mark on one connection. on: whether the system took it. Whether the router goes by it can't be seen from here."""

    def __init__(self, sock):
        self.sock, self.handle, self.on, self.why, self.api = sock, None, False, '', None
        try:
            self._windows() if sys.platform == 'win32' else sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, DSCP << 2)
            self.on = True
        except (OSError, AttributeError) as e:  # Windows Server has no qwave.dll unless it was added
            self.why = str(e)[:120] or type(e).__name__
            self._close()

    def _windows(self):
        import ctypes
        from ctypes import wintypes as w
        q = self.api = ctypes.WinDLL('qwave', use_last_error=True)
        q.QOSCreateHandle.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.HANDLE)]
        q.QOSAddSocketToFlow.argtypes = [w.HANDLE, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int, w.DWORD, ctypes.POINTER(w.ULONG)]
        q.QOSCloseHandle.argtypes = [w.HANDLE]
        h, flow = w.HANDLE(), w.ULONG(0)
        if not q.QOSCreateHandle((ctypes.c_ushort * 2)(1, 0), ctypes.byref(h)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = h
        if not q.QOSAddSocketToFlow(h, self.sock.fileno(), None, 3, 2, ctypes.byref(flow)):  # audio and video; no tests of the line by Windows
            raise ctypes.WinError(ctypes.get_last_error())

    def _close(self):
        if self.handle:
            self.api.QOSCloseHandle(self.handle)  # this also takes the mark off
            self.handle = None

    def off(self):
        self._close()
        if self.on and sys.platform != 'win32':
            try:
                self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, 0)
            except OSError:
                pass
        self.on = False


def full_speed():
    """Windows 11 runs programs without a visible window slower, to save power. This one has live work to do."""
    if sys.platform != 'win32':
        return False
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.GetCurrentProcess.restype = w.HANDLE
    k.SetProcessInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    return any(k.SetProcessInformation(k.GetCurrentProcess(), 4, (w.ULONG * 3)(1, what, 0), 12) for what in (5, 1))  # speed and timers; Windows 10 knows only speed
