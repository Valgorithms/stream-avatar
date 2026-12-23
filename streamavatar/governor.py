"""Keeps the app within limits: lowers quality one visible step at a time, and brings it back when there is room.

The steps always come in the same order. Going down takes 3 seconds of trouble; coming back takes 15 seconds with
clear room to spare. When a step back up turns out to be too much, the next try waits twice as long, so it never flickers.
"""
import time

# What each step adds to the ones before it.
CPU_STEPS = (('face at half speed', {'face_every': 2}), ('hands at half speed', {'hand_every': 2}), ('tracking at two thirds speed', {'rate': 0.67}),
             ('light body model', {'model': 'lite'}), ('tracking at a third of the speed', {'rate': 0.4, 'face_every': 3, 'hand_every': 3}), ('drawing at half speed', {'draw': 0.5}))
GPU_STEPS = (('drawing at three quarter size', {'scale': 0.75}), ('drawing at two thirds speed', {'draw': 0.67}), ('drawing at half size', {'scale': 0.5}), ('drawing at 40% speed', {'draw': 0.4}))
FULL = {'face_every': 1, 'hand_every': 1, 'rate': 1.0, 'model': '', 'draw': 1.0, 'scale': 1.0}


class Side:
    """One ladder: the processor's or the graphics card's."""

    def __init__(self, name, steps, floor=0):
        self.name, self.steps, self.level, self.floor = name, steps, floor, floor
        self.over = self.under = None
        self.patience, self.raised, self.reason, self.went_up = 15.0, -1e9, '', False

    def feel(self, now, load, reason):
        """load: 1.0 is exactly at the limit. Returns True when the level changed."""
        if load > 1.0:
            self.under = None
            self.over = now if self.over is None else self.over
            if now - self.over >= 3 and self.level < len(self.steps):
                if now - self.raised < 25:  # the last step up was too much
                    self.patience = min(300.0, self.patience * 2)
                self.level, self.over, self.reason, self.went_up = self.level + 1, now, reason, False
                return True
        elif load < 0.75:
            self.over = None
            self.under = now if self.under is None else self.under
            if now - self.under >= self.patience and self.level > self.floor:
                self.level, self.under, self.raised, self.went_up = self.level - 1, now, now, True
                if self.level == self.floor:
                    self.reason = ''
                return True
        else:
            self.over = self.under = None
        if self.went_up and now - self.raised > 120 and self.patience > 15:  # that step held, so forget the bad tries
            self.patience = 15.0
        return False


class Governor:
    def __init__(self, limits, metrics, apply):
        self.metrics, self.apply = metrics, apply
        self.cpu, self.gpu = Side('processor', CPU_STEPS), Side('graphics card', GPU_STEPS)
        self.set(limits)

    def set(self, limits):
        self.limits = limits
        if not limits['adjust']:
            self.cpu.level = self.gpu.level = 0
        self.push()

    def knobs(self):
        k = dict(FULL)
        for side in (self.cpu, self.gpu):
            for _, d in side.steps[:side.level]:
                for n, v in d.items():
                    k[n] = min(k[n], v) if n in ('rate', 'draw', 'scale') else v
        return k

    def settled(self):
        """Whether nothing is lowered, apart from what running on battery asks for."""
        return self.cpu.level <= self.cpu.floor and not self.gpu.level

    def wait(self):
        """Start counting trouble again: something else was just done about it."""
        self.cpu.over = self.gpu.over = None

    def push(self):
        self.apply(self.knobs())

    def tick(self, m, now=None):
        """m: what was measured. Missing or None values are left out of the judgement."""
        now, L = time.monotonic() if now is None else now, self.limits
        if not L['adjust']:
            return
        why, load = '', 0.0

        def add(value, limit, text):
            nonlocal why, load
            if value is not None and limit and value / limit > load:
                load, why = value / limit, text
        add(m.get('cpu'), L['cpu_percent'], 'the CPU limit')
        add(m.get('delay'), L['delay_ms'], 'the delay limit')
        add(m.get('busy'), 1.0, 'tracking can\'t keep up')
        add(m.get('whole_cpu'), 96, 'the whole computer is busy')
        saving = m.get('on_battery') and L['battery'] == 'save'
        floor = 3 if saving else 0
        changed = False
        if floor != self.cpu.floor:
            self.cpu.floor, self.cpu.level, changed = floor, max(floor, self.cpu.level) if saving else self.cpu.level, True
            if saving:
                self.cpu.reason = 'running on battery'
        old = self.cpu.level
        changed |= self.cpu.feel(now, load, why)
        g = 0.0
        if m.get('gpu') is not None and L['gpu_percent']:
            g = m['gpu'] / L['gpu_percent']
        changed |= self.gpu.feel(now, g, 'the graphics limit')
        if changed:
            s = self.cpu if self.cpu.level != old else self.gpu
            self.metrics.event('info', f"Quality step {s.level} for the {s.name}: {s.steps[s.level - 1][0] if s.level else 'everything is on again'}{f' ({s.reason})' if s.reason else ''}.")
            self.push()

    def status(self):
        def one(s):
            return {'step': s.level, 'of': len(s.steps), 'lowered': [n for n, _ in s.steps[:s.level]], 'because': s.reason if s.level else ''}
        return {'on': self.limits['adjust'], 'processor': one(self.cpu), 'graphics': one(self.gpu)}


class Meter:
    """Whole-computer readings: CPU, battery, and NVIDIA graphics load where its driver offers it."""

    def __init__(self):
        import psutil
        self.ps, self.nv = psutil, None
        psutil.cpu_percent()
        try:
            import pynvml
            pynvml.nvmlInit()
            self.nv, self.card = pynvml, pynvml.nvmlDeviceGetHandleByIndex(0)
        except Exception:  # no NVIDIA card, or its library is not installed
            pass

    def read(self):
        b = None
        try:
            b = self.ps.sensors_battery()
        except (AttributeError, OSError, RuntimeError):
            pass
        g = None
        if self.nv:
            try:
                g = self.nv.nvmlDeviceGetUtilizationRates(self.card).gpu
            except Exception:
                pass
        return {'whole_cpu': self.ps.cpu_percent(), 'on_battery': bool(b and b.power_plugged is False), 'gpu': g}
