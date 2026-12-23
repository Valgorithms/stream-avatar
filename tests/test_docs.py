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
        sub[:] = [s for s in sub if s not in ('data', '.git', 'node_modules', '__pycache__', '.venv', '.pytest_cache')]
        for f in fs:
            if f.endswith(('.py', '.md', '.js', '.html', '.json', '.txt', '.bat', '.mjs')) and f not in ('test_docs.py', 'stage.bundle.js'):
                assert not bad.search(open(os.path.join(d, f), encoding='utf-8').read()), f


def test_no_avatars_or_art_but_the_free_sample():
    art = ('.vrm', '.vrma', '.vrca', '.glb', '.gltf', '.fbx', '.blend', '.unitypackage', '.spp', '.psd', '.kra', '.clip')
    found, pictures = [], []
    for d, sub, fs in os.walk(ROOT):
        sub[:] = [s for s in sub if not (s == 'data' and os.path.samefile(d, ROOT)) and s not in ('.git', 'node_modules', '__pycache__', '.venv', '.pytest_cache')]
        at = os.path.relpath(d, ROOT).replace(os.sep, '/')
        found += [f'{at}/{f}' for f in fs if f.lower().endswith(art)]
        pictures += [f'{at}/{f}' for f in fs if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.mp4', '.webm')) and not at.startswith('streamdeck/')]
    assert found == ['streamavatar/webroot/sample.vrm']
    assert sorted(pictures) == ['tests/data/front.mp4', 'tests/data/side.mp4'], 'list new pictures here once you know they may be public'
