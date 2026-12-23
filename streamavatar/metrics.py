"""Measuring points. Cheap enough to stay on: a dictionary write per event, worked out only when read."""
import threading
import time
from collections import deque


class Metrics:
    def __init__(self):
        self.values, self.counts, self.events, self.lock, self.started = {}, {}, deque(maxlen=400), threading.Lock(), time.time()
        self.gauges, self.rates = {}, {}

    def time(self, name, ms):
        d = self.values.get(name)
        if d is None:
            d = self.values.setdefault(name, deque(maxlen=240))
        d.append(ms)

    def count(self, name, n=1):
        self.counts[name] = self.counts.get(name, 0) + n
        r = self.rates.get(name)
        if r is None:
            r = self.rates.setdefault(name, deque(maxlen=120))
        r.append(time.monotonic())

    def gauge(self, name, v):
        self.gauges[name] = v

    def event(self, kind, text, **more):
        """kind: info, warning, error. Never put addresses with passwords, pictures or sound in here."""
        last = self.events[-1] if self.events else None
        if last and last['text'] == text and time.time() - last['time'] < 30:
            last['repeat'] = last.get('repeat', 1) + 1
            return
        self.events.append({'time': round(time.time(), 3), 'kind': kind, 'text': text, **more})

    def rate(self, name):
        r = list(self.rates.get(name, ()))
        now = time.monotonic()
        r = [t for t in r if now - t < 3]
        return round((len(r) - 1) / (r[-1] - r[0]), 1) if len(r) > 2 and r[-1] > r[0] else 0.0

    def snapshot(self):
        out = {'timings_ms': {}, 'per_second': {k: self.rate(k) for k in list(self.rates)}, 'totals': dict(self.counts), 'gauges': dict(self.gauges)}
        for k, d in list(self.values.items()):
            v = sorted(d)
            if v:
                out['timings_ms'][k] = {'middle': round(v[len(v) // 2], 2), 'slowest_5_percent': round(v[min(len(v) - 1, int(len(v) * .95))], 2)}
        return out

    def prometheus(self):
        s, L = self.snapshot(), []
        esc = lambda x: str(x).replace('\\', '').replace('"', '')
        for k, v in s['timings_ms'].items():
            for q, n in (('0.5', 'middle'), ('0.95', 'slowest_5_percent')):
                L.append(f'streamavatar_stage_ms{{stage="{esc(k)}",quantile="{q}"}} {v[n]}')
        L += [f'streamavatar_rate{{name="{esc(k)}"}} {v}' for k, v in s['per_second'].items()]
        L += [f'streamavatar_total{{name="{esc(k)}"}} {v}' for k, v in s['totals'].items()]
        L += [f'streamavatar_gauge{{name="{esc(k)}"}} {v}' for k, v in s['gauges'].items() if isinstance(v, (int, float))]
        return '\n'.join(L) + '\n'
