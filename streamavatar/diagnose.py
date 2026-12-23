"""Turns measurements into plain findings with a suggested fix. Read by the control page and by AI helpers."""


def findings(s, cfg, metrics=None):
    out = []

    def add(level, what, fix, change=None):
        out.append({'level': level, 'problem': what, 'suggestion': fix, **({'setting_change': change} if change else {})})
    if not s['cameras']:
        add('info', 'No video source is set.', 'Add a camera number, a file or a stream address.')
    for c in s['cameras']:
        n, q = c['name'], c['tracking']
        if c['state'] != 'live':
            add('error', f"{n} is {c['state']}. {c['detail']}".strip(), 'Fix the address or the device; it reconnects by itself.')
            continue
        if c['fps'] and c['fps'] < 15:
            add('warning', f"{n} sends only {c['fps']} pictures a second.", 'More light helps most webcams run faster. On Wi-Fi, lower the stream\'s picture size.')
        if 0 < q.get('light', 255) < 45:
            add('warning', f'{n} is very dark.', 'Turn on a light in front of you. The app brightens the picture, but it can\'t bring back detail.')
        if not q.get('person_pixels'):
            add('warning', f'{n} is working, but nobody is found in it.', 'Step back until at least head and shoulders show, facing the camera.')
            continue
        if q.get('face') is False and cfg['tracking']['face']:
            add('info', f'{n} can\'t see a face.', 'Face the camera. With a headset on, use the microphone for lip movement.')
        elif 0 < q.get('face_pixels', 999) < 45:
            add('warning', f"The face is only {q['face_pixels']} pixels wide in {n}.", 'Come closer or use a sharper picture. Lips need about 45 pixels; below that, use the microphone.')
        if q.get('jitter_mm', 0) > 12:
            add('warning', f"Tracking from {n} shakes by about {q['jitter_mm']} mm.", 'Raise smoothing, or improve light.', {'tracking': {'smoothing': round(min(4, cfg['tracking']['smoothing'] * 1.6), 2)}})
    for c in s.get('other_computers', []):
        n = c.get('network') or {}
        if n.get('measured', 0) >= 10 and (n['usual_ms'] > 6 or n['often_ms'] > 15 or n['late_answers_in_5_minutes'] > 20):
            air = [w for w, k in ((c['name'], n['there']), ('this computer', n['here'])) if k == 'Wi-Fi']
            late = f", and {n['late_answers_in_5_minutes']} answers came too late in the last 5 minutes" if n['late_answers_in_5_minutes'] else ''
            add('warning', f"The network to {c['name']} is slow: usually {n['usual_ms']} ms there and back, at times {n['often_ms']} ms{late}.",
                f"{' and '.join(air)} {'are' if len(air) > 1 else 'is'} on Wi-Fi. A network cable is best. Next best is 5 or 6 GHz Wi-Fi close to the router." if air
                else 'Both are on a cable, so look for a download that fills the network, or an old switch.' if n['here'] == n['there'] == 'cable' else 'A network cable is best.')
        if n.get('best_mbit_there') and n['mbit_there'] < 0.6 * n['best_mbit_there']:
            add('warning', f"{c['name']}'s Wi-Fi is slower than before: {n['mbit_there']} Mbit a second, and it has been {n['best_mbit_there']}.",
                'It may have moved from 6 GHz to 5 GHz. On that computer, open Settings, Network & internet, Advanced network settings, and press Disable and then Enable next to Wi-Fi.')
        if c.get('role') == 'worker' and not c.get('in_use') and c.get('whole_picture_ms'):
            add('info', f"The chip on {c['name']} is not used right now: {c['why_not']}.", 'Nothing is needed. This computer tracks by itself and tries again.')
        if c.get('on_battery') and (c.get('battery_percent') or 0) < 40:
            add('warning', f"{c['name']} runs on its battery, at {c['battery_percent']}%.", 'Plug it in.')
    if s.get('simulation'):
        add('info', f"A simulation is running ({s['simulation'].replace('_', ' ')}). The avatar follows a pretend person.", 'Your own cameras and settings come back when it ends.')
    vr = s.get('trackers') or {}
    ds = vr.get('devices', [])
    for d in ds:
        if d['state'] == 'where is it worn?':
            add('info', f"{d['name']} ({d['id']}) is there, but not used: the app doesn't know where you wear it.", 'Stand up straight in view of the camera for a few seconds, or pick the place on the control page.')
        if d['state'] == 'disagrees':
            add('warning', f"{d['name']} ({d['id']}) is about {d['off_from_camera_cm']} cm from where everything else says it should be, so it is left out for now.", 'Check that it sits tight and is worn where the control page says. Then stand still for a moment and press Recenter me.')
        if d['battery_percent'] is not None and d['battery_percent'] < 15 and d['state'] != 'gone':
            add('warning', f"{d['name']} ({d['id']}) has {d['battery_percent']}% battery left.", 'Charge it soon. The camera takes over when it stops.')
    guessed = [d for d in ds if d['guess'] and d['state'] in ('standing by', 'leading')]
    if guessed and any(o.get('output') in ('VRChat', 'SteamVR (VMT)') for o in s['outputs']):
        add('info', 'Your headset program also sends guessed legs to VRChat, so the camera\'s legs stay out of VRChat.', 'To use the camera\'s legs there, switch off leg trackers in Virtual Desktop.')
    if ds and vr['lined_up']['usual_distance_cm'] and vr['lined_up']['usual_distance_cm'] > 15 and s['cameras']:
        add('warning', f"The headset and the camera disagree by about {vr['lined_up']['usual_distance_cm']} cm.", 'Set your height in the settings, and walk a few steps in view of the camera.')
    chip = s.get('chip') or {}
    want, used = chip.get('setting', 'auto'), chip.get('in_use', [])
    if 'stopped working' in chip.get('because', ''):
        add('warning', f"{chip['because'][0].upper()}{chip['because'][1:]}, so tracking runs on {chip['name']}.", 'Update that chip\'s driver, then start the app again.')
    elif chip.get('because', '').startswith('you picked ') and ', but ' in chip['because']:
        add('warning', f"{chip['because'][0].upper()}{chip['because'][1:]}, so tracking runs on {chip['name']}.", 'Update that chip\'s driver, or set it to auto.', {'tracking': {'device': 'auto'}})
    for c in chip.get('measured', []):
        if c['device'] in used and c['why'] and not c['ok']:
            add('warning', f"Tracking runs on {c['name']} because you picked it, but {c['why']}. The avatar may move wrongly.", 'Update that chip\'s driver, or set it to auto.', {'tracking': {'device': 'auto'}})
        elif c['device'] in used and c['why']:
            add('info', f"{c['name']} needs the processor for part of the tracking: {c['why']}.", 'Update that chip\'s driver. Nothing else is needed.')
    t = s['timings_ms'].get('tracking total', {})
    if t and t['middle'] > 1000 / cfg['tracking']['track_fps']:
        add('warning', f"Tracking one picture takes {t['middle']} ms, too long for {cfg['tracking']['track_fps']} a second.", 'Use the lighter body model or fewer pictures a second.', {'tracking': {'model': 'lite'}})
    a = s.get('avatar') or {}
    if a.get('ok') is False:
        add('error', f"The avatar did not load: {a.get('error')}", 'Export it from Unity as VRM and choose that file.')
    elif a.get('ok') and not ({'aa'} & set(a.get('expressions', []))) and not a.get('mouth', True):
        add('warning', 'The avatar has no mouth shapes the app recognises.', 'Set the mouth shapes when exporting, or map them on the lip sync page.')
    if cfg['avatar'] != 'off' and not s['renderer']['connected']:
        add('error', 'The part that draws the avatar is not connected.', 'Check that Edge or Chrome is installed and not blocked by security software.')
    for o in s['outputs']:
        if o['output'] == 'Spout2' and not o['on']:
            add('warning', o['state'] + '.', 'Use the raw stream in an OBS Media Source instead.')
    return out
