// The one place the avatar is drawn. Each frame is rendered once; the app shares those pixels with every output.
const { Stage } = window.StageLib, msg = document.getElementById('m');
const token = new URLSearchParams(location.search).get('k') ?? '';
const stage = new Stage(document.getElementById('c')); window.stage = stage;
let ws, cfg = {}, need = false, visible = false, last = performance.now(), renders = 0, reads = 0, busy = 0, spare = [], next = 0, loading = '';
const say = o => ws?.readyState === 1 && ws.send(JSON.stringify(o));
async function configure(c) {
  const p = cfg; cfg = c;
  if (c.width !== stage.w || c.height !== stage.h) { stage.resize(c.width, c.height); spare = []; }
  stage.framing = c.framing; stage.orbit = { yaw: (c.yaw ?? 0) * Math.PI / 180, zoom: c.zoom ?? 1, height: c.raise ?? 0 }; stage.background = c.background || null; stage.profile = c.profile ?? {};
  quality(c.quality);
  if (c.avatar !== loading) { loading = c.avatar; try { const i = await stage.load(c.avatar); stage.profile = c.profile ?? {}; stage.show(c.shown); stage.skin(c.skin); say({ type: 'avatar', ok: true, ...i }); msg.textContent = ''; } catch (e) { say({ type: 'avatar', ok: false, error: String(e.message ?? e) }); msg.textContent = 'Could not load the avatar: ' + (e.message ?? e); } }
}
let slow = 1; function quality(q) { slow = q?.draw ?? 1; stage.setScale(q?.scale ?? 1); }
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws/stage?k=${token}`); ws.binaryType = 'arraybuffer';
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.type === 'pose') stage.setState(m); else if (m.type === 'config') configure(m); else if (m.type === 'show') stage.show(m.shown); else if (m.type === 'skin') stage.skin(m.skin); else if (m.type === 'quality') quality(m); else if (m.type === 'need') { need = m.frames; visible = m.window; } };
  ws.onclose = e => { if (e.code === 4001) { msg.textContent = e.reason; return; } setTimeout(connect, 1000); };
}
async function tick() {
  const now = performance.now(), period = 1000 / ((cfg.fps ?? 30) * slow);
  if (need && busy >= 2) return; // the graphics card is still busy with earlier frames: wait, don't queue up delay
  const room = ws?.readyState === 1 && ws.bufferedAmount < stage.w * stage.h * 8;
  if (need && !visible && !room) return; // the app is still taking earlier frames, so this one could only be thrown away
  if (now < next - 0.7) return; next = Math.max(next + period, now - period);
  if (!need && !visible) { last = now; return; } // nobody is looking: draw nothing
  const dt = (now - last) / 1000; last = now; const t = stage.state?.t ?? 0;
  stage.render(dt); renders++;
  if (need && room) {
    busy++; const n = stage.w * stage.h * 4, w = stage.w, h = stage.h; let b = spare.pop(); if (!b || b.byteLength !== n + 32) b = new ArrayBuffer(n + 32);
    try { await stage.pixels(new Uint8Array(b, 32, n)); const v = new DataView(b); v.setUint32(0, w, true); v.setUint32(4, h, true); v.setFloat64(8, t, true); v.setUint32(16, renders, true); v.setUint32(20, ++reads, true); ws.send(b); } finally { busy--; spare.push(b); }
  }
}
// A worker's timer keeps running when the window is covered or hidden.
const w = new Worker(URL.createObjectURL(new Blob(['setInterval(()=>postMessage(0),4)']))); w.onmessage = tick;
setInterval(() => say({ type: 'stats', renders, reads }), 1000);
connect();
