"""Limits, presets, switches, and staying with one person."""
import threading
import time

import numpy as np
import pytest
from test_app import free, make

from streamavatar import presets
from streamavatar.config import DEFAULTS, Config, merge
from streamavatar.governor import CPU_STEPS, Governor
from streamavatar.metrics import Metrics

LIMITS = {**DEFAULTS['limits'], 'cpu_percent': 20}


def run(g, seconds, start, **m):
    for i in range(seconds):
        g.tick(m, start + i)
    return start + seconds


def test_steps_down_in_order_and_back_without_flicker():
    k = []
    g = Governor(LIMITS, Metrics(), k.append)
    t = run(g, 60, 1000, cpu=10)
    assert g.cpu.level == 0
    levels = []
    for i in range(30):
        g.tick({'cpu': 40}, t + i)
        levels.append(g.cpu.level)
    assert levels == sorted(levels) and max(levels) == len(CPU_STEPS)
    assert g.knobs()['model'] == 'lite' and g.knobs()['rate'] == 0.4 and g.knobs()['draw'] == 0.5
    t = run(g, 14, t + 30, cpu=5)
    assert g.cpu.level == len(CPU_STEPS)  # not yet
    t = run(g, 300, t, cpu=5)
    assert g.cpu.level == 0 and g.status()['processor']['lowered'] == []


def test_a_step_that_was_too_much_waits_longer():
    """A load that fits at step 1 and not at step 0 must not switch back and forth."""
    g, changes, t = Governor(LIMITS, Metrics(), lambda k: None), 0, 0
    last = 0
    for i in range(1800):  # half an hour
        g.tick({'cpu': 25 if g.cpu.level == 0 else 14}, t + i)
        changes, last = changes + (g.cpu.level != last), g.cpu.level
    assert changes <= 20


def test_battery_and_switching_it_off():
    g = Governor(DEFAULTS['limits'], Metrics(), lambda k: None)
    g.tick({'on_battery': True}, 0)
    assert g.cpu.level == 3 and g.status()['processor']['because'] == 'running on battery'
    run(g, 100, 1, on_battery=False)
    assert g.cpu.level == 0
    g.set({**DEFAULTS['limits'], 'adjust': False})
    run(g, 100, 200, busy=9.0, whole_cpu=100)
    assert g.cpu.level == 0


def test_graphics_steps_leave_the_processor_alone():
    g = Governor({**DEFAULTS['limits'], 'gpu_percent': 80}, Metrics(), lambda k: None)
    run(g, 4, 0, gpu=99)
    assert g.gpu.level == 1 and g.cpu.level == 0 and g.knobs()['scale'] == 0.75


@pytest.mark.parametrize('name', list(presets.ALL))
def test_presets_are_ordinary_settings(name):
    merge(DEFAULTS, presets.ALL[name][1])


def test_first_start_picks_settings_and_keeps_yours(tmp_path, clip):
    from streamavatar.engine import App
    c = Config(str(tmp_path / 's.json'))
    c.change({'sources': [{'input': clip}], 'avatar': 'off', 'port': free(), 'outputs': {'raw': {'on': False}}}, save=False)
    a = App(c).start()
    try:
        assert any('Settings picked for this computer' in e['text'] for e in a.metrics.events)
        kept = Config(str(tmp_path / 's.json'))
        assert not kept.fresh and kept['sources'] == [] and kept['avatar'] == ''  # the command line's choices are not saved
        assert c['avatar'] == 'off'
    finally:
        a.stop()


def test_everything_off_costs_nothing(tmp_path):
    before = set(threading.enumerate())
    a = make(free(), free(), avatar='off', idle=False, outputs={'raw': {'on': False}, 'spout': {'on': False}}).start()
    try:
        names = {t.name for t in set(threading.enumerate()) - before}
        assert not names & {'raw stream', 'spout', 'link', 'link beacon', 'osc in', 'sound', 'hotkeys', 'twitch', 'chat queue', 'phone page'}
        import psutil
        p = psutil.Process()
        time.sleep(1)
        c = sum(p.cpu_times()[:2])
        time.sleep(4)
        assert (sum(p.cpu_times()[:2]) - c) / 4 < 0.06
        assert a.renderer is None
    finally:
        a.stop()


def test_parts_switched_off_are_not_loaded(clip):
    from streamavatar.sources import Source
    from streamavatar.tracker import Tracker
    t = Tracker(Source(clip), {**DEFAULTS['tracking'], 'device': 'CPU', 'face': False, 'hands': False}, Metrics(), lambda *a: None)
    assert t.face is None and not t.hands


def test_strength_per_part():
    from streamavatar import quat as Q
    from streamavatar.engine import scaled
    from streamavatar.motion import Motion, joints_from
    m = Motion()
    m.bones = {'head': Q.axis((0, 1, 0), .2), 'leftUpperLeg': Q.axis((1, 0, 0), -1.0)}
    m.joints = joints_from(m.bones)
    s = scaled(m, {**DEFAULTS['tracking']['strength'], 'head': 2.0, 'legs': 0.0}, 1.7)
    assert Q.angle(s.bones['head']) == pytest.approx(.4, abs=.01) and Q.angle(s.bones['leftUpperLeg']) < .01
    assert abs(s.joints['leftKnee'][1] - s.joints['rightKnee'][1]) < .01 and Q.angle(m.bones['leftUpperLeg']) == pytest.approx(1)
    assert scaled(m, DEFAULTS['tracking']['strength'], 1.7) is m


def two_people(clip):
    """The same performer twice in one wide picture: you in the middle, and someone who walks past in front."""
    import av
    with av.open(clip) as b:
        f = [x.to_ndarray(format='rgb24') for x in b.decode(video=0)]
    return f


def test_stays_with_one_person(clip):
    from streamavatar.detect import PoseTracker
    from streamavatar.picture import Picture
    f, p = two_people(clip), PoseTracker('lite')
    p.hold = True
    h, w = f[0].shape[:2]
    at = []
    for i in range(0, 100):
        a = np.full((h, w * 2, 3), f[0][5, 5], np.uint8)
        if not 40 <= i < 52:  # you are hidden for half a second
            a[:, :w] = f[i]
        if i > 15:
            a[:, w:] = f[i + 60]  # somebody else is there the whole time
        b = p.track(Picture(a))
        at.append(None if b is None else float(b.pix[[11, 12, 23, 24], 0].mean()))
    seen = [x for x in at if x is not None]
    assert max(seen) < w, 'it jumped to the other person'
    assert at[-1] is not None and len(seen) > 75
