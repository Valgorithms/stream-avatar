"""Everything besides pictures: tracking sent to other programs over OSC."""
import socket
import time

from pythonosc.osc_bundle_builder import IMMEDIATELY, OscBundleBuilder
from pythonosc.osc_message_builder import OscMessageBuilder


def message(address, *args):
    """args: floats, ints, strings, bytes. A plain Python int is sent as an OSC int, a float as an OSC float."""
    b = OscMessageBuilder(address)
    for a in args:
        b.add_arg(a, {bool: 'T' if a is True else 'F', int: 'i', float: 'f', str: 's', bytes: 'b'}[type(a)])
    return b.build()


class Osc:
    """Sends to one address. A computer that isn't answering is not an error with UDP; it is only counted."""

    def __init__(self, host, port):
        self.to = (socket.gethostbyname(host), port)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sent, self.last = 0, 0.0

    def send(self, *msgs):
        for m in msgs:
            self._out(m.dgram)

    def bundle(self, msgs, limit=1400):
        """Several messages in as few packets as fit a normal network packet."""
        b, size = OscBundleBuilder(IMMEDIATELY), 16
        for m in msgs:
            if size + m.size + 4 > limit and size > 16:
                self._out(b.build().dgram)
                b, size = OscBundleBuilder(IMMEDIATELY), 16
            b.add_content(m)
            size += m.size + 4
        if size > 16:
            self._out(b.build().dgram)

    def _out(self, d):
        try:
            self.s.sendto(d, self.to)
            self.sent += 1
            self.last = time.monotonic()
        except (BlockingIOError, ConnectionResetError):  # Windows reports an unopened port this way
            pass

    def close(self):
        self.s.close()
