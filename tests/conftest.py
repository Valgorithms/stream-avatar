import os
import socket
import sys
import tempfile
import time

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
if 'STREAMAVATAR_HOME' not in os.environ:
    # A home of its own, so tests never touch your settings. The models are shared, since they are large.
    d = tempfile.mkdtemp(prefix='streamavatar-test-')
    os.makedirs(os.path.join(ROOT, 'data', 'models'), exist_ok=True)
    try:
        os.symlink(os.path.abspath(os.path.join(ROOT, 'data', 'models')), os.path.join(d, 'models'), True)
    except OSError:  # Windows without developer mode
        import shutil
        shutil.copytree(os.path.join(ROOT, 'data', 'models'), os.path.join(d, 'models'))
    os.environ['STREAMAVATAR_HOME'] = d


@pytest.fixture
def port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def until():
    def wait(fn, seconds=10, every=0.02):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            r = fn()
            if r:
                return r
            time.sleep(every)
        raise AssertionError(f'Did not happen within {seconds} s')
    return wait


@pytest.fixture
def clip():
    return os.path.join(DATA, 'front.mp4')
