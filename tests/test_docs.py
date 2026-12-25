"""The guides keep up with the code."""
import os
import re

import pytest

from streamavatar import settingsdoc
from streamavatar.config import DEFAULTS, SOURCE
from streamavatar.moves import HELP, parse

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
PAGES = ['README.md', 'AGENTS.md', 'THIRD_PARTY.md', *(f'docs/{f}' for f in sorted(os.listdir(os.path.join(ROOT, 'docs'))))]


def text(p):
    with open(os.path.join(ROOT, p), encoding='utf-8') as f:
        return f.read()


def anchors(t):
    return {re.sub(r'[^\w\- ]', '', h.lower()).replace(' ', '-') for h in re.findall(r'^#+ (.+)$', t, re.M)}


@pytest.mark.parametrize('page', PAGES)
def test_links_lead_somewhere(page):
    t = text(page)
    for link in re.findall(r'\]\(([^)\s]+)\)', t):
        if link.startswith(('http', 'mailto')):
            continue
        f, _, a = link.partition('#')
        p = os.path.normpath(os.path.join(ROOT, os.path.dirname(page), f)) if f else os.path.join(ROOT, page)
        assert os.path.exists(p), link
        if a:
            assert a in anchors(open(p, encoding='utf-8').read()), link


def test_every_setting_is_explained():
    keys = {k for k, _ in settingsdoc.flat(DEFAULTS)}
    assert keys == set(settingsdoc.ABOUT) and set(settingsdoc.SOURCES) == set(SOURCE)
    assert text('docs/SETTINGS.md') == settingsdoc.markdown() + '\n', 'run: python -m streamavatar docs'


def test_every_part_is_in_the_map():
    t = text('docs/ARCHITECTURE.md')
    for f in os.listdir(os.path.join(ROOT, 'streamavatar')):
        if f.endswith('.py') and not f.startswith('__'):
            assert f'`{f}`' in t, f


def test_every_command_is_in_the_guide():
    t = text('docs/MOVES.md')
    for k in HELP:
        assert re.search(rf'\| `{k}', t) or f'`{k} ' in t or f'`{k}`' in t, k
    for line in re.findall(r'^\| `([^`]+)`', t, re.M):
        parse(line)
    block = re.search(r'```\n# hello.txt\n(.*?)```', t, re.S)[1]
    from streamavatar.moves import Script
    assert len(Script(block).steps) == 4


def test_json_in_the_guides_is_accepted():
    import json

    from streamavatar.config import merge
    for page in PAGES:
        for b in re.findall(r'```json\n(.*?)```', text(page), re.S):
            if b.lstrip().startswith('POST'):
                continue
            d = json.loads(b)
            if 'mcpServers' not in d:
                merge(DEFAULTS, d)


def test_nothing_personal_or_unwanted_in_the_repository():
    bad = re.compile(r'[\w.]+@(gmail|outlook|hotmail|yahoo)\.|/home/user|C:\\Users\\|sk-ant-|ghp_[A-Za-z0-9]{20}')
    for d, sub, fs in os.walk(ROOT):
        sub[:] = [s for s in sub if s not in ('data', 'dist', '.git', 'node_modules', '__pycache__', '.venv', '.pytest_cache', 'external')]
        for f in fs:
            if f.endswith(('.py', '.md', '.js', '.html', '.json', '.txt', '.bat', '.mjs')) and f not in ('test_docs.py', 'stage.bundle.js'):
                assert not bad.search(open(os.path.join(d, f), encoding='utf-8').read()), f


def test_no_avatars_or_art_but_the_free_sample():
    art = ('.vrm', '.vrma', '.vrca', '.glb', '.gltf', '.fbx', '.blend', '.unitypackage', '.spp', '.psd', '.kra', '.clip')
    found, pictures = [], []
    for d, sub, fs in os.walk(ROOT):
        sub[:] = [s for s in sub if not (s == 'data' and os.path.samefile(d, ROOT)) and s not in ('dist', '.git', 'node_modules', '__pycache__', '.venv', '.pytest_cache')]
        at = os.path.relpath(d, ROOT).replace(os.sep, '/')
        found += [f'{at}/{f}' for f in fs if f.lower().endswith(art)]
        pictures += [f'{at}/{f}' for f in fs if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.mp4', '.webm')) and not at.startswith('streamdeck/')]
    assert found == ['streamavatar/webroot/sample.vrm']
    assert sorted(pictures) == ['tests/data/front.mp4', 'tests/data/side.mp4'], 'list new pictures here once you know they may be public'


def test_the_first_guide_names_real_buttons():
    """Whoever renames a button on the control page has to change the guide too."""
    page = text('streamavatar/webroot/control.html') + text('streamavatar/webroot/control.js') + text('streamavatar/diagnose.py')
    batch = text('setup.bat') + text('start.bat') + text('help-main-computer.bat')
    ours = ['Video sources', 'Add', 'Remove', 'My room', 'At a desk', 'Standing, whole body', 'Recenter me', 'Tracking', 'Looking for a person', 'Problems', 'Speed', 'Lip sync', 'Sound', 'Picture', 'Whole body', 'Upper body', 'Face',
            'Camera to finished picture', 'Avatar', 'Path to your .vrm file', 'Load', 'Match mouth and eyes', 'No problems found', 'The app is not answering', 'Low light', 'Mirror', 'Quality', 'Low', 'Other computers', 'Let my other computers join',
            'in use', 'VRChat here, laptop tracks', 'Undo', 'Spout2 Capture', 'Media Source']
    theirs = {'How it works:', 'Python 3.13', 'Code', 'Download ZIP', 'Extract All', 'More info', 'Run anyway', 'Leave it open.', 'You should see three windows:', 'You should see', 'Sources', '+', 'OK', 'Composite mode', 'Default',
              'Premultiplied Alpha', 'Opaque', 'Stream Avatar', 'Local File', 'Input', 'Input Format', 'Restart playback when source becomes active', 'Reconnect Delay', 'Start Recording', 'The voice is ahead of the avatar?', 'Edit',
              'Advanced Audio Properties', 'Sync Offset', 'VRM', "First, read the terms of the avatar and its clothes.", 'Add to VCC', 'Packages', 'Add Repository', 'Manage Project', 'SoulFlame VRM Exporter', 'Capture', 'Menu', 'Export', 'Copy as path', 'Start', 'Check, before you go live',
              'Go live', 'Start Streaming', 'Stop', 'Stop Streaming', 'Get a newer version:', 'Run setup.bat first', 'Settings', 'Privacy & security', 'Camera', 'Restart', 'NPU', 'main computer', 'Once', 'private networks', 'Every day after that', 'Or let it start by itself',
              'The page says that the laptop is not used?', 'Network & internet', 'Wi-Fi', 'Network band', 'Advanced network settings', 'Disable', 'Enable', 'Options', 'OSC', 'Enabled', 'Way A in OBS.', 'Way B in OBS on Windows.', 'Part 5 from start to finish',
              'A real webcam and microphone.', 'VRChat running at the same time.'}
    bold = set(re.findall(r'\*\*(.+?)\*\*', text('docs/START_HERE.md')))
    assert not bold - set(ours) - theirs, 'say in this test whose button that is'
    for x in ours:
        assert x in bold and x in page, x
    assert 'Run setup.bat first' in batch and 'Ready. Double-click start.bat.' in batch and '`Ready. Double-click start.bat.`' in text('docs/START_HERE.md')
    assert "'Starts at sign-in:  '" in text('streamavatar/autostart.py') and "'Main computer:      '" in text('streamavatar/autostart.py')
    assert 'Lending: {w.device}' in text('streamavatar/__main__.py') and "print('Connected.'" in text('streamavatar/link.py')


def test_the_guides_open_in_the_browser():
    from streamavatar import guide
    assert guide.FIRST in guide.names() and guide.page('../README') is None and guide.page('NOTHING') is None
    for n in guide.names():
        h = guide.page(n)
        body = re.sub(r'<pre>.*?</pre>|<code>.*?</code>', '', h, flags=re.S)
        assert '**' not in body and '](' not in body and '`' not in body, n
        for a in re.findall(r'href="#([^"]+)"', h):
            assert f'id="{a}"' in h, a
        for k in ('ul', 'ol', 'li', 'table', 'pre'):
            assert len(re.findall(rf'<{k}[ >]', h)) == h.count(f'</{k}>'), (n, k)
    assert '&lt;script' in guide.render('a <script>alert(1)</script>') and 'javascript:' not in guide.render('[x](javascript:alert(1))')
