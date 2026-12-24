"""The helper that starts by itself. On Windows with the real list of startup apps, under a name of its own."""
import json
import os
import socket
import sys
import time

import pytest

from streamavatar import autostart as A, link as L, models
from streamavatar.metrics import Metrics

CODE = 'ABCD-EFGH-JKMN'


class Main:
    cfg, body_model = {'link': {'priority': True, 'screen_mbps': 18}}, 'full'

    def __init__(self):
        self.metrics = Metrics()


@pytest.fixture
def laptop(tmp_path, monkeypatch):
    """A main computer that waits, and a laptop's own folder and list of startup apps."""
    m = os.path.join(models.root(), 'models')
    monkeypatch.setenv('STREAMAVATAR_MODELS', os.environ.get('STREAMAVATAR_MODELS', m))
    monkeypatch.setenv('STREAMAVATAR_HOME', str(tmp_path))
    monkeypatch.setattr(A, 'NAME', 'Stream Avatar test')
    monkeypatch.setattr(A, 'others', lambda: [])
    if sys.platform != 'win32':
        reg = {}

        def fake(key, value=None, delete=False):
            if delete:
                reg.pop(key, None)
            elif value is not None:
                reg[key] = value
            else:
                return reg.get(key)
        monkeypatch.setattr(A, '_reg', fake)
    s = L.LinkServer(Main(), 0, CODE)
    monkeypatch.setattr(L, 'PORT', s.port)
    monkeypatch.setattr(L, 'ways_out', lambda: [('127.0.0.1', '127.0.0.1')])
    yield s
    A.off()
    s._stop = True
    s.sock.close()


def test_from_the_code_to_a_helper_that_starts_by_itself(laptop, monkeypatch, capsys, until, tmp_path):
    said = iter(['too short', 'ZZZZ-ZZZZ-ZZZZ', CODE.lower().replace('-', ' ')])
    monkeypatch.setattr('builtins.input', lambda q='': next(said))
    A.on()
    out = capsys.readouterr().out
    assert 'not a whole code' in out and 'did not take that code' in out and 'Main computer:      connected' in out and 'Starts at sign-in:  yes\n' in out, out
    assert until(lambda: laptop.peers, 10) and laptop.peers[0].role == 'worker'
    c = A.entry()
    assert A.SCRIPT in c and len(c) <= 260 and 'ABCD' not in c.upper() and 'EFGH' not in c.upper()
    assert CODE not in (tmp_path / 'helper.log').read_text(encoding='utf-8') and not list(tmp_path.glob('*.new'))
    first = A.process()

    A.start()  # a second one sees the first and ends
    time.sleep(3)
    assert A.process().pid == first.pid and len(laptop.peers) == 1

    A.on()  # after an update: a new one takes over, and nobody is asked again
    assert A.process().pid != first.pid and 'connected' in capsys.readouterr().out

    first = A.process()
    A.main('stop') if sys.platform == 'win32' else A.stop()
    assert not A.process() and A.entry() and until(lambda: not laptop.peers, 10)
    A.off()
    assert A.entry() is None and L.paired()['code'] and first.pid not in __import__('psutil').pids()


def test_it_waits_for_a_main_computer_that_is_not_on_yet(tmp_path, laptop, until):
    port = laptop.port
    laptop._stop = True
    laptop.sock.close()
    L.remember('127.0.0.1', port, CODE)
    A._reg(A.RUN, value=A.command())
    A.start()
    assert until(lambda: 'No connection' in str(A._read().get('state')) or 'Waiting' in str(A._read().get('state')), 60), A._read()
    late = L.LinkServer(Main(), port, CODE)
    try:
        assert until(lambda: late.peers, 40)
        assert until(lambda: A._read()['state'] == 'connected', 5)
    finally:
        late._stop = True
        late.sock.close()


def test_the_main_computer_answers_whoever_asks(laptop):
    assert L.find(3, listen=False) == ('127.0.0.1', laptop.port)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(1.5)
        s.sendto(b'something else', ('127.0.0.1', laptop.port))
        with pytest.raises(OSError):
            s.recvfrom(100)


def test_a_turned_off_entry_and_a_wrong_note(laptop, tmp_path):
    A._reg(A.RUN, value='"C:\\other\\pythonw.exe" x')
    assert not A.switched_off() and not A.process()
    (tmp_path / 'helper.json').write_text(json.dumps({'pid': os.getpid(), 'since': time.time()}))
    assert not A.process()  # another program has that number now, and must never be ended
    assert not A.stop()
