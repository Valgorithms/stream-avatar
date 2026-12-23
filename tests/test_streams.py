"""Every kind of video input, read over a real connection on this computer, including drops and wrong addresses."""
import http.server
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

import av
import cv2
import numpy as np
import pytest

from streamavatar.sources import Source, SourceError, parse, redact

FF = shutil.which('ffmpeg')
need_ff = pytest.mark.skipif(not FF, reason='needs the ffmpeg program to play the sender')


def ff(*a):
    return subprocess.Popen([FF, '-v', 'error', '-re', '-stream_loop', '-1', *a], stdin=subprocess.DEVNULL)


def test_parse():
    assert parse('0')[:2] == ('camera', 0)
    assert parse('camera:2')[:2] == ('camera', 2)
    assert parse('screen:10,20,300,400')[:2] == ('screen', [10, 20, 300, 400])
    assert parse('rtsp://cam/live')[0] == 'url'
    assert parse(r'C:\Videos\me.mp4')[0] == 'file'
    assert parse('listen:rtmp')[1].startswith('rtmp://0.0.0.0:1935')
    for bad in ('', '  ', 'gopher://x', 'concat://a'):
        with pytest.raises(SourceError):
            parse(bad)


def test_passwords_never_show():
    assert 'secret' not in redact('rtsp://me:secret@10.0.0.2/live')


def test_file_plays_at_its_own_speed(clip, until):
    s = Source(clip, loop=False).start()
    until(lambda: s.decoded >= 24)
    t = time.monotonic()
    until(lambda: s.decoded >= 48)
    assert 0.7 < time.monotonic() - t < 1.4
    s.stop()


def test_only_the_newest_frame_is_kept(clip, until):
    s = Source(clip).start()
    f = until(lambda: s.wait(-1, 1))
    time.sleep(0.6)
    g = s.wait(f.n, 1)
    assert g.n > f.n + 5 and time.monotonic() - g.t < 0.12
    s.stop()


class Mjpeg(http.server.BaseHTTPRequestHandler):
    """What a phone's IP camera app sends. drop: hang up after this many pictures."""
    drop, hits, auth = 10 ** 9, 0, None

    def do_GET(self):
        type(self).hits += 1
        if self.auth and self.headers.get('Authorization') != self.auth:
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="cam"')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
        self.end_headers()
        try:
            for i in range(self.drop):
                img = np.full((240, 320, 3), i * 5 % 255, np.uint8)
                j = cv2.imencode('.jpg', img)[1].tobytes()
                self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n' % len(j) + j + b'\r\n')
                time.sleep(0.03)
        except OSError:
            pass

    def log_message(self, *a):
        pass


def serve(port, **k):
    h = type('H', (Mjpeg,), k)
    s = http.server.ThreadingHTTPServer(('127.0.0.1', port), h)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, h


def test_phone_camera_app(port, until):
    srv, _ = serve(port)
    s = Source(f'http://127.0.0.1:{port}/video').start()
    until(lambda: s.decoded > 40)
    assert s.size == (320, 240) and s.fps > 15
    s.stop()
    srv.shutdown()


def test_dropped_stream_comes_back_by_itself(port, until):
    srv, h = serve(port, drop=25)
    s = Source(f'http://127.0.0.1:{port}/video').start()
    until(lambda: h.hits >= 3 and s.decoded > 55, 15)
    assert s.reconnects >= 2
    s.stop()
    srv.shutdown()


def test_password_needed_is_explained(port, until):
    srv, _ = serve(port, auth='Basic bWU6cHc=')
    s = Source(f'http://127.0.0.1:{port}/video').start()
    until(lambda: s.state == 'reconnecting')
    assert 'user name and password' in s.detail
    s.stop()
    s = Source(f'http://me:pw@127.0.0.1:{port}/video').start()
    until(lambda: s.decoded > 5)
    s.stop()
    srv.shutdown()


def test_nothing_there_is_explained(port, until):
    s = Source(f'rtsp://127.0.0.1:{port}/x').start()
    until(lambda: s.state == 'reconnecting', 20)  # on Windows FFmpeg waits its full ten seconds
    assert 'Nothing is streaming' in s.detail
    s.stop()
    s = Source('nowhere.mp4').start()
    until(lambda: s.state == 'reconnecting')
    assert 'not there' in s.detail
    s.stop()


def test_silent_stream_times_out(port, until):
    """A camera that accepts the call and then says nothing must not hang the app."""
    q = socket.create_server(('127.0.0.1', port))
    s = Source(f'http://127.0.0.1:{port}/video').start()
    until(lambda: s.state == 'reconnecting', 14)
    s.stop()
    q.close()


@need_ff
def test_obs_or_phone_can_push_rtmp(clip, port, until):
    s = Source(f'listen:rtmp:{port}').start()
    until(lambda: s.state == 'waiting')
    time.sleep(0.4)
    p = ff('-i', clip, '-c', 'copy', '-f', 'flv', f'rtmp://127.0.0.1:{port}/live/avatar')
    try:
        until(lambda: s.decoded > 40, 15)
    finally:
        p.kill()
        s.stop()


@need_ff
def test_udp_stream(clip, port, until):
    s = Source(f'listen:udp:{port}').start()
    time.sleep(0.4)
    p = ff('-i', clip, '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-g', '24', '-f', 'mpegts', f'udp://127.0.0.1:{port}?pkt_size=1316')
    try:
        until(lambda: s.decoded > 40, 15)
        assert s.size == (640, 480)
    finally:
        p.kill()
        s.stop()


def gst():
    for py in ('/usr/bin/python3', '/usr/bin/python3.12'):
        if os.path.exists(py) and subprocess.run([py, '-c', 'import gi; gi.require_version("GstRtspServer","1.0")'], capture_output=True).returncode == 0:
            return py


GST = gst() if sys.platform != 'win32' else None
RTSP = '''
import gi, sys
gi.require_version('Gst', '1.0'); gi.require_version('GstRtspServer', '1.0')
from gi.repository import Gst, GstRtspServer, GLib
Gst.init(None)
s = GstRtspServer.RTSPServer(); s.set_address('127.0.0.1'); s.set_service(sys.argv[1])
f = GstRtspServer.RTSPMediaFactory(); f.set_launch('( videotestsrc is-live=true ! video/x-raw,width=320,height=240,framerate=25/1 ! x264enc tune=zerolatency key-int-max=25 ! rtph264pay name=pay0 pt=96 )')
f.set_shared(True); s.get_mount_points().add_factory('/live', f); s.attach(None); GLib.MainLoop().run()
'''


@pytest.mark.skipif(not GST, reason='needs GStreamer\'s RTSP server')
def test_network_camera_rtsp(port, until):
    env = {**os.environ, 'PYTHONPATH': ''}
    p = subprocess.Popen([GST, '-c', RTSP, str(port)], env=env)
    time.sleep(1)
    s = Source(f'rtsp://127.0.0.1:{port}/live').start()
    try:
        until(lambda: s.decoded > 40, 15)
        p.kill()  # someone unplugs the camera
        until(lambda: s.state == 'reconnecting', 12)
        n = s.decoded
        p = subprocess.Popen([GST, '-c', RTSP, str(port)], env=env)
        until(lambda: s.decoded > n + 10, 15)
    finally:
        p.kill()
        s.stop()


def test_colours_survive_the_short_cut(clip):
    """Cut-outs made straight from the video's planes match a full conversion."""
    from streamavatar.picture import Picture
    with av.open(clip) as b:
        f = next(b.decode(video=0))
    p, full = Picture.from_av(f), Picture(f.to_ndarray(format='rgb24'))
    assert p.rgb is None
    m = np.array([[1.3, 0.2, 90], [-0.2, 1.3, 60]], np.float32)
    a, b = p.cut(m, (256, 256)).astype(int), full.cut(m, (256, 256)).astype(int)
    assert np.abs(a - b).mean() < 3
