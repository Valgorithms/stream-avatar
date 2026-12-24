"""Lets the helper start by itself, with no window, when you sign in to Windows. For a laptop that lends its chip every day.

It is one entry in your own list of startup apps (HKEY_CURRENT_USER, Run), the one that Task Manager shows. So it runs as
you, needs no administrator, and starts at sign-in, not before it. The entry holds two file names and never the pairing
code, which stays in data/paired.json."""
import json
import os
import subprocess
import sys
import threading
import time

from . import models

RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
SWITCH = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'  # where Task Manager keeps on and off
NAME = 'Stream Avatar helper'
SCRIPT = 'hidden_helper.pyw'
_noting = threading.Lock()


def path(name):
    return os.path.join(models.root(), name)


# ---- the entry in Windows' list
def command():
    d = os.path.dirname(sys.executable)
    w = os.path.join(d, 'pythonw.exe')  # Python without a window
    c = subprocess.list2cmdline([w if os.path.isfile(w) else sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), SCRIPT)])
    if len(c) > 260:
        raise RuntimeError('The path of this folder is too long for a startup app. Move the folder somewhere shorter.')
    return c


def _reg(key, value=None, delete=False):
    import winreg
    name = NAME
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            if delete:
                winreg.DeleteValue(k, name)
            elif value is not None:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
            else:
                return winreg.QueryValueEx(k, name)[0]
    except FileNotFoundError:
        return None


def entry():
    """The command that Windows runs at sign-in, or None."""
    return _reg(RUN)


def switched_off():
    """Whether somebody turned the entry off in Task Manager or in Settings."""
    v = _reg(SWITCH)
    return bool(v) and v[0] % 2 == 1


# ---- the hidden helper
def _note(**k):
    p = path('helper.json')
    with _noting:
        d = {**_read(), **k}
        for _ in range(20):
            try:
                with open(p + '.new', 'w', encoding='utf-8') as f:
                    json.dump(d, f)
                os.replace(p + '.new', p)
                return
            except OSError:  # Windows doesn't let go of a file that somebody reads right now
                time.sleep(0.05)


def _read():
    try:
        with open(path('helper.json'), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def process():
    """The hidden helper that runs now, or None."""
    import psutil
    d = _read()
    try:
        p = psutil.Process(int(d['pid']))
        return p if abs(p.create_time() - d['since']) < 3 and any(SCRIPT in x for x in p.cmdline()) else None
    except (KeyError, TypeError, ValueError, psutil.Error):
        return None


def others():
    """Helpers in a window of their own, also those of a test."""
    import psutil
    out = []
    for p in psutil.process_iter(['cmdline']):
        c = p.info['cmdline'] or []
        if any(a == '-m' and c[i + 1:i + 3] == ['streamavatar', 'help'] for i, a in enumerate(c)):
            out.append(p)
    return out


class _Log:
    """What the helper says goes to data/helper.log, each line with its time."""

    def __init__(self, p):
        try:
            if os.path.getsize(p) > 200_000:
                os.replace(p, p + '.old')
        except OSError:
            pass
        self.f, self.new = open(p, 'a', encoding='utf-8', buffering=1), True

    def write(self, s):
        for part in s.splitlines(True):
            self.f.write((time.strftime('%Y-%m-%d %H:%M:%S  ') if self.new else '') + part)
            self.new = part.endswith('\n')
        return len(s)

    def flush(self):
        self.f.flush()


def _only_one():
    """Holds a file as long as this program runs, so that a second one ends at once. Returns it, or None."""
    f = open(path('helper.lock'), 'a+b')
    try:
        if sys.platform == 'win32':
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _chip(kind, wait=180):
    """Right after a start, the driver of the NPU may not be there yet. Waits for the kind of chip that was used last time."""
    end = time.monotonic() + wait
    while kind and time.monotonic() < end:
        import openvino
        if any(d.split('.')[0] == kind for d in openvino.Core().available_devices):
            return
        time.sleep(3)


def background():
    """The hidden helper itself. Runs until it is stopped or you sign out."""
    import traceback

    import psutil
    lock = _only_one()
    if not lock:
        return
    sys.stdout = sys.stderr = _Log(path('helper.log'))
    _note(pid=os.getpid(), since=psutil.Process().create_time(), state='starting', device=None)
    from .link import Worker, paired
    print('Started.')
    now = {}

    def watch():
        last = None
        while True:
            w = now.get('w')
            s = (w.state, w.device) if w else None
            if s and s != last:
                _note(state=s[0], device=s[1], at=time.time())
                last = s
            time.sleep(0.25)
    threading.Thread(target=watch, daemon=True).start()
    wait = 10
    while True:
        try:
            code = (paired() or {}).get('code')
            if not code:
                _note(state='not paired')
                print('This computer is not paired.')
                return
            _chip(_read().get('kind'))
            w = Worker(None, None, code, keep=True)
            w.listen = False  # it asks for the main computer and doesn't wait for calls, so the firewall has nothing to ask you
            if _read().get('kind') != 'NPU':  # once it had an NPU, it goes on waiting for that one
                _note(kind=w.device.split('.')[0])
            print(f'Lending: {w.device}')
            now['w'] = w
            w.run()
            return
        except Exception:  # nobody sees a window, so it says what happened and tries again
            traceback.print_exc()
            _note(state='it had a problem and tries again. See data\\helper.log')
            time.sleep(wait)
            wait = min(300, wait * 2)


# ---- what you can ask for
def start():
    """Runs what Windows runs at sign-in, in the same way."""
    c = entry() if sys.platform == 'win32' else command()
    if not c:
        return
    kw = {'cwd': os.path.expanduser('~'), 'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL, 'close_fds': True}
    if sys.platform != 'win32':
        import shlex
        subprocess.Popen(shlex.split(c), start_new_session=True, **kw)
        return
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    try:
        subprocess.Popen(c, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:  # not allowed to leave the group of programs that ends with this one
        subprocess.Popen(c, creationflags=flags, **kw)


def stop():
    import psutil
    p = process()
    if not p:
        return False
    try:
        p.terminate()
        p.wait(8)
    except psutil.TimeoutExpired:
        p.kill()
    except psutil.Error:
        pass
    _note(state='stopped')
    return True


def _pair():
    """Asks for the code, looks for the main computer and keeps both. The hidden helper then shows whether they are right."""
    from .link import clean, find, remember
    print('Which computer should this one help? On that computer, start Stream Avatar, and under "Other computers"\ntick "Let my other computers join". It then shows a pairing code.\n')
    while True:
        code = input('Pairing code: ').strip()
        if len(clean(code)) == 12:
            break
        print('That is not a whole code. It has 12 letters and digits.')
    while True:
        print('Looking for the main computer ...', flush=True)
        f = find(6)
        if f:
            print(f'Found it at {f[0]}.')
            break
        a = input('It was not found. Check that the box is ticked there, then press Enter to look again, or type its address (such as 192.168.1.10): ').strip()
        if a:
            f = a, 8766
            break
    remember(*f, code)


def _wait(seconds):
    """Until the hidden helper has joined or knows why not. Returns what it says."""
    end, since = time.monotonic() + seconds, time.time()
    while time.monotonic() < end:
        d = _read()
        s = d.get('state')
        if process() and d.get('at', 0) >= since - 1 and s not in (None, 'starting') or s == 'not paired':
            return s
        time.sleep(0.3)
    return _read().get('state')


def on():
    from .link import paired
    asked = False
    _reg(RUN, value=command())
    _reg(SWITCH, delete=True)
    print('The helper now starts by itself when you sign in to Windows, with no window.')
    if others():
        print('A helper is already open in a window of its own, so the hidden one waits for your next sign-in.' + ('' if paired() else ' Run this again after it has closed, to pair the computers.'))
        return
    while True:
        stop()
        if not paired():
            _pair()
            asked = True
        print('Starting it now. The first time takes up to a minute.', flush=True)
        start()
        s = _wait(120) or ''
        if 'refused' in s and (asked or sys.stdin and sys.stdin.isatty()):
            stop()
            os.remove(path('paired.json'))
            print('The main computer did not take that code.\n')
            continue
        break
    print()
    status()


def off():
    was = entry() is not None
    _reg(RUN, delete=True)
    _reg(SWITCH, delete=True)
    ran = stop()
    print('Off. The helper no longer starts by itself' + (', and the hidden one has stopped.' if ran else '.') if was or ran else 'It was off already.')
    print('The computers stay paired. To forget that too, delete data\\paired.json.')


def status():
    import psutil
    e, p, d = entry(), process(), _read()
    print('Starts at sign-in:  ' + ('no' if not e else 'no, it was turned off in Task Manager or Settings' if switched_off() else 'yes' if e == command() else 'yes, but from another folder: ' + e))
    print('Runs now:           ' + (f"yes, since {time.strftime('%b %d, %H:%M', time.localtime(d['since']))}. Windows started {time.strftime('%b %d, %H:%M', time.localtime(psutil.boot_time()))}" if p else 'no'))
    if p:
        print('Lends:              ' + (d.get('device') or 'it is still getting the chip ready'))
        s = str(d.get('state'))
        print('Main computer:      ' + ('it does not take the pairing code any more. Run help-at-sign-in.bat again' if 'refused' in s else s))


def main(what=None):
    if sys.platform != 'win32':
        sys.exit('Starting by itself works on Windows only. On Linux, let your desktop or systemd start "python -m streamavatar help".')
    if what is None:  # from help-at-sign-in.bat
        if not entry() or switched_off() or 'refused' in str(_read().get('state')):
            return on()
        status()
        a = input('\nPress Enter to leave it as it is, or type off and press Enter to turn it off: ').strip().lower()
        return off() if a == 'off' else None
    {'on': on, 'off': off, 'status': status, 'stop': stop, 'start': lambda: None if process() or others() or switched_off() else start()}[what]()
