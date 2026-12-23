"""Chat actions, against a stand-in for Twitch that follows its published messages."""
import asyncio
import json
import threading
import time

import pytest
from aiohttp import web

from streamavatar.chat import Director, actions
from streamavatar.chat.twitch import Twitch
from streamavatar.metrics import Metrics
from streamavatar.moves import Library
from streamavatar.performer import Performer

ACT = [{'on': 'chat', 'match': '!wave', 'run': 'gesture wave', 'cooldown': 10}, {'on': 'chat', 'match': '!bow', 'run': 'gesture bow', 'who': 'subs', 'cooldown': 0}, {'on': 'reward', 'match': 'Strike a pose', 'run': 'pose t_pose for 1', 'cooldown': 0},
       {'on': 'cheer', 'at_least': 100, 'run': 'emotion happy', 'cooldown': 0}, {'on': 'cheer', 'at_least': 500, 'run': 'gesture cheer', 'cooldown': 0}, {'on': 'raid', 'run': 'gesture bow', 'cooldown': 0}]


def cfg(**k):
    return {'on': True, 'client_id': 'abc', 'queue': 3, 'gap_seconds': 0, 'person_seconds': 15, 'actions': actions(ACT), **k}


@pytest.fixture
def d(tmp_path):
    p = Performer(Library(str(tmp_path)))
    x = Director(cfg(), p, Metrics())
    x._stop = True  # the tests look at the queue themselves
    x.wake.set()
    x.t.join(2)
    return x


def test_only_listed_words_do_anything(d):
    assert d.event('chat', 'a', '!wave please')['run'] == 'gesture wave'
    for t in ('wave', 'gesture bow', '!wave\u200b', '!WAVEE', 'stop', '!settings', '', '   ', '\x00' * 50, '!' * 5000):
        assert d.event('chat', 'b', t) is None


def test_who_may(d):
    assert d.event('chat', 'a', '!bow') is None
    assert d.event('chat', 'a', '!bow', ['subscriber']) and d.event('chat', 'm', '!bow', ['moderator'])


def test_cooldowns_queue_and_repeats(d):
    assert d.event('chat', 'a', '!wave', id='1', now=100)
    assert not d.event('chat', 'a', '!wave', id='1', now=200)  # delivered twice
    assert not d.event('chat', 'b', '!wave', now=105)  # the action rests
    assert not d.event('chat', 'a', '!bow', ['vip'], now=110)  # this person rests
    assert d.event('chat', 'b', '!wave', now=111) and d.event('chat', 'mod', '!wave', ['moderator'], now=112)
    assert not d.event('raid', 'z', amount=5, now=113)  # the queue is full
    assert not d.event('cheer', 'q', amount=50)


def test_more_bits_take_the_bigger_action(d):
    assert d.event('cheer', 'a', amount=700)['run'] == 'gesture cheer' and d.event('cheer', 'a', amount=100)['run'] == 'emotion happy' and d.event('cheer', 'a', amount=99) is None


def test_stop_and_pause_win(d):
    d.performer.halt()
    assert d.event('chat', 'a', '!wave') is None
    d.performer.halt(False)
    d.pause(True)
    assert d.event('chat', 'a', '!wave') is None
    d.pause(False)
    assert d.event('chat', 'a', '!wave')


@pytest.mark.parametrize('bad', [{'run': 'stop'}, {'run': 'param Tail 1'}, {'run': 'strength 2'}, {'run': 'fly'}, {'match': ''}, {'match': '!a b'}, {'who': 'me'}, {'on': 'whisper'}, {'cooldown': 'x'}, {'x': 1}])
def test_actions_are_checked(bad):
    with pytest.raises(ValueError):
        actions([{**ACT[0], **bad}])


class Mock:
    """Twitch as its documentation describes it."""

    def __init__(self):
        self.subs, self.ws, self.n, self.good, self.polls, self.log, self.posted = [], [], 0, {'t1'}, 0, [], []
        self.loop, self.ready = asyncio.new_event_loop(), threading.Event()
        threading.Thread(target=self.run, daemon=True).start()
        self.ready.wait(5)

    def run(self):
        asyncio.set_event_loop(self.loop)

        async def go():
            a = web.Application()
            for m, p, f in (('POST', '/id/device', self.device), ('POST', '/id/token', self.token), ('POST', '/id/revoke', self.ok), ('GET', '/id/validate', self.validate), ('POST', '/api/eventsub/subscriptions', self.sub), ('POST', '/api/chat/messages', self.message), ('GET', '/ws', self.sock)):
                a.router.add_route(m, p, f)
            r = web.AppRunner(a)
            await r.setup()
            s = web.TCPSite(r, '127.0.0.1', 0)
            await s.start()
            self.port = s._server.sockets[0].getsockname()[1]
            self.ready.set()
        self.loop.run_until_complete(go())
        self.loop.run_forever()

    async def ok(self, r):
        return web.json_response({})

    async def device(self, r):
        f = await r.post()
        self.log.append(('scopes', f['scopes']))
        assert 'client_secret' not in f
        return web.json_response({'device_code': 'dev', 'expires_in': 60, 'interval': 1, 'user_code': 'ABCDEFGH', 'verification_uri': 'https://www.twitch.tv/activate?public=true&device-code=ABCDEFGH'})

    async def token(self, r):
        f = await r.post()
        if f['grant_type'] == 'refresh_token':
            self.log.append(('refresh', f['refresh_token']))
            if f['refresh_token'] != 'r1':
                return web.json_response({'message': 'Invalid refresh token'}, status=400)
            self.good = {'t2'}
            return web.json_response({'access_token': 't2', 'refresh_token': 'r2', 'expires_in': 14400, 'scope': [], 'token_type': 'bearer'})
        self.polls += 1
        if self.polls < 2:
            return web.json_response({'status': 400, 'message': 'authorization_pending'}, status=400)
        return web.json_response({'access_token': 't1', 'refresh_token': 'r1', 'expires_in': 14400, 'scope': [], 'token_type': 'bearer'})

    async def validate(self, r):
        if r.headers['Authorization'].removeprefix('OAuth ') not in self.good:
            return web.json_response({'status': 401, 'message': 'invalid access token'}, status=401)
        return web.json_response({'client_id': 'abc', 'login': 'tester', 'user_id': '42', 'scopes': ['user:read:chat', 'channel:read:redemptions', 'bits:read'], 'expires_in': 5000})

    async def sub(self, r):
        d = await r.json()
        assert r.headers['Client-Id'] == 'abc' and d['transport']['method'] == 'websocket'
        self.subs.append((d['type'], d['transport']['session_id']))
        return web.json_response({}, status=202)

    async def message(self, r):
        d = await r.json()
        assert len(d['message']) <= 500
        self.posted.append((r.headers['Authorization'], d))
        return web.json_response({'data': [{'message_id': f'p{len(self.posted)}', 'is_sent': True, 'drop_reason': None}]})

    async def sock(self, r):
        ws = web.WebSocketResponse()
        await ws.prepare(r)
        self.n += 1
        self.ws.append(ws)
        await ws.send_json({'metadata': {'message_id': f'w{self.n}', 'message_type': 'session_welcome', 'message_timestamp': ''}, 'payload': {'session': {'id': f's{self.n}', 'status': 'connected', 'keepalive_timeout_seconds': 10, 'reconnect_url': None}}})
        async for _ in ws:
            pass
        return ws

    def push(self, typ, event, i, kind='notification', payload=None):
        m = {'metadata': {'message_id': i, 'message_type': kind, 'message_timestamp': '', 'subscription_type': typ, 'subscription_version': '1'}, 'payload': payload or {'subscription': {'type': typ, 'status': 'enabled'}, 'event': event}}
        asyncio.run_coroutine_threadsafe(self.ws[-1].send_json(m), self.loop).result(5)


class Mem:
    def __init__(self, d=None):
        self.mem = d

    def get(self):
        return self.mem

    def set(self, d):
        self.mem = d


def chat(text, i, **k):
    return ('channel.chat.message', {'broadcaster_user_id': '42', 'chatter_user_id': i, 'message': {'text': text}, 'badges': [], 'source_broadcaster_user_id': None, **k}, 'm' + i)


def test_the_whole_way(until, tmp_path):
    m, p = Mock(), Performer(Library(str(tmp_path)))

    class T(Twitch):
        ID, API, WS = f'http://127.0.0.1:{m.port}/id', f'http://127.0.0.1:{m.port}/api', f'ws://127.0.0.1:{m.port}/ws'
    t = T(cfg(person_seconds=0), p, Metrics(), Mem())
    try:
        until(lambda: 'Sign in' in t.state)
        c = t.sign_in()
        assert c['code'] == 'ABCDEFGH' and m.log[0][1] == 'bits:read channel:read:redemptions user:read:chat'  # nothing more than the actions need
        until(lambda: t.state == 'listening to tester', 10)
        assert {x for x, _ in m.subs} == {'channel.chat.message', 'channel.channel_points_custom_reward_redemption.add', 'channel.cheer', 'channel.raid'}
        m.push(*chat('!wave', '7'))
        until(lambda: 'gesture' in p.moves)
        assert p.moves['gesture']['by'] == 'chat'
        p.clear()
        m.push(*chat('!bow', '8', source_broadcaster_user_id='99', badges=[{'set_id': 'moderator', 'id': '1', 'info': ''}]))  # from another channel's shared chat
        m.push('channel.channel_points_custom_reward_redemption.add', {'user_id': '9', 'reward': {'title': 'Strike a Pose', 'id': 'r'}, 'user_input': 'stop'}, 'x1')
        until(lambda: 'pose' in p.moves)
        assert 'gesture' not in p.moves
        # Twitch moves the connection to another server: nothing is subscribed twice, and events keep coming.
        n = len(m.subs)
        m.push('', {}, 'r1', 'session_reconnect', {'session': {'id': 's1', 'status': 'reconnecting', 'reconnect_url': f'ws://127.0.0.1:{m.port}/ws'}})
        until(lambda: m.n == 2)
        time.sleep(.2)
        m.push('channel.cheer', {'user_id': '5', 'bits': 500, 'message': 'x'}, 'c1')
        until(lambda: 'gesture' in p.moves)
        assert len(m.subs) == n
        # The sign-in runs out while the connection drops: it is renewed without asking.
        m.good = set()
        asyncio.run_coroutine_threadsafe(m.ws[-1].close(), m.loop)
        until(lambda: m.n == 3 and t.state.startswith('listening'), 10)
        assert ('refresh', 'r1') in m.log and t.vault.get()['access'] == 't2'
        assert 't2' not in json.dumps(t.status())
    finally:
        t.stop()
        m.loop.call_soon_threadsafe(m.loop.stop)


def test_hang_up_before_hello_and_captions_without_actions(until, tmp_path):
    m, p = Mock(), Performer(Library(str(tmp_path)))
    rude = [2]

    class T(Twitch):
        ID, API, WS = f'http://127.0.0.1:{m.port}/id', f'http://127.0.0.1:{m.port}/api', f'ws://127.0.0.1:{m.port}/ws'

        async def _open(self, url):
            if rude[0]:  # the connection ends before Twitch says hello
                rude[0] -= 1

                class Gone:
                    async def receive(self, timeout=None):
                        import aiohttp
                        return aiohttp.WSMessage(aiohttp.WSMsgType.CLOSE, 4000, '')

                    async def close(self):
                        pass

                async def connect(*a, **k):
                    return Gone()
                keep, self.http.ws_connect = self.http.ws_connect, connect
                try:
                    return await super()._open(url)
                finally:
                    self.http.ws_connect = keep
            return await super()._open(url)
    t = T(cfg(actions=[]), p, Metrics(), Mem({'access': 't1', 'refresh': 'r1', 'client_id': 'abc'}), captions={'on': True, 'when': 'asked', 'account': 'mine', 'prefix': '[CC]'})
    try:
        until(lambda: t.state == 'listening to tester', 15)
        assert rude == [0] and {x for x, _ in m.subs} == {'channel.chat.message'}
        m.push(*chat('!cc', '7'))
        until(lambda: t.director.captions_until > time.monotonic())
    finally:
        t.stop()
        m.loop.call_soon_threadsafe(m.loop.stop)
