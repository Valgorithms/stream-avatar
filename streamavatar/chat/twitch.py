"""Twitch: chat words, channel points, bits, subs, follows and raids, over Twitch's EventSub WebSocket.

Signing in uses Twitch's device code flow for public apps, so there is no secret in the program: you type a short code
on twitch.tv yourself. It asks only for what your actions need. The sign-in is kept in Windows' credential store.
"""
import asyncio
import json
import os
import threading
import time
from collections import deque
from urllib.parse import urlsplit

import aiohttp

from . import Director

SCOPES = {'chat': 'user:read:chat', 'reward': 'channel:read:redemptions', 'cheer': 'bits:read', 'sub': 'channel:read:subscriptions', 'follow': 'moderator:read:followers', 'raid': None}
STORE = 'Stream Avatar Twitch' + (f" ({os.environ['STREAMAVATAR_PERSONA']})" if os.environ.get('STREAMAVATAR_PERSONA') else '')


class Vault:
    """The sign-in, in the system's own credential store. Without one it lasts until the app closes."""

    def __init__(self, name='token'):
        self.mem, self.name = None, name

    def get(self):
        if self.mem is None:
            try:
                import keyring
                self.mem = json.loads(keyring.get_password(STORE, self.name) or 'null')
            except Exception:
                pass
        return self.mem

    def set(self, d):
        self.mem = d
        try:
            import keyring
            if d:
                keyring.set_password(STORE, self.name, json.dumps(d))
            else:
                keyring.delete_password(STORE, self.name)
        except Exception:
            return False
        return True


class SignInNeeded(Exception):
    pass


class Twitch:
    ID, API, WS = 'https://id.twitch.tv/oauth2', 'https://api.twitch.tv/helix', 'wss://eventsub.wss.twitch.tv/ws'

    def __init__(self, cfg, performer, metrics, vault=None, captions=None, other=None):
        self.cfg, self.metrics, self.vault = cfg, metrics, vault or Vault()
        # captions: subtitle settings, when lines go to chat. other: the sign-in of a second account that posts them.
        self.captions, self.other, self.mine = captions or {'on': False, 'account': 'mine'}, other or Vault('captions'), deque(maxlen=200)
        self.director = Director(cfg, performer, metrics)
        self.state, self.code, self.channel, self.missing, self.me = 'starting', None, '', [], None
        self.loop, self.task, self._stop = asyncio.new_event_loop(), None, False
        threading.Thread(target=self._thread, name='twitch', daemon=True).start()

    def _thread(self):
        asyncio.set_event_loop(self.loop)
        self.task = self.loop.create_task(self._main())
        try:
            self.loop.run_until_complete(self.task)
        except asyncio.CancelledError:
            pass
        self.loop.close()

    @property
    def scopes(self):
        return sorted({SCOPES[a['on']] for a in self.cfg['actions'] if SCOPES[a['on']]} | {'user:read:chat'} | ({'user:write:chat'} if self.captions['on'] and self.captions['account'] == 'mine' else set()))

    @property
    def asked(self):
        """Subtitles wait for a viewer to type !cc, so chat is read even without actions."""
        return bool(self.captions['on'] and self.captions.get('when') == 'asked')

    async def _json(self, method, url, **k):
        async with self.http.request(method, url, timeout=aiohttp.ClientTimeout(total=15), **k) as r:
            try:
                d = await r.json(content_type=None)
            except ValueError:
                d = {}
            return r.status, d if isinstance(d, dict) else {}

    # ---- signing in
    def sign_in(self, other=False):
        """Start the sign-in. Returns the code to type and where. other: for the account that only posts subtitles."""
        if not self.cfg['client_id']:
            raise ValueError('Enter your Twitch app\'s Client ID first. docs/CHAT.md shows how to get one.')
        try:
            return asyncio.run_coroutine_threadsafe(self._device(['user:write:chat'] if other else self.scopes, self.other if other else self.vault), self.loop).result(20)
        except (OSError, aiohttp.ClientError, TimeoutError):
            raise ValueError('Twitch could not be reached.') from None

    async def _device(self, scopes, vault):
        s, d = await self._json('POST', f'{self.ID}/device', data={'client_id': self.cfg['client_id'], 'scopes': ' '.join(scopes)})
        if s != 200:
            raise ValueError(f'Twitch refused: {d.get("message", s)}. Check the Client ID, and that the app is registered as Public.')
        u = str(d['verification_uri'])
        host = urlsplit(u).hostname or ''
        if not (u.startswith('https://') and (host == 'twitch.tv' or host.endswith('.twitch.tv'))):
            raise ValueError('Twitch answered with an unexpected address, so the sign-in was stopped.')
        self.code = {'code': d['user_code'], 'open': u, 'until': time.time() + int(d['expires_in'])}
        self.loop.create_task(self._wait_code(d, scopes, vault))
        return self.code

    async def _wait_code(self, d, scopes, vault):
        end, gap = time.monotonic() + int(d['expires_in']), max(1, int(d.get('interval', 5)))
        while time.monotonic() < end and not self._stop:
            await asyncio.sleep(gap)
            s, t = await self._json('POST', f'{self.ID}/token', data={'client_id': self.cfg['client_id'], 'scopes': ' '.join(scopes), 'device_code': d['device_code'], 'grant_type': 'urn:ietf:params:oauth:grant-type:device_code'})
            if s == 200 and t.get('access_token'):
                self._keep(t, vault)
                break
            if 'pending' not in str(t.get('message', '')):
                break
        self.code = None

    def _keep(self, t, vault):
        vault.set({'access': t['access_token'], 'refresh': t.get('refresh_token', ''), 'client_id': self.cfg['client_id']})

    def sign_out(self):
        t = self.vault.get()
        self.vault.set(None)
        self.vault.mem = None
        self.me = None
        if t:
            asyncio.run_coroutine_threadsafe(self._json('POST', f'{self.ID}/revoke', data={'client_id': t['client_id'], 'token': t['access']}), self.loop)
        return {}

    async def _refresh(self, vault=None):
        vault = vault or self.vault
        t = vault.get()
        if not t or not t.get('refresh'):
            raise SignInNeeded
        s, d = await self._json('POST', f'{self.ID}/token', data={'client_id': t['client_id'], 'grant_type': 'refresh_token', 'refresh_token': t['refresh']})
        if s in (400, 401):
            vault.set(None)
            vault.mem = None
            raise SignInNeeded
        if s != 200:
            raise OSError(f'Twitch answered {s}')
        self._keep(d, vault)

    async def _who(self):
        t = self.vault.get()
        if not t or t.get('client_id') != self.cfg['client_id']:
            raise SignInNeeded
        for again in (False, True):
            s, d = await self._json('GET', f'{self.ID}/validate', headers={'Authorization': f'OAuth {self.vault.get()["access"]}'})
            if s == 200:
                self.me, self.channel = d, d.get('login', '')
                return
            if s != 401 or again:
                raise OSError(f'Twitch answered {s}')
            await self._refresh()

    # ---- subtitles in chat
    async def post(self, text, other=False):
        if not self.me:
            raise ValueError('sign in to Twitch first')
        v = self.other if other else self.vault
        for again in (False, True):
            t = v.get()
            if not t:
                raise ValueError('sign in with the account that posts the subtitles')
            h = {'Authorization': f'Bearer {t["access"]}', 'Client-Id': self.cfg['client_id']}
            sender = self.me['user_id']
            if other:
                if not t.get('id'):
                    s, d = await self._json('GET', f'{self.ID}/validate', headers={'Authorization': f'OAuth {t["access"]}'})
                    if s == 200:
                        t['id'] = d['user_id']
                sender = t.get('id', '')
            s, d = await self._json('POST', f'{self.API}/chat/messages', headers=h, json={'broadcaster_id': self.me['user_id'], 'sender_id': sender, 'message': text})
            if s == 401 and not again:
                await self._refresh(v)
                continue
            r = (d.get('data') or [{}])[0]
            if s == 200 and r.get('is_sent'):
                self.mine.append(r.get('message_id'))
                return 'posting to chat'
            raise ValueError(f"Twitch did not post it: {(r.get('drop_reason') or {}).get('message') or d.get('message', s)}")

    # ---- listening
    async def _main(self):
        wait = 1
        async with aiohttp.ClientSession(headers={'User-Agent': 'stream-avatar'}) as self.http:
            while not self._stop:
                try:
                    await self._who()
                    await self._listen()
                    wait = 1
                except SignInNeeded:
                    self.state = 'Sign in to Twitch on the control page'
                    await asyncio.sleep(0.5)
                    continue
                except (OSError, aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as e:
                    self.state = f'Twitch is not connected: {str(e)[:100] or type(e).__name__}. Trying again.'
                    self.metrics.event('warning', 'The Twitch connection dropped. It reconnects by itself.')
                await asyncio.sleep(wait)
                wait = min(60, wait * 2)

    async def _open(self, url):
        ws = await self.http.ws_connect(url, max_msg_size=1 << 20, timeout=aiohttp.ClientWSTimeout(ws_close=5))
        r = await ws.receive(timeout=15)
        m = json.loads(r.data) if r.type == aiohttp.WSMsgType.TEXT else {'metadata': {'message_type': None}}
        if m['metadata']['message_type'] != 'session_welcome':
            await ws.close()
            raise OSError('Twitch did not say hello')
        return ws, m['payload']['session']

    async def _subscribe(self, session):
        me, hdr = self.me['user_id'], {'Authorization': f'Bearer {self.vault.get()["access"]}', 'Client-Id': self.cfg['client_id']}
        have, b = set(self.me.get('scopes') or []), {'broadcaster_user_id': me}
        want = {'chat': [('channel.chat.message', '1', {**b, 'user_id': me})], 'reward': [('channel.channel_points_custom_reward_redemption.add', '1', b)], 'cheer': [('channel.cheer', '1', b)],
                'sub': [('channel.subscribe', '1', b), ('channel.subscription.message', '1', b)], 'follow': [('channel.follow', '2', {**b, 'moderator_user_id': me})], 'raid': [('channel.raid', '1', {'to_broadcaster_user_id': me})]}
        kinds, self.missing = {a['on'] for a in self.cfg['actions']} | ({'chat'} if self.asked else set()), []
        n = 0
        for k in sorted(kinds):
            if SCOPES[k] and SCOPES[k] not in have:
                self.missing.append(k)
                continue
            for typ, ver, cond in want[k]:
                s, d = await self._json('POST', f'{self.API}/eventsub/subscriptions', headers=hdr, json={'type': typ, 'version': ver, 'condition': cond, 'transport': {'method': 'websocket', 'session_id': session}})
                if s == 401:
                    await self._refresh()
                    raise OSError('the sign-in was renewed')
                if s not in (202, 409):
                    self.missing.append(k)
                    self.metrics.event('warning', f'Twitch refused "{k}" events: {str(d.get("message", s))[:120]}')
                else:
                    n += 1
        return n

    async def _listen(self):
        if not self.cfg['actions'] and not self.asked:
            self.state = 'Signed in. Add an action to start listening.'
            await asyncio.sleep(3)
            return
        ws, ses = await self._open(self.WS)
        try:
            if not await self._subscribe(ses['id']):
                self.state = 'Sign in again: your actions need more permissions'
                await asyncio.sleep(10)
                return
            self.state, quiet, checked = f'listening to {self.channel}', float(ses.get('keepalive_timeout_seconds') or 10) + 5, time.monotonic()
            while not self._stop:
                m = await ws.receive(timeout=quiet)
                if m.type != aiohttp.WSMsgType.TEXT:
                    raise OSError(f'Twitch closed the connection ({ws.close_code})')
                d = json.loads(m.data)
                k = d['metadata']['message_type']
                if k == 'notification':
                    self._event(d)
                elif k == 'session_reconnect':
                    new, _ = await self._open(d['payload']['session']['reconnect_url'])  # subscriptions move along by themselves
                    await ws.close()
                    ws = new
                elif k == 'revocation':
                    self.metrics.event('warning', f"Twitch ended {d['payload']['subscription']['type']}: {d['payload']['subscription']['status']}")
                    raise SignInNeeded
                if time.monotonic() - checked > 3600:  # Twitch asks apps to check their sign-in every hour
                    checked = time.monotonic()
                    await self._who()
        finally:
            await ws.close()

    def _event(self, d):
        t, e, i = d['metadata']['subscription_type'], d['payload']['event'], d['metadata']['message_id']
        go = self.director.event
        if t == 'channel.chat.message':
            other = e.get('source_broadcaster_user_id')
            if other and other != e.get('broadcaster_user_id'):
                return  # a shared chat: these people are in somebody else's channel
            p = self.captions.get('prefix', '')
            if e.get('message_id') in self.mine or self.captions['on'] and p and e['message']['text'].startswith(p) and e.get('chatter_user_id') in (self.me['user_id'], (self.other.get() or {}).get('id')):
                return  # our own subtitles must not set anything off
            go('chat', e.get('chatter_user_id', ''), e['message']['text'], [b['set_id'] for b in e.get('badges') or []], id=i)
        elif t.startswith('channel.channel_points'):
            go('reward', e.get('user_id', ''), e['reward']['title'], id=i)
        elif t == 'channel.cheer':
            go('cheer', e.get('user_id') or '', amount=int(e.get('bits') or 0), id=i)
        elif t in ('channel.subscribe', 'channel.subscription.message'):
            go('sub', e.get('user_id', ''), id=i)
        elif t == 'channel.follow':
            go('follow', e.get('user_id', ''), id=i)
        elif t == 'channel.raid':
            go('raid', e.get('from_broadcaster_user_id', ''), amount=int(e.get('viewers') or 0), id=i)

    def status(self):
        return {'site': 'Twitch', 'state': self.state, 'channel': self.channel, 'code': self.code, 'needs_permission': self.missing, **self.director.status()}

    def stop(self):
        self._stop = True
        self.director.stop()
        if self.task and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.task.cancel)
