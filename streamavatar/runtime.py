"""Runs the tracking models on the NPU, a GPU or the CPU, whichever is there."""
import os
import threading
import time

import numpy as np

from . import models

_core = None
unfit = {}  # (chip, model file) -> why; these models run on the CPU instead. Filled in by choose.check
_lock = threading.Lock()


def core():
    global _core
    with _lock:
        if _core is None:
            import openvino as ov
            _core = ov.Core()
        return _core


def kept():
    """Folder for compiled models, so a chip that needs seconds to prepare one does it only once."""
    d = os.environ.get('STREAMAVATAR_CACHE') or os.path.join(models.root(), 'compiled')
    os.makedirs(d, exist_ok=True)
    return d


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


def spell_out(m):
    """Turn the model's half-size numbers into full-size ones, exactly. NVIDIA cards have no code for some of the
    conversions OpenVINO would otherwise leave to them ("Could not find a suitable kernel for convert"). Returns how many."""
    import openvino as ov
    from openvino import opset13
    n = 0
    for o in m.get_ordered_ops():
        if o.get_type_name() != 'Convert' or o.get_output_element_type(0) != ov.Type.f32:
            continue
        c = o.input_value(0).get_node()
        if c.get_type_name() == 'Constant' and c.get_output_element_type(0) == ov.Type.f16:
            full = opset13.constant(c.get_data().astype(np.float32)).output(0)
            for t in list(o.output(0).get_target_inputs()):
                t.replace_source_output(full)
            n += 1
    m.validate_nodes_and_infer_types()
    return n


class Model:
    """One model on one device. Falls back to the CPU if the device can't run it; `note` says so in a line, `trouble` in full."""

    def __init__(self, path, keep=None, device='CPU', threads=1):
        self.path, self.device, self.note, self.trouble = path, device, '', ''
        file = os.path.basename(path)
        if device != 'CPU':
            try:
                if (device, file) in unfit:
                    raise RuntimeError(unfit[device, file])
                m = self._read(path, keep)
                if device.startswith('GPU'):
                    spell_out(m)
                self._compile(m, device, threads)
                self.run(np.zeros(self.shape, np.float32))
                return
            except Exception as e:
                self.trouble = str(e).strip() or type(e).__name__
                self.note = f'{device} could not run {file}: {self.trouble.splitlines()[0][:120]}'
                self.device = 'CPU'
        self._compile(self._read(path, keep), 'CPU', threads)

    @staticmethod
    def _read(path, keep):
        import openvino as ov
        m = core().read_model(path)
        if keep is not None:  # drop answers nobody reads, and the work behind them
            m = ov.Model([m.outputs[i] for i in keep], [p for p in m.get_parameters()], 'pruned')
        shape = m.inputs[0].get_partial_shape()
        if shape.is_dynamic:
            m.reshape([1] + [d.get_length() for d in list(shape)[1:]])
        return m

    def _compile(self, m, device, threads):
        opt = {'PERFORMANCE_HINT': 'LATENCY'}
        if device == 'CPU' or device.startswith('GPU'):
            # Full precision: with the short formats that many CPUs and Intel graphics pick, 3D points drift by 10 to 100 cm.
            opt['INFERENCE_PRECISION_HINT'] = 'f32'
        if device == 'CPU':
            opt.update(INFERENCE_NUM_THREADS=threads, NUM_STREAMS=1, ENABLE_CPU_PINNING=False)
        else:
            opt['CACHE_DIR'] = kept()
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

    def __init__(self, local, kind, helper, metrics, size='full'):
        self.size = size
        self.local, self.kind, self.helper, self.metrics, self.shape, self.path = local, kind, helper, metrics, local.shape, local.path

    @property
    def device(self):
        return self.local.device

    def picture(self, crop):
        p = self.helper(self.kind)
        if p is not None:
            try:
                r = p.ask(self.kind, crop, size=self.size)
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
