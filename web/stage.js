// Avatar stage: loads a VRM, applies tracked motion, draws it, and hands raw frames back to the app.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const V = THREE.Vector3, Q = THREE.Quaternion;
const LEGS = ['leftUpperLeg','leftLowerLeg','leftFoot','leftToes','rightUpperLeg','rightLowerLeg','rightFoot','rightToes'];

// When an exported avatar has no VRM expression for something, look for the raw shape key instead.
const MORPHS = {
  aa: ['vrc.v_aa','v_aa','jawopen','mouth_a','a','あ'], ih: ['vrc.v_ih','v_ih','mouth_i','i','い'],
  ou: ['vrc.v_ou','v_ou','mouth_u','u','う'], ee: ['vrc.v_e','v_e','mouth_e','e','え'],
  oh: ['vrc.v_oh','v_oh','mouth_o','o','お'], blink: ['vrc.blink','blink','eyes_closed','まばたき'],
  blinkLeft: ['blink_l','blinkleft','eyeblinkleft','eyeclosedleft','wink_l','ウィンク'],
  blinkRight: ['blink_r','blinkright','eyeblinkright','eyeclosedright','wink_r','ウィンク右'],
};

const POST = {
  vertexShader: 'varying vec2 u; void main(){ u=uv; gl_Position=vec4(position.xy,0.,1.); }',
  // straight=1: un-multiplied BGRA, top row first, for the raw stream. straight=0: normal canvas picture.
  fragmentShader: `uniform sampler2D t; uniform float straight; varying vec2 u;
    vec3 enc(vec3 c){ return mix(c*12.92, 1.055*pow(max(c,vec3(0.0031308)),vec3(1./2.4))-.055, step(.0031308,c)); }
    void main(){ vec4 c=texture2D(t, straight>.5? vec2(u.x,1.-u.y):u); float a=clamp(c.a,0.,1.);
      vec3 s = a>0.0005 ? enc(clamp(c.rgb/a,0.,1.)) : vec3(0.);
      gl_FragColor = straight>.5 ? vec4(s.bgr,a) : vec4(s*a,a); }`,
};

export class Stage {
  constructor(canvas, { width = 1280, height = 720 } = {}) {
    this.renderer = new THREE.WebGLRenderer({ canvas, alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(1);
    this.renderer.outputColorSpace = THREE.LinearSRGBColorSpace; // the post pass does the encoding
    this.scene = new THREE.Scene();
    this.key = new THREE.DirectionalLight(0xffffff, Math.PI * 0.75); this.key.position.set(0.6, 1.6, 2);
    this.scene.add(this.key, new THREE.AmbientLight(0xffffff, Math.PI * 0.35));
    this.camera = new THREE.PerspectiveCamera(25, width / height, 0.05, 60);
    const pm = new THREE.ShaderMaterial({ ...POST, uniforms: { t: { value: null }, straight: { value: 0 } }, blending: THREE.NoBlending, depthTest: false, depthWrite: false });
    this.post = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), pm); this.post.frustumCulled = false;
    this.postScene = new THREE.Scene(); this.postScene.add(this.post); this.postCam = new THREE.Camera();
    this.background = null; this.framing = 'half'; this.orbit = { yaw: 0, zoom: 1, height: 0 };
    this.root = new V(); this.groundOffset = 0; this.state = null; this.smooth = true; this.reading = 0;
    this.resize(width, height);
  }
  resize(w, h) {
    this.w = w; this.h = h; this.renderer.setSize(w, h, false);
    this.rt?.dispose(); this.out?.dispose();
    const k = this.scale ?? 1; this.rt = new THREE.WebGLRenderTarget(Math.round(w * k), Math.round(h * k), { samples: 4, type: THREE.HalfFloatType });
    this.out = new THREE.WebGLRenderTarget(w, h, { type: THREE.UnsignedByteType, depthBuffer: false });
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
  }
  // Draw smaller and stretch, to save the graphics card. The picture's size for OBS stays the same.
  setScale(k) { if (k !== (this.scale ?? 1)) { this.scale = k; this.resize(this.w, this.h); } }
  // Show or hide parts of the avatar by their name in the file, such as a hat.
  show(list) { if (!this.vrm) return; for (const [n, on] of Object.entries(list ?? {})) this.pieces().forEach(o => { if (this.named(o) === n) o.visible = on; }); }
  // The loader renames a part that shares its name with a bone (Head becomes Head_1). People should see their own name for it.
  named(o) { return o.userData.name || o.name; }
  pieces() { const s = new Set(); this.vrm.scene.traverse(o => { if (o.isMesh) s.add(o.parent?.isGroup && o.parent !== this.vrm.scene && o.parent.parent ? o.parent : o); }); return [...s]; }
  // Put other pictures on the materials, by material name. An empty list puts the avatar's own back.
  async skin(list) {
    if (!this.vrm) return; const want = list ?? {}, loader = new THREE.TextureLoader(), mats = new Set(); this.ownMaps ??= new Map(); this.skinNow = want;
    this.vrm.scene.traverse(o => { if (o.isMesh) for (const m of [o.material].flat()) mats.add(m); });
    for (const m of mats) {
      const url = want[m.name.replace(/ \(Outline\)$/, '')]; if (!this.ownMaps.has(m)) this.ownMaps.set(m, [m.map, m.shadeMultiplyTexture]);
      const [map, shade] = this.ownMaps.get(m); let a = map, b = shade;
      if (url) { try { a = await loader.loadAsync(url); } catch { continue; } a.flipY = false; a.colorSpace = THREE.SRGBColorSpace; if (map) { a.wrapS = map.wrapS; a.wrapT = map.wrapT; a.channel = map.channel; } if (shade) b = a; }
      if (this.skinNow !== want) return; m.map = a; if (shade !== undefined) m.shadeMultiplyTexture = b; m.needsUpdate = true;
    }
  }
  materials() { const s = new Set(); this.vrm.scene.traverse(o => { if (o.isMesh) for (const m of [o.material].flat()) if (m.name) s.add(m.name.replace(/ \(Outline\)$/, '')); }); return [...s]; }
  triangles() { let n = 0; this.vrm.scene.traverse(o => { if (o.isMesh) n += (o.geometry.index?.count ?? o.geometry.attributes.position.count) / 3; }); return Math.round(n); }
  parts() { return [...new Set(this.pieces().map(o => this.named(o)).filter(Boolean))]; }
  async load(url) {
    const loader = new GLTFLoader(); loader.register(p => new VRMLoaderPlugin(p));
    const gltf = await loader.loadAsync(url); const vrm = gltf.userData.vrm;
    if (!vrm) throw new Error('This file has no VRM avatar in it. Export the avatar as VRM and load that file.');
    if (this.vrm) { this.scene.remove(this.vrm.scene); VRMUtils.deepDispose(this.vrm.scene); }
    VRMUtils.rotateVRM0(vrm); this.v0 = vrm.meta?.metaVersion === '0';
    vrm.scene.traverse(o => { o.frustumCulled = false; });
    this.scene.add(vrm.scene); this.vrm = vrm; this.ownMaps = null; vrm.scene.updateMatrixWorld(true);
    this.bones = {}; for (const n of Object.keys(vrm.humanoid.humanBones)) { const b = vrm.humanoid.getNormalizedBoneNode(n); if (b) this.bones[n] = b; }
    this.current = {}; for (const n in this.bones) this.current[n] = new Q();
    const y = n => this.bones[n]?.getWorldPosition(new V()).y ?? 0;
    this.rest = { hips: this.bones.hips.position.clone(), hipY: y('hips'), headY: y('head'),
      foot: Math.min(y('leftFoot'), y('rightFoot')), toe: this.bones.leftToes ? Math.min(y('leftToes'), y('rightToes')) : null };
    this.rest.top = new THREE.Box3().setFromObject(vrm.scene).max.y;
    this.expr = {}; this.exprNow = {}; this.arkNow = {}; this.look = [0, 0];
    const names = new Set((vrm.expressionManager?.expressions ?? []).map(e => e.expressionName));
    this.morph = new Map();
    vrm.scene.traverse(o => { if (o.morphTargetDictionary) for (const [k, i] of Object.entries(o.morphTargetDictionary)) { const l = k.toLowerCase(); if (!this.morph.has(l)) this.morph.set(l, []); this.morph.get(l).push([o, i]); } });
    // An expression that exists but moves nothing counts as missing (exporters often write empty ones).
    this.exprNames = new Set([...names].filter(n => { const e = vrm.expressionManager.getExpression(n); return (e._binds ?? e.binds ?? []).length > 0; }));
    this.groundOffset = 0; this.first = true; this.profile = {};
    this.jaw = vrm.humanoid.getNormalizedBoneNode('jaw');
    this.fullFace = ['jawOpen', 'mouthFunnel', 'mouthPucker'].every(n => this.has(n));
    return { ...this.measure(), parts: this.parts(), materials: this.materials(), triangles: this.triangles(), name: vrm.meta?.name ?? vrm.meta?.title ?? 'avatar', version: this.v0 ? 'VRM 0.x' : 'VRM 1.0', bones: Object.keys(this.bones).length,
      expressions: [...this.exprNames], shapeKeys: this.morph.size, springBones: vrm.springBoneManager?.joints?.size ?? 0,
      height: this.rest.top };
  }
  setState(s) { this.interval = this.state ? Math.min(0.2, Math.max(0.01, s.t - this.state.t)) : 0.033; this.state = s; }
  // How much each shape moves the mesh, and where, so the app can spot missing, empty, swapped or copied ones.
  measure() {
    const p = new V(), base = new V(), box = {}; const hy = this.rest.headY, eyeY = this.vrm.humanoid.getNormalizedBoneNode('leftEye')?.getWorldPosition(new V()).y ?? hy + 0.07;
    const mid = eyeY - 0.028, shapes = {};
    this.vrm.scene.traverse(o => {
      if (!o.morphTargetDictionary) return; const g = o.geometry, pos = g.attributes.position, m = o.matrixWorld;
      for (const [k, i] of Object.entries(o.morphTargetDictionary)) {
        const d = g.morphAttributes.position?.[i]; if (!d) continue; const r = shapes[k] ??= { moves: 0, mouth: 0, eyes: 0, opens: 0, sum: 0 };
        const step = Math.max(1, Math.floor(d.count / 6000));
        for (let q = 0; q < d.count; q += step) {
          p.fromBufferAttribute(d, q); const l = p.length(); if (l < 1e-5) continue; base.fromBufferAttribute(pos, q); const y = base.applyMatrix4(m).y;
          if (l > r.moves) r.moves = l; if (y < mid) { r.mouth = Math.max(r.mouth, l); r.opens = Math.max(r.opens, -p.y); } else r.eyes = Math.max(r.eyes, l); r.sum += l * (q % 97 + 1);
        }
      }
    });
    for (const r of Object.values(shapes)) { r.print = r.sum.toFixed(4); delete r.sum; for (const k of ['moves', 'mouth', 'eyes', 'opens']) r[k] = +r[k].toFixed(5); }
    const measured = {};
    for (const n of this.exprNames) {
      const r = { moves: 0, mouth: 0, eyes: 0, opens: 0, print: '' };
      for (const b of this.vrm.expressionManager.getExpression(n)._binds ?? []) for (const mesh of b.primitives ?? []) { const k = Object.entries(mesh.morphTargetDictionary ?? {}).find(e => e[1] === b.index)?.[0]; const s = shapes[k]; if (!s) continue; for (const f of ['moves', 'mouth', 'eyes', 'opens']) r[f] = Math.max(r[f], s[f] * (b.weight ?? 1)); r.print += s.print; }
      measured[n] = r;
    }
    return { shapes, measured, jaw: !!this.vrm.humanoid.getNormalizedBoneNode('jaw') };
  }
  has(n) { return this.exprNames.has(n) || this.morph.has(n.toLowerCase()); }
  // Shape keys that stand in for a missing expression. Face tracking must not write to them as well.
  standIns() {
    if (this.standFor !== this.profile || this.standVrm !== this.vrm) {
      this.standFor = this.profile; this.standVrm = this.vrm; this.stand = new Set();
      for (const n in MORPHS) { const k = this.profile.map?.[n]?.toLowerCase() ?? (this.exprNames.has(n) ? null : MORPHS[n].find(m => this.morph.has(m))); if (k) this.stand.add(k); }
    }
    return this.stand;
  }
  setExpression(name, v) {
    v = Math.min(1, v * (this.profile.gain?.[name] ?? 1)); const own = this.profile.map?.[name];
    if (own) { for (const [o, i] of this.morph.get(own.toLowerCase()) ?? []) o.morphTargetInfluences[i] = v; return; }
    if (this.exprNames.has(name)) { this.vrm.expressionManager.setValue(name, v); return; }
    for (const k of MORPHS[name] ?? [name.toLowerCase()]) { const m = this.morph.get(k); if (m) { for (const [o, i] of m) o.morphTargetInfluences[i] = v; return; } }
  }
  apply(dt) {
    const s = this.state; if (!s || !this.vrm) return;
    const a = this.smooth && !this.first ? 1 - Math.exp(-dt / Math.max(0.008, 0.45 * (this.interval ?? 0.033))) : 1; this.first = false;
    const q = new Q();
    for (const n in this.bones) {
      const b = s.bones[n]; if (!b) { if (n !== 'hips' && !(n in s.bones)) this.current[n].slerp(q.identity(), a); }
      else { q.set(b[0], b[1], b[2], b[3]); this.current[n].slerp(q, a); }
      const c = this.current[n];
      if (this.v0) this.bones[n].quaternion.set(-c.x, c.y, -c.z, c.w); else this.bones[n].quaternion.copy(c);
    }
    // Hips: sideways and depth from tracking, height from whichever foot is on the floor.
    const h = s.root ?? [0, 0, 0], k = this.rest.hipY;
    this.root.lerp(new V(h[0] * k, h[1] * k, h[2] * k), a);
    const hips = this.bones.hips, f = this.v0 ? -1 : 1;
    hips.position.set(this.rest.hips.x + this.root.x * f, this.rest.hips.y, this.rest.hips.z + this.root.z * f);
    hips.updateWorldMatrix(true, true);
    const wy = n => this.bones[n] ? this.bones[n].getWorldPosition(new V()).y : Infinity;
    let sink = Math.min(wy('leftFoot'), wy('rightFoot')) - this.rest.foot;
    if (this.rest.toe !== null) sink = Math.min(sink, Math.min(wy('leftToes'), wy('rightToes')) - this.rest.toe);
    hips.position.y -= sink; hips.position.y += Math.max(0, this.root.y);
    // Face
    const e = { ...(s.expr ?? {}) };
    if (!this.exprNames.has('blinkLeft') && !this.profile.map?.blinkLeft && !MORPHS.blinkLeft.some(m => this.morph.has(m)) && e.blinkLeft !== undefined) { e.blink = Math.min(e.blinkLeft, e.blinkRight); delete e.blinkLeft; delete e.blinkRight; }
    // An avatar with the 52 face shapes gets those from tracking. The five vowels on top would open the mouth twice.
    const ark = s.arkit ?? {};
    if (this.fullFace && Object.keys(ark).some(n => /^(jaw|mouth)/.test(n))) for (const n of ['aa', 'ih', 'ou', 'ee', 'oh']) e[n] = 0;
    const ea = this.smooth ? 1 - Math.exp(-dt / 0.025) : 1;
    for (const n of new Set([...Object.keys(e), ...Object.keys(this.exprNow)])) { this.exprNow[n] = (this.exprNow[n] ?? 0) + ((e[n] ?? 0) - (this.exprNow[n] ?? 0)) * ea; this.setExpression(n, this.exprNow[n]); }
    for (const n of new Set([...Object.keys(ark), ...Object.keys(this.arkNow)])) {
      const l = n.toLowerCase(); if (/^eyeblink/.test(l) && s.expr?.blinkLeft !== undefined) continue; // the eyelids follow blinkLeft and blinkRight, which are tuned to the person
      // A value that is no longer sent has gone to nothing: let it fade, or the face would freeze in its last shape.
      const v = ark[n] ?? this.arkNow[n] * (1 - ea), w = v < 0.002 ? 0 : v; if (w) this.arkNow[n] = w; else delete this.arkNow[n];
      if (this.exprNames.has(n)) this.vrm.expressionManager.setValue(n, w); else if (this.morph.has(l) && (this.fullFace && l === 'jawopen' || !this.standIns().has(l))) for (const [o, i] of this.morph.get(l)) o.morphTargetInfluences[i] = w;
    }
    if (this.profile.jaw && this.jaw) this.jaw.quaternion.setFromAxisAngle(new V(1, 0, 0), (this.v0 ? -1 : 1) * this.profile.jaw * Math.PI / 180 * Math.min(1, ['aa', 'oh', 'ee', 'ih', 'ou'].reduce((t, k, i) => t + (this.exprNow[k] ?? 0) * [1, .8, .6, .35, .4][i], 0)));
    if (this.vrm.lookAt && s.look) { this.look[0] += (s.look[0] - this.look[0]) * ea; this.look[1] += (s.look[1] - this.look[1]) * ea; this.vrm.lookAt.autoUpdate = false; this.vrm.lookAt.yaw = this.look[0]; this.vrm.lookAt.pitch = this.look[1]; this.vrm.lookAt.applier?.applyYawPitch(this.look[0], this.look[1]); }
    this.vrm.update(this.smooth ? Math.min(dt, 0.05) : dt);
  }
  frame() {
    if (this.fixedCamera) return; const r = this.rest ?? { headY: 1.4 }, H = r.headY * 1.12;
    let [lo, hi] = { full: [-0.03 * H, 1.06 * H], half: [0.5 * H, 1.05 * H], face: [0.8 * H, 1.04 * H] }[this.framing] ?? [0, H];
    hi = Math.max(hi, Math.min(r.top ?? 0, r.headY * 1.5) + 0.01 * H); // tall ears, horns and hats stay in the picture
    const span = (hi - lo) / this.orbit.zoom, mid = (hi + lo) / 2 + this.orbit.height * H;
    const d = span / 2 / Math.tan(this.camera.fov * Math.PI / 360), y = this.orbit.yaw;
    this.camera.position.set(Math.sin(y) * d, mid, Math.cos(y) * d); this.camera.lookAt(0, mid, 0);
  }
  render(dt) {
    this.apply(dt); this.frame();
    const r = this.renderer; r.setRenderTarget(this.rt); r.setClearColor(this.background ?? 0x000000, this.background ? 1 : 0); r.clear(); r.render(this.scene, this.camera);
    this.post.material.uniforms.t.value = this.rt.texture; this.post.material.uniforms.straight.value = 0;
    r.setRenderTarget(null); r.setClearColor(0, 0); r.clear(); r.render(this.postScene, this.postCam);
  }
  // Raw BGRA pixels, top row first, straight alpha.
  async pixels(buf) {
    const r = this.renderer; this.post.material.uniforms.straight.value = 1; r.setRenderTarget(this.out); r.render(this.postScene, this.postCam); r.setRenderTarget(null);
    await r.readRenderTargetPixelsAsync(this.out, 0, 0, this.w, this.h, buf); return buf;
  }
  joints() { const o = {}; for (const n in this.bones) o[n] = this.bones[n].getWorldPosition(new V()).toArray(); return o; }
}
window.StageLib = { Stage, THREE };
