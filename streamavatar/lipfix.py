"""Lip sync setup help: finds an avatar's mouth and eye shapes, checks them, and matches them by itself.

The result is a small profile kept by the app, one per avatar file. The avatar and the Unity project stay as they are.
"""
import hashlib
import json
import os
import re

from .models import home

WANT = {
    'aa': r'(^|[._ ])v[._ ]?aa$|^aa$|mouth[._ ]?a$|^a$|^あ$|fcl_mth_a$|viseme_aa$', 'ih': r'(^|[._ ])v[._ ]?ih$|^ih$|mouth[._ ]?i$|^i$|^い$|fcl_mth_i$|viseme_i$',
    'ou': r'(^|[._ ])v[._ ]?ou$|^ou$|mouth[._ ]?u$|^u$|^う$|fcl_mth_u$|viseme_u$', 'ee': r'(^|[._ ])v[._ ]?e$|^ee$|mouth[._ ]?e$|^e$|^え$|fcl_mth_e$|viseme_e$',
    'oh': r'(^|[._ ])v[._ ]?oh$|^oh$|mouth[._ ]?o$|^o$|^お$|fcl_mth_o$|viseme_o$',
    'blinkLeft': r'blink[._ ]?(l|left)$|eye[._ ]?blink[._ ]?left$|eyeclosed[._ ]?left$|wink[._ ]?(l|left)$|^ウィンク$|fcl_eye_close_l$', 'blinkRight': r'blink[._ ]?(r|right)$|eye[._ ]?blink[._ ]?right$|eyeclosed[._ ]?right$|wink[._ ]?(r|right)$|^ウィンク右$|fcl_eye_close_r$',
    'blink': r'(^|[._ ])blink$|eyes?[._ ]?closed?$|^まばたき$|fcl_eye_close$',
}
MOUTH = ('aa', 'ih', 'ou', 'ee', 'oh')
SAY = {'aa': 'ah', 'ih': 'ee as in see', 'ou': 'oo', 'ee': 'eh', 'oh': 'oh', 'blink': 'blink', 'blinkLeft': 'left wink', 'blinkRight': 'right wink'}


def guess(shapes):
    """shapes: {name: {moves, mouth, eyes}} from the renderer. Returns the best shape key for each need."""
    out = {}
    for k, p in WANT.items():
        hit = [n for n in shapes if re.search(p, n.lower())]
        good = [n for n in hit if shapes[n]['moves'] > 0.0005]
        if good:  # prefer VRChat's own names, then the one that moves most
            out[k] = min(good, key=lambda n: (not n.lower().startswith('vrc'), -shapes[n]['moves']))
    return out


def report(info, profile):
    """Problems with this avatar's mouth and eyes. info comes from the renderer."""
    shapes, have, P = info.get('shapes') or {}, info.get('measured') or {}, []

    def add(level, what, fix):
        P.append({'level': level, 'problem': what, 'suggestion': fix})
    used = profile.get('map', {})
    can = guess(shapes)
    moves = lambda k: shapes[used[k]]['moves'] if k in used and used[k] in shapes else have.get(k, {}).get('moves', 0)
    missing = [k for k in MOUTH if moves(k) < 0.0005]
    if missing:
        fixable = [k for k in missing if k in can]
        if len(missing) == 5 and not fixable:
            if info.get('jaw'):
                add('warning', 'The avatar has no mouth shapes, but it has a jaw bone.', 'The app opens the jaw with loudness instead.')
            else:
                add('error', 'The avatar has no mouth shapes and no jaw bone, so its mouth can\'t move.', 'Export it again with its visemes. In a VRChat project they are usually named vrc.v_aa and so on.')
        elif fixable:
            add('warning', f'Mouth shapes not connected: {", ".join(SAY[k] for k in fixable)}. The avatar does have matching shape keys.', 'Use fix_lips to connect them.')
        for k in missing:
            if k not in can and len(missing) < 5:
                add('warning', f'No shape for "{SAY[k]}".', 'The nearest other shape is used.')
    m = {k: (have.get(k) or {}) for k in MOUTH if k not in missing}
    for k, v in m.items():
        s = shapes.get(used.get(k)) or v
        if s.get('moves', 0) < 0.002:
            add('info', f'The "{SAY[k]}" shape barely moves ({s["moves"] * 1000:.1f} mm).', 'It may look like nothing is happening. The app can boost it.')
        if s.get('eyes', 0) > s.get('mouth', 0) * 1.5:
            add('warning', f'The "{SAY[k]}" shape moves the eyes more than the mouth.', 'It is probably connected to the wrong shape key.')
    ks = list(m)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            if m[a].get('print') and m[a]['print'] == m[b].get('print'):
                add('warning', f'"{SAY[a]}" and "{SAY[b]}" look exactly the same.', 'One of them is probably a copy. Check the visemes in the avatar project.')
    if 'aa' in m and 'ou' in m and m['ou'].get('opens', 0) > m['aa'].get('opens', 0) * 1.4 and m['aa'].get('opens', 0) > 0:
        add('warning', '"oo" opens the mouth wider than "ah".', 'These two may be swapped.')
    if max(moves('blink'), moves('blinkLeft')) < 0.0005:
        add('info', 'The avatar can\'t blink.', 'Use fix_lips to connect an eye shape.' if any(k in can for k in ('blink', 'blinkLeft')) else 'It has no eye closing shape.')
    return P


def key_for(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()[:16]


def load(path):
    p = os.path.join(home(), 'avatars', key_for(path) + '.json')
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(path, profile):
    d = os.path.join(home(), 'avatars')
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, key_for(path) + '.json'), 'w', encoding='utf-8') as f:
        json.dump(profile, f, indent=1, ensure_ascii=False)


def propose(info):
    """A profile that connects every shape that can be found and evens out weak ones."""
    shapes, have = info.get('shapes') or {}, info.get('measured') or {}
    g, prof = guess(shapes), {'map': {}, 'gain': {}}
    for k in WANT:
        if have.get(k, {}).get('moves', 0) < 0.0005 and k in g:
            prof['map'][k] = g[k]
    for k in MOUTH:
        mv = shapes[prof['map'][k]]['moves'] if k in prof['map'] else have.get(k, {}).get('moves', 0)
        if 0.0005 <= mv < 0.004:
            prof['gain'][k] = round(min(2.0, 0.006 / mv), 2)
    if not any(have.get(k, {}).get('moves', 0) >= 0.0005 or k in prof['map'] for k in MOUTH) and info.get('jaw'):
        prof['jaw'] = 14  # degrees at full loudness
    return prof
