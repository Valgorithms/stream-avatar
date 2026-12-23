"""The Stream Deck plugin against a stand-in for Elgato's program and the real app."""
import asyncio
import json
import os
import re
import shutil
import sys

import pytest
from test_app import app  # noqa: F401

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'streamdeck', 'com.valgorithms.stream-avatar.sdPlugin')
NODE = shutil.which('node')
ID = 'com.valgorithms.stream-avatar.'


def test_every_file_the_manifest_names_is_there():
    with open(os.path.join(HERE, 'manifest.json'), encoding='utf-8') as f:
        m = json.load(f)
    want = [m['Icon'] + '.png', m['Icon'] + '@2x.png', m['CategoryIcon'] + '.svg', m['CodePath'], m['PropertyInspectorPath']]
    for a in m['Actions']:
        assert a['UUID'].startswith(m['UUID'] + '.')
        want += [a['Icon'] + '.svg'] + [s['Image'] + '.svg' for s in a['States']] + ([a['Encoder']['layout']] if 'Encoder' in a else [])
    for w in want:
        assert os.path.exists(os.path.join(HERE, w)), w
    assert re.fullmatch(r'\d+\.\d+\.\d+\.\d+', m['Version'])


@pytest.mark.skipif(not NODE, reason='needs Node 22 or newer')
def test_buttons_play_and_show_state(app):  # noqa: F811
    from aiohttp import web
    app.action({'do': 'allow_control'})
    app.performer.clear()
    got, inbox = [], asyncio.Queue()

    async def go():
        async def h(req):
            ws = web.WebSocketResponse()
            await ws.prepare(req)

            async def pump():
                while True:
                    await ws.send_json(await inbox.get())
            t = asyncio.create_task(pump())
            async for m in ws:
                d = json.loads(m.data)
                got.append(d)
                if d['event'] == 'getGlobalSettings':
                    inbox.put_nowait({'event': 'didReceiveGlobalSettings', 'payload': {'settings': {'key': app.keys.keys['deck'], 'port': str(app.server.port)}}})
            t.cancel()
            return ws
        a = web.Application()
        a.router.add_get('/', h)
        r = web.AppRunner(a)
        await r.setup()
        s = web.TCPSite(r, '127.0.0.1', 0)
        await s.start()
        port = s._server.sockets[0].getsockname()[1]
        p = await asyncio.create_subprocess_exec(NODE, os.path.join(HERE, 'bin', 'plugin.js'), '-port', str(port), '-pluginUUID', 'me', '-registerEvent', 'registerPlugin', '-info', '{}')

        async def until(fn, s=6):
            for _ in range(s * 50):
                if fn():
                    return
                await asyncio.sleep(.02)
            raise AssertionError(got[-8:])

        def ev(event, ctx, action, **pl):
            inbox.put_nowait({'event': event, 'context': ctx, 'action': ID + action, 'device': 'd', 'payload': pl})
        state = lambda c: next((x['payload']['state'] for x in reversed(got) if x['event'] == 'setState' and x['context'] == c), None)
        try:
            await until(lambda: got, 30)  # the first start of Node can take long on a busy computer
            assert got[0] == {'event': 'registerPlugin', 'uuid': 'me'}
            pose, hold = {'command': 'pose t_pose', 'mode': 'toggle'}, {'command': 'hand left fist', 'mode': 'hold'}
            ev('willAppear', 'k1', 'do', settings=pose, controller='Keypad')
            ev('willAppear', 'k2', 'do', settings=hold, controller='Keypad')
            ev('willAppear', 's', 'stop', settings={}, controller='Keypad')
            ev('willAppear', 'dial', 'strength', settings={}, controller='Encoder')
            await until(lambda: state('k1') == 0 and any(x['event'] == 'setFeedback' and x['payload']['value'] == '100%' for x in got))
            ev('keyDown', 'k1', 'do', settings=pose)
            ev('keyUp', 'k1', 'do', settings=pose)
            await until(lambda: state('k1') == 1)
            assert 'pose' in app.performer.moves
            ev('keyDown', 'k2', 'do', settings=hold)
            await until(lambda: state('k2') == 1)
            ev('keyUp', 'k2', 'do', settings=hold)
            await until(lambda: state('k2') == 0)
            ev('keyDown', 'k1', 'do', settings=pose)
            await until(lambda: state('k1') == 0)
            ev('dialRotate', 'dial', 'strength', settings={}, ticks=-4, pressed=False)
            await until(lambda: app.performer.strength == 0.8)
            ev('dialDown', 'dial', 'strength', settings={})
            await until(lambda: app.performer.strength == 1.0)
            ev('keyDown', 'k1', 'do', settings={'command': 'dance', 'mode': 'once'})
            await until(lambda: any(x['event'] == 'showAlert' for x in got))
            ev('keyDown', 's', 'stop', settings={})  # held for a second: everybody else is shut out
            await until(lambda: state('s') == 1)
            assert app.performer.halted
            ev('keyUp', 's', 'stop', settings={})
            assert not any(app.keys.keys['deck'] in json.dumps(x) for x in got)
        finally:
            p.kill()
            await r.cleanup()
            app.action({'do': 'allow_control'})
    asyncio.run(go())


