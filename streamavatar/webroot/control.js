const $ = id => document.getElementById(id), key = location.hash.slice(1) || sessionStorage.getItem('key') || '';
if (location.hash) { sessionStorage.setItem('key', key); history.replaceState(null, '', '/'); }
let cfg = null, micsLoaded = false;
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; };
async function post(path, body, quiet) {
  if (!quiet) $('say').textContent = '';
  const r = await fetch(path, { method: 'POST', headers: { 'X-Key': key }, body: JSON.stringify(body ?? {}) }), d = await r.json();
  if (!d.ok) $('say').textContent = d.error; return d;
}
const get = path => fetch(path, { headers: { 'X-Key': key } }).then(r => r.json());
const change = c => post('/api/config', c).then(d => { if (d.ok) { cfg = d.config; draw(); } });
function draw() {
  $('framing').value = cfg.framing; $('mirror').checked = cfg.mirror; $('control').checked = cfg.control.on; $('link').checked = cfg.link.on; $('hybrid').checked = cfg.hybrid.on; $('lower').value = cfg.tracking.lower_body === 'sit' ? 'sit' : 'auto';
  const put = (id, v) => { if (document.activeElement !== $(id)) $(id).value = v; };
  put('delay', cfg.audio.delay_ms); put('maxcpu', cfg.limits.cpu_percent); put('maxgpu', cfg.limits.gpu_percent); put('maxdelay', cfg.limits.delay_ms); put('client', cfg.chat.client_id);
  put('hotkeys', Object.entries(cfg.hotkeys).map(([k, v]) => `${k} = ${v}`).join('\n')); $('adjust').checked = cfg.limits.adjust; $('phones').checked = cfg.phones.on; $('phonebox').hidden = !cfg.phones.on; $('chat').checked = cfg.chat.on;
  const u = cfg.subtitles; $('subs').checked = u.on; $('subcc').checked = u.obs.on; $('subtw').checked = u.twitch.on; $('subtwbox').hidden = !u.twitch.on; $('subwhen').value = u.twitch.when; $('subacc').value = u.twitch.account; $('subsign').hidden = u.twitch.account !== 'other'; put('subhold', u.hold_seconds); put('subwords', Object.entries(u.words).map(([a, b]) => `${a} = ${b}`).join('\n')); put('subblock', u.block.join('\n')); if (![...$('subin').options].some(o => o.value === u.input)) $('subin').append(new Option(u.input, u.input)); $('subin').value = u.input;
  if (!$('acts').contains(document.activeElement)) $('acts').replaceChildren(...cfg.chat.actions.map(act));
}
function status(s) {
  const live = s.cameras.filter(c => c.state === 'live').length, person = s.cameras.some(c => c.tracking.person_pixels);
  $('state').textContent = !s.cameras.length ? 'Showing idle movement. Add a video source to move it.' : live ? (person ? 'Tracking' : 'Looking for a person') : 'Waiting for video';
  $('sources').replaceChildren(...s.cameras.map((c, i) => {
    const d = el('div', undefined, 'src'), t = el('div'); t.append(el('div', c.source), el('small', c.state === 'live' ? `${c.width} x ${c.height}, ${c.fps} a second` : c.detail || c.state));
    const turn = el('button', 'Turn'), x = el('button', 'Remove'); turn.onclick = () => change({ sources: cfg.sources.map((q, k) => k === i ? { ...q, rotate: (q.rotate + 90) % 360 } : q) }); x.onclick = () => change({ sources: cfg.sources.filter((_, k) => k !== i) });
    d.append(t, turn, x); return d;
  }));
  const a = s.avatar; $('avatar').textContent = a.ok ? `${a.name}, ${a.version}, ${a.bones} bones` : a.error ?? (s.renderer.running ? 'Loading' : 'Not drawing');
  $('outs').replaceChildren(...s.outputs.filter(o => o.output !== 'Preview').map(o => {
    const li = el('li'); li.append(el('b', o.output), el('span', ': ' + o.state), el('br'));
    if (o.output === 'Spout2') { li.append('In OBS, add ', el('b', 'Spout2 Capture'), ' and pick ', el('code', o.name)); }
    if (o.output === 'Raw stream') { li.append('Without a plugin: ', el('b', 'Media Source'), ', untick Local File, Input ', el('code', o.address), ', Input Format ', el('code', 'nut')); }
    return li;
  }));
  const t = s.timings_ms, rows = [['Pictures tracked a second', s.per_second.poses ?? 0], ['Pictures sent out a second', s.per_second['frames out'] ?? 0], ['Camera to finished picture', t['camera to picture'] ? `${t['camera to picture'].middle} ms` : '-'],
    ['Tracking one picture', t['tracking total'] ? `${t['tracking total'].middle} ms` : '-'], ['CPU, share of one core', `${s.cpu_percent_of_one_core.app}% tracking, ${s.cpu_percent_of_one_core.renderer}% drawing`], ['Tracking runs on', s.cameras.length ? s.chip.lent ? `${s.chip.lent.kind} on ${s.chip.lent.from} (${s.chip.lent.name}), ${s.chip.lent.whole_picture_ms} ms a picture there and back. ${s.chip.name} stands by${s.chip.lent.here_ms ? `. It would take about ${Math.round(s.chip.lent.here_ms)} ms and be busier` : ''}` : `${s.chip.name}: ${s.chip.because}` : '-']];
  $('speed').replaceChildren(...rows.map(r => { const tr = el('tr'); tr.append(el('td', r[0]), el('td', r[1])); return tr; }));
  const snd = s.sound; $('lips').textContent = snd.input === 'off' ? '' : snd.measured_delay_ms !== null ? `${snd.state}. Your picture runs ${snd.measured_delay_ms} ms behind the sound.` : snd.state;
  const p = Object.entries(s.control.playing).map(([k, v]) => `${k} ${v.name}`); $('playing').textContent = s.control.stopped ? 'Stopped. Tick the box again to allow it.' : p.length ? 'Playing: ' + p.join(', ') : 'Nothing playing';
  trackers(s.trackers); simulation(s.simulation);
  const list = s.other_computers.map(c => el('div', `${c.name}: ${c.role === 'worker' ? `lends its ${c.lends.kind ?? 'chip'} (${c.lends.name ?? '?'}), ${c.in_use ? `in use, ${c.whole_picture_ms} ms a picture there and back${c.hands_take_turns ? ', with the hands taking turns' : ''}` : 'not used: ' + c.why_not}` : c.role === 'tracker' ? 'tracks its own camera' : 'shows the avatar'}. Network: usually ${c.network.usual_ms} ms, at times ${c.network.often_ms} ms${[c.network.here, c.network.there].includes('Wi-Fi') ? ', over Wi-Fi' : ''}`));
  if (cfg?.link.on) { const h = el('p'); h.append('On the other computer, double-click ', el('code', 'help-main-computer.bat'), ' and type this code: ', el('code', cfg.link.code), '. It is needed the first time only.'); list.push(h); }
  $('peers').replaceChildren(...list);
  const low = [...s.quality.processor.lowered, ...s.quality.graphics.lowered]; $('lowered').textContent = low.length ? `Lowered for now, because of ${s.quality.processor.because || s.quality.graphics.because}: ${low.join(', ')}.` : '';
  $('record').textContent = s.control.recording ? 'Stop recording' : 'Record'; $('phonesay').textContent = s.phones?.joined.length ? `Joined: ${s.phones.joined.map(n => 'phone ' + n).join(', ')}` : '';
  const b = s.plugins.subtitles; $('substate').textContent = b ? `${b.state}. ${b.last ? 'Last: ' + b.last : ''}${cfg?.subtitles.obs.on ? ' Captions: ' + b.obs_captions + '.' : ''}${cfg?.subtitles.twitch.on ? ' Chat: ' + b.twitch + '.' : ''}` : 'Off';
  const c = s.chat; $('chatstate').textContent = c ? c.state + (c.needs_permission.length ? '. Sign in again to allow: ' + c.needs_permission.join(', ') : '') + (c.waiting.length ? `. Waiting: ${c.waiting.join(', ')}` : '') : 'Off'; $('chatpause').textContent = c?.paused ? 'Go on' : 'Pause'; $('chatpause').dataset.on = c?.paused ? 1 : '';
  $('chatcode').replaceChildren(); if (c?.code) { const a = el('a', 'twitch.tv'); a.href = c.code.open; a.target = '_blank'; a.rel = 'noreferrer'; $('chatcode').append('Open ', a, ' and check that it shows ', el('code', c.code.code)); }
}
// ---- chat actions
const PLACES = [['auto', 'Find out by itself'], ['hips', 'Hips'], ['chest', 'Chest'], ['leftFoot', 'Left foot'], ['rightFoot', 'Right foot'], ['leftKnee', 'Left knee'], ['rightKnee', 'Right knee'], ['leftElbow', 'Left elbow'], ['rightElbow', 'Right elbow'], ['leftHand', 'Left hand'], ['rightHand', 'Right hand']];
const BODY = [['torso', 'Hips and chest'], ['head', 'Head'], ['leftArm', 'Left arm'], ['rightArm', 'Right arm'], ['legs', 'Legs'], ['leftFingers', 'Left fingers'], ['rightFingers', 'Right fingers']];
let shownTrackers = '';
function trackers(t) {
  const a = t?.lined_up; $('vrstate').textContent = !t ? '' : `SteamVR: ${t.steamvr}.${a.done ? ` Lined up with the camera to about ${a.usual_distance_cm} cm.` : t.devices.length ? ' Move a little in view of the camera, so both can be lined up.' : ''}`;
  if ($('devices').contains(document.activeElement) || $('parts').contains(document.activeElement)) return;  // don't pull an open list away
  const now = JSON.stringify([t?.devices.map(d => [d.id, d.state, d.worn_on, d.battery_percent]), t?.parts, cfg?.hybrid]); if (now === shownTrackers) return; shownTrackers = now;
  $('devices').replaceChildren(...(t?.devices ?? []).map(d => {
    const mine = cfg.hybrid.devices[d.id] ?? {}, e = el('div', undefined, 'row dev'), use = el('input'), l = el('label', undefined, 'check'); use.type = 'checkbox'; use.checked = mine.use !== 'off'; use.onchange = () => { use.blur(); post('/api/v1/tracker', { id: d.id, ...mine, use: use.checked ? 'auto' : 'off' }).then(again); };
    l.append(use, `${d.name}${d.worn_on ? ', ' + d.worn_on : ''}: ${d.state}${d.guess ? ', only a guess' : ''}${d.battery_percent !== null ? `, battery ${d.battery_percent}%` : ''}`); e.append(l);
    if (d.kind === 'tracker') { const w = option(PLACES, mine.part ?? 'auto'); w.setAttribute('aria-label', 'Worn on'); w.onchange = () => { w.blur(); post('/api/v1/tracker', { id: d.id, ...mine, part: w.value }).then(again); }; e.append(w); }
    return e;
  }));
  $('parts').replaceChildren(...(t?.devices.length ? BODY : []).map(([k, name]) => {
    const p = t.parts[k], e = el('div', undefined, 'row'), w = option([['auto', 'Best source first'], ['devices', 'Devices first'], ['camera', 'Camera first']], p.prefer); w.setAttribute('aria-label', name); w.onchange = () => { w.blur(); post('/api/v1/prefer', { part: k, source: w.value }).then(again); };
    e.append(el('span', `${name}: ${p.from.map(f => t.devices.find(d => d.id === f)?.name ?? (f === 'guess' ? 'guessed' : f)).join(', ')}`), w); return e;
  }));
}
let scenes = null, simulating = null;
async function simulation(name) {
  if (name !== simulating) { if (simulating !== null || name) { cfg = await get('/api/config'); draw(); } simulating = name; }
  $('simgo').textContent = name ? 'Stop' : 'Start'; $('scene').disabled = !!name; if (name) $('simbox').open = true;
  if (!$('simbox').open) return;
  if (!scenes) { const d = await post('/api/v1/scenes', {}, true); if (!d.ok) return; scenes = d.scenes; $('scene').append(...Object.keys(scenes).map(k => new Option(k.replaceAll('_', ' '), k))); }
  if (name) $('scene').value = name; $('sceneis').textContent = scenes[$('scene').value].what;
  const d = await post('/api/v1/simulation', {}, true), r = d.now ?? d.last; if (!r) return; const m = r.result;
  $('simsay').textContent = d.now ? `Running, ${Math.round(r.seconds)}${r.of ? ` of ${r.of}` : ''} seconds.` : `Last: ${r.scene.replaceAll('_', ' ')}. ${r.passed === null ? `Ended after ${Math.round(r.seconds)} seconds, so it has no verdict.` : r.passed ? 'Everything was within its limits.' : 'Outside its limits: ' + r.checks.filter(c => !c.ok).map(c => `${c.what.split('.').slice(1).join(' ').replaceAll('_', ' ') || c.what} is ${JSON.stringify(c.is)}`).join(', ') + '.'}`;
  const rows = m.degrees_off ? [...Object.entries(m.degrees_off).map(([k, v]) => [k[0].toUpperCase() + k.slice(1), `${v} degrees off`]), ['Jumps', m.jumps], ['Delay', `${m.delay_ms} ms`], ['Longest wait for a pose', `${m.longest_pause_ms} ms`]] : [];
  for (const [k, n] of [['vrchat', 'VRChat'], ['steamvr', 'SteamVR']]) if (r[k]) rows.push([`${n} got`, r[k].parts ? `${r[k].parts} body parts, at most ${r[k].worst_part_cm} cm off` : r[k].heard ? 'walking and face' : 'nothing yet']);
  $('simnums').replaceChildren(...rows.map(([a, b]) => { const tr = el('tr'); tr.append(el('td', a), el('td', b)); return tr; }));
}
$('scene').onchange = () => { $('sceneis').textContent = scenes[$('scene').value].what; };
$('simgo').onclick = () => { $('simgo').disabled = true; post(simulating ? '/api/v1/simulate_stop' : '/api/v1/simulate', simulating ? {} : { scene: $('scene').value }).finally(() => { $('simgo').disabled = false; }); };
const again = async d => { if (d.ok) { cfg = await get('/api/config'); shownTrackers = ''; } };
const option = (list, v) => { const e = el('select'); for (const [k, t] of list) e.append(new Option(t, k)); e.value = v; return e; };
function act(a = { on: 'chat', match: '', run: '', who: 'everyone', cooldown: 10, at_least: 0 }) {
  const d = el('div', undefined, 'act'), on = option([['chat', 'Chat word'], ['reward', 'Channel points'], ['cheer', 'Bits'], ['sub', 'Sub'], ['follow', 'Follow'], ['raid', 'Raid']], a.on), match = el('input'), run = el('input'), row = el('div', undefined, 'row');
  const who = option([['everyone', 'Everyone'], ['subs', 'Subs and up'], ['vips', 'VIPs and mods'], ['mods', 'Mods']], a.who), cool = el('input'), least = el('input'), x = el('button', 'Remove');
  match.value = a.match; run.value = a.run; run.placeholder = 'gesture wave'; cool.type = least.type = 'number'; cool.value = a.cooldown; least.value = a.at_least;
  const label = (e, t) => e.setAttribute('aria-label', t); label(on, 'When'); label(match, 'Word or reward name'); label(run, 'What to play'); label(who, 'Who may'); label(cool, 'Seconds between uses'); label(least, 'At least');
  const fit = () => { match.disabled = !['chat', 'reward'].includes(on.value); match.placeholder = on.value === 'chat' ? '!wave' : on.value === 'reward' ? 'Reward name' : ''; who.hidden = on.value !== 'chat'; atl.hidden = !['cheer', 'raid'].includes(on.value); };
  const atl = el('span', 'at least '); atl.append(least); const every = el('span', 'every '); every.append(cool, ' seconds'); x.onclick = () => d.remove(); on.onchange = fit; row.append(who, atl, every, x); d.append(on, match, run, row); fit();
  d.read = () => ({ on: on.value, match: match.disabled ? '' : match.value, run: run.value, who: who.value, cooldown: +cool.value, at_least: least.closest('span').hidden ? 0 : +least.value }); return d;
}
let movesList = '';
async function moves() {
  const m = await post('/api/v1/moves', {}, true); if (!m.ok) return; const t = JSON.stringify(m); if (t === movesList) return; movesList = t; const q = n => /\s/.test(n) ? `"${n}"` : n, now = $('play').value;
  const g = [['Gestures', m.gestures, n => `gesture ${n}`], ['Poses', [...m.poses, ...m.ready_poses], n => `pose ${q(n)}`], ['Scripts and recordings', [...m.scripts, ...m.recordings], n => `play ${q(n)}`], ['Expressions', m.emotions, n => `emotion ${n}`], ['Show', m.avatar_parts, n => `show ${q(n)}`], ['Hide', m.avatar_parts, n => `hide ${q(n)}`]];
  $('play').replaceChildren(...g.filter(x => x[1].length).map(([l, names, fn]) => { const o = document.createElement('optgroup'); o.label = l; o.append(...names.map(n => new Option(n.replaceAll('_', ' '), fn(n)))); return o; })); if (now) $('play').value = now;
}
function problems(f) { $('problems').replaceChildren(...(f.length ? f.map(x => { const li = el('li', undefined, x.level); li.append(el('b', x.problem), ' ' + x.suggestion); if (x.setting_change) { const b = el('button', 'Do it'); b.style.marginLeft = '8px'; b.onclick = () => change(x.setting_change); li.append(b); } return li; }) : [el('li', 'No problems found', 'ok')])); }
$('add').onclick = () => { const v = $('input').value.trim(); if (v) change({ sources: [...cfg.sources, { input: v }] }).then(() => { if (!$('say').textContent) $('input').value = ''; }); };
$('input').onkeydown = e => { if (e.key === 'Enter') $('add').click(); };
$('load').onclick = () => change({ avatar: $('path').value.trim().replace(/^"|"$/g, '') });
$('framing').onchange = e => change({ framing: e.target.value }); $('mirror').onchange = e => change({ mirror: e.target.checked }); $('lower').onchange = e => change({ tracking: { lower_body: e.target.value } });
$('recenter').onclick = () => post('/api/action', { do: 'recenter' }); $('fix').onclick = () => post('/api/v1/fix_lips').then(d => { if (d.ok) $('say').textContent = d.problems_now.length ? `Matched. ${d.problems_now.length} problems are left; see Problems.` : 'Mouth and eyes are matched.'; });
$('mic').onchange = e => change({ audio: { input: e.target.value } }); $('delay').onchange = e => change({ audio: { delay_ms: +e.target.value } });
$('control').onchange = e => post('/api/action', { do: e.target.checked ? 'allow_control' : 'stop_control' }).then(() => change({ control: { on: e.target.checked } })); $('stop').onclick = () => post('/api/action', { do: 'stop_control' }).then(() => change({ control: { on: false } }));
$('hybrid').onchange = e => change({ hybrid: { on: e.target.checked } });
$('link').onchange = e => change({ link: { on: e.target.checked } });
for (const id of ['power', 'place', 'body']) $(id).onchange = async e => { const name = e.target.value; e.target.value = ''; if (name) { $('say').textContent = ''; const d = await post('/api/v1/preset', { name }); if (d.ok) { cfg = await get('/api/config'); draw(); $('say').textContent = `Settings changed to ${d.preset.replaceAll('_', ' ')}.`; } } };
$('undo').onclick = () => post('/api/undo').then(d => { if (d.ok) { cfg = d.config; draw(); } });
$('do').onclick = () => post('/api/v1/do', { command: $('play').value, mode: $('play').value.startsWith('pose') ? 'hold' : 'once' }); $('letgo').onclick = () => post('/api/v1/stop');
$('savepose').onclick = () => post('/api/v1/save_pose', { name: $('movename').value.trim() }).then(moves);
$('record').onclick = () => ($('record').textContent === 'Record' ? post('/api/v1/record', { name: $('movename').value.trim() }) : post('/api/v1/record_stop')).then(moves);
$('showdeck').onclick = () => post('/api/action', { do: 'deck_key' }).then(d => { if (d.ok) { $('deck').textContent = d.key; $('deck').hidden = false; } });
$('savekeys').onclick = () => { const t = {}; for (const l of $('hotkeys').value.split('\n')) { const i = l.indexOf('='); if (i > 0) t[l.slice(0, i).trim()] = l.slice(i + 1).trim(); } change({ hotkeys: t }); };
$('phones').onchange = e => change({ phones: { on: e.target.checked } }); $('showqr').onclick = () => post('/api/action', { do: 'phone_link', camera: +$('phonenr').value }).then(d => { if (!d.ok) return; $('qr').innerHTML = d.qr.slice(d.qr.indexOf('<svg')); const p = el('p', 'Scan it with the phone. It will warn that it does not know this computer; go on anyway. Or open '); p.append(el('code', d.link)); $('qr').append(p); const n = `phone:${$('phonenr').value}`; if (!cfg.sources.some(s => s.input === n)) change({ sources: [...cfg.sources, { input: n }] }); });
$('chat').onchange = e => change({ chat: { on: e.target.checked } }); $('client').onchange = e => change({ chat: { client_id: e.target.value.trim() } }); $('chatin').onclick = () => post('/api/action', { do: 'chat_sign_in' }); $('chatout').onclick = () => post('/api/action', { do: 'chat_sign_out' }); $('chatpause').onclick = () => post('/api/action', { do: $('chatpause').dataset.on ? 'chat_go_on' : 'chat_pause' });
$('addact').onclick = () => $('acts').append(act()); $('saveacts').onclick = () => change({ chat: { actions: [...$('acts').children].map(d => d.read()) } });
$('subs').onchange = e => change({ subtitles: { on: e.target.checked } }); $('subin').onchange = e => change({ subtitles: { input: e.target.value } }); $('subhide').onclick = () => post('/api/v1/do', { command: 'subtitles hide' }); $('subhold').onchange = e => change({ subtitles: { hold_seconds: +e.target.value } });
$('sublink').onclick = () => post('/api/action', { do: 'subtitle_link' }).then(d => { if (d.ok) { const p = el('p', 'In OBS, add a Browser source, 1920 x 1080, with this address: '); p.append(el('code', d.link)); $('sublinkbox').replaceChildren(p); } });
$('subsave').onclick = () => { const w = {}; for (const l of $('subwords').value.split('\n')) { const i = l.indexOf('='); if (i > 0) w[l.slice(0, i).trim()] = l.slice(i + 1).trim(); } change({ subtitles: { words: w, block: $('subblock').value.split('\n').map(x => x.trim()).filter(Boolean) } }); };
$('subcc').onchange = e => change({ subtitles: { obs: { on: e.target.checked } } }); $('subtw').onchange = e => change({ subtitles: { twitch: { on: e.target.checked } } }); $('subwhen').onchange = e => change({ subtitles: { twitch: { when: e.target.value } } }); $('subacc').onchange = e => change({ subtitles: { twitch: { account: e.target.value } } }); $('subsign').onclick = () => post('/api/action', { do: 'chat_sign_in_captions' });
$('adjust').onchange = e => change({ limits: { adjust: e.target.checked } }); for (const [id, k] of [['maxcpu', 'cpu_percent'], ['maxgpu', 'gpu_percent'], ['maxdelay', 'delay_ms']]) $(id).onchange = e => change({ limits: { [k]: +e.target.value } });
let round = 0;
async function loop() {
  if (!key) { $('state').textContent = 'Open this page with start.bat, or with the whole address that the app\'s own window shows'; return; }
  try {
    if (!cfg) { cfg = await get('/api/config'); draw(); if (cfg.avatar) $('path').value = cfg.avatar; }
    status(await get('/api/status')); problems((await get('/api/diagnose')).findings);
    if (round++ % 5 === 0) moves();
    if (!micsLoaded) { micsLoaded = true; const m = await post('/api/v1/microphones'); for (const i of [...(m.inputs ?? []), { setting: 'stream', name: "The video's own sound" }]) { const o = el('option', i.name); o.value = i.setting; $('mic').append(o); if (i.setting !== 'stream') $('subin').append(new Option(i.name, i.setting)); } if (![...$('mic').options].some(o => o.value === cfg.audio.input)) { const o = el('option', cfg.audio.input); o.value = cfg.audio.input; $('mic').append(o); } $('mic').value = cfg.audio.input; }
  } catch { $('state').textContent = 'The app is not answering'; }
  setTimeout(loop, 1000);
}
async function view() {
  if (key && !document.hidden) try { const r = await fetch('/preview.jpg', { headers: { 'X-Key': key } }); if (r.status === 200) { const u = URL.createObjectURL(await r.blob()), i = $('view').querySelector('img') ?? new Image(); i.alt = 'The avatar as OBS gets it'; const old = i.src; i.onload = () => old && URL.revokeObjectURL(old); i.src = u; if (!i.isConnected) $('view').replaceChildren(i); } } catch {}
  setTimeout(view, 120);
}
loop(); view();
