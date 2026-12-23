"""Local web server: the control page, the renderer's connection, and the API. This computer only."""
import asyncio
import json
import os
import secrets
import struct
import threading
import time
from collections import deque

from aiohttp import WSMsgType, web

from . import guide
from .api import call

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'webroot')


class Server:
    def __init__(self, app):
        self.app, self.port = app, app.cfg['port']
        self.token = secrets.token_urlsafe(24)
        self.stage, self.stage_info, self.stage_stats, self.last_need = None, {}, {}, None
        self.viewers, self.readers = set(), []
        self.loop, self.ready, self.error, self.limits = None, threading.Event(), None, {}
        self._thread = threading.Thread(target=self._run, name='server', daemon=True)

    def start(self):
        self._thread.start()
        self.ready.wait(10)
        if self.error:
            raise RuntimeError(self.error)
        return self

    def stop(self):
        if self.loop:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(3)

    @property
    def address(self):
        return f'http://127.0.0.1:{self.port}'

    @property
    def page(self):
        """The control page with its key. The part after # stays in the browser, and the page alone can do nothing."""
        return f'{self.address}/#{self.token}'

    def _run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        a = web.Application(middlewares=[self._guard], client_max_size=1 << 20)
        R = a.router
        R.add_get('/', self._page('control.html'))
        R.add_get('/stage', self._page('stage.html'))
        R.add_get('/ws/stage', self._stage)
        R.add_get('/avatar.vrm', self._avatar)
        R.add_get('/skin', self._skin)
        R.add_get('/api/status', self._get(self.app.status))
        R.add_get('/api/config', self._get(lambda: self.app.cfg.data))
        R.add_get('/api/diagnose', self._get(self.app.diagnose))
        R.add_get('/api/events', self._get(lambda: list(self.app.metrics.events)))
        R.add_get('/metrics', self._metrics)
        R.add_get('/preview.jpg', self._preview)
        R.add_post('/api/config', self._post(lambda d: self.app.change(d)))
        R.add_post('/api/undo', self._post(lambda d: self.app.undo()))
        R.add_post('/api/action', self._post(self.app.action))
        for n in ('stage.bundle.js', 'stagepage.js', 'control.js'):
            R.add_get('/' + n, self._page(n))
        R.add_post('/api/v1/{name}', self._v1)
        R.add_get('/deck/do', self._deck_do)
        R.add_get('/ws/deck', self._deck)
        R.add_get('/subtitles', self._page('subtitles.html'))
        R.add_get('/guide', self._guide)
        R.add_get('/guide/{name}', self._guide)
        R.add_get('/ws/view', self._view)
        R.add_get('/ws/pose', self._pose)
        runner = web.AppRunner(a, access_log=None)
        try:
            self.loop.run_until_complete(runner.setup())
            self.loop.run_until_complete(web.TCPSite(runner, '127.0.0.1', self.port).start())
        except OSError:
            self.error = f'Port {self.port} is in use. Is the app already running? Otherwise change "port" in the settings.'
            self.ready.set()
            return
        job = self.loop.create_task(self._need())
        self.ready.set()
        self.loop.run_forever()
        job.cancel()
        self.loop.run_until_complete(asyncio.gather(job, return_exceptions=True))
        self.loop.run_until_complete(runner.cleanup())

    # ---- who may ask
    @web.middleware
    async def _guard(self, req, handler):
        # Web pages from elsewhere can reach local ports through your browser. Only our own address and page may.
        if req.host.split(':')[0] not in ('127.0.0.1', 'localhost'):
            raise web.HTTPForbidden(text='This address is for this computer only.')
        origin = req.headers.get('Origin')
        if origin and origin not in (self.address, f'http://localhost:{self.port}') and not (req.path == '/ws/deck' and self._deck_key(req)) and not (req.path == '/ws/pose' and self._pose_key(req)):
            raise web.HTTPForbidden(text='Requests from other web pages are refused.')
        p = req.path
        if p.startswith('/api/v1/') or p == '/metrics':
            key = req.headers.get('X-Key', '') or req.headers.get('Authorization', '').removeprefix('Bearer ')
            mine = self.allowed(req)
            req['level'] = 2 if mine else self.app.keys.level(key)
            req['by'] = 'you' if mine or self.app.keys.deck(key) else 'ai'
            if req['level'] < 0:
                return web.json_response({'ok': False, 'error': 'The key is missing or wrong. Keys are in data/api-keys.json.'}, status=403)
        elif (p.startswith('/api/') or p in ('/preview.jpg', '/avatar.vrm', '/skin')) and not self.allowed(req):
            return web.json_response({'ok': False, 'error': 'This is for the control page. Programs use /api/v1/.'}, status=403)
        r = await handler(req)
        if not r.prepared:
            r.headers['Cache-Control'] = 'no-store'
            r.headers['X-Frame-Options'] = 'DENY'
        return r

    def allowed(self, req):
        return secrets.compare_digest(req.headers.get('X-Key', '') or req.query.get('k', ''), self.token)

    # ---- plain handlers
    def _page(self, name):
        async def h(req):
            with open(os.path.join(ROOT, name), encoding='utf-8') as f:
                t = f.read()
            kind = 'text/javascript' if name.endswith('.js') else 'text/html'
            return web.Response(text=t, content_type=kind, charset='utf-8')
        return h

    async def _guide(self, req):
        t = guide.page(req.match_info.get('name', ''))
        if t is None:
            raise web.HTTPNotFound(text='There is no guide of that name.')
        return web.Response(text=t, content_type='text/html', charset='utf-8')

    def _get(self, fn):
        async def h(req):
            return web.json_response(await asyncio.get_running_loop().run_in_executor(None, fn), dumps=lambda x: json.dumps(x, default=float))
        return h

    def _post(self, fn):
        async def h(req):
            try:
                d = json.loads(await req.text() or '{}')
                r = await asyncio.get_running_loop().run_in_executor(None, fn, d)
            except (ValueError, RuntimeError) as e:
                return web.json_response({'ok': False, 'error': str(e)}, status=400)
            return web.json_response({'ok': True, **(r or {})})
        return h

    async def _v1(self, req):
        name, now = req.match_info['name'], time.monotonic()
        lim = self.limits.setdefault('raw' if name == 'raw_pose' else 'call', deque(maxlen=60 if name == 'raw_pose' else 20))
        if len(lim) == lim.maxlen and now - lim[0] < 1:
            return web.json_response({'ok': False, 'error': 'Too many calls. Slow down.'}, status=429)
        lim.append(now)
        try:
            d = json.loads(await req.text() or '{}')
            r = await asyncio.get_running_loop().run_in_executor(None, call, self.app, name, d, req['level'], req['by'])
        except PermissionError as e:
            return web.json_response({'ok': False, 'error': str(e)}, status=403)
        except (ValueError, RuntimeError) as e:
            return web.json_response({'ok': False, 'error': str(e)}, status=400)
        return web.json_response({'ok': True, **r}, dumps=lambda x: json.dumps(x, default=float))

    # ---- stream decks and other buttons
    def _deck_run(self, d):
        text, mode = str(d.get('command', ''))[:600], d.get('mode', 'once')
        if mode == 'release':
            return self.app.performer.release(text, 'you')
        if mode not in ('once', 'toggle', 'hold'):
            raise ValueError('mode is once, toggle, hold or release.')
        if text == 'stop everyone':
            return self.app.performer.halt()
        return self.app.performer.run(text, 'you', mode)

    def _deck_key(self, req):
        return self.app.keys.deck(req.query.get('key', '') or req.headers.get('X-Key', ''))

    async def _deck_do(self, req):
        """For decks that can only open an address: /deck/do?key=...&command=gesture wave"""
        if not self._deck_key(req):
            return web.json_response({'ok': False, 'error': 'The deck key is missing or wrong.'}, status=403)
        try:
            r = await asyncio.get_running_loop().run_in_executor(None, self._deck_run, dict(req.query))
        except ValueError as e:
            return web.json_response({'ok': False, 'error': str(e)}, status=400)
        return web.json_response({'ok': True, **r})

    def deck_state(self):
        p = self.app.performer
        now = time.monotonic()
        return {'type': 'state', 'live': any(s.state == 'live' for s in self.app.sources), 'stopped': p.halted, 'strength': p.strength, 'recording': p.recorder is not None,
                'playing': sorted(m.get('text_', '') for m in dict(p.moves).values() if m.get('text_') and now - m['t'] < m['seconds'])}

    async def _deck(self, req):
        """Live buttons: send {"id": 1, "command": "...", "mode": "toggle"}; the state comes whenever it changes."""
        ws = web.WebSocketResponse(max_msg_size=16384, heartbeat=20)
        await ws.prepare(req)
        if not self._deck_key(req):
            await ws.close(code=4003, message=b'The deck key is missing or wrong.')
            return ws

        async def watch():
            last = None
            while not ws.closed:
                s = self.deck_state()
                if s != last:
                    last = s
                    await ws.send_json(s)
                await asyncio.sleep(0.1)
        job = asyncio.create_task(watch())
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    continue
                a = {'type': 'answer'}
                try:
                    d = json.loads(m.data)
                    a['id'] = d.get('id')
                    if d.get('ask') == 'moves':
                        a['moves'] = call(self.app, 'moves', {}, 0, 'you')
                    else:
                        await asyncio.get_running_loop().run_in_executor(None, self._deck_run, d)
                    a['ok'] = True
                except (ValueError, AttributeError) as e:
                    a.update(ok=False, error=str(e))
                await ws.send_json(a)
        except (ConnectionError, RuntimeError):
            pass
        finally:
            job.cancel()
        return ws

    # ---- subtitles
    async def _view(self, req):
        ws = web.WebSocketResponse(max_msg_size=1024, heartbeat=20)
        await ws.prepare(req)
        if not self.app.keys.view(req.query.get('k', '')):
            await ws.close(code=4003, message=b'Copy the link from the control page again.')
            return ws
        self.viewers.add(ws)
        try:
            p = self.app.plugins.get('subtitles')
            if p:
                await ws.send_json(p.look())
            async for _ in ws:
                pass
        finally:
            self.viewers.discard(ws)
        return ws

    def to_viewers(self, d):
        async def go():
            for w in list(self.viewers):
                try:
                    await w.send_json(d)
                except (ConnectionError, RuntimeError):
                    self.viewers.discard(w)
        if self.loop and self.viewers:
            asyncio.run_coroutine_threadsafe(go(), self.loop)

    # ---- the pose, for programs of your own
    def _pose_key(self, req):
        return self.allowed(req) or self.app.keys.level(req.query.get('key', '') or req.headers.get('X-Key', '')) >= 0

    async def _pose(self, req):
        ws = web.WebSocketResponse(max_msg_size=1024, heartbeat=20)
        await ws.prepare(req)
        if not self._pose_key(req):
            await ws.close(code=4003, message=b'The key is missing or wrong. Keys are in data/api-keys.json.')
            return ws
        if len(self.readers) >= 8:
            await ws.close(code=4004, message=b'Eight programs are reading already.')
            return ws
        me = {'new': asyncio.Event(), 'pose': None, 'of': 'avatar' if req.query.get('of') == 'avatar' else 'you'}
        self.readers.append(me)

        async def send():
            while not ws.closed:
                await me['new'].wait()  # a slow reader misses poses in between and always gets the newest
                me['new'].clear()
                await ws.send_str(me['pose'])
        job = asyncio.ensure_future(send())
        try:
            async for _ in ws:
                pass
        finally:
            job.cancel()
            self.readers.remove(me)
        return ws

    def wants(self, of):
        return any(r['of'] == of for r in list(self.readers))

    def to_readers(self, of, m):
        d = m.message()
        d['joints'] = {k: [round(float(x), 4) for x in v] for k, v in m.joints.items()} if m.joints else None
        t = json.dumps(d, separators=(',', ':'))

        def go():
            for r in self.readers:
                if r['of'] == of:
                    r['pose'] = t
                    r['new'].set()
        self.loop.call_soon_threadsafe(go)

    async def _metrics(self, req):
        return web.Response(text=self.app.metrics.prometheus())

    async def _preview(self, req):
        b = await asyncio.get_running_loop().run_in_executor(None, self.app.preview.get)
        return web.Response(body=b, content_type='image/jpeg') if b else web.Response(status=204)

    async def _avatar(self, req):
        p = self.app.avatar_path()
        return web.FileResponse(p, headers={'Content-Type': 'model/gltf-binary'})

    async def _skin(self, req):
        p = self.app.skin_files(self.app.skin).get(req.query.get('m', ''))
        return web.FileResponse(p) if p else web.Response(status=404)

    # ---- the renderer
    async def _stage(self, req):
        ws = web.WebSocketResponse(max_msg_size=64 << 20, compress=False, heartbeat=20)
        await ws.prepare(req)
        if not self.allowed(req):
            await ws.close(code=4001, message=b'This page is opened by the app itself.')
            return ws
        if self.stage is not None and not self.stage.closed:
            await ws.close(code=4001, message=b'The avatar is already being drawn. One window draws for every output.')
            return ws
        self.stage, self.last_need = ws, None
        await ws.send_json(self.app.stage_config())
        try:
            async for m in ws:
                if m.type == WSMsgType.BINARY:
                    w, h, t, drawn, _ = struct.unpack_from('<IIdII', m.data)
                    if len(m.data) == w * h * 4 + 32:
                        self.app.hub.push(w, h, t, memoryview(m.data)[32:], drawn)
                elif m.type == WSMsgType.TEXT:
                    d = json.loads(m.data)
                    if d.get('type') == 'avatar':
                        self.stage_info = d
                        self.app.metrics.event('info' if d['ok'] else 'error', f"Avatar loaded: {d.get('name')}" if d['ok'] else f"Avatar problem: {d.get('error')}")
                    elif d.get('type') == 'stats':
                        self.stage_stats = d
                    self.app.on_stage(d)
        finally:
            if self.stage is ws:
                self.stage = None
        return ws

    async def _need(self):
        while True:
            need = (self.app.hub.wanted, bool(self.app.cfg['window']))
            if self.stage is not None and need != self.last_need:
                self.last_need = need
                await self._send({'type': 'need', 'frames': need[0], 'window': need[1]})
            await asyncio.sleep(0.1)

    async def _send(self, d):
        try:
            if self.stage is not None and not self.stage.closed:
                await self.stage.send_json(d)
        except (ConnectionError, RuntimeError):
            pass

    def to_stage(self, d):
        if self.stage is not None and self.loop:
            asyncio.run_coroutine_threadsafe(self._send(d), self.loop)
