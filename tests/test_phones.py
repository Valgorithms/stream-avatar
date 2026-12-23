"""A phone's browser as a camera: a real browser with a pretend camera, over HTTPS."""
import json
import ssl
import subprocess
import time

import pytest

from streamavatar.browser import find
from streamavatar.metrics import Metrics
from streamavatar.phones import Phones
from streamavatar.sources import Source, parse


def test_inputs():
    assert parse('phone')[:2] == ('phone', 1) and parse('phone:3')[:2] == ('phone', 3)


@pytest.fixture
def phones(port):
    p = Phones(port, Metrics(), '127.0.0.1')
    p.ip = '127.0.0.1'
    yield p
    p.stop()


def test_wrong_code_and_strange_data(phones, until):
    import asyncio

    import aiohttp
    c = ssl.create_default_context()
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE

    async def go(first, data=b''):
        async with aiohttp.ClientSession() as s, s.ws_connect(f'wss://127.0.0.1:{phones.port}/ws', ssl=c) as w:
            await w.send_str(first)
            m = await w.receive(timeout=5)
            if m.data == 'go':
                await w.send_bytes(data)
                await asyncio.sleep(.2)
                return 'go'
            return w.close_code
    assert asyncio.run(go(json.dumps({'camera': 1, 'code': 'x'}))) == 4003
    assert asyncio.run(go('nonsense')) == 4003
    assert asyncio.run(go(json.dumps({'camera': 9, 'code': phones.code}))) == 4003
    s = Source('phone').start()
    assert asyncio.run(go(json.dumps({'camera': 1, 'code': phones.code}), b'\xff\xd8\xff' + b'garbage' * 50)) == 'go'
    time.sleep(.3)
    assert s.decoded == 0 and s.state == 'waiting'  # not a picture: ignored, nothing breaks
    s.stop()


@pytest.mark.skipif(not find(), reason='needs Edge or Chrome')
def test_phone_browser_sends_its_camera(phones, until, tmp_path):
    s = Source('phone:2').start()
    b = subprocess.Popen([find(), '--headless', '--no-sandbox', f'--user-data-dir={tmp_path}', '--ignore-certificate-errors', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', phones.link(2)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until(lambda: s.decoded > 30, 30)
        assert s.fps > 8 and s.size[0] >= 480 and phones.status()['joined'] == [2]
        b.kill()
        until(lambda: s.state == 'waiting', 20)
    finally:
        b.kill()
        s.stop()


def test_qr_holds_the_link(phones):
    cv2 = pytest.importorskip('cv2')
    import io

    import numpy as np
    import segno
    want, got = phones.link(1), set()
    for size in (8, 7, 6, 5, 4, 3):  # OpenCV's reader misses about one good code in 300 at any one size; each link here is random
        buf = io.BytesIO()
        segno.make(want, error='m').save(buf, kind='png', scale=size, border=4)
        got.add(cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(np.frombuffer(buf.getvalue(), np.uint8), 1))[0])
    assert got - {''} == {want} and phones.qr(1).startswith('<?xml')
