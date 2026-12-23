"""MCP server: lets Claude or another AI app use the API as tools. Speaks over standard input and output.

  python -m streamavatar mcp --level read|control|settings

It passes calls to the running app, so the app's own permission checks and limits apply.
"""
import json
import os
import sys
import urllib.error
import urllib.request

from .api import LEVELS, OPS
from .models import home

VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')


def tools(level):
    n = LEVELS.index(level)
    return [{'name': k, 'description': o['doc'], 'inputSchema': o['schema'], 'annotations': {'readOnlyHint': o['level'] == 'read', 'destructiveHint': False, 'openWorldHint': False}}
            for k, o in OPS.items() if LEVELS.index(o['level']) <= n and k != 'raw_pose']


def ask(name, args, level, port):
    try:
        with open(os.path.join(home(), 'api-keys.json')) as f:
            key = json.load(f)[level]
        r = urllib.request.Request(f'http://127.0.0.1:{port}/api/v1/{name}', json.dumps(args or {}).encode(), {'X-Key': key, 'Content-Type': 'application/json', 'User-Agent': 'stream-avatar-mcp'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=15) as a:
            return json.loads(a.read()), False
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read()), True
        except ValueError:
            return {'error': str(e)}, True
    except (OSError, ValueError, KeyError):
        return {'error': 'Stream Avatar is not running. Start it first.'}, True


def serve(level='read', port=8765, inp=None, out=None):
    inp, out = inp or sys.stdin, out or sys.stdout
    for line in inp:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if not isinstance(m, dict) or 'id' not in m:
            continue  # notifications need no answer
        k, p, r = m.get('method'), m.get('params') or {}, None
        if k == 'initialize':
            v = p.get('protocolVersion')
            r = {'protocolVersion': v if v in VERSIONS else VERSIONS[0], 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'stream-avatar', 'version': '0.1.0'},
                 'instructions': 'Moves and watches a live avatar. Start with diagnose when something is wrong. Movement commands end by themselves.'}
        elif k == 'ping':
            r = {}
        elif k == 'tools/list':
            r = {'tools': tools(level)}
        elif k == 'tools/call':
            if p.get('name') in {t['name'] for t in tools(level)}:
                d, bad = ask(p['name'], p.get('arguments'), level, port)
                r = {'content': [{'type': 'text', 'text': json.dumps(d, ensure_ascii=False)}], 'isError': bad}
            else:
                r = {'content': [{'type': 'text', 'text': f'No tool "{p.get("name")}" at the {level} level.'}], 'isError': True}
        a = {'jsonrpc': '2.0', 'id': m['id'], **({'result': r} if r is not None else {'error': {'code': -32601, 'message': f'Unknown method {k}'}})}
        out.write(json.dumps(a) + '\n')
        out.flush()
