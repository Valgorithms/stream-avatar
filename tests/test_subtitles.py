"""Subtitles from real (computer-spoken) speech to the page viewers see, OBS captions and chat."""
import asyncio
import io
import json
import shutil
import subprocess
import threading
import time
import wave

import numpy as np
import pytest
from test_app import free, make
from test_chat import Mem, Mock, cfg, chat

from streamavatar.chat.captions import Poster
from streamavatar.chat.twitch import Twitch
from streamavatar.config import DEFAULTS, Config
from streamavatar.metrics import Metrics
from streamavatar.moves import Library
from streamavatar.performer import Performer
from streamavatar.plugins.obs import Captions, answer, split
from streamavatar.plugins.subtitles import fix
from streamavatar.speech import RATE, Cutter


def test_words():
    w = {'mick a': 'Mika', 'dwarfs': 'dwarves'}
    assert fix('This is mick a with the DWARFS', w, []) == 'This is Mika with the dwarves'
    assert fix('foomick arns', w, []) == 'foomick arns'  # only whole words
    assert fix('My street is Elm Road.', {}, ['elm road']) == '' and fix('Elm Roads', {}, ['elm road']) == 'Elm Roads'
    assert fix('a \\1 b', {'b': '\\1$'}, []) == 'a \\1 \\1$'


def test_split():
    assert split('one two three', 7) == ['one two', 'three'] and split('', 5) == [] and all(len(x) <= 5 for x in split('abcdefghij kl', 5))


def voice(s, level=.1):
    t = np.arange(int(RATE * s)) / RATE
    return (level * np.sin(2 * np.pi * 180 * t) * (.6 + .4 * np.sin(2 * np.pi * 4 * t))).astype(np.float32)


def quiet(s, level=.0008):
    return np.random.default_rng(0).normal(0, level, int(RATE * s)).astype(np.float32)


def cuts(x):
    c, out = Cutter(), []
    for i in range(0, len(x), 700):
        out += c.feed(x[i:i + 700])
    return [round(len(s) / RATE, 1) for s in out]


def test_only_speech_reaches_the_model():
    assert cuts(quiet(20)) == []
    got = cuts(np.concatenate([quiet(2), voice(1.5), quiet(2), voice(2), quiet(2)]))
    assert len(got) == 2 and 1.5 <= got[0] <= 2.6 and 2 <= got[1] <= 3
    assert len(cuts(np.concatenate([quiet(1), voice(40), quiet(2)]))) <= 4  # somebody who never pauses still gets lines
    assert cuts(np.concatenate([quiet(2, .02), quiet(20, .02)])) in ([], cuts(quiet(22, .02)))


ESPEAK = shutil.which('espeak-ng') or shutil.which('espeak')


def speak(path, *lines):
    x = [np.zeros(RATE, np.float32)]
    for s in lines:
        w = wave.open(io.BytesIO(subprocess.run([ESPEAK, '-v', 'en-us', '-s', '150', '--stdout', s], capture_output=True, check=True).stdout))
        a = np.frombuffer(w.readframes(10 ** 9), np.int16).astype(np.float32) / 32768
        x += [np.interp(np.arange(0, len(a) / w.getframerate(), 1 / RATE), np.arange(len(a)) / w.getframerate(), a), np.zeros(int(RATE * 1.2))]
    with wave.open(str(path), 'wb') as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.concatenate(x) * 32767).astype(np.int16).tobytes())


@pytest.mark.skipif(not ESPEAK, reason='needs espeak to speak')
def test_from_sound_to_the_page(until, tmp_path):
    f = tmp_path / 'talk.wav'
    speak(f, 'Hello everyone and welcome back to the stream.', 'Today we are fixing the electricity in the old mining town.', 'My secret password is banana.')
    a = make(free(), free(), avatar='off', audio={'input': str(f)}, subtitles={'on': True, 'words': {'mining': 'MINING'}, 'block': ['banana'], 'show_seconds': 2.0}).start()
    got = []

    async def watch():
        import aiohttp
        async with aiohttp.ClientSession() as s, s.ws_connect(f'{a.server.address}/ws/view?k={a.keys.keys["view"]}') as w:
            async for m in w:
                got.append(json.loads(m.data))
    threading.Thread(target=lambda: asyncio.run(watch()), daemon=True).start()
    try:
        until(lambda: sum(x['type'] == 'line' for x in got) >= 2, 30)
        time.sleep(4)
        t = ' '.join(x['text'] for x in got if x['type'] == 'line')
        assert got[0]['type'] == 'look' and 'back to the stream' in t and 'MINING town' in t
        assert 'banana' not in t.lower() and 'banana' not in json.dumps(a.status()).lower()
        assert a.lips.ear.track  # the mouth heard the same sound
        a.performer.say('This is a typed line', by='you')  # known text needs no listening
        until(lambda: got[-1].get('text') == 'This is a typed line', 3)
        a.performer.run('subtitles hide', 'you')
        until(lambda: got[-1]['type'] == 'clear', 3)
        with pytest.raises(ValueError):
            a.performer.halt() and a.performer.run('subtitles on', 'chat')
    finally:
        a.stop()


def test_hold_and_hide(until):
    a = make(free(), free(), avatar='off', subtitles={'on': True, 'hold_seconds': 1.0}).start()
    try:
        p = a.plugins['subtitles']
        p.line('Oops, that was private', time.monotonic())
        time.sleep(.3)
        a.performer.run('subtitles hide', 'you')
        time.sleep(1.2)
        assert p.n == 0
        p.line('Fine', time.monotonic())
        until(lambda: p.n == 1, 3)
    finally:
        a.stop()


def test_chat_lines_are_joined_and_old_ones_dropped():
    p = Poster({**DEFAULTS['subtitles']['twitch'], 'on': True}, lambda: None, Metrics())
    p.stop()
    time.sleep(.3)
    p.q.clear()
    now = time.monotonic()
    p.q.extend([(now - 60, 'too old'), (now, 'One.'), (now, 'Two.')])
    assert p.take(now) == '[CC] One. Two.' and p.take(now) == ''
    p.q.append((now, 'word ' * 300))
    parts = []
    while m := p.take(now):
        parts.append(m)
    assert len(parts) > 2 and all(len(x) <= 455 for x in parts) and sum(x.count('word') for x in parts) == 300


@pytest.mark.parametrize('account', ['mine', 'other'])
def test_subtitles_in_chat_do_not_set_anything_off(until, tmp_path, account):
    m, p = Mock(), Performer(Library(str(tmp_path)))
    m.good.add('b1')

    class T(Twitch):
        ID, API, WS = f'http://127.0.0.1:{m.port}/id', f'http://127.0.0.1:{m.port}/api', f'ws://127.0.0.1:{m.port}/ws'
    c = {**DEFAULTS['subtitles']['twitch'], 'on': True, 'account': account, 'gap_seconds': 0.3, 'when': 'asked'}
    t = T(cfg(person_seconds=0), p, Metrics(), Mem({'access': 't1', 'refresh': 'r1', 'client_id': 'abc'}), c, Mem({'access': 'b1', 'refresh': 'x', 'client_id': 'abc', 'id': '77'}))
    q = Poster(c, lambda: t, Metrics())
    try:
        assert ('user:write:chat' in t.scopes) == (account == 'mine')
        until(lambda: t.state.startswith('listening'), 10)
        q.add('Nobody asked yet.')
        time.sleep(.6)
        assert not m.posted
        m.push(*chat('!cc', '5'))
        until(lambda: t.director.captions_until > 0)
        q.add('!wave is what I said.')
        until(lambda: m.posted, 5)
        who, d = m.posted[0]
        assert who == ('Bearer t1' if account == 'mine' else 'Bearer b1') and d['sender_id'] == ('42' if account == 'mine' else '77') and d['message'].startswith('[CC] !wave')
        e = chat('[CC] !wave', '42', message_id='p1')
        m.push(*e)
        time.sleep(.3)
        assert not p.moves
    finally:
        q.stop()
        t.stop()


def test_obs_captions_speak_its_protocol(until):
    """OBS's WebSocket messages, with a password."""
    from aiohttp import web
    got, ready, loop = [], threading.Event(), asyncio.new_event_loop()
    port = []

    async def h(r):
        ws = web.WebSocketResponse(protocols=('obswebsocket.json',))
        await ws.prepare(r)
        await ws.send_json({'op': 0, 'd': {'obsWebSocketVersion': '5.5.0', 'rpcVersion': 1, 'authentication': {'challenge': 'c', 'salt': 's'}}})
        d = json.loads((await ws.receive()).data)
        if d['d'].get('authentication') != answer('pw', 's', 'c'):
            await ws.close(code=4009)
            return ws
        await ws.send_json({'op': 2, 'd': {'negotiatedRpcVersion': 1}})
        async for m in ws:
            d = json.loads(m.data)['d']
            got.append(d['requestData']['captionText'])
            await ws.send_json({'op': 7, 'd': {'requestType': d['requestType'], 'requestId': d['requestId'], 'requestStatus': {'result': True, 'code': 100}}})
        return ws

    async def go():
        a = web.Application()
        a.router.add_get('/', h)
        r = web.AppRunner(a)
        await r.setup()
        s = web.TCPSite(r, '127.0.0.1', 0)
        await s.start()
        port.append(s._server.sockets[0].getsockname()[1])
        ready.set()
    threading.Thread(target=lambda: (asyncio.set_event_loop(loop), loop.run_until_complete(go()), loop.run_forever()), daemon=True).start()
    ready.wait(5)
    c, bad = (Captions({'host': '127.0.0.1', 'port': port[0], 'password': p}, Metrics()) for p in ('pw', 'no'))
    try:
        until(lambda: c.state == 'connected to OBS' and bad.state == 'OBS refused the password', 8)
        c.add('Hello there')
        until(lambda: got == ['Hello there'], 5)
    finally:
        c.stop()
        bad.stop()
        loop.call_soon_threadsafe(loop.stop)


def test_settings_are_checked():
    c = Config('/nonexistent/x.json')
    for bad in ({'words': ['a']}, {'words': {'': 'x'}}, {'block': ['']}, {'twitch': {'gap_seconds': 0}}, {'twitch': {'when': 'never'}}):
        with pytest.raises(ValueError):
            c.change({'subtitles': bad}, save=False)
