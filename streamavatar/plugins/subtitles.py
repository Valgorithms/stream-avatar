"""Subtitles for what you say: a see-through page for OBS, real closed captions through OBS, and Twitch chat.

They come a moment late and appear one finished sentence at a time, so nothing flickers. Text goes out only after your
word list has been applied. Transcripts are not kept unless you ask.
"""
import os
import re
import threading
import time
from collections import deque

from ..lips import Lips
from ..models import home


def fix(text, words, block):
    """Apply the person's word list. Returns '' when the line holds something that must not be shown."""
    for wrong, right in words.items():
        text = re.sub(rf'(?<!\w){re.escape(wrong)}(?!\w)', lambda _: right, text, flags=re.I)
    if any(re.search(rf'(?<!\w){re.escape(b)}(?!\w)', text, re.I) for b in block if b.strip()):
        return ''
    return re.sub(r'\s+', ' ', text).strip()[:400]


class Subtitles:
    name = 'subtitles'

    def __init__(self, app, cfg):
        self.app, self.cfg, self.metrics = app, cfg, app.metrics
        self.waiting, self.shown, self._stop, self.on, self.n = deque(), deque(maxlen=20), False, True, 0
        self.listener, self.ears, self.off, self.wake, self.obs, self.chat = None, None, [], threading.Event(), None, None

    def start(self):
        from ..speech import Light, Listener, Whisper
        c = self.cfg
        make = Light if not c['whisper_folder'] else lambda: Whisper(c['whisper_folder'], c['whisper_device'], [w for w in c['words'].values()])
        self.listener = Listener(make, self.line, self.metrics)
        if c['input'] in ('', 'same'):
            self.off.append(self.app.bus.on('sound', self.hear))
        else:
            self.ears = Lips({**self.app.cfg['audio'], 'input': c['input'], 'gain': 1.0}, self.metrics)
            self.ears.tap = self.hear
        if c['say']:
            self.off.append(self.app.bus.on('say', lambda text: self.line(text, time.monotonic(), True)))
        if c['obs']['on']:
            from .obs import Captions
            self.obs = Captions(c['obs'], self.metrics)
        if c['twitch']['on']:
            from ..chat.captions import Poster
            self.chat = Poster(c['twitch'], lambda: self.app.chat, self.metrics)
        self.app.server.to_viewers(self.look())
        threading.Thread(target=self._run, name='subtitles', daemon=True).start()
        return self

    def hear(self, x):
        if self.on:
            self.listener.feed(x)

    # ---- lines
    def line(self, text, t, command=False):
        """command: the text of a `say` command. It is only shown on your own screen, since a script or an AI may have written it."""
        text = fix(text, self.cfg['words'], self.cfg['block'])
        if text and self.on:
            self.waiting.append((time.monotonic() + self.cfg['hold_seconds'], text, command))
            self.wake.set()

    def _run(self):
        while not self._stop:
            self.wake.wait(0.2)
            self.wake.clear()
            while self.waiting and self.waiting[0][0] <= time.monotonic():
                try:
                    _, text, command = self.waiting.popleft()
                except IndexError:  # hidden at this very moment
                    break
                self.show(text, command)

    def show(self, text, command=False):
        self.n += 1
        self.shown.append((self.n, time.monotonic(), text))
        self.metrics.count('subtitle lines')
        self.app.server.to_viewers({'type': 'line', 'n': self.n, 'text': text, 'seconds': max(self.cfg['show_seconds'], len(text) / 15)})
        if command:
            return
        self.app.bus.emit('line', text)
        for out in (self.obs, self.chat):
            if out:
                out.add(text)
        if self.cfg['save']:
            d = os.path.join(home(), 'transcripts')
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, time.strftime('%Y-%m-%d.txt')), 'a', encoding='utf-8') as f:
                f.write(f'{time.strftime("%H:%M:%S")} {text}\n')

    def command(self, what):
        """hide: take back what is waiting and clear the screen. off and on: stop and go on."""
        if what in ('hide', 'off'):
            self.waiting.clear()
            self.shown.clear()
            for out in (self.obs, self.chat):
                if out:
                    out.clear()
            self.app.server.to_viewers({'type': 'clear'})
        if what in ('on', 'off'):
            self.on = what == 'on'

    def look(self):
        return {'type': 'look', **{k: self.cfg[k] for k in ('lines', 'size', 'position', 'font', 'color', 'back')}}

    def status(self):
        return {'on': self.on, 'state': self.listener.state if self.listener else 'off', 'lines': self.n, 'waiting': len(self.waiting), 'last': self.shown[-1][2] if self.shown else '',
                'obs_captions': self.obs.state if self.obs else 'off', 'twitch': self.chat.state if self.chat else 'off'}

    def stop(self):
        self._stop = True
        for f in self.off:
            f()
        if self.ears:
            self.ears.stop()
        for x in (self.listener, self.obs, self.chat):
            if x:
                x.stop()
