"""Picks where the tracking models run: NPU, a graphics chip, or the CPU."""
from . import models, runtime


def check(device, metrics=None):
    """Time the body model on a device and compare its answers with the CPU's. None if it can't be used."""
    import numpy as np
    p = models.path('pose_full', 'pose_landmarks_detector.tflite')
    rng = np.random.default_rng(1)
    x = np.clip(rng.normal(0.5, 0.2, (1, 256, 256, 3)), 0, 1).astype(np.float32)
    x[0, 40:230, 90:165] *= 0.4
    m = runtime.Model(p, [0, 1, 4], device)
    if m.device != device:
        if metrics:
            metrics.event('warning', m.note)
        return None
    ref = runtime.Model(p, [0, 1, 4], 'CPU')
    off = float(np.abs(m.run(x)[2] - ref.run(x)[2]).max()) * 1000
    ms, cpu = m.time(25)
    return {'device': device, 'ms': round(ms, 2), 'cpu_ms': round(cpu, 2), 'difference_mm': round(off, 1)}


def pick(want, metrics):
    """'auto' takes the first of NPU, built-in graphics, CPU that is quick and gives the right answers."""
    if want and want.lower() != 'auto':
        return want.upper()
    for d in runtime.devices():
        if d['kind'] == 'CPU' or d['rank'] > 2:
            break
        try:
            r = check(d['id'], metrics)
        except Exception as e:
            metrics.event('warning', f"{d['name']} was skipped: {str(e).splitlines()[0][:120]}")
            continue
        if r and r['ms'] < 15 and r['difference_mm'] < 25:
            metrics.event('info', f"Tracking runs on {d['name']} ({r['ms']} ms a picture).")
            return d['id']
        metrics.event('info', f"{d['name']} was skipped: {r}")
    return 'CPU'
