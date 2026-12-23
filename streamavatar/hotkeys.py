"""Global hotkeys on Windows, for any deck or keyboard that can press keys. Uses Windows' own hotkey service,
which only reports the chosen combinations. The app never sees anything else you type."""
import sys
import threading

MODS = {'alt': 1, 'ctrl': 2, 'shift': 4, 'win': 8}
KEYS = {**{str(i): 0x30 + i for i in range(10)}, **{chr(97 + i): 0x41 + i for i in range(26)}, **{f'f{i}': 0x6F + i for i in range(1, 25)}, **{f'num{i}': 0x60 + i for i in range(10)},
        'space': 0x20, 'left': 0x25, 'up': 0x26, 'right': 0x27, 'down': 0x28, 'insert': 0x2D, 'delete': 0x2E, 'home': 0x24, 'end': 0x23, 'pageup': 0x21, 'pagedown': 0x22, 'pause': 0x13}


def read(text):
    """'ctrl+alt+1' to (modifiers, key code)."""
    m, k = 0, None
    for p in str(text).lower().replace(' ', '').split('+'):
        if p in MODS:
            m |= MODS[p]
        elif p in KEYS and k is None:
            k = KEYS[p]
        else:
            raise ValueError(f'"{text}" is not a key combination. Use for example ctrl+alt+1 or f13.')
    if k is None:
        raise ValueError(f'"{text}" needs a key besides ctrl, alt, shift or win.')
    if not m and not (0x7C <= k <= 0x87 or k == 0x13):  # f13 to f24 and pause are free; plain letters would be taken from every program
        raise ValueError(f'"{text}" alone would block that key everywhere. Add ctrl, alt, shift or win, or use f13 to f24.')
    return m, k


class Hotkeys:
    """run(text, mode) is called when a combination is pressed. A command may start with 'toggle'."""

    def __init__(self, table, run, metrics):
        self.table, self.run, self.metrics, self.tid, self.state = table, run, metrics, None, 'off'
        if not table:
            return
        if sys.platform != 'win32':
            self.state = 'Hotkeys work on Windows only'
            return
        self.state = 'on'
        threading.Thread(target=self._go, name='hotkeys', daemon=True).start()

    def _go(self):
        import ctypes
        from ctypes import wintypes
        U, K = ctypes.windll.user32, ctypes.windll.kernel32
        self.tid, rows = K.GetCurrentThreadId(), list(self.table.items())
        for i, (key, _) in enumerate(rows, 1):
            m, k = read(key)
            if not U.RegisterHotKey(None, i, m | 0x4000, k):  # 0x4000: no repeats while held
                self.metrics.event('warning', f'The hotkey {key} is taken by another program.')
        msg = wintypes.MSG()
        while U.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and 1 <= msg.wParam <= len(rows):
                self.press(rows[msg.wParam - 1][0])
        for i in range(1, len(rows) + 1):
            U.UnregisterHotKey(None, i)

    def press(self, key):
        text = self.table[key]
        mode = 'toggle' if text.startswith('toggle ') else 'once'
        try:
            self.run(text.removeprefix('toggle '), mode)
        except ValueError as e:
            self.metrics.event('warning', f'Hotkey {key}: {e}')

    def stop(self):
        if self.tid and sys.platform == 'win32':
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)
