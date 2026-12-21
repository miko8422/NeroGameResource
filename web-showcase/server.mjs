import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import zlib from 'node:zlib';
import { buildSyncedPicoBundle } from './xr-glb-builder.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PORT = Number(process.env.PORT || 3000);
const PUBLIC_DIR = path.join(__dirname, 'public');
const THREE_DIR = path.join(__dirname, 'node_modules', 'three');
const PICO_APK_PATH = path.resolve(
  __dirname,
  '..',
  'pico-spatial-showcase',
  'app',
  'build',
  'outputs',
  'apk',
  'debug',
  'app-debug.apk'
);

const GAMES = {
  endfield: {
    id: 'endfield',
    title: 'Arknights: Endfield',
    shortBadge: 'ENDFIELD ARCHIVE',
    subtitle: 'Playable Operator 3D Models, Anime Cel Shader & Avatar Motion Bank',
    unitLabel: 'OPERATORS',
    rosterTitle: 'OPERATOR ROSTER',
    defaultCharId: 'chr_0004_pelica',
    modelsRoot: path.resolve(__dirname, '..', 'arknights-endfield-resources', 'models'),
  },
  'silver-palace': {
    id: 'silver-palace',
    title: 'Silver Palace',
    shortBadge: 'SILVER PALACE ARCHIVE',
    subtitle: 'UE5.4 Playable Hero 3D Models, NPR-PBR Anime Shader & Motion Bank',
    unitLabel: 'HEROES',
    rosterTitle: 'HERO ROSTER',
    defaultCharId: 'sp_1001_munin',
    modelsRoot: path.resolve(__dirname, '..', 'silver-palace-resources', 'models'),
  },
};

function resolveGameConfig(gameParam, charIdHint = '') {
  if (gameParam && GAMES[gameParam]) return GAMES[gameParam];
  if (charIdHint && charIdHint.startsWith('sp_')) return GAMES['silver-palace'];
  return GAMES.endfield;
}

// Precomputed 65,536-entry IEEE-754 float16 -> float32 lookup table
const F16_TO_F32 = new Float32Array(65536);
{
  const buf = new ArrayBuffer(4);
  const u32 = new Uint32Array(buf);
  const f32 = new Float32Array(buf);
  for (let h = 0; h < 65536; h++) {
    const s = (h & 0x8000) << 16;
    const e = (h >> 10) & 0x1f;
    const m = h & 0x03ff;
    if (e === 0) {
      if (m === 0) {
        u32[0] = s;
      } else {
        let mm = m;
        let ee = -14;
        while ((mm & 0x0400) === 0) {
          mm <<= 1;
          ee--;
        }
        mm &= 0x03ff;
        u32[0] = s | ((ee + 127) << 23) | (mm << 13);
      }
    } else if (e === 31) {
      u32[0] = s | 0x7f800000 | (m << 13);
    } else {
      u32[0] = s | ((e - 15 + 127) << 23) | (m << 13);
    }
    F16_TO_F32[h] = f32[0];
  }
}

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
  '.glb': 'model/gltf-binary',
};

function loadCharactersList(gameCfg) {
  const manifestPath = path.join(gameCfg.modelsRoot, 'characters_manifest.json');
  if (fs.existsSync(manifestPath)) {
    const parsed = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    return { ...parsed, gameId: gameCfg.id, gameConfig: { ...gameCfg, modelsRoot: undefined } };
  }
  const dirs = fs.existsSync(gameCfg.modelsRoot)
    ? fs.readdirSync(gameCfg.modelsRoot, { withFileTypes: true }).filter((d) => d.isDirectory())
    : [];
  const characters = [];
  for (const d of dirs) {
    const folder = d.name;
    const idxFp = path.join(gameCfg.modelsRoot, folder, 'animations_index.json');
    if (!fs.existsSync(idxFp)) continue;
    const idxData = JSON.parse(fs.readFileSync(idxFp, 'utf8'));
    const cid = idxData.charId;
    const glbFp = path.join(gameCfg.modelsRoot, folder, `${cid}.glb`);
    if (!fs.existsSync(glbFp)) continue;
    const displayName = idxData.displayName || folder.slice(cid.length + 1).replace(/_/g, ' ');
    characters.push({
      charId: cid,
      displayName,
      cnName: idxData.cnName || '',
      bodyType: '',
      folder,
      files: { glb: `${cid}.glb`, animations: 'animations.efanim.gz', materials: 'materials.json' },
      stats: { animations: idxData.clipCount },
    });
  }
  return {
    gameId: gameCfg.id,
    game: gameCfg.title,
    gameConfig: { ...gameCfg, modelsRoot: undefined },
    characterCount: characters.length,
    characters,
  };
}

function classifyClipCategory(cname, isFacialArchive = false) {
  if (isFacialArchive || cname.startsWith('Facial_')) return 'facial';
  const nl = cname.toLowerCase();
  if (nl.includes('_battle_') || nl.includes('_c_a_') || nl.includes('atk') || nl.includes('attack') || nl.includes('skill') || nl.includes('ult') || nl.includes('hit') || nl.includes('die') || nl.includes('dodge')) return 'battle';
  if (nl.includes('_ui_') || nl.includes('gacha') || nl.includes('overview') || nl.includes('charinfo') || nl.includes('team') || nl.includes('raceshow') || nl.includes('potential') || nl.includes('weapon')) return 'ui';
  if (nl.includes('interact') || nl.includes('plot') || nl.includes('campfire') || nl.includes('sit') || nl.includes('chair') || nl.includes('ladder') || nl.includes('zipline') || nl.includes('collect') || nl.includes('mine')) return 'interact';
  return '3c';
}

function classifyFacialSubcategory(cname) {
  if (cname.startsWith('Facial_Emotion_')) return 'emotion';
  if (cname.startsWith('Facial_Pose_')) return 'phoneme';
  if (cname.startsWith('Facial_Battle_')) return 'battle';
  if (cname.startsWith('Facial_Ear_')) return 'ear';
  if (cname.startsWith('Facial_Story_')) return 'story';
  return 'blink_speak';
}

function parseSingleEfa2File(gzPath, isFacialArchive = false) {
  const rawBuf = zlib.gunzipSync(fs.readFileSync(gzPath));
  if (rawBuf.subarray(0, 4).toString('ascii') !== 'EFA2') {
    throw new Error(`Invalid EFA2 header in ${gzPath}`);
  }

  const dv = new DataView(rawBuf.buffer, rawBuf.byteOffset, rawBuf.byteLength);
  const fcount = dv.getUint32(8, true);
  let pos = 12;

  const frames = new Array(fcount);
  for (let i = 0; i < fcount; i++) {
    const nl = dv.getInt32(pos, true); pos += 4;
    const name = rawBuf.subarray(pos, pos + nl).toString('utf8'); pos += nl;
    const pl = dv.getInt32(pos, true); pos += 4;
    const fpath = rawBuf.subarray(pos, pos + pl).toString('utf8'); pos += pl;
    const parentIdx = dv.getInt32(pos, true); pos += 4;
    const lp = [dv.getFloat32(pos, true), dv.getFloat32(pos + 4, true), dv.getFloat32(pos + 8, true)]; pos += 12;
    const lr = [dv.getFloat32(pos, true), dv.getFloat32(pos + 4, true), dv.getFloat32(pos + 8, true), dv.getFloat32(pos + 12, true)]; pos += 16;
    const ls = [dv.getFloat32(pos, true), dv.getFloat32(pos + 4, true), dv.getFloat32(pos + 8, true)]; pos += 12;
    frames[i] = { name, path: fpath, parentIdx, lp, lr, ls };
  }

  const ccount = dv.getUint32(pos, true); pos += 4;
  const clips = [];
  const clipEntries = [];

  for (let c = 0; c < ccount; c++) {
    const cl = dv.getInt32(pos, true); pos += 4;
    const cname = rawBuf.subarray(pos, pos + cl).toString('utf8'); pos += cl;
    const bodyOffset = pos;

    const sampleRate = dv.getFloat32(pos, true);
    const btCnt = dv.getUint32(pos + 4, true);
    const mtCnt = dv.getUint32(pos + 8, true);
    pos += 12;

    let maxTime = 0;
    let maxFrames = 0;

    for (let b = 0; b < btCnt; b++) {
      pos += 4;
      const pk = dv.getUint32(pos, true);
      const t0_p = dv.getFloat32(pos + 4, true);
      const dt_p = dv.getFloat32(pos + 8, true);
      pos += 12;
      if (pk === 1) pos += 12;
      else if (pk > 1) pos += 16 + (pk - 1) * 6;
      if (pk > 0) maxTime = Math.max(maxTime, t0_p + (pk - 1) * dt_p);
      if (pk > maxFrames) maxFrames = pk;

      const rk = dv.getUint32(pos, true);
      const t0_r = dv.getFloat32(pos + 4, true);
      const dt_r = dv.getFloat32(pos + 8, true);
      pos += 12 + rk * 8;
      if (rk > 0) maxTime = Math.max(maxTime, t0_r + (rk - 1) * dt_r);
      if (rk > maxFrames) maxFrames = rk;

      const sk = dv.getUint32(pos, true);
      const t0_s = dv.getFloat32(pos + 4, true);
      const dt_s = dv.getFloat32(pos + 8, true);
      pos += 12 + sk * 6;
      if (sk > 0) maxTime = Math.max(maxTime, t0_s + (sk - 1) * dt_s);
      if (sk > maxFrames) maxFrames = sk;
    }

    for (let m = 0; m < mtCnt; m++) {
      const ml1 = dv.getInt32(pos, true); pos += 4 + ml1;
      const ml2 = dv.getInt32(pos, true); pos += 4 + ml2;
      const mk = dv.getUint32(pos, true);
      const t0_m = dv.getFloat32(pos + 4, true);
      const dt_m = dv.getFloat32(pos + 8, true);
      pos += 12 + mk * 2;
      if (mk > 0) maxTime = Math.max(maxTime, t0_m + (mk - 1) * dt_m);
      if (mk > maxFrames) maxFrames = mk;
    }

    const cat = classifyClipCategory(cname, isFacialArchive);
    const isFacial = cat === 'facial';
    const meta = {
      name: cname,
      category: cat,
      subcategory: isFacial ? classifyFacialSubcategory(cname) : cat,
      isFacial,
      sampleRate: Math.round(sampleRate * 100) / 100,
      duration: Math.round(maxTime * 10000) / 10000,
      numFrames: maxFrames,
      boneTracks: btCnt,
      morphTracks: mtCnt,
    };
    clips.push(meta);
    clipEntries.push({ name: cname, offset: bodyOffset, duration: meta.duration, rawBuf, dv });
  }

  return { frames, clips, clipEntries };
}

// LRU Cache of parsed EFA2 character animation archives (max 4 characters in memory)
const EFA2_CACHE = new Map();
const MAX_CACHE_ENTRIES = 4;

function getParsedEfa2(gameCfg, charEntry) {
  const cacheKey = `${gameCfg.id}:${charEntry.charId}`;
  if (EFA2_CACHE.has(cacheKey)) {
    const val = EFA2_CACHE.get(cacheKey);
    EFA2_CACHE.delete(cacheKey);
    EFA2_CACHE.set(cacheKey, val);
    return val;
  }

  const gzPath = path.join(gameCfg.modelsRoot, charEntry.folder, 'animations.efanim.gz');
  if (!fs.existsSync(gzPath)) {
    throw new Error(`Animation archive not found: ${gzPath}`);
  }

  const bodyParsed = parseSingleEfa2File(gzPath, false);
  // Also preserve more specific categories from animations_index.json if available
  const bodyIdxFp = path.join(gameCfg.modelsRoot, charEntry.folder, 'animations_index.json');
  const idxCatMap = new Map();
  if (fs.existsSync(bodyIdxFp)) {
    try {
      const idxJson = JSON.parse(fs.readFileSync(bodyIdxFp, 'utf8'));
      for (const c of idxJson.clips || []) {
        if (c.name && c.category) idxCatMap.set(c.name, c.category);
      }
    } catch { /* ignore */ }
  }

  const clips = bodyParsed.clips.map((c) => {
    const overrideCat = idxCatMap.get(c.name);
    return overrideCat ? { ...c, category: overrideCat, subcategory: overrideCat } : c;
  });

  const clipOffsets = new Map();
  for (const ce of bodyParsed.clipEntries) {
    clipOffsets.set(ce.name, ce);
  }

  const facialGzPath = path.join(gameCfg.modelsRoot, charEntry.folder, 'facial_animations.efanim.gz');
  if (fs.existsSync(facialGzPath)) {
    const facialParsed = parseSingleEfa2File(facialGzPath, true);
    for (const fc of facialParsed.clips) {
      clips.push(fc);
    }
    for (const ce of facialParsed.clipEntries) {
      clipOffsets.set(ce.name, ce);
    }
  }

  const parsed = { frames: bodyParsed.frames, clips, clipOffsets };
  if (EFA2_CACHE.size >= MAX_CACHE_ENTRIES) {
    const oldestKey = EFA2_CACHE.keys().next().value;
    EFA2_CACHE.delete(oldestKey);
  }
  EFA2_CACHE.set(cacheKey, parsed);
  return parsed;
}

function decodeClipToBinaryEfc1(parsed, clipName) {
  const info = parsed.clipOffsets.get(clipName);
  if (!info) return null;

  const { rawBuf, dv } = info;
  let pos = info.offset;
  const sampleRate = dv.getFloat32(pos, true);
  const btCnt = dv.getUint32(pos + 4, true);
  const mtCnt = dv.getUint32(pos + 8, true);
  pos += 12;

  let scanPos = pos;
  let outBytes = 20;

  for (let b = 0; b < btCnt; b++) {
    scanPos += 4;
    const pk = dv.getUint32(scanPos, true); scanPos += 12 + (pk === 1 ? 12 : (pk > 1 ? 16 + (pk - 1) * 6 : 0));
    const rk = dv.getUint32(scanPos, true); scanPos += 12 + rk * 8;
    const sk = dv.getUint32(scanPos, true); scanPos += 12 + sk * 6;
    outBytes += 4 + (12 + pk * 12) + (12 + rk * 16) + (12 + sk * 12);
  }

  for (let m = 0; m < mtCnt; m++) {
    const ml1 = dv.getInt32(scanPos, true);
    const mpath = rawBuf.subarray(scanPos + 4, scanPos + 4 + ml1).toString('utf8');
    scanPos += 4 + ml1;
    const leafBytes = Buffer.byteLength(mpath.split('/').pop(), 'utf8');
    const padLeaf = (leafBytes + 3) & ~3;

    const ml2 = dv.getInt32(scanPos, true);
    scanPos += 4 + ml2;
    const padCh = (ml2 + 3) & ~3;

    const mk = dv.getUint32(scanPos, true);
    scanPos += 12 + mk * 2;
    outBytes += 4 + padLeaf + 4 + padCh + 12 + mk * 4;
  }

  const outAb = new ArrayBuffer(outBytes);
  const outU8 = new Uint8Array(outAb);
  const outDv = new DataView(outAb);
  const outF32 = new Float32Array(outAb);

  outU8[0] = 0x45; outU8[1] = 0x46; outU8[2] = 0x43; outU8[3] = 0x31;
  outDv.setFloat32(4, sampleRate, true);
  outDv.setFloat32(8, info.duration, true);
  outDv.setUint32(12, btCnt, true);
  outDv.setUint32(16, mtCnt, true);
  let wByte = 20;

  for (let b = 0; b < btCnt; b++) {
    const fidx = dv.getInt32(pos, true); pos += 4;
    outDv.setInt32(wByte, fidx, true); wByte += 4;

    const pk = dv.getUint32(pos, true);
    const t0_p = dv.getFloat32(pos + 4, true);
    const dt_p = dv.getFloat32(pos + 8, true);
    pos += 12;
    outDv.setUint32(wByte, pk, true);
    outDv.setFloat32(wByte + 4, t0_p, true);
    outDv.setFloat32(wByte + 8, dt_p, true);
    wByte += 12;

    if (pk === 1) {
      const wf = wByte >> 2;
      outF32[wf] = dv.getFloat32(pos, true);
      outF32[wf + 1] = dv.getFloat32(pos + 4, true);
      outF32[wf + 2] = dv.getFloat32(pos + 8, true);
      pos += 12;
      wByte += 12;
    } else if (pk > 1) {
      const p0x = dv.getFloat32(pos, true);
      const p0y = dv.getFloat32(pos + 4, true);
      const p0z = dv.getFloat32(pos + 8, true);
      const pScale = dv.getFloat32(pos + 12, true);
      pos += 16;

      const wf = wByte >> 2;
      outF32[wf] = p0x; outF32[wf + 1] = p0y; outF32[wf + 2] = p0z;
      const nDiff = pk - 1;
      for (let c = 0; c < 3; c++) {
        const p0c = c === 0 ? p0x : (c === 1 ? p0y : p0z);
        let acc = 0;
        let rOff = pos + c * nDiff * 2;
        for (let k = 1; k < pk; k++) {
          acc = (acc + dv.getUint16(rOff, true)) & 0xffff;
          rOff += 2;
          const s16 = acc >= 0x8000 ? acc - 0x10000 : acc;
          outF32[wf + k * 3 + c] = p0c + s16 * pScale;
        }
      }
      pos += nDiff * 6;
      wByte += pk * 12;
    }

    const rk = dv.getUint32(pos, true);
    const t0_r = dv.getFloat32(pos + 4, true);
    const dt_r = dv.getFloat32(pos + 8, true);
    pos += 12;
    outDv.setUint32(wByte, rk, true);
    outDv.setFloat32(wByte + 4, t0_r, true);
    outDv.setFloat32(wByte + 8, dt_r, true);
    wByte += 12;

    if (rk > 0) {
      const wf = wByte >> 2;
      for (let c = 0; c < 4; c++) {
        let acc = 0;
        let rOff = pos + c * rk * 2;
        for (let k = 0; k < rk; k++) {
          acc = (acc + dv.getUint16(rOff, true)) & 0xffff;
          rOff += 2;
          const s16 = acc >= 0x8000 ? acc - 0x10000 : acc;
          outF32[wf + k * 4 + c] = s16 / 32767.0;
        }
      }
      for (let k = 0; k < rk; k++) {
        const idx = wf + k * 4;
        const x = outF32[idx], y = outF32[idx + 1], z = outF32[idx + 2], w = outF32[idx + 3];
        const inv = 1.0 / Math.max(Math.hypot(x, y, z, w), 1e-12);
        outF32[idx] = x * inv; outF32[idx + 1] = y * inv; outF32[idx + 2] = z * inv; outF32[idx + 3] = w * inv;
      }
      pos += rk * 8;
      wByte += rk * 16;
    }

    const sk = dv.getUint32(pos, true);
    const t0_s = dv.getFloat32(pos + 4, true);
    const dt_s = dv.getFloat32(pos + 8, true);
    pos += 12;
    outDv.setUint32(wByte, sk, true);
    outDv.setFloat32(wByte + 4, t0_s, true);
    outDv.setFloat32(wByte + 8, dt_s, true);
    wByte += 12;

    if (sk > 0) {
      const wf = wByte >> 2;
      for (let i = 0; i < sk * 3; i++) {
        outF32[wf + i] = F16_TO_F32[dv.getUint16(pos + i * 2, true)];
      }
      pos += sk * 6;
      wByte += sk * 12;
    }
  }

  for (let m = 0; m < mtCnt; m++) {
    const ml1 = dv.getInt32(pos, true); pos += 4;
    const mpath = rawBuf.subarray(pos, pos + ml1).toString('utf8'); pos += ml1;
    const leafBuf = Buffer.from(mpath.split('/').pop(), 'utf8');
    outDv.setUint32(wByte, leafBuf.length, true); wByte += 4;
    outU8.set(leafBuf, wByte);
    wByte += (leafBuf.length + 3) & ~3;

    const ml2 = dv.getInt32(pos, true); pos += 4;
    const chBuf = rawBuf.subarray(pos, pos + ml2); pos += ml2;
    outDv.setUint32(wByte, chBuf.length, true); wByte += 4;
    outU8.set(chBuf, wByte);
    wByte += (chBuf.length + 3) & ~3;

    const mk = dv.getUint32(pos, true);
    const t0_m = dv.getFloat32(pos + 4, true);
    const dt_m = dv.getFloat32(pos + 8, true);
    pos += 12;
    outDv.setUint32(wByte, mk, true);
    outDv.setFloat32(wByte + 4, t0_m, true);
    outDv.setFloat32(wByte + 8, dt_m, true);
    wByte += 12;

    if (mk > 0) {
      const wf = wByte >> 2;
      for (let i = 0; i < mk; i++) {
        outF32[wf + i] = F16_TO_F32[dv.getUint16(pos + i * 2, true)] * 0.01;
      }
      pos += mk * 2;
      wByte += mk * 4;
    }
  }

  return Buffer.from(outAb);
}

function sendJson(res, status, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-cache',
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type',
  });
  res.end(body);
}

function readJsonBody(req, maxBytes = 2 * 1024 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > maxBytes) {
        reject(new Error('Request body too large'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (chunks.length === 0) return resolve({});
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString('utf8')));
      } catch (e) {
        reject(e);
      }
    });
    req.on('error', reject);
  });
}

function getLanUrls() {
  const nets = os.networkInterfaces();
  const urls = [];
  for (const list of Object.values(nets)) {
    for (const iface of list || []) {
      if (iface.family === 'IPv4' && !iface.internal && !iface.address.startsWith('169.254.')) {
        urls.push(`http://${iface.address}:${PORT}`);
      }
    }
  }
  return urls;
}

function findDefaultIdleClipName(clips) {
  const pick =
    clips.find((c) => !c.isFacial && c.name.toLowerCase().endsWith('_idle_loop') && !c.name.toLowerCase().includes('_girl_') && !c.name.toLowerCase().includes('_boy_')) ||
    clips.find((c) => !c.isFacial && c.name.toLowerCase().includes('standidle')) ||
    clips.find((c) => !c.isFacial && (c.name.toLowerCase().includes('idle_loop') || c.name.toLowerCase().includes('idle01'))) ||
    clips.find((c) => !c.isFacial && c.name.toLowerCase().includes('idle')) ||
    clips.find((c) => !c.isFacial) ||
    clips[0];
  return pick ? pick.name : null;
}

// ---------------------------------------------------------------------------
// Live PICO OS 6 Shared-Space XR Companion Sync State
// ---------------------------------------------------------------------------
const SERVER_BOOT_ID = Date.now().toString(36);

const xrSession = {
  assetRevision: 1,
  playbackRevision: 1,
  remoteRevision: 0,
  triggerNonce: 1,
  game: 'endfield',
  gameTitle: GAMES.endfield.title,
  charId: GAMES.endfield.defaultCharId,
  charName: 'Perlica',
  bodyClip: null,
  facialClip: null,
  shaderMode: 'cel',
  lockRootXZ: true,
  isPlaying: true,
  loop: true,
  speed: 1.0,
  currentTime: 0.0,
  scrubNonce: 0,
  duration: 3.0,
  turntable: false,
  xrHeightCm: 35,
  unscaledHeightMeters: 1.66,
  updatedAtMs: Date.now(),
  picoLastSeenMs: 0,
  picoClientLabel: '',
  pcMasterLastSeenMs: 0,
};

function computeXrAssetSignature() {
  return [
    SERVER_BOOT_ID,
    xrSession.assetRevision,
    xrSession.game,
    xrSession.charId,
    xrSession.bodyClip || '',
    xrSession.facialClip || '',
    xrSession.shaderMode,
  ].join('|');
}

function isWindowsPcMasterRequest(req, body = {}) {
  if (body && body.clientRole === 'headset-browser') return false;
  const ua = String(req.headers['user-agent'] || '');
  if (/Pico|Oculus|Quest|Android|Mobile VR/i.test(ua)) return false;
  if (/Windows NT|Macintosh|X11.*Linux/i.test(ua)) return true;
  const ip = String(req.socket?.remoteAddress || '');
  return ip === '127.0.0.1' || ip === '::1' || ip === '::ffff:127.0.0.1';
}

// Bootstrap default idle clip for immediate standalone PICO headset startup
try {
  const initGame = GAMES.endfield;
  const initManifest = loadCharactersList(initGame);
  const initChar =
    initManifest.characters.find((c) => c.charId === initGame.defaultCharId) ||
    initManifest.characters[0];
  if (initChar) {
    xrSession.charId = initChar.charId;
    xrSession.charName = initChar.cnName ? `${initChar.displayName} (${initChar.cnName})` : initChar.displayName;
    const parsed = getParsedEfa2(initGame, initChar);
    xrSession.bodyClip = findDefaultIdleClipName(parsed.clips);
    const clipMeta = parsed.clips.find((c) => c.name === xrSession.bodyClip);
    if (clipMeta?.duration) xrSession.duration = clipMeta.duration;
  }
} catch (err) {
  console.warn('[XR Init Warning]', err.message);
}

function buildXrStatePayload() {
  const now = Date.now();
  const picoAgo = xrSession.picoLastSeenMs > 0 ? now - xrSession.picoLastSeenMs : -1;
  const pcAgo = xrSession.pcMasterLastSeenMs > 0 ? now - xrSession.pcMasterLastSeenMs : -1;
  return {
    ok: true,
    serverBootId: SERVER_BOOT_ID,
    assetSignature: computeXrAssetSignature(),
    assetRevision: xrSession.assetRevision,
    playbackRevision: xrSession.playbackRevision,
    remoteRevision: xrSession.remoteRevision,
    triggerNonce: xrSession.triggerNonce,
    game: xrSession.game,
    gameTitle: xrSession.gameTitle,
    charId: xrSession.charId,
    charName: xrSession.charName,
    bodyClip: xrSession.bodyClip,
    facialClip: xrSession.facialClip,
    shaderMode: xrSession.shaderMode,
    lockRootXZ: xrSession.lockRootXZ,
    isPlaying: xrSession.isPlaying,
    loop: xrSession.loop,
    speed: xrSession.speed,
    currentTime: xrSession.currentTime,
    scrubNonce: xrSession.scrubNonce,
    duration: xrSession.duration,
    turntable: xrSession.turntable,
    xrHeightCm: xrSession.xrHeightCm,
    unscaledHeightMeters: xrSession.unscaledHeightMeters,
    picoConnected: picoAgo >= 0 && picoAgo < 6000,
    picoLastSeenMsAgo: picoAgo,
    picoClientLabel: xrSession.picoClientLabel,
    pcMasterConnected: pcAgo >= 0 && pcAgo < 8000,
    lanUrls: getLanUrls(),
  };
}

function serveStaticFile(res, baseDir, relPath) {
  const safePath = path.normalize(path.join(baseDir, relPath));
  if (!safePath.startsWith(baseDir) || !fs.existsSync(safePath) || fs.statSync(safePath).isDirectory()) {
    res.writeHead(404, { 'Content-Type': 'text/plain' });
    res.end('Not found');
    return;
  }
  const ext = path.extname(safePath).toLowerCase();
  const mime = MIME_TYPES[ext] || 'application/octet-stream';
  const stat = fs.statSync(safePath);
  const cacheHdr = ext === '.glb' ? 'public, max-age=3600' : 'no-store, no-cache, must-revalidate';
  res.writeHead(200, {
    'Content-Type': mime,
    'Content-Length': stat.size,
    'Cache-Control': cacheHdr,
  });
  fs.createReadStream(safePath).pipe(res);
}

const server = http.createServer(async (req, res) => {
  try {
    if (req.method === 'OPTIONS') {
      res.writeHead(204, {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type',
      });
      return res.end();
    }

    const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`);
    const pathname = decodeURIComponent(url.pathname);
    const gameParam = url.searchParams.get('game');

    // -----------------------------------------------------------------------
    // PICO OS 6 Shared-Space Volumetric App Live Sync Endpoints (`/api/xr/*`)
    // -----------------------------------------------------------------------
    if (pathname === '/api/xr/NeroAvatarShowcase.apk' && req.method === 'GET') {
      if (!fs.existsSync(PICO_APK_PATH)) {
        return sendJson(res, 404, { error: 'APK not built yet. Run gradle assembleDebug in pico-spatial-showcase.' });
      }
      const stat = fs.statSync(PICO_APK_PATH);
      res.writeHead(200, {
        'Content-Type': 'application/vnd.android.package-archive',
        'Content-Disposition': 'attachment; filename="NeroAvatarShowcase.apk"',
        'Content-Length': stat.size,
        'Cache-Control': 'no-cache',
      });
      return fs.createReadStream(PICO_APK_PATH).pipe(res);
    }

    if (pathname === '/api/xr/state' && req.method === 'GET') {
      const clientKind = url.searchParams.get('client');
      if (clientKind === 'pico') {
        xrSession.picoLastSeenMs = Date.now();
        xrSession.picoClientLabel = url.searchParams.get('device') || 'PICO Shared-Space Volume';
      } else if (clientKind === 'pc-master' && isWindowsPcMasterRequest(req)) {
        xrSession.pcMasterLastSeenMs = Date.now();
      }
      return sendJson(res, 200, buildXrStatePayload());
    }

    if (pathname === '/api/xr/sync' && req.method === 'POST') {
      const body = await readJsonBody(req);
      const fromWindowsPc = isWindowsPcMasterRequest(req, body);
      if (fromWindowsPc) {
        xrSession.pcMasterLastSeenMs = Date.now();
      } else if (!body.allowHeadsetOverride) {
        // Ignore non-PC browser syncs (e.g. PICO Browser open on headset) so Windows PC always drives the headset app!
        return sendJson(res, 200, { ...buildXrStatePayload(), ignoredNonPcSync: true });
      }
      const nextGame = body.game && GAMES[body.game] ? body.game : xrSession.game;
      const gameCfg = GAMES[nextGame];
      const nextCharId = typeof body.charId === 'string' && body.charId ? body.charId : xrSession.charId;
      const nextBodyClip = body.bodyClip !== undefined ? (body.bodyClip || null) : xrSession.bodyClip;
      const nextFacialClip = body.facialClip !== undefined ? (body.facialClip || null) : xrSession.facialClip;
      const nextShader = body.shaderMode === 'pbr' ? 'pbr' : (body.shaderMode === 'cel' ? 'cel' : xrSession.shaderMode);
      const nextLockRoot = typeof body.lockRootXZ === 'boolean' ? body.lockRootXZ : xrSession.lockRootXZ;

      const assetChanged =
        nextGame !== xrSession.game ||
        nextCharId !== xrSession.charId ||
        nextBodyClip !== xrSession.bodyClip ||
        nextFacialClip !== xrSession.facialClip ||
        nextShader !== xrSession.shaderMode ||
        nextLockRoot !== xrSession.lockRootXZ;

      xrSession.game = nextGame;
      xrSession.gameTitle = gameCfg.title;
      xrSession.charId = nextCharId;
      if (typeof body.charName === 'string' && body.charName) {
        xrSession.charName = body.charName;
      }
      xrSession.bodyClip = nextBodyClip;
      xrSession.facialClip = nextFacialClip;
      xrSession.shaderMode = nextShader;
      xrSession.lockRootXZ = nextLockRoot;

      let playbackChanged = false;
      if (typeof body.isPlaying === 'boolean' && body.isPlaying !== xrSession.isPlaying) {
        xrSession.isPlaying = body.isPlaying;
        playbackChanged = true;
      }
      if (typeof body.loop === 'boolean' && body.loop !== xrSession.loop) {
        xrSession.loop = body.loop;
        playbackChanged = true;
      }
      if (typeof body.speed === 'number' && Number.isFinite(body.speed) && Math.abs(body.speed - xrSession.speed) > 1e-4) {
        xrSession.speed = Math.max(0.1, Math.min(4.0, body.speed));
        playbackChanged = true;
      }
      if (typeof body.turntable === 'boolean' && body.turntable !== xrSession.turntable) {
        xrSession.turntable = body.turntable;
        playbackChanged = true;
      }
      if (
        body.explicitHeightChange === true &&
        typeof body.xrHeightCm === 'number' &&
        Number.isFinite(body.xrHeightCm)
      ) {
        const clampedH = Math.round(Math.max(15, Math.min(200, body.xrHeightCm)));
        if (clampedH !== xrSession.xrHeightCm) {
          xrSession.xrHeightCm = clampedH;
          playbackChanged = true;
        }
      }
      if (typeof body.duration === 'number' && body.duration > 0) {
        xrSession.duration = body.duration;
      }
      if (body.retrigger === true) {
        xrSession.currentTime = 0;
        xrSession.triggerNonce++;
        xrSession.scrubNonce++;
        playbackChanged = true;
      } else if (typeof body.currentTime === 'number' && Number.isFinite(body.currentTime)) {
        xrSession.currentTime = Math.max(0, body.currentTime);
        if (body.isScrub === true) {
          xrSession.scrubNonce++;
          playbackChanged = true;
        }
      }

      if (assetChanged) {
        xrSession.currentTime = 0;
        xrSession.assetRevision++;
        xrSession.triggerNonce++;
        xrSession.playbackRevision++;
      } else if (playbackChanged) {
        xrSession.playbackRevision++;
      }
      xrSession.updatedAtMs = Date.now();
      return sendJson(res, 200, buildXrStatePayload());
    }

    if (pathname === '/api/xr/command' && req.method === 'POST') {
      const cmd = await readJsonBody(req);
      const action = String(cmd.action || '').toLowerCase();
      const gameCfg = resolveGameConfig(xrSession.game, xrSession.charId);
      const manifest = loadCharactersList(gameCfg);
      const chars = manifest.characters || [];
      let curCharIdx = Math.max(0, chars.findIndex((c) => c.charId === xrSession.charId));
      let assetChanged = false;
      let playbackChanged = false;

      if ((action === 'next_char' || action === 'prev_char') && chars.length > 0) {
        const step = action === 'next_char' ? 1 : -1;
        curCharIdx = (curCharIdx + step + chars.length) % chars.length;
        const targetChar = chars[curCharIdx];
        xrSession.charId = targetChar.charId;
        xrSession.charName = targetChar.cnName
          ? `${targetChar.displayName} (${targetChar.cnName})`
          : targetChar.displayName;
        const parsed = getParsedEfa2(gameCfg, targetChar);
        xrSession.bodyClip = findDefaultIdleClipName(parsed.clips);
        xrSession.facialClip = null;
        xrSession.currentTime = 0;
        const meta = parsed.clips.find((c) => c.name === xrSession.bodyClip);
        if (meta?.duration) xrSession.duration = meta.duration;
        assetChanged = true;
      } else if (action === 'switch_game') {
        const nextG = xrSession.game === 'endfield' ? 'silver-palace' : 'endfield';
        const gCfg = GAMES[nextG];
        const gMan = loadCharactersList(gCfg);
        const defChar = gMan.characters.find((c) => c.charId === gCfg.defaultCharId) || gMan.characters[0];
        if (defChar) {
          xrSession.game = nextG;
          xrSession.gameTitle = gCfg.title;
          xrSession.charId = defChar.charId;
          xrSession.charName = defChar.cnName ? `${defChar.displayName} (${defChar.cnName})` : defChar.displayName;
          const parsed = getParsedEfa2(gCfg, defChar);
          xrSession.bodyClip = findDefaultIdleClipName(parsed.clips);
          xrSession.facialClip = null;
          xrSession.currentTime = 0;
          const meta = parsed.clips.find((c) => c.name === xrSession.bodyClip);
          if (meta?.duration) xrSession.duration = meta.duration;
          assetChanged = true;
        }
      } else if ((action === 'next_clip' || action === 'prev_clip') && chars[curCharIdx]) {
        const parsed = getParsedEfa2(gameCfg, chars[curCharIdx]);
        const bodyClips = parsed.clips.filter((c) => !c.isFacial);
        if (bodyClips.length > 0) {
          const curClipIdx = Math.max(0, bodyClips.findIndex((c) => c.name === xrSession.bodyClip));
          const step = action === 'next_clip' ? 1 : -1;
          const targetClip = bodyClips[(curClipIdx + step + bodyClips.length) % bodyClips.length];
          xrSession.bodyClip = targetClip.name;
          xrSession.duration = targetClip.duration || 1.0;
          xrSession.currentTime = 0;
          assetChanged = true;
        }
      } else if (action === 'toggle_play') {
        xrSession.isPlaying = !xrSession.isPlaying;
        playbackChanged = true;
      } else if (action === 'toggle_turntable') {
        xrSession.turntable = !xrSession.turntable;
        playbackChanged = true;
      } else if (action === 'set_height_cm' && typeof cmd.heightCm === 'number') {
        xrSession.xrHeightCm = Math.round(Math.max(15, Math.min(200, cmd.heightCm)));
        playbackChanged = true;
      } else if (action === 'clear_facial') {
        if (xrSession.facialClip) {
          xrSession.facialClip = null;
          assetChanged = true;
        }
      }

      if (assetChanged) {
        xrSession.assetRevision++;
        xrSession.triggerNonce++;
        xrSession.playbackRevision++;
        xrSession.remoteRevision++;
      } else if (playbackChanged) {
        xrSession.playbackRevision++;
        xrSession.remoteRevision++;
      }
      xrSession.updatedAtMs = Date.now();
      return sendJson(res, 200, buildXrStatePayload());
    }

    if (pathname === '/api/xr/synced-avatar.glb' || pathname === '/api/xr/morph-timeline') {
      const reqGame = url.searchParams.get('game') || xrSession.game;
      const reqCharId = url.searchParams.get('charId') || xrSession.charId;
      const reqBody = url.searchParams.has('bodyClip') ? (url.searchParams.get('bodyClip') || null) : xrSession.bodyClip;
      const reqFacial = url.searchParams.has('facialClip') ? (url.searchParams.get('facialClip') || null) : xrSession.facialClip;
      const reqShader = url.searchParams.get('shaderMode') || xrSession.shaderMode;
      const reqLockRoot = url.searchParams.has('lockRootXZ')
        ? url.searchParams.get('lockRootXZ') === '1'
        : xrSession.lockRootXZ;

      const gameCfg = resolveGameConfig(reqGame, reqCharId);
      const manifest = loadCharactersList(gameCfg);
      const charEntry = manifest.characters.find((c) => c.charId === reqCharId) || manifest.characters[0];
      if (!charEntry) {
        return sendJson(res, 404, { error: `XR character not found: ${reqCharId}` });
      }
      const parsed = getParsedEfa2(gameCfg, charEntry);
      const bundle = await buildSyncedPicoBundle({
        webShowcaseDir: __dirname,
        gameCfg,
        charEntry,
        parsedEfa2: parsed,
        decodeClipToBinaryEfc1,
        bodyClipName: reqBody,
        facialClipName: reqFacial,
        shaderMode: reqShader,
        lockRootXZ: reqLockRoot,
      });

      xrSession.unscaledHeightMeters = bundle.unscaledHeightMeters;
      if (bundle.duration > 0) xrSession.duration = bundle.duration;

      if (pathname === '/api/xr/morph-timeline') {
        return sendJson(res, 200, {
          ok: true,
          assetRevision: xrSession.assetRevision,
          charId: charEntry.charId,
          unscaledHeightMeters: bundle.unscaledHeightMeters,
          ...bundle.morphTimeline,
        });
      }

      res.writeHead(200, {
        'Content-Type': 'model/gltf-binary',
        'Content-Length': bundle.glbBuffer.length,
        'Cache-Control': 'no-cache',
        'Access-Control-Allow-Origin': '*',
        'X-XR-Asset-Revision': String(xrSession.assetRevision),
        'X-XR-Unscaled-Height': String(bundle.unscaledHeightMeters),
      });
      return res.end(bundle.glbBuffer);
    }

    if (pathname === '/api/games') {
      const gamesList = Object.values(GAMES).map((g) => {
        const m = loadCharactersList(g);
        const totalAnims = m.totalAnimations || (m.characters || []).reduce((acc, c) => acc + (c.stats?.animations || 0), 0);
        return {
          id: g.id,
          title: g.title,
          shortBadge: g.shortBadge,
          subtitle: g.subtitle,
          unitLabel: g.unitLabel,
          rosterTitle: g.rosterTitle,
          defaultCharId: g.defaultCharId,
          characterCount: (m.characters || []).length,
          totalAnimations: totalAnims,
        };
      });
      return sendJson(res, 200, { games: gamesList });
    }

    if (pathname === '/api/characters') {
      const gameCfg = resolveGameConfig(gameParam);
      const manifest = loadCharactersList(gameCfg);
      return sendJson(res, 200, manifest);
    }

    const charMatch = pathname.match(/^\/api\/characters\/([^/]+)\/(.+)$/);
    if (charMatch) {
      const charId = charMatch[1];
      const subRoute = charMatch[2];
      const gameCfg = resolveGameConfig(gameParam, charId);
      const manifest = loadCharactersList(gameCfg);
      const charEntry = manifest.characters.find((c) => c.charId === charId);
      if (!charEntry) {
        return sendJson(res, 404, { error: `Character not found: ${charId} in ${gameCfg.id}` });
      }

      if (subRoute === 'model.glb') {
        return serveStaticFile(res, path.join(gameCfg.modelsRoot, charEntry.folder), `${charId}.glb`);
      }

      if (subRoute === 'materials.json') {
        return serveStaticFile(res, path.join(gameCfg.modelsRoot, charEntry.folder), 'materials.json');
      }

      if (subRoute === 'animations') {
        const parsed = getParsedEfa2(gameCfg, charEntry);
        return sendJson(res, 200, {
          gameId: gameCfg.id,
          charId,
          frameCount: parsed.frames.length,
          clipCount: parsed.clips.length,
          frames: parsed.frames,
          clips: parsed.clips,
        });
      }

      if (subRoute.startsWith('animations/')) {
        const clipName = subRoute.slice('animations/'.length);
        const parsed = getParsedEfa2(gameCfg, charEntry);
        const bin = decodeClipToBinaryEfc1(parsed, clipName);
        if (!bin) {
          return sendJson(res, 404, { error: `Animation clip not found: ${clipName}` });
        }
        res.writeHead(200, {
          'Content-Type': 'application/octet-stream',
          'Content-Length': bin.length,
          'Cache-Control': 'public, max-age=3600',
        });
        return res.end(bin);
      }
    }

    if (pathname.startsWith('/vendor/three/')) {
      const rel = pathname.slice('/vendor/three/'.length);
      return serveStaticFile(res, THREE_DIR, rel);
    }

    const staticRel = pathname === '/' ? 'index.html' : pathname.slice(1);
    return serveStaticFile(res, PUBLIC_DIR, staticRel);
  } catch (err) {
    console.error('[ServerError]', err);
    return sendJson(res, 500, { error: String(err?.message || err) });
  }
});

// Dual-stack listen (accepts both IPv6 ::1 `http://localhost:3000` on Windows AND IPv4 `0.0.0.0:3000` LAN/ADB)
server.listen(PORT, () => {
  console.log(`[NeroGameResource Multi-Game Web & PICO XR Showcase] Running at http://localhost:${PORT} (Dual-Stack IPv4/IPv6)`);
  for (const lan of getLanUrls()) {
    console.log(`  [PICO XR LAN Endpoint] ${lan}`);
  }
  for (const g of Object.values(GAMES)) {
    console.log(`  [${g.id}] ${g.modelsRoot}`);
  }
});
