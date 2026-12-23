"""Viewers trigger the avatar. This part knows nothing about Twitch, so other sites can be added beside it.

Viewers only ever pick from the actions you listed. What they type is compared with your trigger words and never run,
shown, spoken or passed on.
"""
import threading
import time
from collections import deque

from ..moves import MoveError, parse

WHO = ('everyone', 'subs', 'vips', 'mods')
KINDS = ('chat', 'reward', 'cheer', 'sub', 'follow', 'raid')
NOT_FOR_CHAT = ('stop', 'strength', 'param', 'subtitles')
ACTION = {'on': 'chat', 'match': '', 'run': '', 'who': 'everyone', 'cooldown': 10.0, 'at_least': 0}


def actions(v):
    """Check the list from the settings."""
    if not isinstance(v, list) or len(v) > 200:
        raise ValueError('"actions" is a list of up to 200 actions.')
    out = []
    for a in v:
        if not isinstance(a, dict) or set(a) - set(ACTION):
            raise ValueError(f'An action has: {", ".join(ACTION)}.')
        a = {**ACTION, **a}
        if a['on'] not in KINDS:
            raise ValueError(f'"on" is one of: {", ".join(KINDS)}.')
        if a['who'] not in WHO:
            raise ValueError(f'"who" is one of: {", ".join(WHO)}.')
        a['match'] = str(a['match']).strip().lower()[:80]
        if a['on'] in ('chat', 'reward') and not a['match']:
            raise ValueError('"match" needs the chat word, such as !wave, or the reward\'s name.')
        if a['on'] == 'chat' and ' ' in a['match']:
            raise ValueError('A chat word is one word, such as !wave.')
        for k in ('cooldown', 'at_least'):
            if isinstance(a[k], bool) or not isinstance(a[k], (int, float)) or not 0 <= a[k] <= 1e6:
                raise ValueError(f'"{k}" needs a number.')
        try:
            d = parse(str(a['run']))
        except MoveError as e:
            raise ValueError(f'"run": {e}') from None
        if d['do'] in NOT_FOR_CHAT:
            raise ValueError(f'"{d["do"]}" is not for viewers.')
        out.append(a)
    return out


class Director:
    """Decides whether an event plays something, and queues it."""

    def __init__(self, cfg, performer, metrics):
        self.cfg, self.performer, self.metrics = cfg, performer, metrics
        self.queue, self.last, self.people, self.paused, self._stop = deque(), {}, {}, False, False
        self.captions_until = -1e9  # viewers asked for subtitles in chat until then
        self.lock, self.wake, self.seen, self.played = threading.Lock(), threading.Event(), deque(maxlen=500), 0
        self.t = threading.Thread(target=self._run, name='chat queue', daemon=True)
        self.t.start()

    def event(self, kind, person='', text='', badges=(), amount=0, id=None, now=None):
        """One thing that happened. Returns the action that was queued, or None."""
        now = time.monotonic() if now is None else now
        if self.paused or self.performer.halted:
            return None
        with self.lock:
            if id is not None:  # sites may deliver the same event twice
                if id in self.seen:
                    return None
                self.seen.append(id)
            word = text.strip().split(' ', 1)[0].lower()[:80] if kind == 'chat' else text.strip().lower()[:80]
            if kind == 'chat' and word == '!cc':
                self.captions_until = now + 120
            rank = {'broadcaster': 3, 'moderator': 3, 'lead_moderator': 3, 'vip': 2, 'subscriber': 1, 'founder': 1}
            r = max((rank.get(b, 0) for b in badges), default=0)
            fits = [(i, a) for i, a in enumerate(self.cfg['actions']) if a['on'] == kind and (kind not in ('chat', 'reward') or a['match'] == word) and amount >= a['at_least']]
            if not fits:
                return None
            i, a = max(fits, key=lambda x: x[1]['at_least'])  # 500 bits takes the 500 action, not the 100 one
            if r < WHO.index(a['who']) and kind == 'chat':
                return None
            boss = r == 3
            if now - self.last.get(i, -1e9) < a['cooldown'] and not boss:
                return None
            if kind == 'chat' and not boss and now - self.people.get(person, -1e9) < self.cfg['person_seconds']:
                return None
            if len(self.queue) >= self.cfg['queue']:
                self.metrics.count('chat actions dropped, queue full')
                return None
            self.last[i] = self.people[person] = now
            if len(self.people) > 5000:
                self.people = {p: t for p, t in self.people.items() if now - t < self.cfg['person_seconds']}
            self.queue.append((now, a))
        self.wake.set()
        return a

    def _run(self):
        while not self._stop:
            self.wake.wait(1)
            self.wake.clear()
            while self.queue and not self._stop:
                if self.paused or self.performer.halted:
                    self.queue.clear()
                    break
                at, a = self.queue[0]
                try:
                    self.performer.run(a['run'], 'chat')
                    self.played += 1
                    self.metrics.count('chat actions')
                except ValueError as e:
                    if 'more important' in str(e) and time.monotonic() - at < 20:
                        time.sleep(0.25)
                        continue
                    self.metrics.event('warning', f'A chat action did not play: {e}')
                if self.queue:
                    self.queue.popleft()
                end = time.monotonic() + self.cfg['gap_seconds']
                while time.monotonic() < end and not self._stop:
                    time.sleep(0.05)

    def pause(self, on):
        self.paused = on
        self.queue.clear()
        if on:
            self.performer.clear('chat')
        return {'paused': on}

    def status(self):
        return {'paused': self.paused, 'waiting': [a['run'] for _, a in list(self.queue)], 'played': self.played}

    def stop(self):
        self._stop = True
        self.wake.set()
