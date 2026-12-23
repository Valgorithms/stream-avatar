"""A pretend second computer: the real helper program, joined over a made-up network. Its chip is this computer's processor."""
import os
import queue
import random
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

from .. import models

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# one way: usual ms, spread, share of messages that hang, how long they hang
# wifi_6ghz and wifi_5ghz are set to what two real computers measured, see docs/PERFORMANCE.md
NETS = {'cable': (0.3, 0.1, 0, 0), 'good_wifi': (1.5, 0.7, 0.002, 25), 'wifi_6ghz': (1.7, 0.4, 0.001, 100), 'wifi_5ghz': (3.9, 1.2, 0.001, 100),
        'poor_wifi': (6, 5, 0.03, 90), 'terrible_wifi': (25, 20, 0.1, 300)}


class Net:
    """Passes a connection on, late. Order is kept, as TCP does. net can be changed while it runs."""

    def __init__(self, to, net):
        self.to, self.net, self.server, self.open, self.down = to, net, socket.create_server(('127.0.0.1', 0)), [], False
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, name='pretend network', daemon=True).start()

    def _accept(self):
        while True:
            try:
                a, _ = self.server.accept()
                if self.down:
                    a.close()
                    continue
                b = socket.create_connection(('127.0.0.1', self.to))
            except OSError:
                if self.server.fileno() < 0:
                    return
                time.sleep(0.2)
                continue
            self.open = [x for x in self.open if x.fileno() >= 0] + [a, b]
            for x, y in ((a, b), (b, a)):
                x.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                threading.Thread(target=self._pass, args=(x, y), name='pretend network', daemon=True).start()

    def _pass(self, a, b):
        q = queue.Queue()

        def out():
            while True:
                at, d = q.get()
                time.sleep(max(0, at - time.monotonic()))
                try:
                    b.sendall(d) if d else b.shutdown(socket.SHUT_RDWR)
                except OSError:
                    return
                if not d:
                    return
        threading.Thread(target=out, name='pretend network', daemon=True).start()
        last = 0.0
        while True:
            try:
                d = a.recv(1 << 18)
            except OSError:
                d = b''
            usual, spread, share, hang = self.net
            last = max(last, time.monotonic() + max(0.05, random.gauss(usual, spread)) / 1000 + (hang / 1000 if random.random() < share else 0))
            q.put((last, d))
            if not d:
                return

    def cut(self, down=True):
        """Pull the plug. Nobody can join until it is back."""
        self.down = down
        if down:
            for x in self.open:
                try:
                    x.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.open = []

    def stop(self):
        self.cut()
        self.server.close()


class Laptop:
    """Joins app as a helper. The pairing is made for this run only and is reachable from this computer only."""

    def __init__(self, app, net='good_wifi'):
        from ..link import LinkServer
        self.app, self.home, code = app, tempfile.mkdtemp(prefix='streamavatar-pretend-'), secrets.token_hex(8)
        if app.link:
            app.link.stop()
        app.link = LinkServer(app, 0, code, host='127.0.0.1')
        self.net = Net(app.link.port, NETS[net])
        self.asleep = False
        with open(os.path.join(self.home, 'paired.json'), 'w', encoding='utf-8') as f:  # not on the command line, where other programs could read it
            f.write('{"host": "127.0.0.1", "port": %d, "code": "%s"}' % (self.net.port, code))
        os.chmod(f.name, 0o600)
        self.p = subprocess.Popen([sys.executable, '-m', 'streamavatar', 'help', '--host', '127.0.0.1', '--port', str(self.net.port), '--name', 'pretend laptop', '--device', 'CPU'], cwd=ROOT,
                                  env={**os.environ, 'STREAMAVATAR_HOME': self.home, 'STREAMAVATAR_MODELS': os.path.join(models.root(), 'models')}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def do(self, what):
        import psutil
        if what in NETS:
            self.net.net = NETS[what]
        elif what in ('cut', 'plug_in'):
            self.net.cut(what == 'cut')
        elif what in ('sleep', 'wake'):  # the whole program stands still, as when a lid closes
            p = psutil.Process(self.p.pid)
            p.suspend() if what == 'sleep' else p.resume()
            self.asleep = what == 'sleep'
        else:
            raise ValueError(f'What can happen to the laptop: {", ".join((*NETS, "cut", "plug_in", "sleep", "wake"))}.')

    def stop(self):
        self.p.kill()
        self.p.wait(5)
        self.net.stop()
        if self.app.link:
            self.app.link.stop()
            self.app.link = None
        shutil.rmtree(self.home, ignore_errors=True)
