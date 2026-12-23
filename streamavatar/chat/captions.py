"""Subtitles as Twitch chat messages: whole sentences, joined, and dropped rather than sent late."""
import asyncio
import threading
import time
from collections import deque

from ..plugins.obs import split


class Poster:
    """cfg: when (always, or asked: for two minutes after a viewer types !cc), prefix, gap_seconds, account (mine or other)."""

    def __init__(self, cfg, chat, metrics):
        self.cfg, self.chat, self.metrics, self.q, self._stop = cfg, chat, metrics, deque(), False
        self.lock, self.state, self.sent, self.last = threading.Lock(), 'waiting for Twitch', 0, -1e9
        threading.Thread(target=self._run, name='chat captions', daemon=True).start()

    def add(self, text):
        with self.lock:
            self.q.append((time.monotonic(), text))

    def clear(self):
        with self.lock:
            self.q.clear()

    def take(self, now):
        """The next message, made of every sentence that is still fresh."""
        with self.lock:
            while self.q and now - self.q[0][0] > 25:
                self.q.popleft()
                self.metrics.count('chat captions dropped, too old')
            words, room = [], 450 - len(self.cfg['prefix'])
            while self.q and sum(len(w) + 1 for w in words) + len(self.q[0][1]) <= room:
                words.append(self.q.popleft()[1])
            if not words and self.q:  # one sentence longer than a message
                t, long = self.q.popleft()
                a, *rest = split(long, room)
                if rest:
                    self.q.appendleft((t, ' '.join(rest)))
                words = [a]
        return f"{self.cfg['prefix']} {' '.join(words)}".strip() if words else ''

    def _run(self):
        while not self._stop:
            time.sleep(0.2)
            now, tw = time.monotonic(), self.chat()
            if tw is None:
                self.state = 'turn Twitch chat on and sign in'
                self.clear()
                continue
            if self.cfg['when'] == 'asked' and now > tw.director.captions_until:
                self.state = 'waiting for a viewer to type !cc'
                self.clear()
                continue
            if now - self.last < self.cfg['gap_seconds'] or not self.q:
                continue
            m = self.take(now)
            if not m:
                continue
            self.last = now
            try:
                self.state = asyncio.run_coroutine_threadsafe(tw.post(m, self.cfg['account'] == 'other'), tw.loop).result(20)
                self.sent += 1
            except Exception as e:
                self.state = str(e)[:140] or type(e).__name__
                self.last = now + 5

    def stop(self):
        self._stop = True
