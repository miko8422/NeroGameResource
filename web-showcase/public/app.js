import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OutlineEffect } from 'three/addons/effects/OutlineEffect.js';

// ---------------------------------------------------------------------------
// DOM References
// ---------------------------------------------------------------------------
const el = {
  canvasContainer: document.getElementById('canvasContainer'),
  brandBadge: document.getElementById('brandBadge'),
  brandSub: document.getElementById('brandSub'),
  gameSwitcher: document.getElementById('gameSwitcher'),
  statCharsLabel: document.getElementById('statCharsLabel'),
  rosterPanelTitle: document.getElementById('rosterPanelTitle'),
  statTotalChars: document.getElementById('statTotalChars'),
  statTotalAnims: document.getElementById('statTotalAnims'),
  statRigInfo: document.getElementById('statRigInfo'),
  statFps: document.getElementById('statFps'),
  charCountTag: document.getElementById('charCountTag'),
  charSearch: document.getElementById('charSearch'),
  bodyTypeFilter: document.getElementById('bodyTypeFilter'),
  charList: document.getElementById('charList'),
  animCountTag: document.getElementById('animCountTag'),
  catTabs: document.getElementById('catTabs'),
  animSearch: document.getElementById('animSearch'),
  facialSubFilter: document.getElementById('facialSubFilter'),
  chkLayerFacial: document.getElementById('chkLayerFacial'),
  btnClearFacial: document.getElementById('btnClearFacial'),
  animList: document.getElementById('animList'),
  hudCharId: document.getElementById('hudCharId'),
  hudCharName: document.getElementById('hudCharName'),
  hudClipName: document.getElementById('hudClipName'),
  hudFacialRow: document.getElementById('hudFacialRow'),
  hudFacialName: document.getElementById('hudFacialName'),
  btnClearFacialHud: document.getElementById('btnClearFacialHud'),
  btnShaderCel: document.getElementById('btnShaderCel'),
  btnShaderPbr: document.getElementById('btnShaderPbr'),
  chkOutlines: document.getElementById('chkOutlines'),
  rngOutline: document.getElementById('rngOutline'),
  rngSunAngle: document.getElementById('rngSunAngle'),
  lblSunAngle: document.getElementById('lblSunAngle'),
  chkTurntable: document.getElementById('chkTurntable'),
  chkSkeleton: document.getElementById('chkSkeleton'),
  chkRootLock: document.getElementById('chkRootLock'),
  loadingOverlay: document.getElementById('loadingOverlay'),
  loadingText: document.getElementById('loadingText'),
  btnPlayPause: document.getElementById('btnPlayPause'),
  btnResetPose: document.getElementById('btnResetPose'),
  timelineScrubber: document.getElementById('timelineScrubber'),
  lblCurTime: document.getElementById('lblCurTime'),
  lblDurTime: document.getElementById('lblDurTime'),
  lblFrameInfo: document.getElementById('lblFrameInfo'),
  speedSelect: document.getElementById('speedSelect'),
  chkLoop: document.getElementById('chkLoop'),
  picoXrPill: document.getElementById('picoXrPill'),
  statPicoXr: document.getElementById('statPicoXr'),
  chkXrAutoSync: document.getElementById('chkXrAutoSync'),
  lblXrSyncRole: document.getElementById('lblXrSyncRole'),
  lblXrEndpoint: document.getElementById('lblXrEndpoint'),
  lblXrHeight: document.getElementById('lblXrHeight'),
};

// Detect whether this browser is the Windows/Desktop PC Master vs a VR Headset Browser (e.g. PICO Browser)
const IS_HEADSET_BROWSER =
  /Pico|Oculus|Quest|Android|Mobile VR/i.test(navigator.userAgent) ||
  (!/Windows NT|Macintosh|X11.*Linux/i.test(navigator.userAgent) &&
    window.location.hostname !== 'localhost' &&
    window.location.hostname !== '127.0.0.1');

if (el.chkXrAutoSync) {
  // Default ON for Windows PC Master; default OFF on headset browser so headset web tabs never hijack Windows PC!
  el.chkXrAutoSync.checked = !IS_HEADSET_BROWSER;
}
if (el.lblXrSyncRole) {
  el.lblXrSyncRole.textContent = IS_HEADSET_BROWSER ? 'HMD Override' : 'PC Master';
}

// ---------------------------------------------------------------------------
// Three.js Scene, Renderer, Lights & OutlineEffect Setup
// ---------------------------------------------------------------------------
const scene = new THREE.Scene();

const camera = new THREE.PerspectiveCamera(36, 1, 0.05, 100);
camera.position.set(0.45, 1.15, 2.95);

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.06;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
el.canvasContainer.appendChild(renderer.domElement);

const outlineEffect = new OutlineEffect(renderer, {
  defaultThickness: 0.0018,
  defaultColor: [0.065, 0.052, 0.058],
  defaultAlpha: 0.92,
  defaultKeepAlive: false,
});

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.07;
controls.target.set(0, 0.92, 0);
controls.minDistance = 0.35;
controls.maxDistance = 12.0;

// Studio 3-point anime lighting + hemisphere bounce
const hemiLight = new THREE.HemisphereLight(0xf6f8ff, 0x383d4f, 1.15);
scene.add(hemiLight);

const keyLight = new THREE.DirectionalLight(0xfff9f2, 2.35);
keyLight.castShadow = true;
keyLight.shadow.mapSize.set(2048, 2048);
keyLight.shadow.camera.near = 0.5;
keyLight.shadow.camera.far = 12;
keyLight.shadow.camera.left = -2.2;
keyLight.shadow.camera.right = 2.2;
keyLight.shadow.camera.top = 2.6;
keyLight.shadow.camera.bottom = -0.5;
keyLight.shadow.bias = -0.0005;
scene.add(keyLight);

const fillLight = new THREE.DirectionalLight(0xcfe0ff, 0.65);
fillLight.position.set(-2.5, 1.8, 1.5);
scene.add(fillLight);

const backRimLight = new THREE.DirectionalLight(0xffe9c8, 0.85);
backRimLight.position.set(0, 2.4, -2.8);
scene.add(backRimLight);

function updateSunAzimuth(deg) {
  const rad = (deg * Math.PI) / 180;
  const radius = 3.6;
  keyLight.position.set(Math.sin(rad) * radius, 2.8, Math.cos(rad) * radius);
  el.lblSunAngle.textContent = `${deg}°`;
}
updateSunAzimuth(35);

// Tactical Endfield Floor Platform & Grid
const grid = new THREE.GridHelper(10, 20, 0xf0c43e, 0x262c3a);
grid.material.opacity = 0.38;
grid.material.transparent = true;
scene.add(grid);

const shadowFloor = new THREE.Mesh(
  new THREE.CircleGeometry(3.5, 48),
  new THREE.ShadowMaterial({ opacity: 0.34 })
);
shadowFloor.rotation.x = -Math.PI / 2;
shadowFloor.position.y = 0.001;
shadowFloor.receiveShadow = true;
scene.add(shadowFloor);

// ---------------------------------------------------------------------------
// Custom Endfield Anime Cel Ramp & Material Builder
// ---------------------------------------------------------------------------
function buildAnimeCelGradientMap(isFace = false) {
  // Smooth-edged anime cel step in RGBAFormat for universal WebGL2 compatibility
  const stops = isFace
    ? [196, 196, 200, 212, 232, 246, 255, 255]
    : [158, 158, 162, 178, 214, 242, 255, 255];
  const data = new Uint8Array(stops.length * 4);
  for (let i = 0; i < stops.length; i++) {
    const v = stops[i];
    data[i * 4] = v;
    data[i * 4 + 1] = Math.round(v * (i === 3 || i === 4 ? 0.96 : 1.0)); // subtle warm terminator
    data[i * 4 + 2] = Math.round(v * (i === 3 || i === 4 ? 0.94 : 1.0));
    data[i * 4 + 3] = 255;
  }
  const tex = new THREE.DataTexture(data, stops.length, 1, THREE.RGBAFormat);
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  tex.needsUpdate = true;
  return tex;
}

const CEL_GRAD_SURFACE = buildAnimeCelGradientMap(false);
const CEL_GRAD_FACE = buildAnimeCelGradientMap(true);

function createEndfieldCelMaterial(pbrMat, meshName) {
  const nl = `${pbrMat.name} ${meshName}`.toLowerCase();
  const isCornea = nl.includes('cornea');
  const isLashShadow = nl.includes('lashshadow');
  const isEyeTrans = nl.includes('eyetrans') || nl.includes('irisring');
  const isEyeOverlay = isCornea || isLashShadow || isEyeTrans;
  const isIris = !isEyeOverlay && (nl.includes('iris') || nl.includes('pupil'));
  const isFace = !isIris && !isEyeOverlay && nl.includes('face');
  const skipOutline =
    isIris ||
    isEyeOverlay ||
    nl.includes('eyebrow') ||
    nl.includes('brow') ||
    nl.includes('furcard') ||
    nl.includes('hairt') ||
    nl.includes('glass') ||
    Boolean(pbrMat.transparent);

  if (isEyeOverlay) {
    pbrMat.depthWrite = false;
  }

  const cel = new THREE.MeshToonMaterial({
    name: `${pbrMat.name}_Cel`,
    color: isCornea
      ? new THREE.Color(0.06, 0.08, 0.12)
      : (pbrMat.color ? pbrMat.color.clone() : new THREE.Color(1, 1, 1)),
    map: isCornea ? null : (pbrMat.map || null),
    gradientMap: isFace ? CEL_GRAD_FACE : CEL_GRAD_SURFACE,
    normalMap: (isFace || isIris || isEyeOverlay) ? null : (pbrMat.normalMap || null),
    normalScale: pbrMat.normalScale ? pbrMat.normalScale.clone().multiplyScalar(0.75) : new THREE.Vector2(0.75, 0.75),
    alphaMap: pbrMat.alphaMap || null,
    alphaTest: pbrMat.alphaTest || 0,
    transparent: isEyeOverlay ? true : (pbrMat.transparent || false),
    opacity: isCornea ? 0.15 : (pbrMat.opacity ?? 1.0),
    depthWrite: isEyeOverlay ? false : pbrMat.depthWrite,
    side: pbrMat.side,
    emissive: isIris
      ? new THREE.Color(0.28, 0.30, 0.35)
      : (isCornea ? new THREE.Color(1.0, 1.0, 1.0) : (pbrMat.emissive ? pbrMat.emissive.clone() : new THREE.Color(0, 0, 0))),
    emissiveMap: isIris ? (pbrMat.map || null) : (pbrMat.emissiveMap || null),
    emissiveIntensity: isIris ? 1.0 : (isCornea ? 1.45 : (pbrMat.emissiveIntensity ?? 1.0)),
  });

  // Inject stylized anime Fresnel rim highlight on grazing view angles
  const rimGain = (isIris || isEyeOverlay) ? 0.0 : (isFace ? 0.10 : 0.24);
  cel.onBeforeCompile = (shader) => {
    shader.uniforms.uRimStrength = { value: rimGain };
    shader.fragmentShader = `uniform float uRimStrength;\n` + shader.fragmentShader.replace(
      '#include <dithering_fragment>',
      `
      if (uRimStrength > 0.001) {
        float fres = 1.0 - clamp(dot(normalize(vNormal), normalize(vViewPosition)), 0.0, 1.0);
        float rim = smoothstep(0.64, 0.86, fres) * uRimStrength;
        gl_FragColor.rgb += vec3(0.94, 0.96, 1.0) * rim * clamp(gl_FragColor.rgb + 0.2, 0.0, 1.0);
      }
      #include <dithering_fragment>
      `
    );
  };

  const baseThick = Number(el.rngOutline.value) || 0.0018;
  const outlineParams = {
    thickness: isFace ? baseThick * 0.45 : baseThick,
    color: [0.065, 0.052, 0.058],
    alpha: 0.92,
    visible: !skipOutline,
    isFace,
    skipOutline,
  };
  cel.userData.outlineParameters = { ...outlineParams };
  pbrMat.userData.outlineParameters = { ...outlineParams };
  return cel;
}

// ---------------------------------------------------------------------------
// Application State
// ---------------------------------------------------------------------------
const gltfLoader = new GLTFLoader();
const utf8Decoder = new TextDecoder('utf-8');

const initialGameParam = new URLSearchParams(window.location.search).get('game');

const state = {
  activeGame: initialGameParam === 'silver-palace' ? 'silver-palace' : 'endfield',
  characters: [],
  activeChar: null,
  clips: [],
  activeCategory: 'ALL',
  activeFacialSubcategory: 'ALL',
  activeClipName: null,
  activeClipRawBuffer: null,
  activeFacialClipName: null,
  activeFacialRawBuffer: null,
  shaderMode: 'cel', // 'cel' | 'pbr'
  modelRoot: null,
  headNode: null,
  skeletonHelper: null,
  mixer: null,
  activeAction: null,
  activeFacialAction: null,
  activeFacialUuids: new Set(),
  activeDuration: 0,
  activeSampleRate: 30,
  isPlaying: true,
  isScrubbing: false,
  charHeight: 1.66,
  xrHeightCm: 35,
  lastRemoteRevision: -1,
  lastServerBootId: null,
  applyingRemoteSync: false,
  animCtx: null, // { frames, adapters, restPose, meshesByLeaf, clipCache }
  loadToken: 0,
};

let xrSyncTimer = null;
function pushXrSync(isScrub = false, retrigger = false, explicitHeightChange = false) {
  if (!el.chkXrAutoSync?.checked || state.applyingRemoteSync || !state.activeChar) return;
  if (xrSyncTimer) {
    clearTimeout(xrSyncTimer);
    xrSyncTimer = null;
  }
  const curTime = retrigger
    ? 0
    : (state.activeAction ? (state.activeAction.time % Math.max(0.0001, state.activeDuration)) : 0);
  const payload = {
    clientRole: IS_HEADSET_BROWSER ? 'headset-browser' : 'windows-pc',
    allowHeadsetOverride: IS_HEADSET_BROWSER && Boolean(el.chkXrAutoSync?.checked),
    game: state.activeGame,
    charId: state.activeChar.charId,
    charName: state.activeChar.cnName
      ? `${state.activeChar.displayName} (${state.activeChar.cnName})`
      : state.activeChar.displayName,
    bodyClip: state.activeClipName,
    facialClip: state.activeFacialClipName,
    shaderMode: state.shaderMode,
    lockRootXZ: Boolean(el.chkRootLock.checked),
    isPlaying: state.isPlaying,
    loop: Boolean(el.chkLoop.checked),
    speed: Number(el.speedSelect.value) || 1.0,
    currentTime: curTime,
    duration: state.activeDuration || 1.0,
    isScrub,
    retrigger,
    turntable: Boolean(el.chkTurntable.checked),
    xrHeightCm: state.xrHeightCm,
    explicitHeightChange,
  };
  fetch('/api/xr/sync', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
    .then((r) => (r.ok ? r.json() : null))
    .then((xr) => {
      if (xr) updateXrHeaderBadge(xr);
    })
    .catch(() => {});
}

function scheduleXrScrubSync() {
  if (!el.chkXrAutoSync?.checked || state.applyingRemoteSync) return;
  if (xrSyncTimer) return;
  xrSyncTimer = setTimeout(() => {
    xrSyncTimer = null;
    pushXrSync(true);
  }, 45);
}

function updateXrHeaderBadge(xr) {
  if (!xr) return;
  if (typeof xr.remoteRevision === 'number' && state.lastRemoteRevision < 0) {
    state.lastRemoteRevision = xr.remoteRevision;
  }
  const connected = Boolean(xr.picoConnected);
  if (el.picoXrPill) el.picoXrPill.classList.toggle('connected', connected);
  if (el.statPicoXr) el.statPicoXr.textContent = connected ? 'LIVE' : 'READY';
  if (el.lblXrEndpoint && Array.isArray(xr.lanUrls) && xr.lanUrls.length > 0) {
    el.lblXrEndpoint.textContent = `LAN: ${xr.lanUrls[0].replace('http://', '')}`;
  }
  if (typeof xr.xrHeightCm === 'number' && xr.xrHeightCm !== state.xrHeightCm) {
    state.xrHeightCm = xr.xrHeightCm;
    if (el.lblXrHeight) el.lblXrHeight.textContent = `${xr.xrHeightCm} cm`;
    document.querySelectorAll('[data-xrsize]').forEach((b) => {
      b.classList.toggle('active', Number(b.dataset.xrsize) === xr.xrHeightCm);
    });
  }
}

async function pollXrStatusAndRemoteCommands() {
  try {
    const isActivePcTab =
      !IS_HEADSET_BROWSER &&
      Boolean(el.chkXrAutoSync?.checked) &&
      !document.hidden &&
      document.hasFocus();
    const res = await fetch(isActivePcTab ? '/api/xr/state?client=pc-master' : '/api/xr/state?client=web');
    if (!res.ok) return;
    const xr = await res.json();
    const bootChanged = Boolean(
      state.lastServerBootId && xr.serverBootId && xr.serverBootId !== state.lastServerBootId
    );
    if (xr.serverBootId) {
      state.lastServerBootId = xr.serverBootId;
    }
    if (bootChanged) {
      state.lastRemoteRevision = typeof xr.remoteRevision === 'number' ? xr.remoteRevision : 0;
    }
    const prevRem = state.lastRemoteRevision;
    updateXrHeaderBadge(xr);

    // Apply remote commands triggered directly inside the PICO Shared-Space HUD
    if (!bootChanged && prevRem >= 0 && typeof xr.remoteRevision === 'number' && xr.remoteRevision > prevRem) {
      state.lastRemoteRevision = xr.remoteRevision;
      state.applyingRemoteSync = true;
      try {
        if (xr.game && xr.game !== state.activeGame) {
          await loadGameArchive(xr.game);
        }
        if (xr.charId && state.activeChar?.charId !== xr.charId) {
          const targetC = state.characters.find((c) => c.charId === xr.charId);
          if (targetC) await selectCharacter(targetC);
        }
        if (xr.bodyClip && xr.bodyClip !== state.activeClipName) {
          await playAnimationClip(xr.bodyClip);
        }
        if (typeof xr.isPlaying === 'boolean' && xr.isPlaying !== state.isPlaying) {
          state.isPlaying = xr.isPlaying;
          if (state.activeAction) state.activeAction.paused = !state.isPlaying;
          if (state.activeFacialAction) state.activeFacialAction.paused = !state.isPlaying;
          el.btnPlayPause.textContent = state.isPlaying ? '❚❚' : '▶';
        }
        if (typeof xr.turntable === 'boolean') {
          el.chkTurntable.checked = xr.turntable;
        }
      } finally {
        state.applyingRemoteSync = false;
      }
      return;
    }

    // Only re-push automatically if server.mjs restarted while this visible tab is active
    // (prevents background/unfocused browser tabs from ever fighting the active Windows PC tab!)
    if (
      bootChanged &&
      !IS_HEADSET_BROWSER &&
      !document.hidden &&
      el.chkXrAutoSync?.checked &&
      state.activeChar &&
      !state.applyingRemoteSync
    ) {
      pushXrSync(false, true);
    }
  } catch {
    // ignore transient poll errors
  }
}
setInterval(pollXrStatusAndRemoteCommands, 1000);

function setLoading(visible, msg = '') {
  if (msg) el.loadingText.textContent = msg;
  el.loadingOverlay.classList.toggle('hidden', !visible);
}

// ---------------------------------------------------------------------------
// Character & Rig Loading + Exact EFA2 <-> GLB Basis Conjugation
// ---------------------------------------------------------------------------
function isMatrixNearlyIdentity(m, eps = 1e-4) {
  const e = m.elements;
  return (
    Math.abs(e[0] - 1) < eps && Math.abs(e[5] - 1) < eps && Math.abs(e[10] - 1) < eps && Math.abs(e[15] - 1) < eps &&
    Math.abs(e[1]) < eps && Math.abs(e[2]) < eps && Math.abs(e[4]) < eps && Math.abs(e[6]) < eps &&
    Math.abs(e[8]) < eps && Math.abs(e[9]) < eps && Math.abs(e[12]) < eps && Math.abs(e[13]) < eps && Math.abs(e[14]) < eps
  );
}

function buildRigAnimationContext(modelRoot, frames) {
  modelRoot.position.set(0, 0, 0);
  modelRoot.quaternion.identity();
  modelRoot.scale.set(1, 1, 1);
  modelRoot.updateMatrixWorld(true);

  const nodesByName = new Map();
  const restPose = [];
  const meshesByLeaf = new Map();

  modelRoot.traverse((obj) => {
    const existing = nodesByName.get(obj.name);
    if (!existing || (obj.isBone && !existing.isBone)) {
      nodesByName.set(obj.name, obj);
    }
    restPose.push({
      obj,
      pos: obj.position.clone(),
      quat: obj.quaternion.clone(),
      scl: obj.scale.clone(),
    });
    if (obj.isMesh && obj.morphTargetDictionary) {
      for (const key of [obj.name, obj.parent?.name]) {
        if (!key) continue;
        if (!meshesByLeaf.has(key)) meshesByLeaf.set(key, []);
        const arr = meshesByLeaf.get(key);
        if (!arr.includes(obj)) arr.push(obj);
      }
    }
  });

  const wEfa = new Array(frames.length);
  for (let i = 0; i < frames.length; i++) {
    const f = frames[i];
    const q = new THREE.Quaternion(f.lr[0], f.lr[1], f.lr[2], f.lr[3]).normalize();
    const mLoc = new THREE.Matrix4().compose(
      new THREE.Vector3(f.lp[0], f.lp[1], f.lp[2]),
      q,
      new THREE.Vector3(f.ls[0], f.ls[1], f.ls[2])
    );
    wEfa[i] = f.parentIdx < 0 ? mLoc : new THREE.Matrix4().multiplyMatrices(wEfa[f.parentIdx], mLoc);
  }

  const adapters = new Array(frames.length).fill(null);
  for (let i = 0; i < frames.length; i++) {
    const f = frames[i];
    const node = nodesByName.get(f.name);
    if (!node) continue;

    const wParentGlbInv = node.parent
      ? new THREE.Matrix4().copy(node.parent.matrixWorld).invert()
      : new THREE.Matrix4();
    const wEfaParent = f.parentIdx >= 0 ? wEfa[f.parentIdx] : new THREE.Matrix4();

    // L_mat = W_glb(node.parent)^{-1} * W_efa(parent), R_mat = W_efa(i)^{-1} * W_glb(node)
    const L = new THREE.Matrix4().multiplyMatrices(wParentGlbInv, wEfaParent);
    const R = new THREE.Matrix4().copy(wEfa[i]).invert().multiply(node.matrixWorld);
    const directPass = isMatrixNearlyIdentity(L) && isMatrixNearlyIdentity(R);

    adapters[i] = {
      name: f.name,
      uuid: node.uuid,
      isRootMotionBone: f.name.toLowerCase() === 'root',
      L,
      R,
      directPass,
      lp: f.lp,
      lr: f.lr,
      ls: f.ls,
    };
  }

  return {
    frames,
    adapters,
    restPose,
    meshesByLeaf,
    clipCache: new Map(),
  };
}

function resetRigToBindPose() {
  if (!state.animCtx) return;
  for (const item of state.animCtx.restPose) {
    item.obj.position.copy(item.pos);
    item.obj.quaternion.copy(item.quat);
    item.obj.scale.copy(item.scl);
    if (item.obj.isMesh && item.obj.morphTargetInfluences) {
      item.obj.morphTargetInfluences.fill(0);
    }
  }
}

function makeUniformTimes(K, t0, dt) {
  const safeT0 = Number.isFinite(t0) ? Math.max(0, t0) : 0;
  const safeDt = Number.isFinite(dt) && dt > 0 ? dt : 0;
  const times = new Float32Array(K);
  for (let k = 0; k < K; k++) {
    const raw = safeT0 + k * safeDt;
    times[k] = k > 0 && raw <= times[k - 1] ? times[k - 1] + 1e-4 : raw;
  }
  return times;
}

function sampleUniformVec3AtTime(vals, count, t0, dt, fallbackArr, t, outVec) {
  if (!vals || count <= 0) {
    outVec.set(fallbackArr[0], fallbackArr[1], fallbackArr[2]);
    return outVec;
  }
  if (count === 1 || dt <= 1e-7 || t <= t0) {
    outVec.set(vals[0], vals[1], vals[2]);
    return outVec;
  }
  const endT = t0 + (count - 1) * dt;
  if (t >= endT) {
    const b = (count - 1) * 3;
    outVec.set(vals[b], vals[b + 1], vals[b + 2]);
    return outVec;
  }
  const f = (t - t0) / dt;
  const i0 = Math.max(0, Math.min(count - 2, Math.floor(f)));
  const a = Math.max(0, Math.min(1, f - i0));
  const b0 = i0 * 3;
  const b1 = b0 + 3;
  outVec.set(
    vals[b0] * (1 - a) + vals[b1] * a,
    vals[b0 + 1] * (1 - a) + vals[b1 + 1] * a,
    vals[b0 + 2] * (1 - a) + vals[b1 + 2] * a
  );
  return outVec;
}

const _slerpQ1 = new THREE.Quaternion();
function sampleUniformQuatAtTime(vals, count, t0, dt, fallbackArr, t, outQuat) {
  if (!vals || count <= 0) {
    outQuat.set(fallbackArr[0], fallbackArr[1], fallbackArr[2], fallbackArr[3]).normalize();
    return outQuat;
  }
  if (count === 1 || dt <= 1e-7 || t <= t0) {
    outQuat.set(vals[0], vals[1], vals[2], vals[3]).normalize();
    return outQuat;
  }
  const endT = t0 + (count - 1) * dt;
  if (t >= endT) {
    const b = (count - 1) * 4;
    outQuat.set(vals[b], vals[b + 1], vals[b + 2], vals[b + 3]).normalize();
    return outQuat;
  }
  const f = (t - t0) / dt;
  const i0 = Math.max(0, Math.min(count - 2, Math.floor(f)));
  const a = Math.max(0, Math.min(1, f - i0));
  const b0 = i0 * 4;
  const b1 = b0 + 4;
  outQuat.set(vals[b0], vals[b0 + 1], vals[b0 + 2], vals[b0 + 3]);
  _slerpQ1.set(vals[b1], vals[b1 + 1], vals[b1 + 2], vals[b1 + 3]);
  if (outQuat.dot(_slerpQ1) < 0) {
    _slerpQ1.set(-_slerpQ1.x, -_slerpQ1.y, -_slerpQ1.z, -_slerpQ1.w);
  }
  outQuat.slerp(_slerpQ1, a).normalize();
  return outQuat;
}

function buildThreeClipFromEfc1(clipName, ab, animCtx, lockRootXZ) {
  const cacheKey = `${clipName}|lock:${lockRootXZ ? 1 : 0}`;
  if (animCtx.clipCache.has(cacheKey)) {
    return animCtx.clipCache.get(cacheKey);
  }

  const dv = new DataView(ab);
  const u8 = new Uint8Array(ab);
  if (String.fromCharCode(u8[0], u8[1], u8[2], u8[3]) !== 'EFC1') {
    throw new Error('Unexpected clip binary header');
  }

  const sampleRate = dv.getFloat32(4, true);
  const duration = dv.getFloat32(8, true);
  const btCnt = dv.getUint32(12, true);
  const mtCnt = dv.getUint32(16, true);
  let pos = 20;

  const tracks = [];
  const tmpV = new THREE.Vector3();
  const tmpQ = new THREE.Quaternion();
  const tmpS = new THREE.Vector3();
  const tmpM = new THREE.Matrix4();
  const tmpOut = new THREE.Matrix4();

  for (let b = 0; b < btCnt; b++) {
    const fidx = dv.getInt32(pos, true); pos += 4;

    const pk = dv.getUint32(pos, true);
    const t0_p = dv.getFloat32(pos + 4, true);
    const dt_p = dv.getFloat32(pos + 8, true);
    pos += 12;
    const pv = pk > 0 ? new Float32Array(ab, pos, pk * 3) : null;
    pos += pk * 12;

    const rk = dv.getUint32(pos, true);
    const t0_r = dv.getFloat32(pos + 4, true);
    const dt_r = dv.getFloat32(pos + 8, true);
    pos += 12;
    const rv = rk > 0 ? new Float32Array(ab, pos, rk * 4) : null;
    pos += rk * 16;

    const sk = dv.getUint32(pos, true);
    const t0_s = dv.getFloat32(pos + 4, true);
    const dt_s = dv.getFloat32(pos + 8, true);
    pos += 12;
    const sv = sk > 0 ? new Float32Array(ab, pos, sk * 3) : null;
    pos += sk * 12;

    const ad = animCtx.adapters[fidx];
    if (!ad) continue;

    if (ad.directPass) {
      if (pk > 0) {
        let posVals = pv;
        if (lockRootXZ && ad.isRootMotionBone) {
          posVals = new Float32Array(pv);
          for (let k = 0; k < pk; k++) {
            posVals[k * 3] = 0;
            posVals[k * 3 + 2] = 0;
          }
        }
        tracks.push(new THREE.VectorKeyframeTrack(`${ad.uuid}.position`, makeUniformTimes(pk, t0_p, dt_p), posVals));
      }
      if (rk > 0) {
        tracks.push(new THREE.QuaternionKeyframeTrack(`${ad.uuid}.quaternion`, makeUniformTimes(rk, t0_r, dt_r), rv));
      }
      if (sk > 0) {
        tracks.push(new THREE.VectorKeyframeTrack(`${ad.uuid}.scale`, makeUniformTimes(sk, t0_s, dt_s), sv));
      }
    } else {
      // Full 4x4 basis conjugation fallback: M_glb = L * M_efa * R
      const maxCount = Math.max(pk, rk, sk);
      if (maxCount === 0) continue;
      let endTime = 0;
      if (pk > 1 && dt_p > 0) endTime = Math.max(endTime, Math.max(0, t0_p) + (pk - 1) * dt_p);
      if (rk > 1 && dt_r > 0) endTime = Math.max(endTime, Math.max(0, t0_r) + (rk - 1) * dt_r);
      if (sk > 1 && dt_s > 0) endTime = Math.max(endTime, Math.max(0, t0_s) + (sk - 1) * dt_s);

      const fps = Math.max(30, Math.min(60, sampleRate || 30));
      const K = endTime > 1e-5 ? Math.max(2, Math.round(endTime * fps) + 1) : 1;
      const dt = K > 1 ? endTime / (K - 1) : 0;
      const times = makeUniformTimes(K, 0, dt);
      const outP = new Float32Array(K * 3);
      const outR = new Float32Array(K * 4);
      const outS = new Float32Array(K * 3);

      for (let k = 0; k < K; k++) {
        const t = times[k];
        sampleUniformVec3AtTime(pv, pk, t0_p, dt_p, ad.lp, t, tmpV);
        sampleUniformQuatAtTime(rv, rk, t0_r, dt_r, ad.lr, t, tmpQ);
        sampleUniformVec3AtTime(sv, sk, t0_s, dt_s, ad.ls, t, tmpS);

        tmpM.compose(tmpV, tmpQ, tmpS);
        tmpOut.multiplyMatrices(ad.L, tmpM).multiply(ad.R);
        tmpOut.decompose(tmpV, tmpQ, tmpS);
        tmpQ.normalize();

        if (lockRootXZ && ad.isRootMotionBone) {
          tmpV.x = 0;
          tmpV.z = 0;
        }
        outP[k * 3] = tmpV.x; outP[k * 3 + 1] = tmpV.y; outP[k * 3 + 2] = tmpV.z;
        if (k > 0) {
          const prevDot = outR[(k - 1) * 4] * tmpQ.x + outR[(k - 1) * 4 + 1] * tmpQ.y + outR[(k - 1) * 4 + 2] * tmpQ.z + outR[(k - 1) * 4 + 3] * tmpQ.w;
          if (prevDot < 0) tmpQ.set(-tmpQ.x, -tmpQ.y, -tmpQ.z, -tmpQ.w);
        }
        outR[k * 4] = tmpQ.x; outR[k * 4 + 1] = tmpQ.y; outR[k * 4 + 2] = tmpQ.z; outR[k * 4 + 3] = tmpQ.w;
        outS[k * 3] = tmpS.x; outS[k * 3 + 1] = tmpS.y; outS[k * 3 + 2] = tmpS.z;
      }

      tracks.push(new THREE.VectorKeyframeTrack(`${ad.uuid}.position`, times, outP));
      tracks.push(new THREE.QuaternionKeyframeTrack(`${ad.uuid}.quaternion`, times, outR));
      tracks.push(new THREE.VectorKeyframeTrack(`${ad.uuid}.scale`, times, outS));
    }
  }

  for (let m = 0; m < mtCnt; m++) {
    const leafLen = dv.getUint32(pos, true); pos += 4;
    const leafName = utf8Decoder.decode(u8.subarray(pos, pos + leafLen));
    pos += (leafLen + 3) & ~3;

    const chLen = dv.getUint32(pos, true); pos += 4;
    const chName = utf8Decoder.decode(u8.subarray(pos, pos + chLen));
    pos += (chLen + 3) & ~3;

    const mk = dv.getUint32(pos, true);
    const t0_m = dv.getFloat32(pos + 4, true);
    const dt_m = dv.getFloat32(pos + 8, true);
    pos += 12;
    const mw = mk > 0 ? new Float32Array(ab, pos, mk) : null;
    pos += mk * 4;

    if (mk === 0) continue;
    let meshes = animCtx.meshesByLeaf.get(leafName);
    if (!meshes) {
      for (const arr of animCtx.meshesByLeaf.values()) {
        if (arr.some((m) => m.morphTargetDictionary?.[chName] !== undefined)) {
          meshes = arr;
          break;
        }
      }
    }
    if (!meshes) continue;
    const times = makeUniformTimes(mk, t0_m, dt_m);
    for (const mesh of meshes) {
      const idx = mesh.morphTargetDictionary?.[chName];
      if (idx !== undefined) {
        tracks.push(new THREE.NumberKeyframeTrack(`${mesh.uuid}.morphTargetInfluences[${idx}]`, times, mw));
      }
    }
  }

  const clip = new THREE.AnimationClip(clipName, duration > 0.001 ? duration : 0.1, tracks);
  const entry = { clip, sampleRate: sampleRate || 30, duration: Math.max(0.1, clip.duration) };
  animCtx.clipCache.set(cacheKey, entry);
  return entry;
}

function applyShaderModeToCurrentModel() {
  if (!state.modelRoot) return;
  const useCel = state.shaderMode === 'cel';
  const baseThick = Number(el.rngOutline.value) || 0.0018;

  state.modelRoot.traverse((obj) => {
    if (!obj.isMesh || !obj.userData.pbrMaterial) return;
    const activeMat = useCel ? obj.userData.celMaterial : obj.userData.pbrMaterial;
    if (activeMat.userData?.outlineParameters) {
      const op = activeMat.userData.outlineParameters;
      op.thickness = op.isFace ? baseThick * 0.45 : baseThick;
      op.visible = el.chkOutlines.checked && !op.skipOutline;
    }
    obj.material = activeMat;
  });

  el.btnShaderCel.classList.toggle('active', useCel);
  el.btnShaderPbr.classList.toggle('active', !useCel);
}

function resetFacialOnlyToBindPose() {
  if (!state.animCtx) return;
  const uuids = state.activeFacialUuids;
  for (const item of state.animCtx.restPose) {
    if (uuids.size === 0 || uuids.has(item.obj.uuid)) {
      if (uuids.has(item.obj.uuid)) {
        item.obj.position.copy(item.pos);
        item.obj.quaternion.copy(item.quat);
        item.obj.scale.copy(item.scl);
      }
    }
    if (item.obj.isMesh && item.obj.morphTargetInfluences) {
      item.obj.morphTargetInfluences.fill(0);
    }
  }
}

function updateFacialHud() {
  const hasFace = Boolean(state.activeFacialClipName);
  el.hudFacialRow.classList.toggle('hidden', !hasFace);
  el.btnClearFacial.classList.toggle('hidden', !hasFace);
  if (hasFace) {
    el.hudFacialName.textContent = `Face: ${state.activeFacialClipName}`;
  }
}

function clearFacialOverlay() {
  if (state.activeFacialAction) {
    state.activeFacialAction.stop();
    state.activeFacialAction = null;
  }
  resetFacialOnlyToBindPose();
  state.activeFacialUuids.clear();
  state.activeFacialClipName = null;
  state.activeFacialRawBuffer = null;
  updateFacialHud();
  renderAnimationList();
  pushXrSync(false, true);
}

function applyCameraPreset(preset) {
  const h = state.charHeight || 1.66;
  if (preset === 'face') {
    let headY = h * 0.84;
    if (state.headNode) {
      const wp = new THREE.Vector3();
      state.headNode.getWorldPosition(wp);
      if (wp.y > 0.3) headY = wp.y + 0.065;
    }
    controls.target.set(0, headY, 0);
    camera.position.set(0.08, headY + 0.02, Math.max(0.55, h * 0.42));
  } else if (preset === 'action') {
    controls.target.set(0, h * 0.54, 0);
    camera.position.set(1.15, h * 0.72, h * 2.25);
  } else {
    controls.target.set(0, h * 0.53, 0);
    camera.position.set(0.42, h * 0.64, h * 1.68);
  }
  controls.update();
  document.querySelectorAll('[data-cam]').forEach((b) => {
    b.classList.toggle('active', b.dataset.cam === preset);
  });
}

async function selectCharacter(charEntry) {
  const token = ++state.loadToken;
  state.activeChar = charEntry;
  renderCharacterList();

  el.hudCharId.textContent = charEntry.charId;
  el.hudCharName.textContent = charEntry.cnName ? `${charEntry.displayName} (${charEntry.cnName})` : charEntry.displayName;
  el.hudClipName.textContent = 'Loading 3D model & motion bank...';
  setLoading(true, `Loading ${charEntry.displayName} (${charEntry.charId})...`);

  try {
    const gameQuery = `?game=${encodeURIComponent(state.activeGame)}`;
    const [gltf, animData] = await Promise.all([
      gltfLoader.loadAsync(`/api/characters/${encodeURIComponent(charEntry.charId)}/model.glb${gameQuery}`),
      fetch(`/api/characters/${encodeURIComponent(charEntry.charId)}/animations${gameQuery}`).then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      }),
    ]);

    if (token !== state.loadToken) return;

    // Dispose previous character model cleanly
    if (state.mixer) {
      state.mixer.stopAllAction();
      state.mixer = null;
    }
    if (state.skeletonHelper) {
      scene.remove(state.skeletonHelper);
      state.skeletonHelper.dispose?.();
      state.skeletonHelper = null;
    }
    if (state.modelRoot) {
      scene.remove(state.modelRoot);
      state.modelRoot.traverse((o) => {
        if (o.isMesh) {
          o.geometry?.dispose();
          for (const m of [o.userData.pbrMaterial, o.userData.celMaterial]) {
            if (!m) continue;
            for (const k of ['map', 'normalMap', 'emissiveMap', 'alphaMap', 'aoMap', 'roughnessMap', 'metalnessMap']) {
              m[k]?.dispose?.();
            }
            m.dispose?.();
          }
        }
      });
      state.modelRoot = null;
    }

    const modelRoot = gltf.scene;

    // Prepare dual PBR & Endfield Anime Cel materials + UV1 fur-card alpha masks
    let vertCount = 0;
    let meshCount = 0;
    modelRoot.traverse((obj) => {
      if (!obj.isMesh) return;
      meshCount++;
      vertCount += obj.geometry?.attributes?.position?.count || 0;
      obj.castShadow = true;
      obj.receiveShadow = true;
      obj.frustumCulled = false; // prevent skinned limbs from culling during wide combat jumps

      const srcMat = obj.material;
      if (srcMat.userData?.endfield_uv2_alpha_in_ao && srcMat.aoMap) {
        srcMat.alphaMap = srcMat.aoMap;
        srcMat.alphaMap.channel = 1; // UV1 fur-strand mask
        srcMat.aoMap = null;
        srcMat.alphaTest = 0.45;
        srcMat.side = THREE.DoubleSide;
        srcMat.needsUpdate = true;
      }

      obj.userData.pbrMaterial = srcMat;
      obj.userData.celMaterial = createEndfieldCelMaterial(srcMat, obj.name);
    });

    state.animCtx = buildRigAnimationContext(modelRoot, animData.frames);
    state.modelRoot = modelRoot;
    state.headNode = null;
    modelRoot.traverse((o) => {
      if (!state.headNode && (o.name === 'Bip001_Head' || o.name === 'Head' || o.name === 'head')) {
        state.headNode = o;
      }
    });
    scene.add(modelRoot);

    // Measure upright character height for smart camera framing
    const bbox = new THREE.Box3().setFromObject(modelRoot);
    const size = new THREE.Vector3();
    bbox.getSize(size);
    state.charHeight = Math.max(0.8, Math.min(2.6, size.y || 1.66));

    state.skeletonHelper = new THREE.SkeletonHelper(modelRoot);
    state.skeletonHelper.visible = el.chkSkeleton.checked;
    scene.add(state.skeletonHelper);

    applyShaderModeToCurrentModel();
    const activeCamBtn = document.querySelector('[data-cam].active');
    applyCameraPreset(activeCamBtn ? activeCamBtn.dataset.cam : 'full');

    state.mixer = new THREE.AnimationMixer(modelRoot);
    state.clips = animData.clips;
    state.activeAction = null;
    state.activeFacialAction = null;
    state.activeFacialUuids.clear();
    state.activeClipName = null;
    state.activeClipRawBuffer = null;
    state.activeFacialClipName = null;
    state.activeFacialRawBuffer = null;
    updateFacialHud();

    const boneCount = charEntry.stats?.bones || animData.frameCount;
    el.statRigInfo.textContent = `${(vertCount / 1000).toFixed(1)}k V · ${boneCount} B · ${meshCount} M`;
    renderAnimationList();

    // Auto-play default idle animation (supports both Endfield & Silver Palace naming)
    const defaultIdle =
      state.clips.find((c) => !c.isFacial && c.name.toLowerCase().endsWith('_idle_loop') && !c.name.toLowerCase().includes('_girl_') && !c.name.toLowerCase().includes('_boy_')) ||
      state.clips.find((c) => !c.isFacial && c.name.toLowerCase().includes('standidle')) ||
      state.clips.find((c) => !c.isFacial && (c.name.toLowerCase().includes('idle_loop') || c.name.toLowerCase().includes('idle01'))) ||
      state.clips.find((c) => !c.isFacial && c.name.toLowerCase().includes('idle')) ||
      state.clips[0];

    setLoading(false);
    if (defaultIdle) {
      await playAnimationClip(defaultIdle.name);
    }
  } catch (err) {
    console.error('[LoadCharacterError]', err);
    el.hudClipName.textContent = `Error: ${err.message}`;
    setLoading(false);
  }
}

async function playAnimationClip(clipName) {
  if (!state.activeChar || !state.mixer || !state.animCtx) return;
  const clipMeta = state.clips.find((c) => c.name === clipName);
  const isFacial = Boolean(clipMeta?.isFacial || clipMeta?.category === 'facial' || clipName.startsWith('Facial_'));
  const layerMode = isFacial && el.chkLayerFacial.checked && Boolean(state.activeAction);

  if (layerMode) {
    state.activeFacialClipName = clipName;
    updateFacialHud();
    renderAnimationList();
  } else {
    state.activeClipName = clipName;
    if (!isFacial && !el.chkLayerFacial.checked) {
      state.activeFacialClipName = null;
      updateFacialHud();
    }
    renderAnimationList();
    el.hudClipName.textContent = `Loading ${clipName}...`;
  }

  try {
    const gameQuery = `?game=${encodeURIComponent(state.activeGame)}`;
    const res = await fetch(
      `/api/characters/${encodeURIComponent(state.activeChar.charId)}/animations/${encodeURIComponent(clipName)}${gameQuery}`
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const ab = await res.arrayBuffer();

    if (layerMode) {
      if (state.activeFacialClipName !== clipName) return;
      state.activeFacialRawBuffer = ab;
      activateFacialLayerClip(clipName, ab);
    } else {
      if (state.activeClipName !== clipName) return;
      state.activeClipRawBuffer = ab;
      activateDecodedClip(clipName, ab, isFacial);
    }
  } catch (err) {
    console.error('[PlayClipError]', err);
    el.hudClipName.textContent = `Clip Error: ${err.message}`;
  }
}

function collectTrackTargetUuids(threeClip) {
  const s = new Set();
  for (const tr of threeClip.tracks) {
    const dot = tr.name.indexOf('.');
    if (dot > 0) s.add(tr.name.slice(0, dot));
  }
  return s;
}

function activateFacialLayerClip(clipName, ab) {
  const { clip } = buildThreeClipFromEfc1(clipName, ab, state.animCtx, false);

  if (state.activeFacialAction) {
    state.activeFacialAction.stop();
    state.activeFacialAction = null;
  }
  resetFacialOnlyToBindPose();
  state.activeFacialUuids = collectTrackTargetUuids(clip);

  const fAction = state.mixer.clipAction(clip);
  fAction.setLoop(el.chkLoop.checked ? THREE.LoopRepeat : THREE.LoopOnce, Infinity);
  fAction.clampWhenFinished = !el.chkLoop.checked;
  fAction.timeScale = Number(el.speedSelect.value) || 1.0;
  fAction.reset().play();
  fAction.paused = !state.isPlaying;

  state.activeFacialAction = fAction;
  updateFacialHud();
  renderAnimationList();
  pushXrSync(false, true);
}

function activateDecodedClip(clipName, ab, isStandaloneFacial = false) {
  const { clip, sampleRate, duration } = buildThreeClipFromEfc1(
    clipName,
    ab,
    state.animCtx,
    el.chkRootLock.checked
  );

  const keepFacialBuf = (!isStandaloneFacial && el.chkLayerFacial.checked && state.activeFacialClipName && state.activeFacialRawBuffer)
    ? { name: state.activeFacialClipName, ab: state.activeFacialRawBuffer }
    : null;

  state.mixer.stopAllAction();
  state.activeFacialAction = null;
  state.activeFacialUuids.clear();
  resetRigToBindPose();

  const action = state.mixer.clipAction(clip);
  action.setLoop(el.chkLoop.checked ? THREE.LoopRepeat : THREE.LoopOnce, Infinity);
  action.clampWhenFinished = !el.chkLoop.checked;
  action.timeScale = Number(el.speedSelect.value) || 1.0;
  action.reset().play();
  action.paused = !state.isPlaying;

  state.activeAction = action;
  state.activeDuration = Math.max(0.001, duration);
  state.activeSampleRate = sampleRate || 30;
  el.hudClipName.textContent = clipName;
  el.lblDurTime.textContent = `${duration.toFixed(2)}s`;
  el.btnPlayPause.textContent = state.isPlaying ? '❚❚' : '▶';

  if (isStandaloneFacial) {
    state.activeFacialClipName = null;
    state.activeFacialRawBuffer = null;
    updateFacialHud();
  } else if (keepFacialBuf) {
    activateFacialLayerClip(keepFacialBuf.name, keepFacialBuf.ab);
    renderAnimationList();
    return;
  } else {
    updateFacialHud();
  }
  renderAnimationList();
  pushXrSync(false, true);
}

// ---------------------------------------------------------------------------
// UI Rendering & Filtering
// ---------------------------------------------------------------------------
function renderCharacterList() {
  const q = el.charSearch.value.trim().toLowerCase();
  const bt = el.bodyTypeFilter.value;

  const filtered = state.characters.filter((c) => {
    if (bt !== 'ALL' && c.bodyType !== bt) return false;
    if (!q) return true;
    return (
      c.displayName.toLowerCase().includes(q) ||
      (c.cnName && c.cnName.toLowerCase().includes(q)) ||
      c.charId.toLowerCase().includes(q)
    );
  });

  el.charCountTag.textContent = `${filtered.length} / ${state.characters.length}`;
  el.charList.innerHTML = '';

  for (const c of filtered) {
    const div = document.createElement('div');
    div.className = `char-item${state.activeChar?.charId === c.charId ? ' active' : ''}`;
    div.dataset.charId = c.charId;
    const animCnt = c.stats?.animations ?? '--';
    const vertK = c.stats?.vertices ? `${(c.stats.vertices / 1000).toFixed(1)}k V` : '';
    div.innerHTML = `
      <div class="char-row-top">
        <div>
          <span class="char-name">${c.displayName}</span>
          ${c.cnName ? `<span class="char-cn">${c.cnName}</span>` : ''}
        </div>
        ${c.bodyType ? `<span class="char-body-badge">${c.bodyType}</span>` : ''}
      </div>
      <div class="char-row-sub">
        <span>${c.charId}</span>
        <span>${vertK ? `${vertK} · ` : ''}${animCnt} clips</span>
      </div>
    `;
    div.addEventListener('click', () => {
      if (state.activeChar?.charId !== c.charId) {
        selectCharacter(c);
      }
    });
    el.charList.appendChild(div);
  }
}

function renderAnimationList() {
  const q = el.animSearch.value.trim().toLowerCase();
  const cat = state.activeCategory;
  const fSub = state.activeFacialSubcategory;

  el.facialSubFilter.classList.toggle('hidden', cat !== 'facial');

  const filtered = state.clips.filter((c) => {
    if (cat !== 'ALL' && c.category !== cat) return false;
    if (cat === 'facial' && fSub !== 'ALL' && c.subcategory !== fSub) return false;
    if (!q) return true;
    return c.name.toLowerCase().includes(q);
  });

  el.animCountTag.textContent = `${filtered.length} / ${state.clips.length}`;
  el.animList.innerHTML = '';

  const frag = document.createDocumentFragment();
  for (const c of filtered) {
    const div = document.createElement('div');
    const isPrimary = state.activeClipName === c.name;
    const isFacialActive = state.activeFacialClipName === c.name;
    div.className = `anim-item${isPrimary ? ' active' : ''}${isFacialActive ? ' active-facial' : ''}`;
    div.dataset.clipName = c.name;
    const pillLabel = (c.category === 'facial' && c.subcategory) ? `facial · ${c.subcategory}` : c.category;
    div.innerHTML = `
      <div class="anim-title">${c.name}</div>
      <div class="anim-meta">
        <span class="cat-pill cat-${c.category}">${pillLabel}</span>
        <span>${c.duration.toFixed(2)}s · ${c.numFrames}f · ${c.sampleRate}fps</span>
      </div>
    `;
    div.addEventListener('click', () => playAnimationClip(c.name));
    frag.appendChild(div);
  }
  el.animList.appendChild(frag);
}

// ---------------------------------------------------------------------------
// Event Listeners
// ---------------------------------------------------------------------------
el.charSearch.addEventListener('input', renderCharacterList);
el.bodyTypeFilter.addEventListener('change', renderCharacterList);
el.animSearch.addEventListener('input', renderAnimationList);
el.facialSubFilter.addEventListener('change', () => {
  state.activeFacialSubcategory = el.facialSubFilter.value;
  renderAnimationList();
});
el.btnClearFacial.addEventListener('click', clearFacialOverlay);
el.btnClearFacialHud.addEventListener('click', clearFacialOverlay);

el.catTabs.addEventListener('click', (e) => {
  const btn = e.target.closest('.cat-tab');
  if (!btn) return;
  state.activeCategory = btn.dataset.cat;
  el.catTabs.querySelectorAll('.cat-tab').forEach((b) => b.classList.toggle('active', b === btn));
  renderAnimationList();
});

el.btnShaderCel.addEventListener('click', () => {
  state.shaderMode = 'cel';
  applyShaderModeToCurrentModel();
  pushXrSync(false);
});

el.btnShaderPbr.addEventListener('click', () => {
  state.shaderMode = 'pbr';
  applyShaderModeToCurrentModel();
  pushXrSync(false);
});

el.chkOutlines.addEventListener('change', applyShaderModeToCurrentModel);
el.rngOutline.addEventListener('input', applyShaderModeToCurrentModel);
el.rngSunAngle.addEventListener('input', () => updateSunAzimuth(Number(el.rngSunAngle.value)));

document.querySelectorAll('[data-cam]').forEach((btn) => {
  btn.addEventListener('click', () => applyCameraPreset(btn.dataset.cam));
});

el.chkTurntable.addEventListener('change', () => pushXrSync(false));

  document.querySelectorAll('[data-xrsize]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const cm = Number(btn.dataset.xrsize) || 35;
    state.xrHeightCm = cm;
    if (el.lblXrHeight) el.lblXrHeight.textContent = `${cm} cm`;
    document.querySelectorAll('[data-xrsize]').forEach((b) => b.classList.toggle('active', b === btn));
    pushXrSync(false, false, true);
  });
});

if (el.chkXrAutoSync) {
  el.chkXrAutoSync.addEventListener('change', () => {
    if (el.chkXrAutoSync.checked) pushXrSync(false);
  });
}

el.chkSkeleton.addEventListener('change', () => {
  if (state.skeletonHelper) state.skeletonHelper.visible = el.chkSkeleton.checked;
});

el.chkRootLock.addEventListener('change', () => {
  if (state.activeClipName && state.activeClipRawBuffer) {
    activateDecodedClip(state.activeClipName, state.activeClipRawBuffer);
  }
});

el.btnPlayPause.addEventListener('click', () => {
  state.isPlaying = !state.isPlaying;
  if (state.activeAction) state.activeAction.paused = !state.isPlaying;
  if (state.activeFacialAction) state.activeFacialAction.paused = !state.isPlaying;
  el.btnPlayPause.textContent = state.isPlaying ? '❚❚' : '▶';
  pushXrSync(false);
});

el.btnResetPose.addEventListener('click', () => {
  if (state.mixer) state.mixer.stopAllAction();
  state.activeAction = null;
  state.activeFacialAction = null;
  state.activeFacialUuids.clear();
  state.activeClipName = null;
  state.activeFacialClipName = null;
  state.activeFacialRawBuffer = null;
  resetRigToBindPose();
  updateFacialHud();
  renderAnimationList();
  el.hudClipName.textContent = 'Bind Rest Pose (T-Pose)';
  el.lblCurTime.textContent = '0.00s';
  el.lblDurTime.textContent = '0.00s';
  el.lblFrameInfo.textContent = '(Rest Pose)';
  pushXrSync(false, true);
});

el.speedSelect.addEventListener('change', () => {
  const sp = Number(el.speedSelect.value) || 1.0;
  if (state.activeAction) state.activeAction.timeScale = sp;
  if (state.activeFacialAction) state.activeFacialAction.timeScale = sp;
  pushXrSync(false);
});

el.chkLoop.addEventListener('change', () => {
  for (const act of [state.activeAction, state.activeFacialAction]) {
    if (!act) continue;
    act.setLoop(el.chkLoop.checked ? THREE.LoopRepeat : THREE.LoopOnce, Infinity);
    act.clampWhenFinished = !el.chkLoop.checked;
  }
  pushXrSync(false);
});

el.timelineScrubber.addEventListener('input', () => {
  if (!state.activeAction) return;
  state.isScrubbing = true;
  const t = Number(el.timelineScrubber.value) * state.activeDuration;
  state.activeAction.paused = false;
  if (state.activeFacialAction) state.activeFacialAction.paused = false;
  state.mixer.setTime(0);
  state.activeAction.time = t;
  if (state.activeFacialAction) {
    const fDur = Math.max(0.001, state.activeFacialAction.getClip().duration);
    state.activeFacialAction.time = t % fDur;
  }
  state.mixer.update(0);
  state.activeAction.paused = !state.isPlaying;
  if (state.activeFacialAction) state.activeFacialAction.paused = !state.isPlaying;
  scheduleXrScrubSync();
});

el.timelineScrubber.addEventListener('change', () => {
  state.isScrubbing = false;
  pushXrSync(true);
});

window.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
  if (e.code === 'Space') {
    e.preventDefault();
    el.btnPlayPause.click();
  }
});

function handleResize() {
  const w = el.canvasContainer.clientWidth || 800;
  const h = el.canvasContainer.clientHeight || 600;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
}
window.addEventListener('resize', handleResize);
new ResizeObserver(handleResize).observe(el.canvasContainer);

// ---------------------------------------------------------------------------
// Main Render Loop
// ---------------------------------------------------------------------------
const clock = new THREE.Clock();
let fpsFrames = 0;
let fpsAccum = 0;

function animate() {
  requestAnimationFrame(animate);
  const dt = Math.min(clock.getDelta(), 0.1);

  fpsFrames++;
  fpsAccum += dt;
  if (fpsAccum >= 0.5) {
    el.statFps.textContent = String(Math.round(fpsFrames / fpsAccum));
    fpsFrames = 0;
    fpsAccum = 0;
  }

  if (el.chkTurntable.checked && state.modelRoot) {
    state.modelRoot.rotation.y += dt * 0.65;
  }

  if (state.mixer && state.activeAction && !state.isScrubbing) {
    state.mixer.update(dt);
    const cur = state.activeAction.time % Math.max(0.0001, state.activeDuration);
    el.timelineScrubber.value = String(cur / state.activeDuration);
    el.lblCurTime.textContent = `${cur.toFixed(2)}s`;
    const totF = Math.max(1, Math.round(state.activeDuration * state.activeSampleRate));
    const curF = Math.min(totF, Math.round(cur * state.activeSampleRate));
    el.lblFrameInfo.textContent = `(Frame ${curF} / ${totF})`;
  }

  controls.update();
  if (el.chkOutlines.checked) {
    outlineEffect.render(scene, camera);
  } else {
    renderer.render(scene, camera);
  }
}

// ---------------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------------
async function loadGameArchive(gameId) {
  state.activeGame = gameId;
  if (el.gameSwitcher) {
    el.gameSwitcher.querySelectorAll('.game-switch-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.game === gameId);
    });
  }

  el.charSearch.value = '';
  el.animSearch.value = '';
  state.activeCategory = 'ALL';
  state.activeFacialSubcategory = 'ALL';
  el.facialSubFilter.value = 'ALL';
  el.catTabs.querySelectorAll('.cat-tab').forEach((b) => {
    b.classList.toggle('active', b.dataset.cat === 'ALL');
  });

  setLoading(true, `Loading ${gameId === 'silver-palace' ? 'Silver Palace' : 'Arknights: Endfield'} archive...`);

  try {
    const res = await fetch(`/api/characters?game=${encodeURIComponent(gameId)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const manifest = await res.json();
    state.characters = manifest.characters || [];

    const cfg = manifest.gameConfig || {};
    if (el.brandBadge) el.brandBadge.textContent = cfg.shortBadge || (gameId === 'silver-palace' ? 'SILVER PALACE ARCHIVE' : 'ENDFIELD ARCHIVE');
    if (el.brandSub) el.brandSub.textContent = cfg.subtitle || '';
    if (el.statCharsLabel) el.statCharsLabel.textContent = cfg.unitLabel || 'CHARACTERS';
    if (el.rosterPanelTitle) el.rosterPanelTitle.textContent = cfg.rosterTitle || 'CHARACTER ROSTER';
    el.charSearch.placeholder = gameId === 'silver-palace' ? 'Search hero name or ID...' : 'Search operator name or ID...';

    el.statTotalChars.textContent = String(state.characters.length);
    const totalAnims = manifest.totalAnimations || state.characters.reduce((acc, c) => acc + (c.stats?.animations || 0), 0);
    el.statTotalAnims.textContent = totalAnims.toLocaleString();

    el.bodyTypeFilter.innerHTML = '<option value="ALL">All Body Types</option>';
    const bodyTypes = [...new Set(state.characters.map((c) => c.bodyType).filter(Boolean))].sort();
    for (const bt of bodyTypes) {
      const opt = document.createElement('option');
      opt.value = bt;
      opt.textContent = bt;
      el.bodyTypeFilter.appendChild(opt);
    }

    renderCharacterList();

    const wantId = cfg.defaultCharId || (gameId === 'silver-palace' ? 'sp_1001_munin' : 'chr_0004_pelica');
    const defaultChar = state.characters.find((c) => c.charId === wantId) || state.characters[0];
    if (defaultChar) {
      await selectCharacter(defaultChar);
    } else {
      setLoading(false);
    }
  } catch (err) {
    console.error('[LoadGameError]', err);
    setLoading(true, `Failed to load game archive: ${err.message}`);
  }
}

if (el.gameSwitcher) {
  el.gameSwitcher.addEventListener('click', (e) => {
    const btn = e.target.closest('.game-switch-btn');
    if (!btn || btn.dataset.game === state.activeGame) return;
    loadGameArchive(btn.dataset.game);
  });
}

async function init() {
  handleResize();
  animate();
  await loadGameArchive(state.activeGame);
}

init();
