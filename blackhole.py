#!/usr/bin/env python3.12
"""
Gargantua — a physically-grounded, GPU-rendered black hole simulation.

This is a SINGLE self-contained Python 3.12 file. It has ZERO external Python
dependencies: it uses only the standard library to serve an embedded HTML page
and open it in your browser. All rendering is done client-side with Three.js
(loaded from a CDN) and custom GLSL shaders.

Run it:

    python3.12 blackhole.py

...then a browser window opens with the interactive simulation.

Physics implemented (Schwarzschild, geometrized-ish units with c = G = 1):
  * Schwarzschild radius            rs = 2GM/c^2
  * ISCO (inner disk edge)          r  = 3 rs  (6 GM/c^2)
  * Photon sphere                   r  = 1.5 rs
  * Gravitational light deflection  alpha ~ 2 rs / b   (screen-space lensing)
  * Keplerian orbital velocity      v  = sqrt(GM/r)
  * Relativistic Doppler beaming    D  = 1 / (gamma (1 - beta cos t)),  I ~ D^3
  * Gravitational redshift          g  = sqrt(1 - rs/r)
  * Shakura-Sunyaev temperature     T  ~ r^{-3/4}
  * Time dilation                   dt_obs/dt_far = sqrt(1 - rs/r)
"""

import http.server
import socketserver
import threading
import webbrowser
import sys

# ---------------------------------------------------------------------------
# The entire client application lives in this HTML document. It is intentionally
# kept in one string so the Python file remains fully self-contained.
# ---------------------------------------------------------------------------
HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no" />
<title>Gargantua — Black Hole Simulation</title>
<style>
  :root { --fg: #e8ecf4; --accent: #7fb0ff; }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; overflow: hidden; background: #000;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
  #app { position: fixed; inset: 0; }
  canvas { display: block; }

  /* ---- UI panel ---- */
  #ui {
    position: fixed; top: 16px; left: 16px; width: 268px; padding: 16px 16px 14px;
    background: rgba(10,13,22,0.62); backdrop-filter: blur(14px) saturate(140%);
    -webkit-backdrop-filter: blur(14px) saturate(140%);
    border: 1px solid rgba(140,170,255,0.14); border-radius: 14px;
    color: var(--fg); z-index: 10; user-select: none;
    box-shadow: 0 10px 40px rgba(0,0,0,0.55);
    transition: transform .35s cubic-bezier(.22,.61,.36,1), opacity .35s;
  }
  #ui.collapsed { transform: translateX(-292px); opacity: 0; }
  #ui h1 { font-size: 13px; letter-spacing: 2.5px; font-weight: 600; margin: 0 0 2px;
    text-transform: uppercase; color: #fff; }
  #ui .sub { font-size: 10.5px; color: #8a93a8; margin: 0 0 14px; letter-spacing: .5px; }
  .row { margin: 12px 0; }
  .row label { display: flex; justify-content: space-between; font-size: 11px;
    color: #b8c1d6; margin-bottom: 6px; letter-spacing: .4px; }
  .row label .val { color: var(--accent); font-variant-numeric: tabular-nums; }
  input[type=range] { -webkit-appearance: none; appearance: none; width: 100%; height: 4px;
    border-radius: 3px; background: linear-gradient(90deg, #3a4a72, #1a2136); outline: none; }
  input[type=range]::-webkit-slider-thumb { -webkit-appearance: none; appearance: none;
    width: 14px; height: 14px; border-radius: 50%; background: #cfe0ff; cursor: pointer;
    box-shadow: 0 0 8px rgba(127,176,255,0.9); border: 1px solid #7fb0ff; }
  input[type=range]::-moz-range-thumb { width: 14px; height: 14px; border-radius: 50%;
    background: #cfe0ff; cursor: pointer; border: 1px solid #7fb0ff; }
  .toggles { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 14px; }
  .btn { font-size: 10.5px; letter-spacing: .5px; color: #cdd6ea; text-align: center;
    padding: 8px 6px; border-radius: 9px; cursor: pointer; border: 1px solid rgba(140,170,255,0.18);
    background: rgba(30,40,66,0.5); transition: all .18s; }
  .btn:hover { background: rgba(52,72,120,0.6); }
  .btn.on { background: rgba(90,130,225,0.32); border-color: #7fb0ff; color: #fff;
    box-shadow: 0 0 12px rgba(127,176,255,0.35) inset; }
  .hint { font-size: 10px; color: #6f788c; margin-top: 14px; line-height: 1.5; letter-spacing:.3px; }
  #readout { position: fixed; bottom: 14px; left: 16px; z-index: 10; color: #7f8aa3;
    font-size: 10.5px; letter-spacing: .5px; font-variant-numeric: tabular-nums;
    background: rgba(10,13,22,0.4); padding: 6px 10px; border-radius: 8px;
    border: 1px solid rgba(140,170,255,0.08); }
  #readout b { color: var(--accent); font-weight: 600; }
  #toggleUI { position: fixed; top: 16px; left: 16px; z-index: 11; width: 34px; height: 34px;
    border-radius: 10px; background: rgba(10,13,22,0.62); border: 1px solid rgba(140,170,255,0.14);
    color: #cdd6ea; cursor: pointer; display: none; align-items: center; justify-content: center;
    font-size: 16px; backdrop-filter: blur(10px); }
  #toggleUI.show { display: flex; }
  #loader { position: fixed; inset: 0; display: flex; align-items: center; justify-content: center;
    background: #000; color: #6f788c; z-index: 50; font-size: 12px; letter-spacing: 3px; }
  #loader.hide { opacity: 0; pointer-events: none; transition: opacity .8s; }
  a { color: var(--accent); }
</style>
</head>
<body>
<div id="app"></div>
<div id="loader">COLLAPSING SPACETIME&hellip;</div>
<div id="toggleUI">&#9776;</div>

<div id="ui">
  <h1>Gargantua</h1>
  <p class="sub">Schwarzschild black hole &middot; relativistic disk</p>

  <div class="row">
    <label>Black hole mass <span class="val" id="massVal">1.0 M&#9737;&times;10&#8310;</span></label>
    <input type="range" id="mass" min="0.35" max="3.0" step="0.01" value="1.0" />
  </div>
  <div class="row">
    <label>Disk density <span class="val" id="densVal">1.0</span></label>
    <input type="range" id="density" min="0.0" max="2.0" step="0.01" value="1.0" />
  </div>
  <div class="row">
    <label>Rotation speed <span class="val" id="spinVal">1.0&times;</span></label>
    <input type="range" id="spin" min="0.0" max="3.0" step="0.01" value="1.0" />
  </div>
  <div class="row">
    <label>Disk tilt <span class="val" id="tiltVal">18&deg;</span></label>
    <input type="range" id="tilt" min="2" max="42" step="1" value="18" />
  </div>

  <div class="toggles">
    <div class="btn on" id="btnLens">Lensing</div>
    <div class="btn on" id="btnJets">Jets</div>
    <div class="btn on" id="btnBloom">Bloom</div>
    <div class="btn" id="btnDilate">Time&nbsp;dilation</div>
    <div class="btn" id="btnGas">Gas&nbsp;disk</div>
  </div>

  <p class="hint">Drag to orbit &middot; scroll to zoom &middot; click empty space to
  drop a test particle and watch it fall past the horizon.</p>
</div>

<div id="readout">
  r<sub>s</sub> = <b id="rsOut">--</b> &nbsp;|&nbsp; ISCO = <b id="iscoOut">--</b>
  &nbsp;|&nbsp; photon sphere = <b id="phOut">--</b> &nbsp;|&nbsp; <b id="fpsOut">-- fps</b>
</div>

<script type="importmap">
{
  "imports": {
    "three": "https://unpkg.com/three@0.160.0/build/three.module.js",
    "three/addons/": "https://unpkg.com/three@0.160.0/examples/jsm/"
  }
}
</script>

<script type="module">
import * as THREE from 'three';
import { OrbitControls }      from 'three/addons/controls/OrbitControls.js';
import { EffectComposer }     from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass }         from 'three/addons/postprocessing/RenderPass.js';
import { ShaderPass }         from 'three/addons/postprocessing/ShaderPass.js';
import { UnrealBloomPass }    from 'three/addons/postprocessing/UnrealBloomPass.js';
import * as BufferGeometryUtils from 'three/addons/utils/BufferGeometryUtils.js';

/* =====================================================================
   0.  Physical constants & simulation state (geometrized units c=G=1)
   ===================================================================== */
const P = {
  mass:      1.0,   // mass multiplier -> scales rs
  density:   1.0,   // accretion disk opacity/brightness
  spin:      1.0,   // rotation speed multiplier
  tiltDeg:   18,    // disk tilt vs viewing plane
  lensing:   true,
  jets:      true,
  bloom:     true,
  dilation:  false,
  gas:       false,  // false = particle disk mode, true = volumetric gas mode
};
// Base geometry: rs (Schwarzschild radius) in scene units. rs = 2 G M / c^2.
// We anchor 1.0 solar-mass-slider -> rsBase; the slider linearly scales it.
const RS_BASE = 1.0;
let rs        = RS_BASE * P.mass;            // event horizon radius
let rISCO     = 3.0 * rs;                    // innermost stable circular orbit
let rPhoton   = 1.5 * rs;                    // photon sphere
let rDiskOut  = 11.0 * rs;                   // outer disk edge

/* =====================================================================
   1.  Renderer / scene / camera
   ===================================================================== */
const app = document.getElementById('app');
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.toneMapping = THREE.ACESFilmicToneMapping;   // HDR-style tonemap
renderer.toneMappingExposure = 0.85;
renderer.outputColorSpace = THREE.SRGBColorSpace;
app.appendChild(renderer.domElement);

const scene  = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(55, window.innerWidth/window.innerHeight, 0.01, 5000);
camera.position.set(0, 5.0*rs, 21*rs);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.06;
controls.rotateSpeed = 0.5;
controls.minDistance = 2.2*rs;
controls.maxDistance = 90*rs;
controls.target.set(0,0,0);

/* =====================================================================
   2.  Background spiral galaxy (60k-star GPU point cloud)
   ---------------------------------------------------------------------
   A full 3-arm spiral galaxy is placed FAR BEHIND the black hole (a
   discrete distant object, not wrapped around the camera) so the screen-
   space lensing pass warps it dramatically when the hole passes in front.
   Two point clouds, each a single GPU draw call:
     * galaxyPoints — bulge + logarithmic-spiral arms + dust lanes, tilted
                      ~25 deg and slowly rotating, sitting at ~ -Z distance.
     * haloHalo     — a sparse omnidirectional star halo centred on the
                      origin so the background never empties as you orbit.
   ===================================================================== */
function randn(){ // standard normal via Box-Muller
  let u=0,v=0; while(!u)u=Math.random(); while(!v)v=Math.random();
  return Math.sqrt(-2*Math.log(u))*Math.cos(2*Math.PI*v);
}
// Twinkle uniforms shared by both point clouds -> update once per frame.
const starUniforms = { uTime:{value:0}, uPixelRatio:{value:renderer.getPixelRatio()} };
function makeStarMaterial(){
  return new THREE.ShaderMaterial({
    uniforms: starUniforms,
    vertexShader: `
      attribute float aSize; attribute vec3 color;
      varying vec3 vColor; varying float vTwinkle;
      uniform float uTime, uPixelRatio;
      void main(){
        vColor = color;
        vec4 mv = modelViewMatrix * vec4(position,1.0);
        vTwinkle = 0.82 + 0.18*sin(uTime*2.0 + position.x*0.05 + position.z*0.07);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = aSize * uPixelRatio * (300.0 / -mv.z);
      }`,
    fragmentShader: `
      varying vec3 vColor; varying float vTwinkle;
      void main(){
        vec2 d = gl_PointCoord - 0.5; float r = length(d);
        if (r>0.5) discard;
        float core = smoothstep(0.5,0.0,r);
        gl_FragColor = vec4(vColor*vTwinkle*(pow(core,2.5)+0.15), 1.0);
      }`,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  });
}

let galaxyPoints;               // spiral disk cloud
let galaxySpin;                 // inner group given a slow rotation
function makeGalaxy(){
  const N = 46000, ARMS = 3, RMAX = 380, RCORE = 42, WIND = 2.6;
  const pos  = new Float32Array(N*3);
  const col  = new Float32Array(N*3);
  const size = new Float32Array(N);
  const c = new THREE.Color();
  for (let i=0;i<N;i++){
    let x,y,z,r,bright,sz; const kind = Math.random();
    if (kind < 0.22){
      // ---- central bulge: flattened, yellow-orange old stars ----
      r = Math.abs(randn())*RCORE*0.6;
      const th = Math.random()*Math.PI*2, ph = Math.acos(2*Math.random()-1);
      x = r*Math.sin(ph)*Math.cos(th);
      z = r*Math.sin(ph)*Math.sin(th);
      y = r*Math.cos(ph)*0.42;                          // flatten the bulge
      c.setHSL(0.10 + Math.random()*0.05, 0.70, 0.58 + Math.random()*0.20);
      bright = 1.25; sz = Math.random()*1.5 + 0.9;
    } else {
      // ---- spiral-arm stars: blue-white young population + dust lanes ----
      r = RCORE*0.4 + Math.pow(Math.random(), 2.2)*(RMAX - RCORE*0.4);
      const arm = Math.floor(Math.random()*ARMS);
      let theta = arm*(Math.PI*2/ARMS) + Math.log(r/(RCORE*0.4))*WIND;
      theta += randn() * (0.30*(1.0 - 0.4*r/RMAX));     // arm width (tighter inner)
      const rr = r + randn()*(r*0.03 + 3.0);
      x = Math.cos(theta)*rr;  z = Math.sin(theta)*rr;
      y = randn()*(3.0 + rr*0.012);                     // thin disk thickness
      // dust lane: a secondary tighter spiral phase darkens + browns stars
      const inLane = Math.sin(theta*ARMS - Math.log(rr)*3.0) > 0.55;
      const cool = Math.min(rr/RMAX, 1.0);
      c.setHSL(THREE.MathUtils.clamp(0.60 - cool*0.20, 0, 0.66),
               0.35 + cool*0.22, 0.58 + Math.random()*0.30);
      if (inLane){ c.offsetHSL(0.04, 0.25, -0.02); c.multiplyScalar(0.32); } // dark brown lane
      bright = inLane ? 0.5 : 1.0; sz = Math.random()*1.3 + 0.5;
    }
    pos[i*3]=x; pos[i*3+1]=y; pos[i*3+2]=z;
    col[i*3]=c.r*bright; col[i*3+1]=c.g*bright; col[i*3+2]=c.b*bright;
    size[i]=sz;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos,3));
  g.setAttribute('color',    new THREE.BufferAttribute(col,3));
  g.setAttribute('aSize',    new THREE.BufferAttribute(size,1));
  galaxyPoints = new THREE.Points(g, makeStarMaterial());

  // ---- soft diffuse glow from the galactic plane (blooms into a core halo) ----
  const glowMat = new THREE.ShaderMaterial({
    uniforms:{ uColor:{ value:new THREE.Color(0xffe6b0) } },
    vertexShader:`varying vec2 vUv; void main(){ vUv=uv;
      gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
    fragmentShader:`
      uniform vec3 uColor; varying vec2 vUv;
      void main(){
        float d = length(vUv-0.5)*2.0;
        float core = pow(1.0-clamp(d,0.0,1.0), 3.0);       // bright centre
        float disk = smoothstep(1.0,0.2,d)*0.14;           // broad plane haze
        gl_FragColor = vec4(uColor*(core*0.5 + disk), core*0.32 + disk*0.25);
      }`,
    transparent:true, depthWrite:false, blending:THREE.AdditiveBlending, side:THREE.DoubleSide,
  });
  const glow = new THREE.Mesh(new THREE.CircleGeometry(RMAX*0.95, 64), glowMat);
  glow.rotation.x = -Math.PI/2;                            // lie in galactic plane

  galaxySpin = new THREE.Group();
  galaxySpin.add(galaxyPoints);
  galaxySpin.add(glow);
  const tiltGroup = new THREE.Group();
  tiltGroup.add(galaxySpin);
  tiltGroup.position.set(60, 90, -640);                    // distant backdrop, behind BH
  tiltGroup.rotation.x = THREE.MathUtils.degToRad(25);     // ~25 deg -> 3D look
  tiltGroup.rotation.z = THREE.MathUtils.degToRad(10);
  return tiltGroup;
}
const galaxy = makeGalaxy();
scene.add(galaxy);

// ---- omnidirectional faint star halo centred on the black hole ----
function makeHalo(count = 16000, radius = 780){
  const pos = new Float32Array(count*3), col = new Float32Array(count*3), size = new Float32Array(count);
  const c = new THREE.Color();
  for (let i=0;i<count;i++){
    const u = Math.random()*2-1, t = Math.random()*Math.PI*2, rr = Math.sqrt(1-u*u);
    const R = radius*(0.7+Math.random()*0.35);
    pos[i*3]=R*rr*Math.cos(t); pos[i*3+1]=R*u; pos[i*3+2]=R*rr*Math.sin(t);
    const temp = Math.pow(Math.random(),1.6);
    c.setHSL(THREE.MathUtils.clamp(0.62-temp*0.62,0,0.66), 0.2+temp*0.4, 0.5+Math.random()*0.35);
    const b = Math.random()<0.02 ? 2.2 : 0.7;            // a few bright foreground stars
    col[i*3]=c.r*b; col[i*3+1]=c.g*b; col[i*3+2]=c.b*b;
    size[i]=(Math.random()*Math.random()*2.0+0.4)*b;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos,3));
  g.setAttribute('color',    new THREE.BufferAttribute(col,3));
  g.setAttribute('aSize',    new THREE.BufferAttribute(size,1));
  return new THREE.Points(g, makeStarMaterial());
}
scene.add(makeHalo());

// Faint nebular backdrop so space isn't pure black between stars.
scene.background = new THREE.Color(0x02030a);

/* =====================================================================
   3.  Black hole group (tilted so front + lensed back of disk are seen)
   ===================================================================== */
const bh = new THREE.Group();
scene.add(bh);

// ---- 3a. Event horizon: a pure-black sphere with a razor edge -------
const horizonMat = new THREE.MeshBasicMaterial({ color: 0x000000 });
const horizon = new THREE.Mesh(new THREE.SphereGeometry(1, 64, 64), horizonMat);
bh.add(horizon);

// ---- 3b. Photon sphere: faint glowing shell at 1.5 rs ---------------
const photonMat = new THREE.ShaderMaterial({
  uniforms: { uTime:{value:0}, uColor:{value:new THREE.Color(0xffdca8)} },
  vertexShader: `
    varying vec3 vN; varying vec3 vView;
    void main(){
      vN = normalize(normalMatrix*normal);
      vec4 mv = modelViewMatrix*vec4(position,1.0);
      vView = normalize(-mv.xyz);
      gl_Position = projectionMatrix*mv;
    }`,
  fragmentShader: `
    uniform float uTime; uniform vec3 uColor;
    varying vec3 vN; varying vec3 vView;
    void main(){
      float fres = pow(1.0 - abs(dot(normalize(vN), normalize(vView))), 3.5);
      float flick = 0.85 + 0.15*sin(uTime*3.0);
      gl_FragColor = vec4(uColor*fres*flick*1.6, fres);
    }`,
  transparent:true, blending:THREE.AdditiveBlending, depthWrite:false, side:THREE.BackSide,
});
const photonSphere = new THREE.Mesh(new THREE.SphereGeometry(1,64,64), photonMat);
bh.add(photonSphere);

/* ---- 3c. Accretion disk (relativistic shader on a ring) ------------- */
const diskUniforms = {
  uTime:     { value: 0 },
  uRs:       { value: rs },
  uRin:      { value: rISCO },
  uRout:     { value: rDiskOut },
  uDensity:  { value: P.density },
  uSpin:     { value: P.spin },
  uCamPos:   { value: new THREE.Vector3() },
  uDilation: { value: 0 },
};
const diskMat = new THREE.ShaderMaterial({
  uniforms: diskUniforms,
  transparent: true, side: THREE.DoubleSide, depthWrite: false,
  blending: THREE.AdditiveBlending,
  vertexShader: `
    varying vec3 vLocal;   // object-space position (disk lies in XZ plane)
    varying vec3 vWorld;
    varying vec3 vVelWorld; // world-space Keplerian orbital velocity direction
    void main(){
      vLocal = position;
      vec4 w = modelMatrix * vec4(position,1.0);
      vWorld = w.xyz;
      vec3 velLocal = normalize(vec3(-position.z, 0.0, position.x));
      vVelWorld = normalize((modelMatrix * vec4(velLocal,0.0)).xyz);
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0);
    }`,
  fragmentShader: `
    precision highp float;
    varying vec3 vLocal; varying vec3 vWorld; varying vec3 vVelWorld;
    uniform float uTime, uRs, uRin, uRout, uDensity, uSpin, uDilation;
    uniform vec3  uCamPos;

    // --- cheap value-noise fbm for turbulence ---
    float hash(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y); }
    float noise(vec2 p){
      vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
      float a=hash(i), b=hash(i+vec2(1,0)), c=hash(i+vec2(0,1)), d=hash(i+vec2(1,1));
      return mix(mix(a,b,f.x),mix(c,d,f.x),f.y);
    }
    float fbm(vec2 p){ float s=0.0,a=0.5; for(int i=0;i<5;i++){ s+=a*noise(p); p*=2.03; a*=0.5;} return s; }

    // Shakura-Sunyaev-ish temperature -> colour (deep red -> white/blue-white)
    vec3 tempColor(float t){          // t in [0,1], 1 = hottest inner
      vec3 c = vec3(0.85,0.12,0.03);                                   // deep red
      c = mix(c, vec3(1.0,0.45,0.10), smoothstep(0.0,0.35,t));         // orange
      c = mix(c, vec3(1.0,0.85,0.42), smoothstep(0.35,0.62,t));        // yellow
      c = mix(c, vec3(1.0,1.0,0.98),  smoothstep(0.62,0.85,t));        // white-hot
      c = mix(c, vec3(0.72,0.84,1.0), smoothstep(0.85,1.0,t));         // blue-white
      return c;
    }

    void main(){
      float r = length(vLocal.xz);
      if (r < uRin || r > uRout) discard;
      float ang = atan(vLocal.z, vLocal.x);

      // radial fraction & temperature (T ~ r^-3/4)
      float f = (r - uRin) / (uRout - uRin);          // 0 inner .. 1 outer
      float temp = pow(uRin / r, 0.75);                // ~1 at ISCO, small outside
      temp = clamp(temp, 0.0, 1.0);

      // spiral turbulence, advected by rotation (faster inner: v ~ r^-1/2)
      float vk = sqrt(uRs / (2.0*r));                  // beta = v/c for circular orbit
      float rot = uTime * uSpin * (0.6/ max(r*0.15,0.05));
      vec2 np = vec2(ang*3.0 + rot, r*1.4);
      float turb = fbm(np) * 0.65 + fbm(np*2.7 - rot)*0.35;
      float lanes = 0.55 + 0.45*turb;

      // --- Keplerian orbital velocity (computed in vertex shader) ---
      vec3 toCam    = normalize(uCamPos - vWorld);
      float cosT    = dot(vVelWorld, toCam);           // >0 approaching observer

      // --- relativistic Doppler beaming: D = 1/(gamma (1 - beta cosT)) ---
      float beta  = clamp(vk, 0.0, 0.98);
      float gamma = 1.0 / sqrt(1.0 - beta*beta);
      float dopp  = 1.0 / (gamma * (1.0 - beta*cosT));

      // --- gravitational redshift g = sqrt(1 - rs/r) ---
      float grav  = sqrt(max(1.0 - uRs/r, 0.0));

      // combined observed shift; brightness beaming ~ D^3 (clamped for display)
      float shift  = dopp * grav;
      float beam   = pow(clamp(dopp, 0.35, 1.9), 2.6);

      vec3 col = tempColor(temp);
      // hue shift: approaching -> bluer, receding + deep well -> redder
      float ds = clamp((shift-1.0)*1.4, -1.0, 1.0);
      col = mix(col, vec3(0.6,0.75,1.0), max(ds,0.0)*0.7);   // blueshift
      col = mix(col, vec3(1.0,0.28,0.12), max(-ds,0.0)*0.7); // redshift

      // radial brightness profile (bright hot inner, fading outer)
      float radial = pow(1.0 - f, 1.4) + 0.10;
      float edgeIn  = smoothstep(uRin, uRin*1.15, r);        // soft inner cut
      float edgeOut = 1.0 - smoothstep(uRout*0.8, uRout, r); // soft outer fade
      float flicker = 0.9 + 0.1*sin(uTime*6.0 + ang*4.0 + r);

      float alpha = uDensity * lanes * radial * edgeIn * edgeOut * grav;
      vec3  outc  = col * beam * radial * lanes * flicker * 0.55;

      // optional time-dilation tint: material near horizon appears "frozen"/reddened
      if (uDilation > 0.5){
        float dil = 1.0 - grav;                              // 0 far .. 1 at horizon
        outc = mix(outc, outc*vec3(1.2,0.5,0.4), dil*0.8);
      }

      gl_FragColor = vec4(outc, clamp(alpha,0.0,1.0));
    }`,
});
let disk = new THREE.Mesh(new THREE.RingGeometry(rISCO, rDiskOut, 256, 64), diskMat);
disk.rotation.x = -Math.PI/2;                 // put ring in XZ plane
bh.add(disk);

/* ---- 3d. Accretion particle system (Keplerian orbits) --------------- */
let diskParticles;
function buildParticles(count = 9000){
  if (diskParticles){ bh.remove(diskParticles); diskParticles.geometry.dispose(); }
  const pos = new Float32Array(count*3);
  const rad = new Float32Array(count);
  const ang = new Float32Array(count);
  const off = new Float32Array(count);      // vertical scatter
  const sz  = new Float32Array(count);
  for (let i=0;i<count;i++){
    const rr = rISCO + Math.pow(Math.random(),1.6)*(rDiskOut-rISCO);
    const a  = Math.random()*Math.PI*2;
    rad[i]=rr; ang[i]=a;
    off[i]=(Math.random()*2-1)*rs*0.10*(rr/rDiskOut);
    sz[i]=Math.random()*1.8+0.6;
    pos[i*3]=rr*Math.cos(a); pos[i*3+1]=off[i]; pos[i*3+2]=rr*Math.sin(a);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos,3));
  g.setAttribute('aRad', new THREE.BufferAttribute(rad,1));
  g.setAttribute('aAng', new THREE.BufferAttribute(ang,1));
  g.setAttribute('aOff', new THREE.BufferAttribute(off,1));
  g.setAttribute('aSize',new THREE.BufferAttribute(sz,1));
  const m = new THREE.ShaderMaterial({
    uniforms:{ uTime:{value:0}, uSpin:{value:P.spin}, uRs:{value:rs},
               uRin:{value:rISCO}, uRout:{value:rDiskOut},
               uPixelRatio:{value:renderer.getPixelRatio()}, uDensity:{value:P.density} },
    vertexShader:`
      attribute float aRad, aAng, aOff, aSize;
      uniform float uTime, uSpin, uRs, uRin, uRout, uPixelRatio;
      varying vec3 vCol; varying float vA;
      vec3 tc(float t){
        vec3 c=vec3(0.9,0.15,0.03);
        c=mix(c,vec3(1.0,0.5,0.12),smoothstep(0.0,0.4,t));
        c=mix(c,vec3(1.0,0.9,0.5),smoothstep(0.4,0.7,t));
        c=mix(c,vec3(0.8,0.9,1.0),smoothstep(0.7,1.0,t));
        return c;
      }
      void main(){
        float w = uSpin * sqrt(uRs/(2.0*aRad)) * (14.0/aRad);  // omega ~ v/r
        float a = aAng + uTime*w;
        vec3 p = vec3(aRad*cos(a), aOff, aRad*sin(a));
        float t = pow(uRin/aRad, 0.75);
        vCol = tc(clamp(t,0.0,1.0));
        vA = 0.55 + 0.45*pow(1.0-(aRad-uRin)/(uRout-uRin),1.2);
        vec4 mv = modelViewMatrix*vec4(p,1.0);
        gl_Position = projectionMatrix*mv;
        gl_PointSize = aSize*uPixelRatio*(150.0/-mv.z);
      }`,
    fragmentShader:`
      varying vec3 vCol; varying float vA; uniform float uDensity;
      void main(){
        vec2 d=gl_PointCoord-0.5; float r=length(d);
        if(r>0.5) discard;
        float g=pow(smoothstep(0.5,0.0,r),2.0);
        gl_FragColor=vec4(vCol*g*1.1, g*vA*uDensity);
      }`,
    transparent:true, depthWrite:false, blending:THREE.AdditiveBlending,
  });
  diskParticles = new THREE.Points(g,m);
  bh.add(diskParticles);
}
buildParticles();

/* ---- 3e. Relativistic jets (perpendicular to disk plane) ------------ */
const jetUniforms = { uTime:{value:0}, uRs:{value:rs} };
const jetMat = new THREE.ShaderMaterial({
  uniforms: jetUniforms, transparent:true, depthWrite:false,
  blending:THREE.AdditiveBlending, side:THREE.DoubleSide,
  vertexShader:`
    varying vec2 vUv; varying float vY;
    void main(){ vUv=uv; vY=position.y;
      gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
  fragmentShader:`
    uniform float uTime, uRs; varying vec2 vUv; varying float vY;
    float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
    float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.0-2.0*f);
      float a=hash(i),b=hash(i+vec2(1,0)),c=hash(i+vec2(0,1)),d=hash(i+vec2(1,1));
      return mix(mix(a,b,f.x),mix(c,d,f.x),f.y);}
    void main(){
      float edge = 1.0 - abs(vUv.x-0.5)*2.0;      // radial across cone
      float axial = vUv.y;                         // 0 base .. 1 tip
      float flow = noise(vec2(vUv.x*6.0, vUv.y*10.0 - uTime*3.0));
      float core = pow(edge, 2.2);
      float taper = smoothstep(1.0,0.15,axial);    // fade toward tip
      vec3 hot = mix(vec3(0.55,0.72,1.0), vec3(0.9,0.95,1.0), core); // blue-white plasma
      float a = core*taper*(0.5+0.5*flow)*0.6;
      gl_FragColor = vec4(hot*(core*1.3+0.2), a);
    }`,
});
const jets = new THREE.Group();
function buildJets(){
  jets.clear();
  const len = rDiskOut*1.7, rad = rs*0.9;
  for (const dir of [1,-1]){
    const geo = new THREE.CylinderGeometry(rs*0.12, rad, len, 40, 1, true);
    const m = new THREE.Mesh(geo, jetMat);
    m.position.y = dir*(len/2 + rs*0.4);
    if (dir<0) m.rotation.z = Math.PI;
    jets.add(m);
  }
}
buildJets();
bh.add(jets);

/* ---- 3f. Volumetric GAS accretion disk (alternative to particle mode)
   ---------------------------------------------------------------------
   Rendered as a stack of K thin ring "sheets" spanning the disk half-
   thickness. A single ShaderMaterial ray-samples layered 3D fbm noise so
   the gas churns, swirls and spirals inward. Each sheet carries a
   normalised height attribute (aH in [-1,1]) used for the vertical
   optical-depth profile (thick near midplane, wispy at the faces).
   Blackbody colour + relativistic Doppler beaming + gravitational
   redshift + faint magnetic filaments are all evaluated per fragment.  */
const gasUniforms = {
  uTime:     { value: 0 },
  uRs:       { value: rs },
  uRin:      { value: rISCO },
  uRout:     { value: rDiskOut },
  uDensity:  { value: P.density },
  uSpin:     { value: P.spin },
  uCamPos:   { value: new THREE.Vector3() },
  uDilation: { value: 0 },
};
const gasMat = new THREE.ShaderMaterial({
  uniforms: gasUniforms,
  transparent: true, side: THREE.DoubleSide, depthWrite: false,
  blending: THREE.AdditiveBlending,
  vertexShader: `
    attribute float aH;                 // normalised sheet height [-1,1]
    varying vec3 vLocal; varying vec3 vWorld; varying vec3 vVel; varying float vH;
    void main(){
      vLocal = position;                // .y already carries the sheet offset
      vH = aH;
      vec4 w = modelMatrix * vec4(position,1.0);
      vWorld = w.xyz;
      vec3 velLocal = normalize(vec3(-position.z, 0.0, position.x));
      vVel = normalize((modelMatrix * vec4(velLocal,0.0)).xyz);
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0);
    }`,
  fragmentShader: `
    precision highp float;
    varying vec3 vLocal; varying vec3 vWorld; varying vec3 vVel; varying float vH;
    uniform float uTime, uRs, uRin, uRout, uDensity, uSpin, uDilation;
    uniform vec3  uCamPos;

    // ---- 3D value-noise + fbm (with domain warp) for volumetric gas ----
    float hash(vec3 p){ p=fract(p*0.3183099+vec3(0.1,0.2,0.3)); p*=17.0;
      return fract(p.x*p.y*p.z*(p.x+p.y+p.z)); }
    float noise(vec3 x){
      vec3 i=floor(x), f=fract(x); f=f*f*(3.0-2.0*f);
      float n000=hash(i+vec3(0,0,0)), n100=hash(i+vec3(1,0,0));
      float n010=hash(i+vec3(0,1,0)), n110=hash(i+vec3(1,1,0));
      float n001=hash(i+vec3(0,0,1)), n101=hash(i+vec3(1,0,1));
      float n011=hash(i+vec3(0,1,1)), n111=hash(i+vec3(1,1,1));
      return mix(mix(mix(n000,n100,f.x),mix(n010,n110,f.x),f.y),
                 mix(mix(n001,n101,f.x),mix(n011,n111,f.x),f.y), f.z);
    }
    float fbm(vec3 p){ float s=0.0,a=0.5; for(int i=0;i<4;i++){ s+=a*noise(p); p*=2.02; a*=0.5;} return s; }

    // ---- Tanner Helland blackbody approximation: Kelvin -> linear RGB ----
    vec3 blackbody(float K){
      float t = clamp(K, 1000.0, 40000.0) / 100.0;
      float r,g,b;
      if (t<=66.0){ r=1.0; } else { r = clamp(1.292936*pow(t-60.0,-0.1332047),0.0,1.0); }
      if (t<=66.0){ g = clamp(0.3900816*log(t)-0.6318414,0.0,1.0); }
      else        { g = clamp(1.129891*pow(t-60.0,-0.0755148),0.0,1.0); }
      if (t>=66.0){ b=1.0; } else if (t<=19.0){ b=0.0; }
      else        { b = clamp(0.5432068*log(t-10.0)-1.196254,0.0,1.0); }
      return vec3(r,g,b);
    }

    void main(){
      float r = length(vLocal.xz);
      if (r < uRin || r > uRout) discard;
      float ang = atan(vLocal.z, vLocal.x);
      float f   = (r - uRin) / (uRout - uRin);          // 0 inner .. 1 outer

      // orbital speed (beta) and angular rate: inner gas swirls faster
      float beta  = clamp(sqrt(uRs/(2.0*r)), 0.0, 0.96);
      float t     = uTime * uSpin;

      // trailing logarithmic-spiral sampling frame; the -t term advects
      // features inward + around, so the gas visibly spirals toward the hole
      float swirl = ang - log(r/uRin)*3.0 - t*(0.5/(r*0.12+0.35));
      vec3  sp    = vec3(cos(swirl)*r, vH*1.6, sin(swirl)*r) * 0.32;
      sp.x += t*0.15;                                   // slow drift for churn

      // domain-warped fbm -> rich, cloud-like turbulent density (2 taps = LOD-cheap)
      float w2 = fbm(sp*2.1 + vec3(5.2,1.3,8.7));
      float dens = fbm(sp*1.3 + w2*0.9);
      dens = smoothstep(0.25, 0.9, dens);               // carve wisps + voids
      // continuous, optically-thick gas base with the turbulence layered on top
      float body = mix(0.45, 1.0, dens);

      // vertical optical-depth profile: optically thick midplane, wispy faces
      float vprof = exp(-vH*vH*2.6);

      // radial density falloff (denser inner) + soft inner/outer edges
      float radial  = pow(1.0 - f, 1.3) + 0.08;
      float edgeIn  = smoothstep(uRin, uRin*1.12, r);
      float edgeOut = 1.0 - smoothstep(uRout*0.82, uRout, r);

      // ---- temperature -> blackbody colour (T ~ r^-3/4) ----
      float temp = pow(uRin / r, 0.75);                 // 1 at ISCO -> 0 outer
      float Kelvin = mix(2600.0, 13000.0, clamp(temp,0.0,1.0));
      vec3 col = blackbody(Kelvin);

      // ---- relativistic Doppler beaming (approaching side brighter/bluer) ----
      vec3  toCam = normalize(uCamPos - vWorld);
      float cosT  = dot(vVel, toCam);
      float gamma = 1.0/sqrt(1.0 - beta*beta);
      float dopp  = 1.0/(gamma*(1.0 - beta*cosT));
      float grav  = sqrt(max(1.0 - uRs/r, 0.0));        // gravitational redshift
      float shift = dopp * grav;
      float beam  = pow(clamp(dopp, 0.35, 1.9), 2.6);

      float ds = clamp((shift-1.0)*1.4, -1.0, 1.0);
      col = mix(col, vec3(0.6,0.75,1.0), max(ds,0.0)*0.6);    // blueshift
      col = mix(col, vec3(1.0,0.26,0.10), max(-ds,0.0)*0.7);  // redshift

      // ---- faint magnetic-field filaments threading the gas ----
      float fil = sin(swirl*7.0 + w2*5.0 + t*0.5);
      fil = pow(smoothstep(0.82, 1.0, fil), 2.0);
      vec3 mag = vec3(0.55,0.75,1.0) * fil * 0.35;

      float flicker = 0.9 + 0.1*sin(uTime*5.0 + ang*3.0 + r);
      float alpha = uDensity * body * vprof * radial * edgeIn * edgeOut * grav;
      vec3  outc  = col * beam * (radial*0.8 + 0.3) * flicker * body * 1.7
                  + mag * body * 0.5;

      if (uDilation > 0.5){
        float dil = 1.0 - grav;
        outc = mix(outc, outc*vec3(1.2,0.5,0.4), dil*0.8);
      }

      gl_FragColor = vec4(outc, clamp(alpha, 0.0, 1.0));
    }`,
});
let gasDisk = null;
function buildGasDisk(){
  if (gasDisk){ bh.remove(gasDisk); gasDisk.geometry.dispose(); }
  const LAYERS = 4;                       // stacked sheets -> volumetric depth (LOD)
  const halfH  = rs * 0.55;               // disk half-thickness
  const geos = [];
  for (let k=0;k<LAYERS;k++){
    const hn = LAYERS>1 ? (k/(LAYERS-1))*2 - 1 : 0;   // normalised height [-1,1]
    const g = new THREE.RingGeometry(rISCO, rDiskOut, 180, 8);
    g.rotateX(-Math.PI/2);                            // lie in XZ plane
    g.translate(0, hn*halfH, 0);                      // offset this sheet
    const n = g.attributes.position.count;
    const aH = new Float32Array(n).fill(hn);
    g.setAttribute('aH', new THREE.BufferAttribute(aH,1));
    geos.push(g);
  }
  const merged = BufferGeometryUtils.mergeGeometries(geos, false);
  geos.forEach(g=>g.dispose());
  gasDisk = new THREE.Mesh(merged, gasMat);
  gasDisk.visible = P.gas;
  bh.add(gasDisk);
}
buildGasDisk();

// Switch between particle disk (default) and volumetric gas disk at runtime.
function applyDiskMode(){
  const gas = P.gas;
  if (gasDisk) gasDisk.visible = gas;
  disk.visible = !gas;                    // original relativistic shader surface
  if (diskParticles) diskParticles.visible = !gas;
}
applyDiskMode();

/* =====================================================================
   4.  Post-processing: bloom + gravitational-lensing / chromatic pass
   ===================================================================== */
const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));

const bloom = new UnrealBloomPass(
  new THREE.Vector2(window.innerWidth, window.innerHeight), 0.6, 0.5, 0.8);
composer.addPass(bloom);

// Screen-space gravitational lensing + chromatic aberration + lens-flare-ish
// glint. Approximates deflection alpha ~ 2 rs / b around the projected BH.
const lensPass = new ShaderPass({
  uniforms: {
    tDiffuse:   { value: null },
    uBH:        { value: new THREE.Vector2(0.5,0.5) }, // BH centre in screen UV
    uHorizonR:  { value: 0.05 },   // apparent horizon radius (screen units)
    uPhotonR:   { value: 0.075 },  // apparent photon-sphere radius
    uStrength:  { value: 1.0 },    // lensing strength (0 = off)
    uAspect:    { value: window.innerWidth/window.innerHeight },
    uVisible:   { value: 1.0 },    // 0 when BH is behind camera
    uTime:      { value: 0 },
  },
  vertexShader:`
    varying vec2 vUv;
    void main(){ vUv=uv; gl_Position=vec4(position,1.0); }`,
  fragmentShader:`
    precision highp float;
    uniform sampler2D tDiffuse;
    uniform vec2 uBH; uniform float uHorizonR, uPhotonR, uStrength, uAspect, uVisible, uTime;
    varying vec2 vUv;

    void main(){
      // aspect-correct so distances are circular on screen
      vec2 uv = vUv;
      vec2 p  = (uv - uBH) * vec2(uAspect, 1.0);
      float d = length(p);
      vec2 dir = d>1e-5 ? p/d : vec2(0.0);

      if (uVisible < 0.5){ gl_FragColor = texture2D(tDiffuse, uv); return; }

      // gravitational deflection: pull background toward the hole.
      // magnitude ~ rs^2 / b^2 (screen-space analogue of alpha ~ 2rs/b integrated)
      float defl = uStrength * (uHorizonR*uHorizonR) / max(d*d, 1e-4);
      defl = min(defl, 0.35);

      // chromatic aberration: sample R/G/B with slightly different deflection
      vec2 base = uv - dir * defl / vec2(uAspect,1.0);
      float ca = 0.010 * uStrength * smoothstep(uPhotonR*3.0, uHorizonR, d);
      vec2 offR = dir*ca/vec2(uAspect,1.0);
      float cr = texture2D(tDiffuse, base + offR).r;
      float cg = texture2D(tDiffuse, base       ).g;
      float cb = texture2D(tDiffuse, base - offR).b;
      vec3 col = vec3(cr,cg,cb);

      // photon-sphere glow ring (thin bright annulus just outside horizon)
      float ring = smoothstep(uPhotonR*1.10, uPhotonR, d) *
                   smoothstep(uHorizonR*0.98, uPhotonR, d);
      float flick = 0.85 + 0.15*sin(uTime*3.0 + atan(p.y,p.x)*6.0);
      col += vec3(1.0,0.82,0.55) * ring * 1.4 * flick;

      // event horizon: clean black interior with a razor edge
      float inside = smoothstep(uHorizonR, uHorizonR*0.985, d);
      col *= (1.0 - inside);

      gl_FragColor = vec4(col, 1.0);
    }`,
});
lensPass.renderToScreen = true;
composer.addPass(lensPass);

/* =====================================================================
   5.  Test particles (click empty space) — infalling geodesic + tides
   ===================================================================== */
const testParticles = [];
const tpGeo = new THREE.SphereGeometry(1, 12, 12);
const tpMat = new THREE.MeshBasicMaterial({ color: 0x9fd0ff });
const raycaster = new THREE.Raycaster();
const ndc = new THREE.Vector2();
// plane through origin facing the camera, used to place the drop point
const dropPlane = new THREE.Plane(new THREE.Vector3(0,0,1), 0);

function spawnTestParticle(clientX, clientY){
  ndc.x = (clientX/window.innerWidth)*2 - 1;
  ndc.y = -(clientY/window.innerHeight)*2 + 1;
  raycaster.setFromCamera(ndc, camera);
  dropPlane.normal.copy(camera.getWorldDirection(new THREE.Vector3())).negate();
  const hit = new THREE.Vector3();
  if (!raycaster.ray.intersectPlane(dropPlane, hit)) return;
  if (hit.length() < rISCO*1.2) return;              // don't spawn inside disk core

  const mesh = new THREE.Mesh(tpGeo, tpMat.clone());
  mesh.scale.setScalar(rs*0.10);
  mesh.position.copy(hit);
  scene.add(mesh);

  // give it a small tangential kick so it spirals rather than dives straight in
  const radial = hit.clone().normalize();
  const tang = new THREE.Vector3(-radial.z,0,radial.x).normalize();
  const v0 = tang.multiplyScalar(0.35*Math.sqrt(rs/hit.length()));
  testParticles.push({ mesh, pos: hit.clone(), vel: v0, alive: true, trail: [] });
}

function updateTestParticles(dt){
  for (const tp of testParticles){
    if (!tp.alive) continue;
    // sub-step integrate Newtonian-ish gravity with GR-flavoured tweaks
    for (let s=0; s<4; s++){
      const r = tp.pos.length();
      if (r <= rs*1.01){ tp.alive=false; break; }
      // gravitational time dilation slows apparent motion near horizon
      const gfac = Math.sqrt(Math.max(1 - rs/r, 0.0));
      const h = (dt/4) * (0.4 + 0.6*gfac);            // proper-ish time step
      // acceleration a = -GM/r^2 ; GM = rs/2  (c=1). extra 1/(1-rs/r) steepening.
      const acc = -(rs*0.5)/(r*r) / Math.max(gfac*gfac, 0.05);
      const dirv = tp.pos.clone().normalize().multiplyScalar(acc*h);
      tp.vel.add(dirv);
      tp.pos.addScaledVector(tp.vel, h);
    }
    tp.mesh.position.copy(tp.pos);

    // spaghettification: stretch radially, thin tangentially as r shrinks
    const r = tp.pos.length();
    const stretch = THREE.MathUtils.clamp(rISCO/r, 1, 9);
    const radial = tp.pos.clone().normalize();
    tp.mesh.scale.set(rs*0.10/Math.sqrt(stretch), rs*0.10/Math.sqrt(stretch), rs*0.10);
    tp.mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0,0,1), radial);
    tp.mesh.scale.z = rs*0.10*stretch;
    // redshift toward horizon
    tp.mesh.material.color.setRGB(0.6+0.4*(1-1/stretch), 0.8/stretch+0.1, 1.0/stretch);
    tp.mesh.material.opacity = THREE.MathUtils.clamp(r/(rs*1.5)-0.1,0,1);
    tp.mesh.material.transparent = true;

    if (!tp.alive){
      scene.remove(tp.mesh); tp.mesh.material.dispose();
    }
  }
  // reap dead
  for (let i=testParticles.length-1;i>=0;i--) if(!testParticles[i].alive) testParticles.splice(i,1);
}

/* =====================================================================
   6.  Apply mass / geometry changes
   ===================================================================== */
function applyGeometry(){
  rs       = RS_BASE * P.mass;
  rISCO    = 3.0*rs;
  rPhoton  = 1.5*rs;
  rDiskOut = 11.0*rs;

  horizon.scale.setScalar(rs*0.999);          // just inside so lensing edge dominates
  photonSphere.scale.setScalar(rPhoton);

  // rebuild disk ring for new radii
  bh.remove(disk); disk.geometry.dispose();
  disk = new THREE.Mesh(new THREE.RingGeometry(rISCO, rDiskOut, 256, 64), diskMat);
  disk.rotation.x = -Math.PI/2;
  bh.add(disk);

  diskUniforms.uRs.value=rs; diskUniforms.uRin.value=rISCO; diskUniforms.uRout.value=rDiskOut;
  gasUniforms.uRs.value=rs; gasUniforms.uRin.value=rISCO; gasUniforms.uRout.value=rDiskOut;
  jetUniforms.uRs.value=rs;
  buildJets();
  buildParticles();
  buildGasDisk();
  applyDiskMode();          // restore particle/gas visibility after rebuild

  controls.minDistance = 2.2*rs;
  controls.maxDistance = 90*rs;

  // readout
  document.getElementById('rsOut').textContent   = rs.toFixed(2)+' u';
  document.getElementById('iscoOut').textContent = rISCO.toFixed(2)+' u';
  document.getElementById('phOut').textContent   = rPhoton.toFixed(2)+' u';
}
applyGeometry();

// disk tilt: rotate the whole BH group so front & lensed back are visible
function applyTilt(){ bh.rotation.z = THREE.MathUtils.degToRad(P.tiltDeg); }
applyTilt();

/* =====================================================================
   7.  UI wiring
   ===================================================================== */
const $ = id => document.getElementById(id);
function bindSlider(id, key, fmt, after){
  const el=$(id), val=$(id+'Val');
  el.addEventListener('input', ()=>{
    P[key]=parseFloat(el.value);
    if(val) val.innerHTML=fmt(P[key]);
    if(after) after();
  });
  if(val) val.innerHTML=fmt(P[key]);
}
bindSlider('mass','mass', v=>(v).toFixed(2)+' &times;', ()=>applyGeometry());
bindSlider('density','density', v=>v.toFixed(2));
bindSlider('spin','spin', v=>v.toFixed(2)+'&times;');
bindSlider('tilt','tiltDeg', v=>v.toFixed(0)+'&deg;', ()=>applyTilt());
// custom label for mass to feel astrophysical
$('mass').addEventListener('input', ()=>{
  $('massVal').innerHTML = (P.mass*4.3).toFixed(1)+' M&#9737;&times;10&#8310;';
});
$('massVal').innerHTML = (P.mass*4.3).toFixed(1)+' M&#9737;&times;10&#8310;';

function bindToggle(id, key, onChange){
  const el=$(id);
  el.addEventListener('click', ()=>{ P[key]=!P[key]; el.classList.toggle('on',P[key]); if(onChange)onChange(); });
}
bindToggle('btnLens','lensing');
bindToggle('btnJets','jets', ()=>{ jets.visible=P.jets; });
bindToggle('btnBloom','bloom');
bindToggle('btnDilate','dilation', ()=>{
  diskUniforms.uDilation.value = P.dilation?1:0;
  gasUniforms.uDilation.value  = P.dilation?1:0;
});
bindToggle('btnGas','gas', ()=>applyDiskMode());

// collapse panel
const uiPanel=$('ui'), toggleBtn=$('toggleUI');
toggleBtn.addEventListener('click', ()=>{ uiPanel.classList.remove('collapsed'); toggleBtn.classList.remove('show'); });
// double-click empty area toggles panel too
window.addEventListener('keydown', e=>{ if(e.key==='h'||e.key==='H'){
  const c=uiPanel.classList.toggle('collapsed'); toggleBtn.classList.toggle('show',c);} });

// click empty space -> drop a test particle (ignore clicks on the UI)
let downX=0,downY=0,downT=0;
renderer.domElement.addEventListener('pointerdown', e=>{ downX=e.clientX; downY=e.clientY; downT=performance.now(); });
renderer.domElement.addEventListener('pointerup', e=>{
  const moved = Math.hypot(e.clientX-downX, e.clientY-downY);
  const quick = performance.now()-downT < 350;
  if (moved<5 && quick) spawnTestParticle(e.clientX, e.clientY);   // a click, not a drag
});

/* =====================================================================
   8.  Resize handling
   ===================================================================== */
function onResize(){
  const w=window.innerWidth, h=window.innerHeight;
  camera.aspect=w/h; camera.updateProjectionMatrix();
  renderer.setSize(w,h); composer.setSize(w,h);
  bloom.setSize(w,h);
  lensPass.uniforms.uAspect.value = w/h;
}
window.addEventListener('resize', onResize);

/* =====================================================================
   9.  Main loop
   ===================================================================== */
const clock = new THREE.Clock();
const tmp = new THREE.Vector3();
let fpsT=0, fpsN=0, fpsShown=0;

function projectBH(){
  // project BH world origin -> screen UV + compute apparent radii
  tmp.set(0,0,0).project(camera);
  const visible = tmp.z < 1.0;             // in front of camera
  const uvx = tmp.x*0.5+0.5, uvy = tmp.y*0.5+0.5;
  lensPass.uniforms.uBH.value.set(uvx, uvy);
  lensPass.uniforms.uVisible.value = visible ? 1.0 : 0.0;

  // apparent screen radius of horizon: project a point rs away, measure delta
  const camDist = camera.position.length();
  // vertical FOV half-height in world units at BH distance
  const halfH = Math.tan(THREE.MathUtils.degToRad(camera.fov*0.5)) * camDist;
  const horizonUV = (rs / halfH) * 0.5;    // fraction of screen height
  lensPass.uniforms.uHorizonR.value = Math.max(horizonUV, 0.001);
  lensPass.uniforms.uPhotonR.value  = Math.max(horizonUV*1.5, 0.001);
}

function animate(){
  requestAnimationFrame(animate);
  const dt = Math.min(clock.getDelta(), 0.05);
  const t  = clock.elapsedTime;

  controls.update();

  // update time-driven uniforms
  galaxyPoints.material.uniforms.uTime.value = t;
  galaxySpin.rotation.y = t * 0.006;          // slow, majestic galactic rotation
  photonMat.uniforms.uTime.value = t;
  diskUniforms.uTime.value = t;
  diskUniforms.uDensity.value = P.density;
  diskUniforms.uSpin.value = P.spin;
  diskUniforms.uCamPos.value.copy(camera.position);
  jetUniforms.uTime.value = t;
  if (diskParticles){
    diskParticles.material.uniforms.uTime.value = t;
    diskParticles.material.uniforms.uSpin.value = P.spin;
    diskParticles.material.uniforms.uDensity.value = P.density;
  }
  // volumetric gas disk uniforms (only meaningful while in gas mode)
  gasUniforms.uTime.value = t;
  gasUniforms.uDensity.value = P.density;
  gasUniforms.uSpin.value = P.spin;
  gasUniforms.uCamPos.value.copy(camera.position);
  jets.visible = P.jets;

  // lensing pass params
  projectBH();
  const targetStrength = P.lensing ? 1.0 : 0.0;
  lensPass.uniforms.uStrength.value += (targetStrength - lensPass.uniforms.uStrength.value)*0.1;
  lensPass.uniforms.uTime.value = t;

  // bloom on/off
  bloom.enabled = P.bloom;

  updateTestParticles(dt);

  composer.render();

  // fps
  fpsN++; fpsT += dt;
  if (fpsT>=0.5){ fpsShown=Math.round(fpsN/fpsT); fpsN=0; fpsT=0;
    document.getElementById('fpsOut').textContent = fpsShown+' fps'; }
}

// hide loader once first frame is ready
requestAnimationFrame(()=>{
  animate();
  const l=document.getElementById('loader');
  setTimeout(()=>{ l.classList.add('hide'); setTimeout(()=>l.remove(),900); }, 350);
});
</script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    """Serve the embedded single-page app for any GET request."""

    def do_GET(self):  # noqa: N802 (stdlib naming)
        body = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):  # silence per-request logging
        pass


def find_free_port(preferred: int = 8000) -> int:
    """Return the first available TCP port at or after `preferred`."""
    import socket
    for port in range(preferred, preferred + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port found in range.")


def main() -> None:
    port = find_free_port(8000)
    url = f"http://127.0.0.1:{port}/"

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    with Server(("127.0.0.1", port), Handler) as httpd:
        print("=" * 60)
        print("  Gargantua — black hole simulation")
        print(f"  Serving at: {url}")
        print("  Press Ctrl+C to stop.")
        print("=" * 60)
        # open the browser shortly after the server starts accepting
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down. Spacetime restored.")
            httpd.shutdown()


if __name__ == "__main__":
    if sys.version_info < (3, 12):
        print("This simulation targets Python 3.12+. Continuing anyway...", file=sys.stderr)
    main()
