"""Extras that can be left off. A plugin is a class with `name`, `start()`, `stop()` and `status()`; it is made with
(app, its settings) and talks to the rest only through the app's bus, so removing one breaks nothing else.

Topics on the bus:
  sound   16 kHz mono samples from the lip sync input
  say     text the avatar is about to mouth on command
  line    one finished subtitle line
"""
import importlib

PLUGINS = {'subtitles': 'subtitles.Subtitles'}


class Bus:
    def __init__(self, metrics):
        self.subs, self.metrics = {}, metrics

    def on(self, topic, fn):
        self.subs.setdefault(topic, []).append(fn)
        return lambda: self.subs[topic].remove(fn) if fn in self.subs.get(topic, []) else None

    def emit(self, topic, x):
        for fn in list(self.subs.get(topic, ())):
            try:
                fn(x)
            except Exception as e:  # one broken plugin must not stop the avatar
                self.metrics.event('warning', f'A plugin failed on "{topic}": {type(e).__name__}: {str(e)[:100]}')

    def wanted(self, topic):
        return bool(self.subs.get(topic))


def load(name, app, cfg):
    mod, cls = PLUGINS[name].split('.')
    return getattr(importlib.import_module(f'.{mod}', __package__), cls)(app, cfg)
