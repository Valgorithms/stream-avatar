// Stream Deck plugin for Stream Avatar. Plain Node, no packages: Node has WebSocket built in.
'use strict';
const arg = n => process.argv[process.argv.indexOf(n) + 1];
const deck = new WebSocket(`ws://127.0.0.1:${arg('-port')}`);
const say = o => deck.readyState === 1 && deck.send(JSON.stringify(o));
const ID = 'com.valgorithms.stream-avatar.', keys = new Map(), held = new Map(), waiting = new Map();
let conf = {}, app = null, state = null, moves = null, count = 0, retry = null, wrong = false;

// ---- the app
function connect() {
  clearTimeout(retry);
  const old = app; app = null; old?.close();
  if (!conf.key) return show();
  const port = Number(conf.port) || 8765, mine = new WebSocket(`ws://127.0.0.1:${port}/ws/deck?key=${encodeURIComponent(conf.key)}`);
  app = mine;
  mine.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.type === 'state') { state = m; wrong = false; show(); }
    else if (m.type === 'answer') { if (m.moves) { moves = m.moves; inspector(); } waiting.get(m.id)?.(m); waiting.delete(m.id); }
  };
  mine.onopen = () => mine.send(JSON.stringify({ id: ++count, ask: 'moves' }));
  mine.onerror = () => {};
  mine.onclose = e => { if (app !== mine) return; app = state = null; wrong = e.code === 4003; show(); inspector(); if (!wrong) retry = setTimeout(connect, 3000); };
}
function run(context, command, mode) {
  if (app?.readyState !== 1 || !command) return say({ event: 'showAlert', context });
  const id = ++count; waiting.set(id, a => a.ok || (say({ event: 'showAlert', context }), say({ event: 'logMessage', payload: { message: `${command}: ${a.error}` } })));
  app.send(JSON.stringify({ id, command, mode }));
}

// ---- the deck
function show() {
  for (const [context, k] of keys) {
    if (k.action === ID + 'do') say({ event: 'setState', context, payload: { state: state?.playing.includes(k.settings.command) ? 1 : 0 } });
    if (k.action === ID + 'stop') say({ event: 'setState', context, payload: { state: state?.stopped ? 1 : 0 } });
    if (k.action === ID + 'do' || k.action === ID + 'stop') say({ event: 'setTitle', context, payload: state ? {} : { title: wrong || !conf.key ? 'Key?' : 'Not running' } });
    if (k.action === ID + 'strength') { const v = Math.round((state?.strength ?? 1) * 100); say({ event: 'setFeedback', context, payload: { title: 'Move strength', value: state ? `${v}%` : 'Not running', bar: { value: v } } }); }
  }
}
function inspector(context) {
  for (const [c] of keys) if (!context || c === context) say({ event: 'sendToPropertyInspector', context: c, payload: { connected: !!state, wrong, moves } });
}
const on = {
  willAppear: m => { keys.set(m.context, { action: m.action, settings: m.payload.settings ?? {} }); show(); },
  willDisappear: m => { keys.delete(m.context); const h = held.get(m.context); if (h) { clearTimeout(h.timer); if (h.command) run(m.context, h.command, 'release'); held.delete(m.context); } },
  didReceiveSettings: m => { if (keys.has(m.context)) keys.get(m.context).settings = m.payload.settings ?? {}; show(); },
  didReceiveGlobalSettings: m => { const n = m.payload.settings ?? {}; if (n.key !== conf.key || n.port !== conf.port || !app) { conf = n; connect(); } },
  propertyInspectorDidAppear: m => { if (app?.readyState === 1) app.send(JSON.stringify({ id: ++count, ask: 'moves' })); inspector(m.context); },
  keyDown: m => {
    const s = m.payload.settings ?? {};
    if (m.action === ID + 'stop') { run(m.context, 'stop', 'once'); held.set(m.context, { timer: setTimeout(() => run(m.context, 'stop everyone', 'once'), 1000) }); return; }
    const mode = m.payload.isInMultiAction ? 'once' : s.mode ?? 'once';
    run(m.context, s.command, mode);
    if (mode === 'hold') held.set(m.context, { command: s.command });
  },
  keyUp: m => { const h = held.get(m.context); if (!h) return; held.delete(m.context); clearTimeout(h.timer); if (h.command) run(m.context, h.command, 'release'); },
  dialRotate: m => { if (state) { state.strength = Math.min(1.5, Math.max(0, Math.round((state.strength + m.payload.ticks * 0.05) * 100) / 100)); run(m.context, `strength ${state.strength}`, 'once'); show(); } },
  dialDown: m => run(m.context, 'strength 1', 'once'),
  touchTap: m => run(m.context, 'strength 1', 'once'),
};
deck.onopen = () => { say({ event: arg('-registerEvent'), uuid: arg('-pluginUUID') }); say({ event: 'getGlobalSettings', context: arg('-pluginUUID') }); };
deck.onmessage = e => { const m = JSON.parse(e.data); on[m.event]?.(m); };
deck.onclose = () => process.exit(0);
