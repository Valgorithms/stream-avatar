"""Choosing a chip and moving between them, with stand-ins: this computer's processor plays the NPU and graphics chips."""
import json
import os
import threading
import time

import numpy as np
import pytest

from streamavatar import choose, compare, models, runtime
from streamavatar.config import DEFAULTS
from streamavatar.metrics import Metrics

CPU, NPU = ('CPU', 'CPU', 'Test processor', 2), ('NPU', 'NPU', 'Test NPU', 0)
INTEL, NVIDIA = ('GPU.0', 'GPU', 'Test Intel graphics', 1), ('GPU.1', 'GPU', 'Test NVIDIA RTX', 3)
HAND = 'hand_landmarks_detector.tflite'


@pytest.fixture
def chips(monkeypatch, tmp_path):
    """chips(NPU, CPU, slow={'NPU': 30}, broken={('GPU.1', HAND)}, short={'GPU.0'}) puts those chips in this computer."""
    monkeypatch.setattr(runtime, 'unfit', {})
    monkeypatch.setattr(choose, '_checks', {})
    monkeypatch.setattr(choose, '_file', lambda: str(tmp_path / 'chips.json'))
    monkeypatch.setenv('STREAMAVATAR_CACHE', str(tmp_path / 'compiled'))
    real, run, state = runtime.Model._compile, runtime.Model.run, {'slow': {}, 'broken': set(), 'dead': set(), 'answers': {}}

    def compile(self, m, device, threads):
        if (device, os.path.basename(self.path)) in state['broken']:
            raise RuntimeError('Exception from compile_graph.cpp:61:\n[GPU] Could not find a suitable kernel for convert:Convert_120087\nF16_BFYX')
        if device in state.get('short', ()):
            self.compiled = runtime.core().compile_model(m, 'CPU', {'INFERENCE_PRECISION_HINT': 'bf16'})  # the fault Intel graphics had
            self.request, self.shape, self.outs = self.compiled.create_infer_request(), tuple(self.compiled.inputs[0].shape), list(self.compiled.outputs)
        else:
            real(self, m, 'CPU', threads)

    def slow(self, x):
        if self.device in state['dead']:
            raise RuntimeError('device lost')
        time.sleep(state['slow'].get(self.device, 0) / 1000)
        r = run(self, x)
        change = state['answers'].get(self.device)
        return change(os.path.basename(self.path), [a.copy() for a in r]) if change else r

    def put(*have, **more):
        monkeypatch.setattr(runtime, 'devices', lambda: sorted((dict(zip(('id', 'kind', 'name', 'rank'), d)) for d in have), key=lambda d: d['rank']))
        state.update(more)
        return state
    monkeypatch.setattr(runtime.Model, '_compile', compile)
    monkeypatch.setattr(runtime.Model, 'run', slow)
    return put


def made(id, ms, cpu, rank=None, name=None, ok=True):
    d = next(x for x in (CPU, NPU, INTEL, NVIDIA) if x[0] == id)
    return {'device': id, 'kind': d[1], 'name': name or d[2], 'rank': d[3] if rank is None else rank, 'ok': ok, 'why': '' if ok else 'its body points were 252 mm off', 'picture_ms': ms, 'cpu_ms': cpu,
            'parts': {'body': {'ms': ms / 3}}}


@pytest.fixture
def known(monkeypatch):
    """known(made(...), ...) skips measuring."""
    def put(*checks):
        monkeypatch.setattr(runtime, 'devices', lambda: sorted(({k: c[k] for k in ('kind', 'name', 'rank')} | {'id': c['device']} for c in checks), key=lambda d: d['rank']))
        monkeypatch.setattr(choose, 'check', lambda device, **k: next(c for c in checks if c['device'] == device))
        return choose.Chips(Metrics())
    return put


class Camera:
    def __init__(self, name, device, took=10.0):
        self.name, self.device, self.took, self.failed, self.moving = name, device, took, 0, False

    def move(self, d):
        self.device, self.failed = d, 0


def said(c):
    return ' '.join(e['text'] for e in c.metrics.events)


def go(c, t, seconds, **m):
    for i in range(seconds):
        c.tick(m, t + i, m.pop('settled', True))
    return t + seconds


# ---- the models themselves
@pytest.mark.parametrize('kind,file', [('pose_full', 'pose_landmarks_detector.tflite'), ('pose_full', 'pose_detector.tflite'), ('hand', HAND), ('face', 'face_landmarks_detector.tflite')])
def test_spelled_out_models_answer_exactly_the_same(kind, file):
    import openvino as ov
    p = models.path(kind, file)
    ref = runtime.Model(p)
    m = runtime.Model._read(p, None)
    assert runtime.spell_out(m) > 50
    assert not any(o.get_element_type() == ov.Type.f16 for op in m.get_ops() for o in op.outputs())
    x = np.random.default_rng(1).random(ref.shape, np.float32)
    want = [a.copy() for a in ref.run(x)]
    ref._compile(m, 'CPU', 1)
    for a, b in zip(want, ref.run(x)):
        assert np.abs(a - b).max() < 0.01


def test_graphics_chips_get_full_precision_and_no_half_size_numbers(monkeypatch, tmp_path):
    import openvino as ov
    monkeypatch.setenv('STREAMAVATAR_CACHE', str(tmp_path))
    real, seen = runtime.core(), {}

    class Core:
        read_model = staticmethod(real.read_model)

        @staticmethod
        def compile_model(m, device, opt):
            seen[device] = opt, sum(o.get_element_type() == ov.Type.f16 for op in m.get_ops() for o in op.outputs())
            return real.compile_model(m, 'CPU', {})
    monkeypatch.setattr(runtime, 'core', lambda: Core)
    for d in ('CPU', 'NPU', 'GPU.0', 'GPU.1'):
        assert runtime.Model(models.path('hand', HAND), None, d).device == d
    assert all(seen[d][0]['INFERENCE_PRECISION_HINT'] == 'f32' for d in ('CPU', 'GPU.0', 'GPU.1'))
    assert seen['GPU.0'][1] == seen['GPU.1'][1] == 0 and 'INFERENCE_PRECISION_HINT' not in seen['NPU'][0]


# ---- measuring
def off_by(mm, odd=0.0, flag=None):
    """Answers like another kind of chip's: every point about this far off, and in one picture of nine an odd point this many mm more."""
    rng, count = np.random.default_rng(5), {}

    def change(file, r):
        if file == 'face_landmarks_detector.tflite':
            return r
        n = count[file] = count.get(file, 0) + 1
        d = rng.normal(size=(r[3].size // 3, 3))
        d *= mm / 1000 / np.linalg.norm(d, axis=1, keepdims=True)
        if n % 9 == 4:
            d[-1] += odd / 1000
        r[3] = r[3] + d.reshape(r[3].shape).astype(np.float32)
        if flag is not None:
            r[1] = np.full_like(r[1], flag)
        return r
    return change


def test_the_pictures_show_a_person_and_noise_does_not():
    c = compare.cutouts()
    assert len(c['body']) == sum(map(len, compare.FRAMES.values())) and min(map(len, c.values())) >= compare.LEAST
    for part in ('body', 'body (light)', 'hand', 'face'):
        kind, file, keep = choose.PARTS[part][:3]
        m = runtime.Model(models.path(kind, file), keep)
        assert min(compare.seen(part.split()[0], m.picture(x)) for x in c[part.split()[0]]) > 0.5, part
        assert compare.seen(part.split()[0], m.picture(np.random.default_rng(1).integers(0, 255, m.shape[1:], np.uint8))) < 0.5, part


def test_a_slightly_different_chip_is_good(chips):
    chips(NPU, INTEL, CPU, answers={'NPU': off_by(5, odd=300)})  # like a real NPU, with one odd picture in nine
    c = choose.Chips(Metrics())
    assert c.choose('auto', 10) == 'NPU' and 'least power' in c.because
    p = choose.check('NPU')['parts']
    assert 4 < p['body']['off'] < 6 and p['body']['worst'] < 10 and p['body']['farthest'] > 300 and p['body']['pictures'] == 10
    assert not any('why' in x for x in p.values()) and 'skipped' not in said(c) and 'needs the processor' not in said(c)


@pytest.mark.parametrize('change,why', [(off_by(250), 'body points were 250 mm off'), (off_by(18), 'body points were 18 mm off'), (off_by(float('nan')), 'body points were nan mm off'), (off_by(1, flag=0.1), 'missed the body in 10 of 10')])
def test_a_wrong_chip_is_not_chosen(chips, change, why):
    chips(NPU, CPU, answers={'NPU': change})
    c = choose.Chips(Metrics())
    assert c.choose('auto') == 'CPU'
    assert why in choose.check('NPU')['why'] and why in said(c)
    assert not os.path.exists(choose._file())  # so the next start looks again


def test_short_numbers_are_found_wrong_on_real_pictures(chips):
    if 'BF16' not in runtime.core().get_property('CPU', 'OPTIMIZATION_CAPABILITIES'):
        pytest.skip('this processor has no short number format to be wrong with')
    chips(INTEL, CPU, short={'GPU.0'})
    c = choose.Chips(Metrics())
    assert c.choose('auto') == 'CPU' and choose.check('GPU.0')['parts']['body']['worst'] > 100


def test_a_wrong_chip_you_name_is_used_with_a_warning(chips):
    from streamavatar.detect import PoseTracker
    from streamavatar.diagnose import findings
    chips(NPU, CPU, answers={'NPU': off_by(250)})
    c = choose.Chips(Metrics())
    assert c.choose('NPU') == 'NPU' and 'you picked it, although its body points were 250 mm off' in c.because
    assert 'may move wrongly' in said(c) and 'was skipped' not in said(c)
    assert PoseTracker('full', 'NPU').marks.device == PoseTracker('lite', 'NPU').marks.device == 'NPU'
    assert runtime.Model(models.path('hand', HAND), None, 'NPU').device == 'CPU'  # wrong hands still go to the processor
    f = findings({'cameras': [], 'timings_ms': {}, 'outputs': [], 'renderer': {'connected': True}, 'chip': c.status()}, DEFAULTS)
    assert any('because you picked it, but its body points were 250 mm off' in x['problem'] for x in f)
    assert c.choose('auto') == 'CPU'


def test_a_chip_you_name_that_cannot_run_is_not_used(chips):
    chips(NVIDIA, CPU, broken={('GPU.1', 'pose_landmarks_detector.tflite')})
    c = choose.Chips(Metrics())
    assert c.choose('GPU') == 'CPU' and 'you picked GPU, but' in c.because


def test_one_failing_model_does_not_cost_the_whole_chip(chips):
    chips(NVIDIA, CPU, broken={('GPU.1', HAND)})
    r = choose.check('GPU.1')
    assert r['ok'] and set(r['parts']) == set(choose.PARTS)
    assert 'ms' in r['parts']['body'] and 'ms' in r['parts']['face']
    assert 'Could not find a suitable kernel' in r['parts']['hand']['trouble'] and 'F16_BFYX' in r['parts']['hand']['trouble']
    assert runtime.Model(models.path('hand', HAND), None, 'GPU.1').device == 'CPU'
    assert runtime.Model(models.path('face', 'face_landmarks_detector.tflite'), None, 'GPU.1').device == 'GPU.1'
    from streamavatar import bench
    d = runtime.devices()
    t = bench.text({'chip': 'x', 'cores': 1, 'system': 'y', 'devices': d, 'models': {x['id']: bench.models_on(x['id']) for x in d}, 'auto_picks': 'CPU', 'why': 'z', 'tracking': {}, 'moves': []})
    assert 'F16_BFYX' in t and t.count('ms a picture') == 9


def test_measurements_are_kept_for_the_next_start(chips, tmp_path):
    chips(NPU, CPU)
    first = choose.check('NPU')
    choose._checks.clear()
    assert choose.check('NPU')['parts'] == first['parts']
    (tmp_path / 'chips.json').write_text('{broken')
    choose._checks.clear()
    assert choose.check('NPU')['ok']
    kept = json.loads((tmp_path / 'chips.json').read_text())
    assert len(kept) == 1


def test_results_from_an_older_check_are_measured_again(chips, tmp_path):
    chips(NPU, INTEL, CPU)
    choose.check('NPU')
    choose.check('GPU.0')
    file = tmp_path / 'chips.json'
    kept = json.loads(file.read_text())
    assert len(kept) == 2  # the second chip doesn't push the first one out
    old = {k.replace(choose.MEASURED, 'v1'): {**v, 'ok': False, 'why': 'from before'} for k, v in kept.items()}
    file.write_text(json.dumps(old))
    choose._checks.clear()
    assert choose.check('NPU')['ok']
    assert [k.endswith(choose.MEASURED) for k in json.loads(file.read_text())] == [True]


# ---- choosing
def test_the_npu_comes_first_even_when_a_graphics_chip_is_faster(known):
    c = known(made('NPU', 9, 1), made('GPU.0', 5, 3), made('GPU.1', 3, 3), made('CPU', 13, 22))
    assert c.choose('auto', 30) == 'NPU' and 'least power' in c.because


def test_the_npu_gives_way_when_it_is_too_slow(known):
    c = known(made('NPU', 14, 1), made('GPU.0', 9, 3), made('GPU.1', 4, 3), made('CPU', 13, 22))
    assert c.choose('auto', 30) == 'NPU'
    assert c.choose('auto', 60) == 'GPU.1' and '60 pictures' in c.because
    assert c.choose('auto', 30, cameras=5) == 'GPU.1'


def test_the_npu_stays_when_nothing_is_faster(known):
    c = known(made('NPU', 14, 1), made('GPU.1', 13, 3), made('CPU', 13, 22))
    assert c.choose('auto', 90) == 'NPU'


def test_without_an_npu_the_best_measured_chip_wins(known):
    assert known(made('GPU.1', 6, 6, name='Test NVIDIA RTX'), made('CPU', 13, 22)).choose() == 'GPU.1'
    assert known(made('GPU.1', 14, 18), made('CPU', 13, 22)).choose() == 'CPU'  # hardly better, and it has an avatar to draw
    assert known(made('GPU.1', 1, 1, ok=False), made('CPU', 13, 22)).choose() == 'CPU'
    assert known(made('CPU', 13, 22)).choose() == 'CPU'


def test_a_named_chip_is_kept_and_a_bad_or_missing_one_is_not(known):
    c = known(made('NPU', 9, 1), made('GPU.0', 5, 3, ok=False), made('GPU.1', 40, 40), made('CPU', 13, 22))
    assert c.choose('gpu.1') == 'GPU.1' and c.because == 'you picked it'
    assert c.choose('GPU') == 'GPU.1'  # the other one is wrong
    assert c.choose('nvidia') == 'GPU.1' and c.choose('cpu') == 'CPU'
    assert c.choose('GPU.0') == 'NPU' and '252 mm' in c.because
    assert c.choose('GPU.7') == 'NPU' and 'no GPU.7' in c.because
    cam = Camera('a', 'GPU.1', 60)
    c.choose('GPU.1')
    c.watch([cam])
    go(c, 0, 60, busy=3.0)
    assert cam.device == 'GPU.1'


# ---- moving
def test_moves_to_graphics_when_too_slow_and_back_when_it_can(known):
    c = known(made('NPU', 9, 1), made('GPU.0', 5, 3), made('GPU.1', 3, 3), made('CPU', 13, 22))
    c.choose('auto', 30)
    cam = Camera('a', 'NPU', 45)  # something else keeps the NPU busy
    c.watch([cam])
    c._all()
    t = go(c, 100, 2, busy=1.3)
    assert cam.device == 'NPU'
    t = go(c, t, 2, busy=1.3)
    assert cam.device == 'GPU.1' and "can't keep up" in c.status()['because'] and c.status()['in_use'] == ['GPU.1']
    cam.took = 9
    t = go(c, t, 25, busy=0.3)
    assert cam.device == 'GPU.1'
    t = go(c, t, 10, busy=0.3)
    assert cam.device == 'NPU'


def test_never_flickers_between_chips(known):
    c = known(made('NPU', 9, 1), made('GPU.1', 3, 3), made('CPU', 13, 22))
    c.choose('auto', 30)
    cam, moves, last, slow = Camera('a', 'NPU', 45), 0, 'NPU', 0
    c.watch([cam])
    c._all()
    for i in range(3600):  # an hour of an NPU that is always too slow
        cam.took = 45 if cam.device == 'NPU' else 9
        c.tick({'busy': cam.took * 0.03}, i)
        moves, last, slow = moves + (cam.device != last), cam.device, slow + (cam.device == 'NPU')
    assert moves <= 20 and slow < 100


def test_a_move_that_did_not_help_is_not_repeated(known):
    """When the whole computer is slow, no chip helps. Then quality has to give way, not the chip again and again."""
    c = known(made('NPU', 9, 1), made('GPU.0', 6, 3), made('GPU.1', 3, 3), made('CPU', 13, 22))
    c.choose('auto', 30)
    cam, moves, last = Camera('a', 'NPU', 60), 0, 'NPU'
    c.watch([cam])
    c._all()
    for i in range(290):
        c.tick({'busy': 1.8}, i, False)
        moves, last = moves + (cam.device != last), cam.device
    assert moves <= 3


def test_a_busy_graphics_card_is_left_alone(known):
    c = known(made('NPU', 9, 1), made('GPU.1', 3, 3), made('CPU', 40, 60))
    c.choose('auto', 30)
    cam = Camera('a', 'NPU', 40)
    c.watch([cam])
    c._all()
    go(c, 0, 20, busy=1.2, gpu=97)
    assert cam.device == 'NPU'
    go(c, 50, 20, busy=1.2, gpu=30)
    assert cam.device == 'GPU.1'


def test_gives_the_graphics_card_back_to_a_game(known):
    c = known(made('GPU.1', 5, 5), made('CPU', 13, 22))
    assert c.choose('auto', 30) == 'GPU.1'
    cam = Camera('a', 'GPU.1', 11)
    c.watch([cam])
    t = go(c, 0, 10, busy=0.4, gpu=99)
    assert cam.device == 'CPU' and 'other work' in c.because
    t = go(c, t, 100, busy=0.6, gpu=90)
    assert cam.device == 'CPU'
    go(c, t, 100, busy=0.6, gpu=20)
    assert cam.device == 'GPU.1'


def test_several_cameras_are_shared_out(known):
    c = known(made('NPU', 9, 1), made('GPU.0', 8, 3), made('CPU', 13, 22))
    c.choose('auto', 30, 3)
    cams = [Camera(n, 'NPU', 36) for n in 'abc']
    c.watch(cams)
    c._all()
    t = go(c, 0, 5, busy=1.1)
    assert [x.device for x in cams].count('GPU.0') == 1 and cams[0].device == 'NPU'
    assert c.status()['in_use'] == ['NPU', 'NPU', 'GPU.0'] and ' and ' in c.status()['name']


def test_the_delay_limit_counts(known):
    c = known(made('NPU', 9, 1), made('GPU.0', 4, 3), made('CPU', 13, 22))
    c.choose()
    cam = Camera('a', 'NPU', 20)
    c.watch([cam])
    c._all()
    go(c, 0, 10, busy=0.6, delay=70, delay_limit=0)
    assert cam.device == 'NPU'
    go(c, 20, 10, busy=0.6, delay=70, delay_limit=50)
    assert cam.device == 'GPU.0' and 'delay' in c.because


def test_a_chip_that_dies_is_left_for_good(known):
    c = known(made('NPU', 9, 1), made('CPU', 13, 22))
    c.choose('NPU')
    cam = Camera('a', 'NPU')
    c.watch([cam])
    cam.failed = 6
    go(c, 0, 1)
    assert cam.device == 'CPU' and 'stopped working' in said(c)
    go(c, 1, 700, busy=0.2)
    assert cam.device == 'CPU'


# ---- with real tracking
def test_tracking_goes_on_while_the_chip_changes(chips, clip, until):
    from streamavatar.sources import Source
    from streamavatar.tracker import Tracker
    chips(NPU, INTEL, CPU)
    got, M = [], Metrics()
    s = Source(clip, name='a')
    t = Tracker(s, {**DEFAULTS['tracking'], 'device': 'NPU'}, M, lambda n, m: got.append((time.monotonic(), m)))
    s.start()
    t.start()
    try:
        assert until(lambda: len(got) > 20)
        for d in ('GPU.0', 'CPU', 'NPU'):
            n = len(got)
            t.move(d)
            assert until(lambda: not t.moving)
            assert t.pose.marks.device == t.pose.finder.device == t.face.marks.device == d and all(h.model.device == d for h in t.hands.values())
            assert until(lambda: len(got) > n + 15)
        assert not M.counts.get('tracking errors') and all(m is not None for _, m in got[20:])
    finally:
        t.stop()
        s.stop()


def test_bench_tries_moving_between_chips(chips, clip):
    from streamavatar.bench import moving
    chips(NPU, CPU)
    r = moving(['NPU', 'CPU'], clip, 1)
    assert [(x['from'], x['to'], x['worked'], x['errors']) for x in r] == [('NPU', 'CPU', True, 0), ('CPU', 'NPU', True, 0)]


def test_the_whole_app_moves_off_a_chip_that_dies(chips, clip, until, tmp_path):
    from streamavatar.config import Config
    from streamavatar.engine import App
    from test_quality import free
    state = chips(NPU, CPU)
    c = Config(str(tmp_path / 's.json'))
    c.change({'sources': [{'input': clip, 'loop': True}], 'avatar': 'off', 'auto_setup': False, 'tracking': {'track_fps': 12}, 'port': free(), 'outputs': {'raw': {'on': False}, 'spout': {'on': False}}}, save=False)
    a = App(c).start()
    try:
        assert until(lambda: a.metrics.counts.get('poses', 0) > 10, 20)
        s = a.status()
        assert s['chip']['in_use'] == ['NPU'] and s['cameras'][0]['device'] == 'NPU' and 'least power' in s['chip']['because']
        state['dead'].add('NPU')
        assert until(lambda: a.trackers[0].pose.marks.device == 'CPU', 15)
        n = a.metrics.counts['poses']
        assert until(lambda: a.metrics.counts['poses'] > n + 10, 10)
        assert any('stopped working' in f['problem'] for f in a.diagnose()['findings'])
    finally:
        a.stop()


def test_findings_name_a_chip_that_was_refused(known):
    from streamavatar.diagnose import findings
    c = known(made('GPU.0', 5, 3, ok=False), made('CPU', 13, 22))
    base = {'cameras': [], 'timings_ms': {}, 'outputs': [], 'renderer': {'connected': True}}

    def found(want):
        c.choose(want)
        return ' '.join(f['problem'] for f in findings({**base, 'chip': c.status()}, DEFAULTS))
    assert 'You picked GPU, but its body points were 252 mm off, so tracking runs on Test processor (CPU).' in found('GPU')
    assert 'picked' not in found('CPU') and 'picked' not in found('auto')


def test_chip_checks_can_run_side_by_side(chips):
    chips(NPU, CPU)
    out = []
    ts = [threading.Thread(target=lambda: out.append(choose.check('NPU')['ok'])) for _ in range(3)]
    [x.start() for x in ts]
    [x.join() for x in ts]
    assert out == [True] * 3
