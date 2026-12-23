"""Reads a VRChat avatar's Unity project and says what will and won't come along into a VRM file.

It only reads text files. Unity need not be running, nothing in the project is changed, and nothing leaves this computer.
"""
import json
import os
import re
from collections import Counter

SKIP = {'Library', 'Temp', 'Logs', 'obj', '.git', 'Builds'}
TOON = ('liltoon', 'poiyomi', 'mtoon', 'unlit', 'standard', 'toon standard', 'vrchat/mobile')
# VRChat's own parts live in compiled files, so they are known by the fields they save.
PARTS = (('VRChat avatar', ('baseAnimationLayers:', 'lipSync:')), ('PhysBone', ('integrationType:', 'pull:', 'allowGrabbing:')), ('PhysBone collider', ('shapeType:', 'insideBounds:', 'bonesAsSpheres:')),
         ('Contact', ('collisionTags:',)), ('VRChat constraint', ('GlobalWeight:', 'Sources:')), ('Head chop', ('targetBones:', 'globalScaleFactor:')))
KINDS = {'198': 'Particle system', '82': 'Audio source', '108': 'Light', '96': 'Trail', '120': 'Line', '20': 'Camera', '54': 'Rigid body', '65': 'Box collider', '183': 'Cloth', '137': 'Skinned mesh'}


def read(path, most=80 << 20):
    try:
        if os.path.getsize(path) > most:
            return ''
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def blocks(text):
    """The objects in a Unity text file: (class number, text)."""
    for m in re.finditer(r'^--- !u!(\d+) &-?\d+.*?\n(.*?)(?=^--- !u!|\Z)', text, re.S | re.M):
        yield m[1], m[2]


def scan(root, only=None):
    root = os.path.abspath(root)
    if not os.path.isdir(os.path.join(root, 'Assets')):
        raise ValueError('That folder is not a Unity project: it has no Assets folder in it.')
    names, files = {}, []
    for d, sub, fs in os.walk(root):
        sub[:] = [s for s in sub if s not in SKIP]
        for f in fs:
            p, low = os.path.join(d, f), f.lower()
            if low.endswith('.meta'):
                if low.endswith(('.cs.meta', '.shader.meta', '.lilcontainer.meta', '.mat.meta', '.anim.meta', '.controller.meta', '.shadergraph.meta')):
                    g = re.search(r'^guid: (\w+)', read(p, 1 << 20), re.M)
                    if g:
                        names[g[1]] = os.path.relpath(p[:-5], root)
            elif low.endswith(('.unity', '.prefab', '.mat', '.anim', '.controller')) and os.sep + 'Packages' + os.sep not in p[len(root):]:
                files.append(p)
    r = {'scenes': [], 'parts': Counter(), 'add_ons': Counter(), 'shaders': Counter(), 'other_shaders': {}, 'toggles': set(), 'texture_swaps': set(), 'colour_changes': set(), 'moving_shapes': 0, 'unreadable': 0}
    for p in files:
        rel, t = os.path.relpath(p, root), read(p)
        if not t.startswith('%YAML'):
            r['unreadable'] += 1  # saved in Unity's binary form
            continue
        if p.endswith('.mat'):
            g = re.search(r'm_Shader: \{fileID: -?\d+, guid: (\w+)', t)
            s = names.get(g[1], '') if g else ''
            short = shader_name(os.path.join(root, s)) if s else 'Unity built-in' if g and g[1].startswith('0000') else 'missing'
            r['shaders'][short] += 1
            if not any(k in short.lower() for k in TOON) and short != 'Unity built-in':
                r['other_shaders'].setdefault(short, []).append(os.path.splitext(os.path.basename(p))[0])
        elif p.endswith('.anim'):
            n = os.path.splitext(os.path.basename(p))[0]
            if re.search(r'attribute: m_Materials', t):
                r['texture_swaps'].add(n)
            if re.search(r'attribute: material\.', t):
                r['colour_changes'].add(n)
            if re.search(r'attribute: m_IsActive', t):
                r['toggles'].add(n)
            r['moving_shapes'] += bool(re.search(r'attribute: blendShape\.', t))
        elif p.endswith(('.unity', '.prefab')):
            if only and only.lower() not in rel.lower():
                continue
            found = Counter()
            for k, b in blocks(t):
                if k in KINDS:
                    found[KINDS[k]] += 1
                elif k == '114':
                    kind = next((n for n, f in PARTS if all(x in b for x in f)), None)
                    if kind:
                        found[kind] += 1
                        if kind == 'PhysBone' and re.search(r'colliders:\s*\n\s*- ', b):
                            found['PhysBone with colliders'] += 1
                    else:
                        g = re.search(r'm_Script: \{fileID: -?\d+, guid: (\w+)', b)
                        s = names.get(g[1], '') if g else ''
                        if s:
                            r['add_ons'][(s.replace('\\', '/').split('/')[1] if s.startswith('Packages') else 'script') + ': ' + os.path.splitext(os.path.basename(s))[0]] += 1
            if found.get('VRChat avatar') or only:
                r['scenes'].append(rel)
                r['parts'] += found
    return r


def shader_name(path):
    m = re.search(r'Shader\s+"([^"]+)"', read(path, 4 << 20))
    return m[1] if m else os.path.splitext(os.path.basename(path))[0]


def report(r):
    """[(level, text)]: ok comes along, look needs checking, no stays behind."""
    p, out = r['parts'], []
    say = lambda lv, t: out.append((lv, t))
    few = lambda x, n=8: ', '.join(sorted(x)[:n]) + (f' and {len(x) - n} more' if len(x) > n else '')
    if not r['scenes']:
        say('look', 'No VRChat avatar was found in a scene or prefab. If the project saves files in binary form, set Edit, Project Settings, Editor, Asset Serialization to Force Text in a copy of the project.')
    else:
        say('ok', f"Avatar found in: {few(r['scenes'], 4)}.")
    if p['Skinned mesh']:
        say('ok', f"{p['Skinned mesh']} skinned meshes: shape, bones and shape keys come along. Clothes with their own bones are fine once they are merged, which the exporter does when Modular Avatar set them up.")
    if p['PhysBone']:
        say('look', f"{p['PhysBone']} PhysBones ({p['PhysBone with colliders']} use colliders): they become VRM spring bones. Check hair, tail and skirt afterwards: stiffness and limits feel different, and grabbing is gone.")
    if p['PhysBone collider']:
        say('look', f"{p['PhysBone collider']} PhysBone colliders: spheres and capsules come along. Flat planes and inside-out colliders do not exist in VRM 0.x.")
    toon = {k: v for k, v in r['shaders'].items() if k not in r['other_shaders'] and k != 'missing'}
    if toon:
        say('look', f"{sum(toon.values())} materials use {few(toon)}: they become VRM's toon material. Colours, shading, outlines and rim light are close. Glitter, fur, glass, decals, dissolve and moving textures are not carried over.")
    if r['other_shaders']:
        say('no', 'Materials with shaders an exporter may not know: ' + '; '.join(f'{k} ({few(v, 4)})' for k, v in list(r['other_shaders'].items())[:8]) + '.')
    if r['texture_swaps']:
        say('no', f"Animations that swap materials: {few(r['texture_swaps'])}. VRM can't do this. Put each look's pictures in data/skins and use the command \"skin <name>\" (docs/AVATAR.md).")
    if r['colour_changes']:
        say('no', f"Animations that change material values: {few(r['colour_changes'])}. Export the look you want to stream with.")
    if r['toggles']:
        say('look', f"Animations that switch parts on and off: {few(r['toggles'])}. Export with all parts you want switched ON, then use \"hide <part>\" and \"show <part>\".")
    for k, t in (('Contact', 'contacts'), ('VRChat constraint', 'VRChat constraints'), ('Head chop', 'head chop parts'), ('Particle system', 'particle systems'), ('Audio source', 'sounds'), ('Light', 'lights'), ('Trail', 'trails'), ('Cloth', 'Unity cloth parts')):
        if p[k]:
            say('no', f'{p[k]} {t} stay behind.')
    if r['add_ons']:
        say('look', 'Add-ons in use: ' + few([f'{k} x{v}' for k, v in r['add_ons'].items()], 10) + '. Those that build the avatar at upload, such as Modular Avatar, need an exporter that runs them.')
    if r['unreadable']:
        say('look', f"{r['unreadable']} files are saved in binary form and were not read.")
    return out


def main(folder, only=None, as_json=False):
    r = scan(folder, only)
    if as_json:
        print(json.dumps([{'level': a, 'text': b} for a, b in report(r)], indent=1))
        return
    for a, b in report(r):
        print({'ok': 'Comes along   ', 'look': 'Check after   ', 'no': 'Stays behind  '}[a] + b + '\n')
    print('Only read, nothing in the project was changed.')
