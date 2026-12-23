"""Real closed captions: OBS puts them inside the stream, and viewers switch them on in their player."""
import asyncio
import base64
import hashlib
import json
import threading
import time


def answer(password, salt, challenge):
    """OBS's own way of checking a password without sending it."""
    h = lambda t: base64.b64encode(hashlib.sha256(t.encode()).digest()).decode()
    return h(h(password + salt) + challenge)


class Captions:
    def __init__(self, cfg, metrics):
        self.cfg, self.metrics, self.state, self._stop = cfg, metrics, 'connecting', False
        self.loop, self.q, self.sent, self.round = asyncio.new_event_loop(), None, 0, 0
        threading.Thread(target=self._thread, name='obs captions', daemon=True).start()

    def _thread(self):
        asyncio.set_event_loop(self.loop)
        self.q = asyncio.Queue(20)
        self.task = self.loop.create_task(self._main())
        try:
            self.loop.run_until_complete(self.task)
        except asyncio.CancelledError:
            pass
        self.loop.close()

    def add(self, text):
        def put():
            if self.q.full():
                self.q.get_nowait()
            self.q.put_nowait((self.round, time.monotonic(), text))
        if self.q and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(put)

    def clear(self):
        """Take back everything that has not been sent."""
        self.round += 1

    async def _main(self):
        import aiohttp
        async with aiohttp.ClientSession() as s:
            while not self._stop:
                try:
                    async with s.ws_connect(f"ws://{self.cfg['host']}:{self.cfg['port']}", protocols=('obswebsocket.json',), heartbeat=20) as w:
                        hello = json.loads((await w.receive(timeout=5)).data)['d']
                        me = {'rpcVersion': 1, 'eventSubscriptions': 0}
                        if 'authentication' in hello:
                            a = hello['authentication']
                            me['authentication'] = answer(self.cfg['password'], a['salt'], a['challenge'])
                        await w.send_json({'op': 1, 'd': me})
                        r = await w.receive(timeout=5)
                        if r.type != aiohttp.WSMsgType.TEXT:
                            self.state = 'OBS refused the password' if w.close_code == 4009 else 'OBS refused the connection'
                            await asyncio.sleep(10)
                            continue
                        self.state = 'connected to OBS'
                        while not self._stop:
                            n, t, text = await self.q.get()
                            if time.monotonic() - t > 10:
                                continue  # a late caption is worse than none
                            for part in split(text, 90):
                                if n != self.round:
                                    break
                                await w.send_json({'op': 6, 'd': {'requestType': 'SendStreamCaption', 'requestId': str(self.sent), 'requestData': {'captionText': part}}})
                                d = json.loads((await w.receive(timeout=5)).data)['d']
                                ok = d['requestStatus']['result']
                                self.sent += ok
                                self.state = 'sending captions' if ok else 'OBS is not streaming yet'
                                if not ok:
                                    break
                                await asyncio.sleep(1.2)
                except (OSError, aiohttp.ClientError, TimeoutError, KeyError, ValueError, TypeError):
                    self.state = 'OBS is not answering. In OBS, turn on Tools, WebSocket Server Settings.'
                await asyncio.sleep(3)

    def stop(self):
        self._stop = True
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.task.cancel)


def split(text, n):
    """Pieces of at most n characters, cut between words."""
    out, line = [], ''
    for w in text.split():
        w = w[:n]
        if line and len(line) + 1 + len(w) > n:
            out.append(line)
            line = w
        else:
            line = f'{line} {w}'.strip()
    return out + [line] if line else out
