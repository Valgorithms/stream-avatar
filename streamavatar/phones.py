"""Phones and tablets as cameras, with nothing to install on them: they open a page and send their picture.

Browsers give a page the camera only over HTTPS, so the app makes its own certificate the first time. The phone will
warn that it doesn't know the certificate; that is expected on your own network. A device needs the code in the link,
and all it can do is send pictures.
"""
import asyncio
import datetime
import ipaddress
import json
import os
import secrets
import socket
import ssl
import threading
import time

from .models import home

PLACES, WAKE = {}, threading.Condition()  # camera number -> (count, JPEG bytes, arrived)
MOST = 4


def address():
    """This computer's address on the home network."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('192.0.2.1', 9))  # sends nothing; it only picks the network card
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()


def certificate(ip):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    pem = os.path.join(home(), 'phone-page.pem')
    if os.path.exists(pem):
        with open(pem, 'rb') as f:
            b = f.read()
        c = x509.load_pem_x509_certificate(b)
        names = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)
        if ipaddress.ip_address(ip) in names and c.not_valid_after_utc > datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=7):
            return pem
    k, now = ec.generate_private_key(ec.SECP256R1()), datetime.datetime.now(datetime.UTC)
    n = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Stream Avatar phone page')])
    c = (x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=390)).add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip)), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), True).sign(k, hashes.SHA256()))
    with os.fdopen(os.open(pem, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + c.public_bytes(serialization.Encoding.PEM))
    return pem


class Phones:
    def __init__(self, port, metrics, host='0.0.0.0'):
        self.port, self.metrics, self.host, self.ip = port, metrics, host, address()
        self.code, self.on, self.error, self.fails = secrets.token_urlsafe(9), {}, '', []
        self.loop, self.ready = None, threading.Event()
        threading.Thread(target=self._run, name='phone page', daemon=True).start()
        self.ready.wait(10)
        if self.error:
            raise OSError(self.error)

    def link(self, n=1):
        return f'https://{self.ip}:{self.port}/#{n}.{self.code}'

    def qr(self, n=1):
        import io

        import segno
        b = io.BytesIO()
        segno.make(self.link(n), error='m').save(b, kind='svg', scale=5, border=3, light='#fff')
        return b.getvalue().decode()

    def _run(self):
        from aiohttp import web
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        a = web.Application()
        a.router.add_get('/', self._page)
        a.router.add_get('/ws', self._ws)
        run = web.AppRunner(a, access_log=None)
        try:
            c = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
            c.load_cert_chain(certificate(self.ip))
            self.loop.run_until_complete(run.setup())
            self.loop.run_until_complete(web.TCPSite(run, self.host, self.port, ssl_context=c).start())
        except OSError as e:
            self.error = f'The phone page could not start on port {self.port}: {e.strerror or e}'
            self.ready.set()
            return
        self.ready.set()
        self.loop.run_forever()
        self.loop.run_until_complete(run.cleanup())

    async def _page(self, req):
        from aiohttp import web

        from .server import ROOT
        with open(os.path.join(ROOT, 'phone.html'), encoding='utf-8') as f:
            return web.Response(text=f.read(), content_type='text/html', charset='utf-8', headers={'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY'})

    async def _ws(self, req):
        from aiohttp import WSMsgType, web
        ws = web.WebSocketResponse(max_msg_size=3 << 20, heartbeat=10, compress=False)
        await ws.prepare(req)
        now = time.monotonic()
        self.fails = [t for t in self.fails if now - t < 60]
        try:
            d = json.loads((await ws.receive(timeout=5)).data)
            n = int(d['camera'])
            good = len(self.fails) < 10 and secrets.compare_digest(str(d['code']).encode(), self.code.encode()) and 1 <= n <= MOST
        except (ValueError, KeyError, TypeError, TimeoutError):
            good = False
        if not good:
            self.fails.append(now)
            await ws.close(code=4003, message=b'This link is old. Scan the code on the computer again.')
            return ws
        old = self.on.get(n)
        self.on[n] = ws
        if old:
            await old.close(code=4004, message=b'Another device took this place.')
        self.metrics.event('info', f'Phone camera {n} joined.')
        await ws.send_str('go')
        try:
            async for m in ws:
                if m.type == WSMsgType.BINARY and m.data[:3] == b'\xff\xd8\xff':
                    with WAKE:
                        PLACES[n] = (PLACES.get(n, (0,))[0] + 1, m.data, time.monotonic())
                        WAKE.notify_all()
                    await ws.send_str('ok')
        except (ConnectionError, RuntimeError):
            pass
        finally:
            if self.on.get(n) is ws:
                del self.on[n]
                self.metrics.event('warning', f'Phone camera {n} left.')
        return ws

    def status(self):
        return {'joined': sorted(self.on), 'port': self.port}

    def stop(self):
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)


def frames(n, stopped):
    """Pictures from one phone as they come: (JPEG bytes, arrival time), or None each second without one."""
    last = PLACES.get(n, (0,))[0]
    while not stopped():
        with WAKE:
            WAKE.wait_for(lambda: PLACES.get(n, (0,))[0] > last or stopped(), 1.0)
            f = PLACES.get(n)
        if f and f[0] > last:
            last = f[0]
            yield f[1], f[2]
        else:
            yield None
