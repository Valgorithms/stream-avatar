// Makes test videos with known answers: a 3D person acts a fixed script in front of known cameras.
// node perform.mjs <person.vrm> <out folder> <camera> <seconds> <fps> <w> <h>
import p from 'puppeteer-core'; import fs from 'fs'; import http from 'http'; import path from 'path'; import { spawn } from 'child_process';
const [,, vrm, out, camName, secs, fps, W, H] = process.argv; const w = +W, h = +H, N = Math.round(+secs * +fps);
const root = path.resolve(import.meta.dirname, '../../streamavatar/webroot');
const page0 = `<canvas id=c></canvas><script type=module src=/stage.bundle.js></script>`;
const srv = http.createServer((q, r) => { if (q.url === '/') { r.setHeader('content-type', 'text/html'); r.end(page0); } else if (q.url === '/p.vrm') r.end(fs.readFileSync(vrm)); else { r.setHeader('content-type', 'text/javascript'); r.end(fs.readFileSync(path.join(root, path.basename(q.url)))); } }).listen(0);
const b = await p.launch({ executablePath: process.env.STREAMAVATAR_BROWSER, headless: 'shell', args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const g = await b.newPage(); g.on('pageerror', e => console.error(e)); await g.goto(`http://127.0.0.1:${srv.address().port}/`); await g.waitForFunction('window.StageLib');
const cams = { front: [0, 1.15, 3.1, 0, 0.88, 0, 42], side: [2.35, 1.3, 2.0, 0, 0.88, 0, 42], desk: [0.05, 1.5, 0.95, 0, 1.36, 0, 45] };
await g.evaluate(async (w, h, cam) => {
  const { Stage, THREE } = window.StageLib; const s = new Stage(document.getElementById('c'), { width: w, height: h }); await s.load('/p.vrm'); s.smooth = false; s.fixedCamera = true;
  s.camera.fov = cam[6]; s.camera.updateProjectionMatrix(); s.camera.position.set(cam[0], cam[1], cam[2]); s.camera.lookAt(cam[3], cam[4], cam[5]); s.background = '#8d9a94';
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(9, 5), new THREE.MeshLambertMaterial({ color: '#a9b7b0' })); wall.position.set(0, 2.2, -1.6); const floor = new THREE.Mesh(new THREE.PlaneGeometry(9, 6), new THREE.MeshLambertMaterial({ color: '#6f5b49' })); floor.rotation.x = -Math.PI / 2;
  s.scene.add(wall, floor); for (let i = 0; i < 5; i++) { const m = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.7, 0.05), new THREE.MeshLambertMaterial({ color: ['#7a4a3a', '#3a5a7a', '#c9b05a', '#566b3f', '#884d77'][i] })); m.position.set(-2.4 + i * 1.2, 2 + (i % 2) * 0.3, -1.55); s.scene.add(m); }
  window.s = s;
}, w, h, cams[camName]);
// The script. Every turn is written the same way the app writes it.
const script = `(t)=>{const ax=(x,y,z,a)=>{const n=Math.hypot(x,y,z),s=Math.sin(a/2)/n;return[x*s,y*s,z*s,Math.cos(a/2)]};
 const mul=(a,b)=>[a[3]*b[0]+a[0]*b[3]+a[1]*b[2]-a[2]*b[1],a[3]*b[1]-a[0]*b[2]+a[1]*b[3]+a[2]*b[0],a[3]*b[2]+a[0]*b[1]-a[1]*b[0]+a[2]*b[3],a[3]*b[3]-a[0]*b[0]-a[1]*b[1]-a[2]*b[2]];
 const on=(a,b)=>{const k=Math.min(1,Math.max(0,Math.min((t-a)/.5,(b-t)/.5)));return k*k*(3-2*k)}, S=Math.sin; const B={}; const sway=.05*S(t*1.7);
 const wave=on(1,4), up=on(4.2,6.2), sq=on(6.4,8.4), step=on(8.6,11.4), turn=.35*on(2,3.8)-.35*on(9,11);
 B.hips=mul(ax(0,1,0,turn*.5),ax(0,0,1,sway)); B.spine=ax(1,0,0,.12*sq); B.chest=mul(ax(0,1,0,turn*.5),ax(1,0,0,.18*sq)); B.neck=ax(0,1,0,.15*S(t*1.1)); B.head=mul(ax(0,1,0,.3*S(t*1.1)),ax(1,0,0,.12*S(t*.8)));
 const down=1.2; const la=down*(1-up)-1.0*up, ra=down*(1-Math.max(up,wave))-1.0*up-.15*wave;
 B.leftUpperArm=mul(ax(0,1,0,-.9*sq),ax(0,0,1,-la)); B.rightUpperArm=mul(ax(0,1,0,.9*sq),ax(0,0,1,ra));
 B.leftLowerArm=ax(0,-1,0,.35+.5*sq+.4*up); B.rightLowerArm=mul(ax(1,0,0,-1.2*wave),ax(0,1,0,.35+wave*(1.35+.35*S(t*7))+.5*sq+.4*up));
 const sl=step*Math.max(0,S(t*6)), sr=step*Math.max(0,-S(t*6));
 for(const [n,k] of [['left',sl],['right',sr]]){B[n+'UpperLeg']=ax(1,0,0,-1.25*sq-1.0*k);B[n+'LowerLeg']=ax(1,0,0,1.75*sq+1.5*k);B[n+'Foot']=ax(1,0,0,-.5*sq-.2*k);}
 const fist=.5+.5*S(t*1.9); for(const [n,d] of [['left',-1],['right',1]]) for(const f of ['Index','Middle','Ring','Little']) for(const j of ['Proximal','Intermediate','Distal']) B[n+f+j]=ax(0,0,d,.08+(wave>.3&&n==='right'?0:fist)*(j==='Distal'?.8:1.35));
 const vis=['aa','ih','ou','ee','oh'],v=vis[Math.floor(t/.6)%5],mv=Math.max(0,S((t%.6)/.6*Math.PI)); const bl=(t%2.3)<.18?1:0;
 return {t,bones:B,root:[.12*S(t*.9)*step,0,.1*S(t*.7)*step],expr:{[v]:mv,blinkLeft:bl,blinkRight:bl},look:[0,0],curl:fist,viseme:v,open:mv};}`;
fs.mkdirSync(out, { recursive: true });
const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', `${w}x${h}`, '-r', fps, '-i', '-', '-c:v', 'libx264', '-crf', '14', '-pix_fmt', 'yuv420p', `${out}/${camName}.mp4`], { stdio: ['pipe', 'inherit', 'inherit'] });
const truth = []; const CH = 6;
for (let i = 0; i < N; i += CH) {
  const r = await g.evaluate(async (i, n, fps, src, w, h) => { const f = eval(src), o = []; for (let k = i; k < i + n; k++) { const st = f(k / fps); s.setState(st); s.render(1 / fps); const buf = new Uint8Array(w * h * 4); await s.pixels(buf); let t = ''; for (let q = 0; q < buf.length; q += 32768) t += String.fromCharCode.apply(null, buf.subarray(q, q + 32768)); o.push({ t: st.t, joints: s.joints(), curl: st.curl, viseme: st.viseme, open: st.open, bones: st.bones, blink: st.expr.blinkLeft, px: btoa(t) }); } return o; }, i, Math.min(CH, N - i), +fps, script, w, h);
  for (const x of r) { if (!ff.stdin.write(Buffer.from(x.px, 'base64'))) await new Promise(q => ff.stdin.once('drain', q)); delete x.px; truth.push(x); }
}
ff.stdin.end(); await new Promise(r => ff.on('close', r)); fs.writeFileSync(`${out}/${camName}.json`, JSON.stringify({ fps: +fps, camera: cams[camName], width: w, height: h, frames: truth })); await b.close(); srv.close(); console.log(camName, truth.length);
