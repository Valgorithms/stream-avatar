"""Commands. With no command name, the app itself starts."""
import argparse
import json
import os
import sys
import time


def leave_cleanly():
    """Closing the window or ending the program from outside also runs the clean-up. Returns what to call once it is done."""
    import signal
    import threading

    def stop(*_):
        raise KeyboardInterrupt
    for n in ('SIGTERM', 'SIGHUP', 'SIGBREAK'):
        if hasattr(signal, n):
            signal.signal(getattr(signal, n), stop)
    if sys.platform != 'win32':
        return lambda: None
    import _thread
    import ctypes
    done = threading.Event()

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def closing(kind):  # 2 the window's X, 5 signing out, 6 shutting down: Windows ends the program when this returns
        if kind not in (2, 5, 6):
            return 0
        _thread.interrupt_main()
        done.wait(4.5)
        return 1
    ctypes.windll.kernel32.SetConsoleCtrlHandler(closing, 1)
    leave_cleanly.keep = closing  # Windows holds no reference to it
    return done.set


def start(argv):
    p = argparse.ArgumentParser(prog='streamavatar', description='Stream as your own avatar, moved by any video.',
                                epilog='Other commands: ' + ', '.join(COMMANDS) + '. Each has its own --help.')
    p.add_argument('input', nargs='*', help='video sources: camera number, file, or stream address')
    p.add_argument('--avatar', help='path to a .vrm file, or "off" to send tracking only')
    p.add_argument('--headless', action='store_true', help='no window')
    p.add_argument('--open', action='store_true', help='open the control page')
    p.add_argument('--persona', metavar='NAME', help='a separate set of settings, moves, voice and sign-ins')
    p.add_argument('--config', help='settings file to use')
    p.add_argument('--set', action='append', default=[], metavar='JSON', help='any setting, as JSON')
    p.add_argument('--software', action='store_true', help='draw without a graphics card (slow; for testing)')
    p.add_argument('--seconds', type=float, help='stop after this long and print the measurements')
    p.add_argument('--check', action='store_true', help='test the sources, say what is wrong, and stop')
    a = p.parse_args(argv)
    from .config import Config
    from .engine import App
    cfg = Config(a.config)
    new = {}
    if a.input:
        new['sources'] = [{'input': x} for x in a.input]
    if a.avatar is not None:
        new['avatar'] = a.avatar
    if a.headless:
        new['window'] = False
    try:
        cfg.change(new, 'command line', save=False)
        for s in a.set:
            cfg.change(json.loads(s), 'command line', save=False)
    except ValueError as e:
        sys.exit(f'Setting problem: {e}')
    if a.check:
        cfg.change({'avatar': 'off'}, save=False)
    done = leave_cleanly()
    app = App(cfg, a.software)
    problem = None
    try:
        app.start()
        print(f'Control page: {app.server.page}', flush=True)
        if a.open:
            import webbrowser
            webbrowser.open(app.server.page)
        end = time.time() + (a.seconds or (8 if a.check else 1e12))
        half = time.time() + 5
        while time.time() < end:
            time.sleep(0.2)
            if time.time() > half:
                half = 1e18
                app.status()  # starts the CPU measurement once everything is running
        if a.check:
            for f in app.diagnose()['findings'] or [{'level': 'ok', 'problem': 'Everything works.', 'suggestion': ''}]:
                print(f"{f['level'].upper()}: {f['problem']} {f['suggestion']}")
        elif a.seconds:
            print(json.dumps(app.status(), indent=1))
    except KeyboardInterrupt:
        pass
    except RuntimeError as e:
        problem = str(e)
    app.stop()
    done()
    if problem:
        sys.exit(problem)


# ---- other computers
def _join(p):
    p.add_argument('--host', help='the main computer\'s address; left out, it is looked for on the network')
    p.add_argument('--port', type=int, default=None, help='the main computer\'s port (8766)')
    p.add_argument('--code', help='the pairing code from the main computer\'s control page; needed the first time only')
    p.add_argument('--name', help='what to call this computer')


def _who(a):
    """(host, port, code, name) for a Helper. The code is remembered after the first time."""
    from .link import paired
    code = a.code or (paired() or {}).get('code')
    if not code:
        sys.exit('This computer is not paired yet. Start again with --code and the pairing code from the main computer\'s control page.')
    return a.host, a.port, code, a.name


def _serve(h):
    done = leave_cleanly()
    try:
        h.run()
    except KeyboardInterrupt:
        h.stop()
    done()


def help_(argv):
    p = argparse.ArgumentParser(prog='streamavatar help', description='Lend this computer\'s NPU, graphics chip or CPU to the main computer.')
    _join(p)
    p.add_argument('--device', default='auto', help='auto, NPU, GPU or CPU')
    p.add_argument('--limit', type=int, default=100, help='most percent of the time to spend on it')
    p.add_argument('--model', default='full', choices=('lite', 'full', 'heavy'), help='the body model to load first; the main computer asks for the one it needs')
    p.add_argument('--once', type=float, nargs='?', const=30, metavar='MINUTES', help='for one test: end when the main computer has gone, or when it doesn\'t turn up in this time (30), and don\'t remember the pairing')
    a = p.parse_args(argv)
    from .autostart import process
    from .link import Worker
    if not a.once and process():
        sys.exit('This computer already helps, with no window. Nothing more is needed. To look or to turn that off, use help-at-sign-in.bat.')
    w = Worker(*_who(a), keep=not a.once, once=60 * a.once if a.once else None, device=a.device, limit=a.limit, size=a.model)
    print(f'Lending: {w.device}', flush=True)
    _serve(w)


def autostart(argv):
    p = argparse.ArgumentParser(prog='streamavatar autostart', description='Let this computer\'s helper start by itself, with no window, when you sign in to Windows.')
    p.add_argument('what', nargs='?', choices=('on', 'off', 'status', 'stop', 'start'), help='on, off or status. stop and start: for now only, the sign-in stays as it is. Left out, it asks you')
    from .autostart import main
    main(p.parse_args(argv).what)


def track(argv):
    p = argparse.ArgumentParser(prog='streamavatar track', description='Track this computer\'s own camera and send only the movement to the main computer.')
    p.add_argument('input', nargs='*', help='video sources, as for the app itself')
    _join(p)
    p.add_argument('--device', default='auto', help='auto, NPU, GPU or CPU')
    a = p.parse_args(argv)
    from .link import RemoteTracker
    _serve(RemoteTracker(*_who(a), keep=True, inputs=a.input, device=a.device))


def screen(argv):
    p = argparse.ArgumentParser(prog='streamavatar screen', description='Receive the finished avatar picture and offer it here as Spout2 and a raw stream.')
    _join(p)
    p.add_argument('--spout-name', default='Stream Avatar')
    p.add_argument('--raw-port', type=int, default=9550)
    a = p.parse_args(argv)
    from .link import Screen
    _serve(Screen(*_who(a), keep=True, spout=a.spout_name, port=a.raw_port))


# ---- the rest
def mcp(argv):
    p = argparse.ArgumentParser(prog='streamavatar mcp', description='Tools for Claude and other AI apps, over standard input and output.')
    p.add_argument('--level', default='read', choices=('read', 'control', 'settings'), help='read: look only. control: move the avatar. settings: change settings too')
    p.add_argument('--port', type=int, default=8765, help='the running app\'s port')
    a = p.parse_args(argv)
    from .mcp import serve
    for s in (sys.stdin, sys.stdout):
        s.reconfigure(encoding='utf-8')
    serve(a.level, a.port)


def bench(argv):
    p = argparse.ArgumentParser(prog='streamavatar bench', description='Measure how fast each chip in this computer tracks, and what it costs.')
    p.add_argument('video', nargs='?', help='a video of a person; left out, the bundled one is used')
    p.add_argument('--quick', action='store_true')
    p.add_argument('--helper', action='store_true', help='on the main computer: compare tracking with and without the chip your other computer lends')
    p.add_argument('--wait', type=float, default=90, metavar='SECONDS', help='with --helper: how long to wait for the other computer')
    p.add_argument('--code', help='with --helper: a pairing code for this one test, at least 12 letters and digits. Nothing is saved')
    p.add_argument('--json', metavar='FILE', help='save the numbers too')
    from .bench import main as go
    go(p.parse_args(argv))


def simulate(argv):
    from .sim import NOTE
    from .sim.scenes import SCENES
    p = argparse.ArgumentParser(prog='streamavatar simulate', description='Run the whole app with pretend hardware and measure it against the true movement.', epilog='Scenes: ' + ', '.join(SCENES))
    p.add_argument('scene', nargs='*', help='which to play; left out, all of them, which takes about eleven minutes')
    p.add_argument('--list', action='store_true', help='say what each scene does')
    p.add_argument('--camera', default='{}', metavar='JSON', help='faults for the pretend camera, such as {"light": 0.3}')
    p.add_argument('--seconds', type=float, help='how long; 0 keeps going until you press Ctrl+C')
    p.add_argument('--mine', action='store_true', help='use my own settings where the scene names none; left out, the normal ones')
    p.add_argument('--open', action='store_true', help='open the control page, to watch or to make things happen')
    p.add_argument('--json', metavar='FILE', help='save the full results')
    a = p.parse_args(argv)
    if a.list:
        for k, v in SCENES.items():
            print(f"{k:18}{v['doc']}")
        return
    bad = [n for n in a.scene if n not in SCENES]
    if bad:
        sys.exit(f'There is no scene "{bad[0]}". They are: {", ".join(SCENES)}.')
    import socket
    from .config import DEFAULTS, Config
    from .engine import App
    names, done, out = a.scene or list(SCENES), leave_cleanly(), {}
    # Drawing costs a computer with no graphics card so much that it would spoil the other scenes, so only some scenes draw.
    groups = [(True, names)] if a.open else [(d, [n for n in names if SCENES[n]['draw'] is d]) for d in (False, True)]
    print(f'{NOTE}\n', flush=True)
    for draw, some in groups:
        if not some:
            continue
        cfg = Config()
        if not a.mine:
            cfg.data = json.loads(json.dumps(DEFAULTS))
        cfg.fresh, cfg.save = False, lambda: None  # nothing here changes your settings
        new = {'sources': [], 'window': False, 'auto_setup': False, 'chat': {'on': False}, 'phones': {'on': False}, 'link': {'on': False}}
        if not draw:
            new.update(avatar='off', outputs={'raw': {'on': False}, 'spout': {'on': False}})
        with socket.socket() as s:  # beside an app that is running already
            s.settimeout(0.3)
            if s.connect_ex(('127.0.0.1', cfg['port'])) == 0:
                with socket.create_server(('127.0.0.1', 0)) as free:
                    new['port'] = free.getsockname()[1]
        cfg.change(new, save=False)
        app = App(cfg, software=sys.platform != 'win32')
        try:
            app.start()
            if a.open:
                import webbrowser
                print(f'Control page: {app.server.page}\n', flush=True)
                webbrowser.open(app.server.page)
            for n in some:
                r = out[n] = _play(app, n, json.loads(a.camera), a.seconds)
                m = r['result']
                print(f"{'     ' if r['passed'] is None else 'ok   ' if r['passed'] else 'FAIL '}{n:18}" + (f"{m['all_degrees_off']} degrees off, {m['jumps']} jumps, {m['delay_ms']} ms behind" if m.get('delay_ms') is not None else 'nothing measured'), flush=True)
                for c in r['checks']:
                    if not c['ok']:
                        print(f"       {c['what']} is {c['is']}, and may be {c['least'] if c['least'] is not None else 'anything'} to {c['most'] if c['most'] is not None else 'anything'}", flush=True)
        except KeyboardInterrupt:
            break
        except (ValueError, RuntimeError) as e:
            done()
            sys.exit(str(e))
        finally:
            app.stop()
    done()
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(out, f, indent=1, default=float)
    if any(r['passed'] is False for r in out.values()):
        sys.exit(1)


def _play(app, name, camera, seconds):
    s = app.simulate(name, camera=camera or None, seconds=seconds)
    try:
        while not s.ended.wait(0.3):
            pass
    except KeyboardInterrupt:
        s.stop()
    return s.report


def docs(argv):
    from . import api, settingsdoc
    for name, make in (('API.md', api.markdown), ('SETTINGS.md', settingsdoc.markdown)):
        out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', name)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(make() + '\n')
        print(f'Wrote {out}')


def steamvr(argv):
    p = argparse.ArgumentParser(prog='streamavatar steamvr', description='Set SteamVR up to run without a headset, or put it back. Close SteamVR first.')
    p.add_argument('do', choices=('on', 'off'))
    p.add_argument('--file', help='steamvr.vrsettings, if it is not in the usual place')
    a = p.parse_args(argv)
    f = a.file or os.path.join(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'), 'Steam', 'config', 'steamvr.vrsettings')
    if not os.path.exists(f):
        sys.exit(f'{f} is not there. Start SteamVR once, or give the file with --file.')
    from .outputs.steamvr import headless_settings
    try:
        headless_settings(f, a.do == 'on')
    except ValueError as e:
        sys.exit(str(e))
    print('SteamVR will start without a headset.' if a.do == 'on' else 'SteamVR is back to how it was.')


def check_project(argv):
    p = argparse.ArgumentParser(prog='streamavatar check-project', description='Read a VRChat avatar\'s Unity project and list what will not come along into a VRM file. Changes nothing.')
    p.add_argument('folder', help='the project folder, the one with Assets in it')
    p.add_argument('--only', help='look only at scenes and prefabs with this in their name')
    p.add_argument('--json', action='store_true')
    a = p.parse_args(argv)
    from .unitycheck import main as go
    try:
        go(a.folder, a.only, a.json)
    except ValueError as e:
        sys.exit(str(e))


def hand_worker(argv):
    import secrets
    p = argparse.ArgumentParser(prog='streamavatar hand-worker', description='Run a loopback-only RM01 worker for streamavatar.hand_landmarks.v1.')
    p.add_argument('--port', type=int, default=0, help='TCP port on 127.0.0.1 (0 picks a free port)')
    p.add_argument('--token', default=None, help='shared RM01 auth token (defaults to RIGMESH_IPC_TOKEN or generated)')
    p.add_argument('--device', default='CPU', help='OpenVINO device: CPU, GPU, or NPU')
    p.add_argument('--threads', type=int, default=1, help='CPU inference threads')
    a = p.parse_args(argv)
    from .rigmesh_bridge import HAND_WORKLOAD_ID
    from .rigmesh_worker import HandWorkloadHandler, RigmeshHandServer
    token = a.token or os.environ.get('RIGMESH_IPC_TOKEN') or secrets.token_urlsafe(24)
    generated = not (a.token or os.environ.get('RIGMESH_IPC_TOKEN'))
    handler = HandWorkloadHandler(device=a.device, threads=a.threads)
    srv = RigmeshHandServer(handler, token=token, host='127.0.0.1', port=a.port).start()
    print(f'RIGMESH_IPC_PORT={srv.port}', flush=True)
    if generated:
        print(f'RIGMESH_IPC_TOKEN={token}', flush=True)
    print(f'device={handler.device}', flush=True)
    print(f'workload_id={HAND_WORKLOAD_ID}', flush=True)
    done = leave_cleanly()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
        done()


def worker(argv):
    import secrets
    p = argparse.ArgumentParser(prog='streamavatar worker', description='Run a loopback-only RM01 worker for pose, face, and hand landmark workloads.')
    p.add_argument('--workloads', default='pose,face,hand', help='comma-separated workloads: pose,face,hand, all, or hand')
    p.add_argument('--device', default='auto', help='OpenVINO device: auto, CPU, GPU, or NPU')
    p.add_argument('--pose-size', default='full', choices=('lite', 'full', 'heavy'), help='pose landmark model size')
    p.add_argument('--port', type=int, default=0, help='TCP port on 127.0.0.1 (0 picks a free port)')
    p.add_argument('--token', default=None, help='shared RM01 auth token (defaults to RIGMESH_IPC_TOKEN or generated)')
    p.add_argument('--threads', type=int, default=1, help='CPU inference threads')
    a = p.parse_args(argv)
    from .rigmesh_worker import MultiWorkloadHandler, RigmeshWorkerServer
    device = a.device
    if device == 'auto':
        try:
            from .runtime import devices
            found = devices()
            device = found[0]['id'] if found else 'CPU'
        except Exception:
            device = 'CPU'
    token = a.token or os.environ.get('RIGMESH_IPC_TOKEN') or secrets.token_urlsafe(24)
    generated = not (a.token or os.environ.get('RIGMESH_IPC_TOKEN'))
    handler = MultiWorkloadHandler(workloads=a.workloads, device=device, pose_size=a.pose_size, threads=a.threads)
    srv = RigmeshWorkerServer(handler, token=token, host='127.0.0.1', port=a.port).start()
    print(f'RIGMESH_IPC_PORT={srv.port}', flush=True)
    if generated:
        print(f'RIGMESH_IPC_TOKEN={token}', flush=True)
    print(f'device={handler.device}', flush=True)
    print(f'workloads={",".join(handler.workloads)}', flush=True)
    done = leave_cleanly()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
        done()


COMMANDS = {'check-project': check_project, 'help': help_, 'autostart': autostart, 'track': track, 'screen': screen, 'mcp': mcp, 'bench': bench, 'docs': docs, 'simulate': simulate, 'steamvr': steamvr, 'hand-worker': hand_worker, 'worker': worker}


def main():
    a = sys.argv[1:]
    if '--persona' in a:  # each persona keeps its own settings, keys, moves, voice and avatars
        i = a.index('--persona')
        name = a[i + 1] if i + 1 < len(a) else ''
        if not name or not all(c.isalnum() or c in '-_ ' for c in name):
            sys.exit('--persona needs a name made of letters, numbers, spaces, - or _.')
        os.environ['STREAMAVATAR_PERSONA'] = name.lower()
        del a[i:i + 2]
    if a and a[0] in COMMANDS:
        COMMANDS[a[0]](a[1:])
    else:
        start(a[1:] if a and a[0] == 'start' else a)


def run():
    """main(), and then out at once. Everything is stopped and saved by then, and a video or model library that still has a
    thread at work can crash while Python takes it down."""
    import atexit
    code = 0
    try:
        main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1 if e.code else 0
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
    atexit._run_exitfuncs()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


if __name__ == '__main__':
    run()
