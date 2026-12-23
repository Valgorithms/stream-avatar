"""Shows the guides in docs/ as web pages, so they are at hand while the app runs, also with no internet."""
import html
import os
import re

DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs')
FIRST = 'START_HERE'
STYLE = ('body{font:17px/1.55 system-ui,sans-serif;max-width:46rem;margin:0 auto;padding:1.5rem 1.2rem 5rem;background:#16181d;color:#e8eaee}a{color:#8ab8ff}h1{font-size:1.9rem;line-height:1.2}h2{margin-top:2.6rem;border-top:1px solid #343842;padding-top:1.4rem}'
         'code{background:#262a33;padding:.1em .35em;border-radius:4px;font-size:.92em;overflow-wrap:anywhere}pre{background:#262a33;padding:.8rem 1rem;border-radius:8px;overflow:auto}pre code{padding:0;background:none;overflow-wrap:normal}li{margin:.45rem 0}'
         'table{border-collapse:collapse;display:block;overflow:auto}td,th{border:1px solid #343842;padding:.45rem .6rem;text-align:left;vertical-align:top}nav{color:#a8adb8}@media(prefers-color-scheme:light){body{background:#fff;color:#1b1d22}a{color:#1a5fcc}code,pre{background:#eef0f4}h2,td,th{border-color:#d5d9e0}nav{color:#5a606c}}')


def names():
    return sorted(f[:-3] for f in os.listdir(DOCS) if re.fullmatch(r'[A-Z_]+\.md', f)) if os.path.isdir(DOCS) else []


def _anchor(t):
    return re.sub(r'[^\w\- ]', '', t.lower()).replace(' ', '-')


def _link(m):
    text, to = m[1], html.unescape(m[2])
    f, _, a = to.partition('#')
    if to.startswith('https://'):
        return f'<a href="{html.escape(to)}" target="_blank" rel="noreferrer">{text}</a>'
    n = os.path.basename(f)[:-3] if f.endswith('.md') else ''
    if not f or n in names():
        return f'<a href="{"/guide/" + n if n else ""}{"#" + html.escape(a) if a else ""}">{text}</a>'
    return text  # a file outside the guides


def _inline(t):
    bits = re.split(r'(`[^`]+`)', t)
    for i, b in enumerate(bits):
        if i % 2:
            bits[i] = f'<code>{html.escape(b[1:-1])}</code>'
        else:
            bits[i] = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', html.escape(b, quote=False)) if '**' in b else html.escape(b, quote=False)
    t = ''.join(bits)
    return re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)', _link, t))


def render(md):
    """The part of Markdown that the guides use: headings, lists inside lists, tables, code, bold and links."""
    out, lists, lines, i = [], [], md.split('\n'), 0

    def close(depth=0):
        while len(lists) > depth:
            out.append(f'</li></{lists.pop()[1]}>')
    while i < len(lines):
        s = lines[i]
        t = s.strip()
        item = re.match(r'( *)(-|\d+\.) (.+)', s)
        if t.startswith('```'):
            inside, block = len(s) - len(s.lstrip()), []
            if not inside:
                close()
            i += 1
            while i < len(lines) and not lines[i].strip().startswith('```'):
                block.append(lines[i][inside:])
                i += 1
            out.append(f'<pre><code>{html.escape(chr(10).join(block))}</code></pre>')
        elif item:
            at, kind = len(item[1]), 'ul' if item[2] == '-' else 'ol'
            while lists and (lists[-1][0] > at or lists[-1][0] == at and lists[-1][1] != kind):
                close(len(lists) - 1)
            if lists and lists[-1][0] == at:
                out.append('</li><li>')
            else:
                first = f' start="{item[2][:-1]}"' if kind == 'ol' and item[2] != '1.' else ''
                lists.append((at, kind))
                out.append(f'<{kind}{first}><li>')
            out.append(_inline(item[3]))
        elif not t:
            pass
        elif s.startswith('#'):
            close()
            n = len(s) - len(s.lstrip('#'))
            out.append(f'<h{n} id="{_anchor(s[n:].strip())}">{_inline(s[n:].strip())}</h{n}>')
        elif t.startswith('|'):
            close()
            rows = []
            while i < len(lines) and lines[i].strip().startswith('|'):
                rows.append([c.strip() for c in re.split(r'(?<!\\)\|', lines[i].strip().strip('|'))])
                i += 1
            i -= 1
            out.append('<table>' + ''.join('<tr>' + ''.join(f'<{"td" if k else "th"}>{_inline(c)}</{"td" if k else "th"}>' for c in r) + '</tr>' for k, r in enumerate(rows) if k != 1) + '</table>')
        else:
            if not s.startswith(' '):
                close()
            out.append(f'<p>{_inline(t)}</p>' if not lists else f'<br>{_inline(t)}')
        i += 1
    close()
    return '\n'.join(out)


def page(name=''):
    """One guide as a whole web page, or None when there is no such guide."""
    name = name.removesuffix('.md') or FIRST
    if name not in names():
        return None
    with open(os.path.join(DOCS, name + '.md'), encoding='utf-8') as f:
        md = f.read()
    others = ' · '.join(f'<a href="/guide/{n}">{n.replace("_", " ").capitalize()}</a>' for n in names() if n != name)
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(name.replace("_", " ").capitalize())}</title><style>{STYLE}</style>'
            f'<main>{render(md)}</main><h2>All guides</h2><nav>{others}</nav></html>')
