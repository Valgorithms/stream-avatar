"""Runs the tracking models on the NPU, a GPU or the CPU, whichever is there."""
import os
import threading
import time

import numpy as np

_core = None
_lock = threading.Lock()


def core():
    global _core
    with _lock:
        if _core is None:
            import openvino as ov
            _core = ov.Core()
            cache = os.environ.get('STREAMAVATAR_CACHE')
            if cache:  # compiled models are kept, so later starts are quick
                _core.set_property({'CACHE_DIR': cache})
        return _core


def devices():
    """[{id, kind, name}] in order of least power use first."""
    out = []
    for d in core().available_devices:
        try:
            name = core().get_property(d, 'FULL_DEVICE_NAME')
        except Exception:
            name = d
        kind = d.split('.')[0]
        try:
            integrated = 'INTEGRATED' in str(core().get_property(d, 'DEVICE_TYPE')).upper()
        except Exception:
            integrated = False
        out.append({'id': d, 'kind': kind, 'name': name, 'rank': {'NPU': 0, 'GPU': 1 if integrated else 3}.get(kind, 2)})
    return sorted(out, key=lambda d: d['rank'])


class Model:
    """One model on one device. Falls back to the CPU if the device can't run it."""

    def __init__(self, path, keep=None, device='CPU', threads=1):
        import openvino as ov
        self.path = path
        m = core().read_model(path)
        if keep is not None:  # drop answers nobody reads, and the work behind them
            m = ov.Model([m.outputs[i] for i in keep], [p for p in m.get_parameters()], 'pruned')
        shape = m.inputs[0].get_partial_shape()
        if shape.is_dynamic:
            m.reshape([1] + [d.get_length() for d in list(shape)[1:]])
        self.device, self.note = device, ''
        if device != 'CPU':
            try:
                self._compile(m, device, threads)
                self.run(np.zeros(self.shape, np.float32))
                return
            except Exception as e:
                self.note = f'{device} could not run {os.path.basename(path)}: {str(e).splitlines()[0][:120]}'
                self.device = 'CPU'
        self._compile(m, 'CPU', threads)

    def _compile(self, m, device, threads):
        opt = {'PERFORMANCE_HINT': 'LATENCY'}
        if device == 'CPU':
            # Full precision: with the short formats some CPUs pick, 3D points drift by 10 cm and more.
            opt.update(INFERENCE_NUM_THREADS=threads, NUM_STREAMS=1, INFERENCE_PRECISION_HINT='f32', ENABLE_CPU_PINNING=False)
        self.compiled = core().compile_model(m, device, opt)
        self.request = self.compiled.create_infer_request()
        self.shape = tuple(self.compiled.inputs[0].shape)
        self.outs = list(self.compiled.outputs)

    def run(self, x):
        r = self.request.infer([x], share_inputs=True, share_outputs=True)
        return [r[o] for o in self.outs]

    def picture(self, crop):
        """Run on an 8-bit RGB cut-out."""
        return self.run(crop.astype(np.float32)[None] * (1 / 255))

    def time(self, n=30):
        x = np.random.default_rng(0).random(self.shape, dtype=np.float32)
        for _ in range(3):
            self.run(x)
        t, c = time.perf_counter(), time.process_time()
        for _ in range(n):
            self.run(x)
        return (time.perf_counter() - t) / n * 1000, (time.process_time() - c) / n * 1000


class Shared:
    """A model that may run on another computer. Goes back to this one the moment that is slow or gone."""

    def __init__(self, local, kind, helper, metrics):
        self.local, self.kind, self.helper, self.metrics, self.device, self.shape = local, kind, helper, metrics, local.device, local.shape

    def picture(self, crop):
        p = self.helper(self.kind)
        if p is not None:
            try:
                r = p.ask(self.kind, crop)
                self.metrics.count('done on another computer')
                self.metrics.time(f'{self.kind} on {p.name}', p.trip[self.kind])
                return r
            except (OSError, ValueError):
                self.metrics.count('taken back from another computer')
        return self.local.picture(crop)

    def run(self, x):
        return self.local.run(x)

    def time(self, n=30):
        return self.local.time(n)
