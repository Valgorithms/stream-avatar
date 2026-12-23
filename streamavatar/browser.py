"""Starts the one renderer: Edge or Chrome on Windows, with its own window or hidden."""
import os
import shutil
import subprocess
import sys

from .models import home


def find():
    if os.environ.get('STREAMAVATAR_BROWSER'):
        return os.environ['STREAMAVATAR_BROWSER']
    if sys.platform == 'win32':
        for base in (os.environ.get('ProgramFiles(x86)'), os.environ.get('ProgramFiles'), os.environ.get('LocalAppData')):
            for tail in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
                p = os.path.join(base or '', tail)
                if base and os.path.exists(p):
                    return p
    return next((p for n in ('google-chrome', 'chromium', 'microsoft-edge', 'chrome') if (p := shutil.which(n))), None)


def tie(proc):
    """On Windows, have the browser end with this program however it ends. Returns what must be kept alive."""
    if sys.platform != 'win32':
        return None
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [('a', ctypes.c_int64), ('b', ctypes.c_int64), ('flags', w.DWORD), ('c', ctypes.c_size_t), ('d', ctypes.c_size_t), ('e', w.DWORD), ('f', ctypes.c_size_t), ('g', w.DWORD), ('h', w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6), ('m', ctypes.c_size_t * 4)]
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, (ctypes.c_void_p, w.LPCWSTR)
    k.SetInformationJobObject.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)
    k.AssignProcessToJobObject.argtypes = (w.HANDLE, w.HANDLE)
    job, info = k.CreateJobObjectW(None, None), Extended()
    info.basic.flags = 0x2000  # end everything in it when the last handle closes
    if job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        k.AssignProcessToJobObject(job, int(proc._handle))
    return job


class Renderer:
    def __init__(self, url, window=True, size=(1280, 720), software=False):
        self.url, self.window, self.size, self.software, self.proc = url, window, size, software, None

    def start(self):
        exe = find()
        if not exe:
            raise RuntimeError('No Edge or Chrome was found to draw the avatar with. Install one, or turn the avatar off to send tracking only.')
        a = [exe, f'--user-data-dir={os.path.join(home(), "renderer")}', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
             '--disable-sync', '--disable-background-networking', '--disable-component-update', '--mute-audio', '--disable-features=Translate,CalculateNativeWinOcclusion',
             '--disable-background-timer-throttling', '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding', '--disable-ipc-flooding-protection']
        if self.window:
            a += [f'--app={self.url}', f'--window-size={self.size[0] * 3 // 4},{self.size[1] * 3 // 4}']
        else:
            a += ['--headless=new' if 'headless' not in exe else '--headless', '--window-size=320,200', self.url]
        if self.software:
            a += ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist']
        elif sys.platform == 'win32':
            a += ['--force_high_performance_gpu']  # on a laptop, Spout2 needs the same graphics card as OBS
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            a += ['--no-sandbox']
        self.proc = subprocess.Popen(a, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.job = tie(self.proc)
        return self

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.running:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
