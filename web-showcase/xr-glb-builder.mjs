import fs from 'node:fs';
import path from 'node:path';
import sharp from 'sharp';
import * as THREE from 'three';

/**
 * PICO Spatial SDK 6.3.4 Dynamic Standard glTF 2.0 (.glb) Assembler (`xr-glb-builder.mjs`)
 * ----------------------------------------------------------------------------------------
 * Converts NeroGameResource character `.glb` models (`EXT_texture_webp`) + decoded `EFC1`
 * body & layered facial animation streams into 100% standard core glTF 2.0 `.glb` bundles
 * (`image/png` + `image/jpeg`, `KHR_materials_unlit` or PBR, baked TRS + morph tracks)
 * ready for `Entity.loadSuspend(File)` + `AnimationPlaybackController` +
 * `BlendShapeControllerComponent` in PICO OS 6 Shared Space.
 */

const utf8Decoder = new TextDecoder('utf-8');

// Disk cache for transcoded PNG/JPEG textures per character (avoids re-decoding WebP across restarts)
let CACHE_DIR = null;
function ensureCacheDir(baseDir) {
  if (!CACHE_DIR) {
    CACHE_DIR = path.join(baseDir, '.xr-cache');
    fs.mkdirSync(CACHE_DIR, { recursive: true });
  }
  return CACHE_DIR;
}

// In-memory LRU cache of prepared character base rigs (max 4 characters)
const BASE_CHAR_CACHE = new Map();
const MAX_BASE_CHAR_CACHE = 4;

// In-memory cache of the most recently assembled synced GLB bundle
let lastBundleCache = {
  key: '',
  glbBuffer: null,
  morphTimeline: null,
  duration: 0,
  unscaledHeightMeters: 1.66,
};

function parseGlbChunks(buf) {
  const magic = buf.toString('utf8', 0, 4);
  if (magic !== 'glTF') {
    throw new Error(`Invalid GLB header magic: ${magic}`);
  }
  const jsonLen = buf.readUInt32LE(12);
  const gltfJson = JSON.parse(buf.toString('utf8', 20, 20 + jsonLen));
  const binHeaderOffset = 20 + jsonLen;
  const binLen = buf.readUInt32LE(binHeaderOffset);
  const binStart = binHeaderOffset + 8;
  const binChunk = Buffer.from(buf.subarray(binStart, binStart + binLen));
  return { gltfJson, binChunk };
}

function packGlbBuffer(gltfJson, binBuffer) {
  let jsonBuf = Buffer.from(JSON.stringify(gltfJson), 'utf8');
  const jsonPad = (4 - (jsonBuf.length % 4)) % 4;
  if (jsonPad > 0) {
    jsonBuf = Buffer.concat([jsonBuf, Buffer.alloc(jsonPad, 0x20)]); // space padding per glTF 2.0 spec
  }
  const binPad = (4 - (binBuffer.length % 4)) % 4;
  const finalBin = binPad > 0 ? Buffer.concat([binBuffer, Buffer.alloc(binPad, 0x00)]) : binBuffer;

  const totalLength = 12 + 8 + jsonBuf.length + 8 + finalBin.length;
  const header = Buffer.alloc(12);
  header.write('glTF', 0, 4, 'utf8');
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(totalLength, 8);

  const jsonHdr = Buffer.alloc(8);
  jsonHdr.writeUInt32LE(jsonBuf.length, 0);
  jsonHdr.write('JSON', 4, 4, 'utf8');

  const binHdr = Buffer.alloc(8);
  binHdr.writeUInt32LE(finalBin.length, 0);
  binHdr.write('BIN\0', 4, 4, 'utf8');

  return Buffer.concat([header, jsonHdr, jsonBuf, binHdr, finalBin]);
}

function isMatrixNearlyIdentity(m, eps = 1e-4) {
  const e = m.elements;
  return (
    Math.abs(e[0] - 1) < eps &&
    Math.abs(e[5] - 1) < eps &&
    Math.abs(e[10] - 1) < eps &&
    Math.abs(e[15] - 1) < eps &&
    Math.abs(e[1]) < eps &&
    Math.abs(e[2]) < eps &&
    Math.abs(e[4]) < eps &&
    Math.abs(e[6]) < eps &&
    Math.abs(e[8]) < eps &&
    Math.abs(e[9]) < eps &&
    Math.abs(e[12]) < eps &&
    Math.abs(e[13]) < eps &&
    Math.abs(e[14]) < eps
  );
}

/**
 * Transcodes all `image/webp` bufferViews inside a character `.glb` into standard
 * `image/png` (when alpha channel is used or material uses MASK/BLEND) and `image/jpeg`
 * (for strictly opaque RGB maps), caching the transcoded core `.glb` on disk in `.xr-cache/`.
 */
async function loadOrTranscodeStandardGlb(webShowcaseDir, gameId, charId, srcGlbPath) {
  const cacheDir = ensureCacheDir(webShowcaseDir);
  const cachedPath = path.join(cacheDir, `${gameId}__${charId}__std.glb`);
  const srcStat = fs.statSync(srcGlbPath);

  if (fs.existsSync(cachedPath)) {
    const cStat = fs.statSync(cachedPath);
    if (cStat.mtimeMs >= srcStat.mtimeMs && cStat.size > 1024) {
      return parseGlbChunks(fs.readFileSync(cachedPath));
    }
  }

  const srcBuf = fs.readFileSync(srcGlbPath);
  const { gltfJson, binChunk } = parseGlbChunks(srcBuf);

  // Normalize texture.source from EXT_texture_webp before inspecting material usage
  for (const tex of gltfJson.textures || []) {
    if (tex.source === undefined && tex.extensions?.EXT_texture_webp?.source !== undefined) {
      tex.source = tex.extensions.EXT_texture_webp.source;
    }
    if (tex.extensions?.EXT_texture_webp) {
      delete tex.extensions.EXT_texture_webp;
      if (Object.keys(tex.extensions).length === 0) delete tex.extensions;
    }
  }

  // Determine which image indices are used by alpha-masked / alpha-blended materials
  const alphaImageIndices = new Set();
  const textures = gltfJson.textures || [];
  for (const mat of gltfJson.materials || []) {
    const needsAlpha =
      mat.alphaMode === 'MASK' ||
      mat.alphaMode === 'BLEND' ||
      Boolean(mat.extras?.endfield_uv2_alpha_in_ao);
    if (needsAlpha) {
      const baseTexIdx = mat.pbrMetallicRoughness?.baseColorTexture?.index;
      if (baseTexIdx !== undefined && textures[baseTexIdx]?.source !== undefined) {
        alphaImageIndices.add(textures[baseTexIdx].source);
      }
      const occTexIdx = mat.occlusionTexture?.index;
      if (occTexIdx !== undefined && textures[occTexIdx]?.source !== undefined) {
        alphaImageIndices.add(textures[occTexIdx].source);
      }
    }
  }

  const images = gltfJson.images || [];
  const bufferViews = gltfJson.bufferViews || [];
  const replacedBvData = new Map();

  await Promise.all(
    images.map(async (img, imgIdx) => {
      if (img.bufferView === undefined) return;
      const mime = (img.mimeType || '').toLowerCase();
      if (!mime.includes('webp')) return;

      const bv = bufferViews[img.bufferView];
      if (!bv) return;
      const start = bv.byteOffset || 0;
      const slice = binChunk.subarray(start, start + bv.byteLength);

      const meta = await sharp(slice).metadata();
      let keepAlpha = false;
      if (meta.hasAlpha) {
        const stats = await sharp(slice).stats();
        const alphaMin = stats.channels?.[3]?.min ?? 255;
        if (alphaMin < 252) {
          keepAlpha = true;
        }
      }

      let proc = sharp(slice);
      if ((meta.width || 0) > 2048 || (meta.height || 0) > 2048) {
        proc = proc.resize(2048, 2048, { fit: 'inside', withoutEnlargement: true });
      }

      if (keepAlpha) {
        const pngBuf = await proc.png({ compressionLevel: 6 }).toBuffer();
        replacedBvData.set(img.bufferView, pngBuf);
        img.mimeType = 'image/png';
      } else {
        const jpgBuf = await proc.jpeg({ quality: 88, mozjpeg: true }).toBuffer();
        replacedBvData.set(img.bufferView, jpgBuf);
        img.mimeType = 'image/jpeg';
      }
    })
  );

  // Rebuild BIN chunk cleanly with 4-byte alignment on every bufferView
  const newChunks = [];
  let cursor = 0;
  for (let i = 0; i < bufferViews.length; i++) {
    const bv = bufferViews[i];
    const data = replacedBvData.has(i)
      ? replacedBvData.get(i)
      : binChunk.subarray(bv.byteOffset || 0, (bv.byteOffset || 0) + bv.byteLength);

    const pad = (4 - (cursor % 4)) % 4;
    if (pad > 0) {
      newChunks.push(Buffer.alloc(pad, 0));
      cursor += pad;
    }
    bv.byteOffset = cursor;
    bv.byteLength = data.length;
    newChunks.push(data);
    cursor += data.length;
  }

  const rebuiltBin = Buffer.concat(newChunks);
  if (gltfJson.buffers?.[0]) {
    gltfJson.buffers[0].byteLength = rebuiltBin.length;
  }

  // Strip EXT_texture_webp from extensionsUsed / extensionsRequired
  if (Array.isArray(gltfJson.extensionsUsed)) {
    gltfJson.extensionsUsed = gltfJson.extensionsUsed.filter((e) => e !== 'EXT_texture_webp');
    if (gltfJson.extensionsUsed.length === 0) delete gltfJson.extensionsUsed;
  }
  if (Array.isArray(gltfJson.extensionsRequired)) {
    gltfJson.extensionsRequired = gltfJson.extensionsRequired.filter((e) => e !== 'EXT_texture_webp');
    if (gltfJson.extensionsRequired.length === 0) delete gltfJson.extensionsRequired;
  }

  // Ensure every node uses explicit TRS instead of raw 4x4 `matrix` so glTF animation channels are 100% valid
  const tmpM = new THREE.Matrix4();
  const tmpP = new THREE.Vector3();
  const tmpQ = new THREE.Quaternion();
  const tmpS = new THREE.Vector3();
  for (const node of gltfJson.nodes || []) {
    if (Array.isArray(node.matrix) && node.matrix.length === 16) {
      tmpM.fromArray(node.matrix);
      tmpM.decompose(tmpP, tmpQ, tmpS);
      node.translation = [tmpP.x, tmpP.y, tmpP.z];
      node.rotation = [tmpQ.x, tmpQ.y, tmpQ.z, tmpQ.w];
      node.scale = [tmpS.x, tmpS.y, tmpS.z];
      delete node.matrix;
    }
  }

  const packed = packGlbBuffer(gltfJson, rebuiltBin);
  fs.writeFileSync(cachedPath, packed);
  return { gltfJson, binChunk: rebuiltBin };
}

/**
 * Tunes glTF materials for PICO OS 6 Shared Space (`cel` -> crisp KHR_materials_unlit anime look,
 * `pbr` -> lit spatial PBR) and ensures eye cornea overlays remain crystal clear.
 */
function applyPicoMaterialProfile(gltfJson, shaderMode) {
  const useUnlit = shaderMode !== 'pbr';
  const extSet = new Set(gltfJson.extensionsUsed || []);

  if (useUnlit) {
    extSet.add('KHR_materials_unlit');
    extSet.delete('KHR_materials_emissive_strength');
  }

  for (const mat of gltfJson.materials || []) {
    const nl = (mat.name || '').toLowerCase();
    const isCornea = nl.includes('cornea');
    const isEyeTrans = nl.includes('eyetrans') || nl.includes('irisring');
    const isLashShadow = nl.includes('lashshadow');
    const isEyeOverlay = isCornea || isEyeTrans || isLashShadow;

    if (mat.extras?.endfield_uv2_alpha_in_ao) {
      mat.doubleSided = true;
    }
    if (nl.includes('hair') || nl.includes('brow') || nl.includes('cloth')) {
      if (mat.doubleSided === undefined) mat.doubleSided = true;
    }

    if (!mat.pbrMetallicRoughness) {
      mat.pbrMetallicRoughness = {};
    }

    if (isCornea) {
      mat.alphaMode = 'BLEND';
      mat.pbrMetallicRoughness.baseColorFactor = [0.96, 0.98, 1.0, 0.045];
      delete mat.emissiveFactor;
    } else if (isEyeOverlay) {
      mat.alphaMode = 'BLEND';
    }

    if (useUnlit) {
      mat.extensions = { KHR_materials_unlit: {} };
      mat.pbrMetallicRoughness.metallicFactor = 0.0;
      mat.pbrMetallicRoughness.roughnessFactor = 1.0;
      if (mat.pbrMetallicRoughness.baseColorTexture?.extensions) {
        delete mat.pbrMetallicRoughness.baseColorTexture.extensions;
      }
    } else {
      if (mat.extensions?.KHR_materials_unlit) {
        delete mat.extensions.KHR_materials_unlit;
        if (Object.keys(mat.extensions).length === 0) delete mat.extensions;
      }
    }
  }

  if (extSet.size > 0) {
    gltfJson.extensionsUsed = [...extSet];
  } else {
    delete gltfJson.extensionsUsed;
  }
}

/**
 * Builds the exact glTF node world matrices, EFA2 -> glTF basis conjugation adapters (`L`, `R`),
 * morph-target mesh lookup tables, and unscaled upright height in meters.
 */
function buildGltfRigContext(gltfJson, binChunk, frames) {
  const nodes = gltfJson.nodes || [];
  const parentOf = new Int32Array(nodes.length).fill(-1);
  for (let i = 0; i < nodes.length; i++) {
    for (const c of nodes[i].children || []) {
      parentOf[c] = i;
    }
  }

  const jointSet = new Set();
  for (const skin of gltfJson.skins || []) {
    for (const j of skin.joints || []) jointSet.add(j);
  }

  const localMats = new Array(nodes.length);
  const restTRS = new Array(nodes.length);
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    const p = n.translation ? new THREE.Vector3(n.translation[0], n.translation[1], n.translation[2]) : new THREE.Vector3(0, 0, 0);
    const q = n.rotation
      ? new THREE.Quaternion(n.rotation[0], n.rotation[1], n.rotation[2], n.rotation[3]).normalize()
      : new THREE.Quaternion(0, 0, 0, 1);
    const s = n.scale ? new THREE.Vector3(n.scale[0], n.scale[1], n.scale[2]) : new THREE.Vector3(1, 1, 1);
    restTRS[i] = { p, q, s };
    localMats[i] = new THREE.Matrix4().compose(p, q, s);
  }

  const wGlb = new Array(nodes.length).fill(null);
  function getWorldGlb(ni) {
    if (wGlb[ni]) return wGlb[ni];
    const pIdx = parentOf[ni];
    wGlb[ni] = pIdx < 0
      ? localMats[ni].clone()
      : new THREE.Matrix4().multiplyMatrices(getWorldGlb(pIdx), localMats[ni]);
    return wGlb[ni];
  }
  for (let i = 0; i < nodes.length; i++) getWorldGlb(i);

  // Measure upright rest-pose height & sole floor Y from true skinned bindToWorld (`wGlb[joint0] * IBM[0]`)
  let minY = Infinity;
  let maxY = -Infinity;
  const tmpCorner = new THREE.Vector3();
  const accessors = gltfJson.accessors || [];
  const bufferViews = gltfJson.bufferViews || [];
  const meshes = gltfJson.meshes || [];
  const skins = gltfJson.skins || [];

  for (let ni = 0; ni < nodes.length; ni++) {
    const n = nodes[ni];
    const mIdx = n.mesh;
    if (mIdx !== undefined && meshes[mIdx]) {
      let bindToWorld = wGlb[ni];
      if (n.skin !== undefined && skins[n.skin] && skins[n.skin].joints?.length > 0) {
        const skin = skins[n.skin];
        const ibmAcc = skin.inverseBindMatrices !== undefined ? accessors[skin.inverseBindMatrices] : null;
        const bv = ibmAcc && ibmAcc.bufferView !== undefined ? bufferViews[ibmAcc.bufferView] : null;
        if (bv && binChunk) {
          const byteOff = (bv.byteOffset || 0) + (ibmAcc.byteOffset || 0);
          if (byteOff + 64 <= binChunk.length) {
            const ibm0 = new THREE.Matrix4();
            const elems = [];
            for (let k = 0; k < 16; k++) {
              elems.push(binChunk.readFloatLE(byteOff + k * 4));
            }
            ibm0.fromArray(elems);
            bindToWorld = new THREE.Matrix4().multiplyMatrices(wGlb[skin.joints[0]], ibm0);
          }
        }
      }
      for (const prim of meshes[mIdx].primitives || []) {
        const posAccIdx = prim.attributes?.POSITION;
        const acc = posAccIdx !== undefined ? accessors[posAccIdx] : null;
        if (acc?.min && acc?.max) {
          for (const x of [acc.min[0], acc.max[0]]) {
            for (const y of [acc.min[1], acc.max[1]]) {
              for (const z of [acc.min[2], acc.max[2]]) {
                tmpCorner.set(x, y, z).applyMatrix4(bindToWorld);
                if (tmpCorner.y < minY) minY = tmpCorner.y;
                if (tmpCorner.y > maxY) maxY = tmpCorner.y;
              }
            }
          }
        }
      }
    }
  }
  if (!Number.isFinite(maxY - minY)) {
    for (let ni = 0; ni < nodes.length; ni++) {
      if (jointSet.has(ni)) {
        tmpCorner.setFromMatrixPosition(wGlb[ni]);
        if (tmpCorner.y < minY) minY = tmpCorner.y;
        if (tmpCorner.y > maxY) maxY = tmpCorner.y;
      }
    }
  }
  const effectiveMeshMinY = Number.isFinite(minY) ? minY : 0;
  const unscaledHeightMeters = Number.isFinite(maxY - minY) && maxY - minY > 0.3
    ? Math.max(0.8, Math.min(2.6, maxY - minY))
    : 1.66;

  // Identify skeletonRootNodeIdx, pelvisNodeIdx, and foot/sole reference joints for in-place stage ground pinning
  let skeletonRootNodeIdx = -1;
  let pelvisNodeIdx = -1;
  for (const ni of jointSet) {
    const nm = (nodes[ni]?.name || '').trim();
    if (skeletonRootNodeIdx < 0 && /^root$/i.test(nm)) {
      skeletonRootNodeIdx = ni;
    }
    if (pelvisNodeIdx < 0 && /^(bip001[\s_]*pelvis|pelvis|hips|c_pelvis)$/i.test(nm)) {
      pelvisNodeIdx = ni;
    }
  }
  if (pelvisNodeIdx < 0) {
    for (const ni of jointSet) {
      if (/^bip001$/i.test((nodes[ni]?.name || '').trim())) {
        pelvisNodeIdx = ni;
        break;
      }
    }
  }
  if (pelvisNodeIdx < 0 && jointSet.size > 0) {
    pelvisNodeIdx = [...jointSet][0];
  }
  if (skeletonRootNodeIdx < 0 && pelvisNodeIdx >= 0) {
    let cur = pelvisNodeIdx;
    while (parentOf[cur] >= 0 && jointSet.has(parentOf[cur])) {
      cur = parentOf[cur];
      if (/root/i.test(nodes[cur]?.name || '')) break;
    }
    skeletonRootNodeIdx = cur;
  }

  function isDescendantOf(ni, ancestorIdx) {
    let cur = ni;
    while (cur >= 0) {
      if (cur === ancestorIdx) return true;
      cur = parentOf[cur];
    }
    return false;
  }

  const soleRefNodes = [];
  if (pelvisNodeIdx >= 0) {
    for (const ni of jointSet) {
      if (!isDescendantOf(ni, pelvisNodeIdx)) continue;
      const nm = (nodes[ni]?.name || '').trim();
      if (
        /^(bip001_[lr]_(foot|toe0|toe0nub)|foot_[lr]|ball_[lr]|toe_[lr](_end)?|ankle_[lr])$/i.test(nm)
      ) {
        const restY = wGlb[ni].elements[13];
        soleRefNodes.push({
          nodeIdx: ni,
          name: nm,
          soleClearanceY: Math.max(0, restY - effectiveMeshMinY),
        });
      }
    }
    if (soleRefNodes.length === 0) {
      for (const ni of jointSet) {
        if (!isDescendantOf(ni, pelvisNodeIdx)) continue;
        const nm = (nodes[ni]?.name || '').trim();
        if (/(foot|toe|ball|ankle)/i.test(nm) && !/(dyn_|belt|bowknot|ribbon|ik_)/i.test(nm)) {
          const restY = wGlb[ni].elements[13];
          soleRefNodes.push({
            nodeIdx: ni,
            name: nm,
            soleClearanceY: Math.max(0, restY - effectiveMeshMinY),
          });
        }
      }
    }
    // Add pelvis sit/prone floor safety guard so sitting/lying motions never dip under Y = 0
    const pelvisRestY = wGlb[pelvisNodeIdx].elements[13];
    soleRefNodes.push({
      nodeIdx: pelvisNodeIdx,
      name: nodes[pelvisNodeIdx]?.name || 'pelvis',
      soleClearanceY: Math.max(0.045, (pelvisRestY - effectiveMeshMinY) * 0.08),
    });
  }

  // Build minimal topologically sorted chain (parent before child) for fast 30 Hz FK ground pinning
  const neededFkSet = new Set();
  function markAncestors(ni) {
    let cur = ni;
    while (cur >= 0 && !neededFkSet.has(cur)) {
      neededFkSet.add(cur);
      cur = parentOf[cur];
    }
  }
  if (skeletonRootNodeIdx >= 0) markAncestors(skeletonRootNodeIdx);
  if (pelvisNodeIdx >= 0) markAncestors(pelvisNodeIdx);
  for (const s of soleRefNodes) markAncestors(s.nodeIdx);

  const evalChainNodes = [];
  const visitedFk = new Set();
  function pushTopo(ni) {
    if (ni < 0 || visitedFk.has(ni) || !neededFkSet.has(ni)) return;
    if (parentOf[ni] >= 0) pushTopo(parentOf[ni]);
    visitedFk.add(ni);
    evalChainNodes.push(ni);
  }
  for (const ni of neededFkSet) pushTopo(ni);

  const restPelvisWorldPos = pelvisNodeIdx >= 0
    ? [wGlb[pelvisNodeIdx].elements[12], wGlb[pelvisNodeIdx].elements[13], wGlb[pelvisNodeIdx].elements[14]]
    : [0, 0.95, 0];

  // Map node names (preferring skin joint nodes when names collide, identical to app.js)
  const nodeIdxByName = new Map();
  for (let ni = 0; ni < nodes.length; ni++) {
    const name = nodes[ni].name;
    if (!name) continue;
    const existing = nodeIdxByName.get(name);
    if (existing === undefined || (jointSet.has(ni) && !jointSet.has(existing))) {
      nodeIdxByName.set(name, ni);
    }
  }

  // EFA2 bind-pose world matrices & basis conjugation adapters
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
    const ni = nodeIdxByName.get(f.name);
    if (ni === undefined) continue;

    const pNi = parentOf[ni];
    const wParentGlbInv = pNi >= 0 ? new THREE.Matrix4().copy(wGlb[pNi]).invert() : new THREE.Matrix4();
    const wEfaParent = f.parentIdx >= 0 ? wEfa[f.parentIdx] : new THREE.Matrix4();

    const L = new THREE.Matrix4().multiplyMatrices(wParentGlbInv, wEfaParent);
    const R = new THREE.Matrix4().copy(wEfa[i]).invert().multiply(wGlb[ni]);
    const directPass = isMatrixNearlyIdentity(L) && isMatrixNearlyIdentity(R);

    adapters[i] = {
      nodeIdx: ni,
      name: f.name,
      isRootMotionBone: f.name.toLowerCase() === 'root',
      L,
      R,
      directPass,
      lp: f.lp,
      lr: f.lr,
      ls: f.ls,
      rest: restTRS[ni],
    };
  }

  // Index morph-target mesh nodes by mesh name & node name (identical to app.js meshesByLeaf)
  const morphTargetsList = [];
  const morphNodesByLeaf = new Map();

  for (let ni = 0; ni < nodes.length; ni++) {
    const mIdx = nodes[ni].mesh;
    if (mIdx === undefined || !meshes[mIdx]) continue;
    const mesh = meshes[mIdx];
    const numTargets = mesh.primitives?.[0]?.targets?.length || 0;
    if (numTargets === 0) continue;

    const targetNames =
      mesh.extras?.targetNames ||
      mesh.primitives?.[0]?.extras?.targetNames ||
      [];
    const dict = new Map();
    for (let ti = 0; ti < targetNames.length; ti++) {
      dict.set(targetNames[ti], ti);
    }

    const entry = {
      nodeIdx: ni,
      nodeName: nodes[ni].name || mesh.name || `mesh_${mIdx}`,
      meshIdx: mIdx,
      meshName: mesh.name || nodes[ni].name || `mesh_${mIdx}`,
      numTargets,
      targetNames,
      dict,
    };
    morphTargetsList.push(entry);

    const pNi = parentOf[ni];
    const parentName = pNi >= 0 ? nodes[pNi].name : null;
    for (const key of [entry.nodeName, entry.meshName, parentName]) {
      if (!key) continue;
      if (!morphNodesByLeaf.has(key)) morphNodesByLeaf.set(key, []);
      const arr = morphNodesByLeaf.get(key);
      if (!arr.includes(entry)) arr.push(entry);
    }
  }

  return {
    adapters,
    parentOf,
    restTRS,
    morphTargetsList,
    morphNodesByLeaf,
    unscaledHeightMeters: +unscaledHeightMeters.toFixed(4),
    defaultAnimTargetNode: jointSet.size > 0 ? [...jointSet][0] : 0,
    skeletonRootNodeIdx,
    pelvisNodeIdx,
    soleRefNodes,
    evalChainNodes,
    restPelvisWorldPos,
  };
}

async function getPreparedCharacterRig(webShowcaseDir, gameCfg, charEntry, parsedEfa2) {
  const cacheKey = `${gameCfg.id}:${charEntry.charId}`;
  if (BASE_CHAR_CACHE.has(cacheKey)) {
    const hit = BASE_CHAR_CACHE.get(cacheKey);
    BASE_CHAR_CACHE.delete(cacheKey);
    BASE_CHAR_CACHE.set(cacheKey, hit);
    return hit;
  }

  const srcGlbPath = path.join(gameCfg.modelsRoot, charEntry.folder, `${charEntry.charId}.glb`);
  const { gltfJson, binChunk } = await loadOrTranscodeStandardGlb(
    webShowcaseDir,
    gameCfg.id,
    charEntry.charId,
    srcGlbPath
  );
  const rigCtx = buildGltfRigContext(gltfJson, binChunk, parsedEfa2.frames);

  const prepared = {
    baseGltfJsonStr: JSON.stringify(gltfJson),
    baseBinChunk: binChunk,
    rigCtx,
  };

  if (BASE_CHAR_CACHE.size >= MAX_BASE_CHAR_CACHE) {
    const oldest = BASE_CHAR_CACHE.keys().next().value;
    BASE_CHAR_CACHE.delete(oldest);
  }
  BASE_CHAR_CACHE.set(cacheKey, prepared);
  return prepared;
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

/**
 * Decodes an `EFC1` buffer into glTF node-local TRS tracks + morph channel curves.
 */
function evaluateEfc1ToGltfTracks(efc1Buf, rigCtx, lockRootXZ) {
  const ab = efc1Buf.buffer.slice(efc1Buf.byteOffset, efc1Buf.byteOffset + efc1Buf.byteLength);
  const dv = new DataView(ab);
  const u8 = new Uint8Array(ab);
  if (String.fromCharCode(u8[0], u8[1], u8[2], u8[3]) !== 'EFC1') {
    throw new Error('Invalid EFC1 buffer header');
  }

  const sampleRate = dv.getFloat32(4, true) || 30;
  const duration = dv.getFloat32(8, true);
  const btCnt = dv.getUint32(12, true);
  const mtCnt = dv.getUint32(16, true);
  let pos = 20;

  // nodeTracks: Map<nodeIdx, { translation?: {times, values}, rotation?: {times, values}, scale?: {times, values} }>
  const nodeTracks = new Map();
  // morphCurves: Array<{ entry, morphIdx, channelName, times, values }>
  const morphCurves = [];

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

    const ad = rigCtx.adapters[fidx];
    if (!ad) continue;

    if (ad.directPass) {
      const tr = {};
      if (pk > 0) {
        let posVals = new Float32Array(pv);
        if (lockRootXZ && ad.isRootMotionBone) {
          for (let k = 0; k < pk; k++) {
            posVals[k * 3] = 0;
            posVals[k * 3 + 2] = 0;
          }
        }
        tr.translation = { times: makeUniformTimes(pk, t0_p, dt_p), values: posVals };
      }
      if (rk > 0) {
        const rotVals = new Float32Array(rv);
        for (let k = 1; k < rk; k++) {
          const dot =
            rotVals[(k - 1) * 4] * rotVals[k * 4] +
            rotVals[(k - 1) * 4 + 1] * rotVals[k * 4 + 1] +
            rotVals[(k - 1) * 4 + 2] * rotVals[k * 4 + 2] +
            rotVals[(k - 1) * 4 + 3] * rotVals[k * 4 + 3];
          if (dot < 0) {
            rotVals[k * 4] = -rotVals[k * 4];
            rotVals[k * 4 + 1] = -rotVals[k * 4 + 1];
            rotVals[k * 4 + 2] = -rotVals[k * 4 + 2];
            rotVals[k * 4 + 3] = -rotVals[k * 4 + 3];
          }
        }
        tr.rotation = { times: makeUniformTimes(rk, t0_r, dt_r), values: rotVals };
      }
      if (sk > 0) {
        tr.scale = { times: makeUniformTimes(sk, t0_s, dt_s), values: new Float32Array(sv) };
      }
      if (tr.translation || tr.rotation || tr.scale) {
        nodeTracks.set(ad.nodeIdx, tr);
      }
    } else {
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
        outP[k * 3] = Number.isFinite(tmpV.x) ? tmpV.x : 0;
        outP[k * 3 + 1] = Number.isFinite(tmpV.y) ? tmpV.y : 0;
        outP[k * 3 + 2] = Number.isFinite(tmpV.z) ? tmpV.z : 0;

        if (!Number.isFinite(tmpQ.x) || !Number.isFinite(tmpQ.y) || !Number.isFinite(tmpQ.z) || !Number.isFinite(tmpQ.w)) {
          tmpQ.set(0, 0, 0, 1);
        }
        if (k > 0) {
          const prevDot =
            outR[(k - 1) * 4] * tmpQ.x +
            outR[(k - 1) * 4 + 1] * tmpQ.y +
            outR[(k - 1) * 4 + 2] * tmpQ.z +
            outR[(k - 1) * 4 + 3] * tmpQ.w;
          if (prevDot < 0) tmpQ.set(-tmpQ.x, -tmpQ.y, -tmpQ.z, -tmpQ.w);
        }
        outR[k * 4] = tmpQ.x;
        outR[k * 4 + 1] = tmpQ.y;
        outR[k * 4 + 2] = tmpQ.z;
        outR[k * 4 + 3] = tmpQ.w;

        outS[k * 3] = Number.isFinite(tmpS.x) ? tmpS.x : 1;
        outS[k * 3 + 1] = Number.isFinite(tmpS.y) ? tmpS.y : 1;
        outS[k * 3 + 2] = Number.isFinite(tmpS.z) ? tmpS.z : 1;
      }

      nodeTracks.set(ad.nodeIdx, {
        translation: { times, values: outP },
        rotation: { times, values: outR },
        scale: { times, values: outS },
      });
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

    if (mk === 0 || !mw) continue;
    let entries = rigCtx.morphNodesByLeaf.get(leafName);
    if (!entries) {
      for (const arr of rigCtx.morphNodesByLeaf.values()) {
        if (arr.some((e) => e.dict.has(chName))) {
          entries = arr;
          break;
        }
      }
    }
    if (!entries) continue;

    const times = makeUniformTimes(mk, t0_m, dt_m);
    const vals = new Float32Array(mw);
    for (const entry of entries) {
      const idx = entry.dict.get(chName);
      if (idx !== undefined) {
        morphCurves.push({
          entry,
          morphIdx: idx,
          channelName: chName,
          times,
          values: vals,
        });
      }
    }
  }

  return { sampleRate, duration: Math.max(duration, 0), nodeTracks, morphCurves };
}

function sampleScalarCurve(times, values, t) {
  const n = times.length;
  if (n === 0) return 0;
  if (n === 1 || t <= times[0]) return values[0];
  if (t >= times[n - 1]) return values[n - 1];
  const dt = times[1] - times[0];
  if (dt > 1e-6) {
    const f = (t - times[0]) / dt;
    const i0 = Math.max(0, Math.min(n - 2, Math.floor(f)));
    const alpha = Math.max(0, Math.min(1, f - i0));
    return values[i0] * (1 - alpha) + values[i0 + 1] * alpha;
  }
  // Fallback binary search
  let lo = 0;
  let hi = n - 1;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= t) lo = mid;
    else hi = mid;
  }
  const span = Math.max(1e-6, times[hi] - times[lo]);
  const a = (t - times[lo]) / span;
  return values[lo] * (1 - a) + values[hi] * a;
}

function tileTrackToDuration(trackObj, clipDur, masterDur, components, isQuat = false) {
  const { times, values } = trackObj;
  if (times.length === 1) {
    const outT = new Float32Array([0, masterDur]);
    const outV = new Float32Array(components * 2);
    for (let c = 0; c < components; c++) {
      outV[c] = values[c];
      outV[components + c] = values[c];
    }
    return { times: outT, values: outV };
  }
  if (clipDur <= 0.001 || Math.abs(clipDur - masterDur) < 0.02 || clipDur > masterDur) {
    return trackObj;
  }
  // Resample periodic facial bone track across masterDur at 30 Hz so facial loop seamlessly overlays body clip
  const fps = 30;
  const numFrames = Math.max(2, Math.round(masterDur * fps) + 1);
  const outT = new Float32Array(numFrames);
  const outV = new Float32Array(numFrames * components);
  const q0 = new THREE.Quaternion();
  const q1 = new THREE.Quaternion();

  for (let f = 0; f < numFrames; f++) {
    const t = Math.min(masterDur, (f / (numFrames - 1)) * masterDur);
    outT[f] = t;
    const localT = t % clipDur;
    const n = times.length;
    const step = Math.max(1e-5, times[1] - times[0]);
    const pos = Math.max(0, (localT - times[0]) / step);
    const i0 = Math.min(n - 2, Math.floor(pos));
    const alpha = Math.max(0, Math.min(1, pos - i0));

    if (isQuat) {
      q0.set(values[i0 * 4], values[i0 * 4 + 1], values[i0 * 4 + 2], values[i0 * 4 + 3]);
      q1.set(values[(i0 + 1) * 4], values[(i0 + 1) * 4 + 1], values[(i0 + 1) * 4 + 2], values[(i0 + 1) * 4 + 3]);
      q0.slerp(q1, alpha);
      if (f > 0) {
        const dot =
          outV[(f - 1) * 4] * q0.x +
          outV[(f - 1) * 4 + 1] * q0.y +
          outV[(f - 1) * 4 + 2] * q0.z +
          outV[(f - 1) * 4 + 3] * q0.w;
        if (dot < 0) q0.set(-q0.x, -q0.y, -q0.z, -q0.w);
      }
      outV[f * 4] = q0.x;
      outV[f * 4 + 1] = q0.y;
      outV[f * 4 + 2] = q0.z;
      outV[f * 4 + 3] = q0.w;
    } else {
      for (let c = 0; c < components; c++) {
        outV[f * components + c] =
          values[i0 * components + c] * (1 - alpha) +
          values[(i0 + 1) * components + c] * alpha;
      }
    }
  }
  return { times: outT, values: outV };
}

function sampleTrackVec3(trackObj, restVec, t, outVec) {
  if (!trackObj || !trackObj.times || trackObj.times.length === 0) {
    outVec.copy(restVec);
    return outVec;
  }
  const { times, values } = trackObj;
  const n = times.length;
  if (n === 1 || t <= times[0]) {
    outVec.set(values[0], values[1], values[2]);
    return outVec;
  }
  if (t >= times[n - 1]) {
    const b = (n - 1) * 3;
    outVec.set(values[b], values[b + 1], values[b + 2]);
    return outVec;
  }
  const dt = times[1] - times[0];
  let i0 = 0;
  let a = 0;
  if (dt > 1e-6) {
    const f = (t - times[0]) / dt;
    i0 = Math.max(0, Math.min(n - 2, Math.floor(f)));
    a = Math.max(0, Math.min(1, f - i0));
  } else {
    let lo = 0;
    let hi = n - 1;
    while (lo + 1 < hi) {
      const mid = (lo + hi) >> 1;
      if (times[mid] <= t) lo = mid;
      else hi = mid;
    }
    i0 = lo;
    a = (t - times[lo]) / Math.max(1e-6, times[hi] - times[lo]);
  }
  const b0 = i0 * 3;
  const b1 = b0 + 3;
  outVec.set(
    values[b0] * (1 - a) + values[b1] * a,
    values[b0 + 1] * (1 - a) + values[b1 + 1] * a,
    values[b0 + 2] * (1 - a) + values[b1 + 2] * a
  );
  return outVec;
}

const _fkSlerpQ = new THREE.Quaternion();
function sampleTrackQuat(trackObj, restQuat, t, outQuat) {
  if (!trackObj || !trackObj.times || trackObj.times.length === 0) {
    outQuat.copy(restQuat);
    return outQuat;
  }
  const { times, values } = trackObj;
  const n = times.length;
  if (n === 1 || t <= times[0]) {
    outQuat.set(values[0], values[1], values[2], values[3]).normalize();
    return outQuat;
  }
  if (t >= times[n - 1]) {
    const b = (n - 1) * 4;
    outQuat.set(values[b], values[b + 1], values[b + 2], values[b + 3]).normalize();
    return outQuat;
  }
  const dt = times[1] - times[0];
  let i0 = 0;
  let a = 0;
  if (dt > 1e-6) {
    const f = (t - times[0]) / dt;
    i0 = Math.max(0, Math.min(n - 2, Math.floor(f)));
    a = Math.max(0, Math.min(1, f - i0));
  } else {
    let lo = 0;
    let hi = n - 1;
    while (lo + 1 < hi) {
      const mid = (lo + hi) >> 1;
      if (times[mid] <= t) lo = mid;
      else hi = mid;
    }
    i0 = lo;
    a = (t - times[lo]) / Math.max(1e-6, times[hi] - times[lo]);
  }
  const b0 = i0 * 4;
  const b1 = b0 + 4;
  outQuat.set(values[b0], values[b0 + 1], values[b0 + 2], values[b0 + 3]);
  _fkSlerpQ.set(values[b1], values[b1 + 1], values[b1 + 2], values[b1 + 3]);
  if (outQuat.dot(_fkSlerpQ) < 0) {
    _fkSlerpQ.set(-_fkSlerpQ.x, -_fkSlerpQ.y, -_fkSlerpQ.z, -_fkSlerpQ.w);
  }
  outQuat.slerp(_fkSlerpQ, a).normalize();
  return outQuat;
}

/**
 * Per-Frame Forward-Kinematics In-Place Centering & Stick-to-Ground Stage Pinning:
 * Evaluates the character's animated skeleton chain at 30 Hz and shifts the common
 * skeleton root node (`Root` / `root`) rigidly in world space so:
 *   1. Horizontal (`X, Z`): Pelvis stays centered over the holographic pedestal (within ±2.5 cm
 *      unscaled hip weight-shift) — walking, sprinting, dodging, forward attack combos, and
 *      cutscene dashes NEVER leave the compact Volumetric screen!
 *   2. Vertical (`Y`): Lowest foot/toe sole (and sit-guard) sticks cleanly to the stage floor
 *      (`0 .. 3 cm` unscaled = `0 .. 6 mm` at 35 cm scale), preventing floor sinking as well as
 *      aerial jumps / horse-mount offsets from flying outside the Volumetric window!
 *   3. Detached prop/weapon/funnel bones under `Root` shift together with the body rigidly,
 *      preserving 100% exact hand-to-weapon alignment!
 */
function pinAnimationTracksToStageGround(mergedNodeTracks, rigCtx, masterDuration) {
  const rootNi = rigCtx.skeletonRootNodeIdx;
  const pelvisNi = rigCtx.pelvisNodeIdx;
  if (rootNi < 0 || pelvisNi < 0 || rigCtx.evalChainNodes.length === 0) return;

  const fps = 30;
  const numFrames = Math.max(2, Math.min(900, Math.round(masterDuration * fps) + 1));
  const outTimes = new Float32Array(numFrames);
  const outPos = new Float32Array(numFrames * 3);

  const wMats = new Map();
  for (const ni of rigCtx.evalChainNodes) {
    wMats.set(ni, new THREE.Matrix4());
  }

  const pTmp = new THREE.Vector3();
  const qTmp = new THREE.Quaternion();
  const sTmp = new THREE.Vector3();
  const locMat = new THREE.Matrix4();
  const corrRootWorld = new THREE.Matrix4();
  const parentInv = new THREE.Matrix4();
  const newLocalRoot = new THREE.Matrix4();

  const [restPx, , restPz] = rigCtx.restPelvisWorldPos;
  const maxSwayXZ = 0.025; // ±2.5 cm unscaled (~5 mm at 35 cm height)
  const maxStrideBounceY = 0.03; // 0 .. 3.0 cm unscaled (~6 mm at 35 cm height)

  for (let f = 0; f < numFrames; f++) {
    const t = numFrames > 1 ? (f / (numFrames - 1)) * masterDuration : 0;
    outTimes[f] = t;

    for (const ni of rigCtx.evalChainNodes) {
      const tr = mergedNodeTracks.get(ni);
      const rest = rigCtx.restTRS[ni];
      sampleTrackVec3(tr?.translation, rest.p, t, pTmp);
      sampleTrackQuat(tr?.rotation, rest.q, t, qTmp);
      sampleTrackVec3(tr?.scale, rest.s, t, sTmp);
      locMat.compose(pTmp, qTmp, sTmp);

      const pNi = rigCtx.parentOf[ni];
      const dstW = wMats.get(ni);
      if (pNi >= 0 && wMats.has(pNi)) {
        dstW.multiplyMatrices(wMats.get(pNi), locMat);
      } else {
        dstW.copy(locMat);
      }
    }

    const pelvisW = wMats.get(pelvisNi);
    const px = pelvisW.elements[12];
    const pz = pelvisW.elements[14];
    const dx = px - restPx;
    const dz = pz - restPz;
    const corrX = Math.max(-maxSwayXZ, Math.min(maxSwayXZ, dx)) - dx;
    const corrZ = Math.max(-maxSwayXZ, Math.min(maxSwayXZ, dz)) - dz;

    let minSoleY = Infinity;
    for (const sRef of rigCtx.soleRefNodes) {
      const sw = wMats.get(sRef.nodeIdx);
      if (!sw) continue;
      const soleY = sw.elements[13] - sRef.soleClearanceY;
      if (soleY < minSoleY) minSoleY = soleY;
    }
    let corrY = 0;
    if (Number.isFinite(minSoleY)) {
      const clampedSoleY = Math.max(0.0, Math.min(maxStrideBounceY, minSoleY));
      corrY = clampedSoleY - minSoleY;
    }

    corrRootWorld.copy(wMats.get(rootNi));
    corrRootWorld.elements[12] += corrX;
    corrRootWorld.elements[13] += corrY;
    corrRootWorld.elements[14] += corrZ;

    const pRoot = rigCtx.parentOf[rootNi];
    if (pRoot >= 0 && wMats.has(pRoot)) {
      parentInv.copy(wMats.get(pRoot)).invert();
      newLocalRoot.multiplyMatrices(parentInv, corrRootWorld);
    } else {
      newLocalRoot.copy(corrRootWorld);
    }

    newLocalRoot.decompose(pTmp, qTmp, sTmp);
    outPos[f * 3] = Number.isFinite(pTmp.x) ? pTmp.x : 0;
    outPos[f * 3 + 1] = Number.isFinite(pTmp.y) ? pTmp.y : 0;
    outPos[f * 3 + 2] = Number.isFinite(pTmp.z) ? pTmp.z : 0;
  }

  const prevRootTr = mergedNodeTracks.get(rootNi) || {};
  mergedNodeTracks.set(rootNi, {
    ...prevRootTr,
    translation: { times: outTimes, values: outPos },
  });
}

/**
 * Builds the complete synced PICO `.glb` binary + 30 Hz `BlendShapeControllerComponent` sidecar
 * timeline for the active character, body animation, layered facial animation, and shader mode.
 */
export async function buildSyncedPicoBundle({
  webShowcaseDir,
  gameCfg,
  charEntry,
  parsedEfa2,
  decodeClipToBinaryEfc1,
  bodyClipName,
  facialClipName,
  shaderMode = 'cel',
  lockRootXZ = true,
  pinToGround = true,
}) {
  const bundleKey = [
    gameCfg.id,
    charEntry.charId,
    bodyClipName || '__REST__',
    facialClipName || '__NONE__',
    shaderMode,
    lockRootXZ ? '1' : '0',
    pinToGround ? 'pin1' : 'pin0',
  ].join('|');

  if (lastBundleCache.key === bundleKey && lastBundleCache.glbBuffer) {
    return lastBundleCache;
  }

  const prepared = await getPreparedCharacterRig(webShowcaseDir, gameCfg, charEntry, parsedEfa2);
  const gltfJson = JSON.parse(prepared.baseGltfJsonStr);
  const rigCtx = prepared.rigCtx;

  applyPicoMaterialProfile(gltfJson, shaderMode);

  const bodyEfc1 = bodyClipName ? decodeClipToBinaryEfc1(parsedEfa2, bodyClipName) : null;
  const facialEfc1 =
    facialClipName && facialClipName !== bodyClipName
      ? decodeClipToBinaryEfc1(parsedEfa2, facialClipName)
      : null;

  const bodyEval = bodyEfc1 ? evaluateEfc1ToGltfTracks(bodyEfc1, rigCtx, lockRootXZ) : null;
  const facialEval = facialEfc1 ? evaluateEfc1ToGltfTracks(facialEfc1, rigCtx, false) : null;

  let masterDuration = 1.0;
  if (bodyEval && bodyEval.duration > 0.001) {
    masterDuration = bodyEval.duration;
  } else if (facialEval && facialEval.duration > 0.001) {
    masterDuration = facialEval.duration;
  } else if (bodyEval || facialEval) {
    // 1-frame static pose / facial emotion clips: give a clean 0.5s 2-keyframe duration so PICO playback always triggers
    masterDuration = 0.5;
  }
  masterDuration = Math.max(0.1, masterDuration);

  // Merge bone tracks (layered facial bone tracks cleanly override overlapping facial/ear joints)
  const mergedNodeTracks = new Map();
  if (bodyEval) {
    for (const [ni, tr] of bodyEval.nodeTracks.entries()) {
      mergedNodeTracks.set(ni, { ...tr });
    }
  }
  if (facialEval) {
    const fDur = facialEval.duration;
    for (const [ni, tr] of facialEval.nodeTracks.entries()) {
      const prev = mergedNodeTracks.get(ni) || {};
      mergedNodeTracks.set(ni, {
        translation: tr.translation ? tileTrackToDuration(tr.translation, fDur, masterDuration, 3, false) : prev.translation,
        rotation: tr.rotation ? tileTrackToDuration(tr.rotation, fDur, masterDuration, 4, true) : prev.rotation,
        scale: tr.scale ? tileTrackToDuration(tr.scale, fDur, masterDuration, 3, false) : prev.scale,
      });
    }
  }

  // Keep character centered on the volumetric pedestal and stuck to the ground across walks, dashes, jumps, and mounts
  if (pinToGround && mergedNodeTracks.size > 0) {
    pinAnimationTracksToStageGround(mergedNodeTracks, rigCtx, masterDuration);
  }

  // Merge morph target curves (facial layer overrides matching morph channels on body clip)
  const morphCurveMap = new Map(); // key: `${nodeIdx}:${morphIdx}` -> { curve, clipDur }
  if (bodyEval) {
    for (const mc of bodyEval.morphCurves) {
      morphCurveMap.set(`${mc.entry.nodeIdx}:${mc.morphIdx}`, { curve: mc, clipDur: bodyEval.duration });
    }
  }
  if (facialEval) {
    for (const mc of facialEval.morphCurves) {
      morphCurveMap.set(`${mc.entry.nodeIdx}:${mc.morphIdx}`, { curve: mc, clipDur: facialEval.duration });
    }
  }

  // Append animation accessors & bufferViews onto baseBinChunk
  if (!gltfJson.bufferViews) gltfJson.bufferViews = [];
  if (!gltfJson.accessors) gltfJson.accessors = [];
  const extraBuffers = [];
  let binOffset = prepared.baseBinChunk.length;

  function appendFloat32Accessor(float32Arr, type) {
    const pad = (4 - (binOffset % 4)) % 4;
    if (pad > 0) {
      extraBuffers.push(Buffer.alloc(pad, 0));
      binOffset += pad;
    }
    const rawBuf = Buffer.from(float32Arr.buffer, float32Arr.byteOffset, float32Arr.byteLength);
    const bvIdx = gltfJson.bufferViews.length;
    gltfJson.bufferViews.push({
      buffer: 0,
      byteOffset: binOffset,
      byteLength: rawBuf.length,
    });
    extraBuffers.push(rawBuf);
    binOffset += rawBuf.length;

    const comps = type === 'SCALAR' ? 1 : type === 'VEC3' ? 3 : 4;
    const count = float32Arr.length / comps;
    const acc = {
      bufferView: bvIdx,
      byteOffset: 0,
      componentType: 5126, // FLOAT
      count,
      type,
    };
    if (type === 'SCALAR' && count > 0) {
      let mn = Infinity;
      let mx = -Infinity;
      for (let i = 0; i < count; i++) {
        const v = float32Arr[i];
        if (v < mn) mn = v;
        if (v > mx) mx = v;
      }
      acc.min = [mn];
      acc.max = [mx];
    }
    const accIdx = gltfJson.accessors.length;
    gltfJson.accessors.push(acc);
    return accIdx;
  }

  const samplers = [];
  const channels = [];
  const timeAccessorCache = new Map();

  function getOrAddTimeAccessor(times) {
    if (times.length === 1) {
      // glTF 2.0 animation samplers work best across engines with >= 2 keyframes
      const twoT = new Float32Array([0, masterDuration]);
      const key = `2:0:${masterDuration.toFixed(5)}`;
      if (!timeAccessorCache.has(key)) {
        timeAccessorCache.set(key, { accIdx: appendFloat32Accessor(twoT, 'SCALAR'), duplicateSingle: true });
      }
      return timeAccessorCache.get(key);
    }
    const dtEst = times.length > 1 ? times[1] - times[0] : 0;
    const key = `${times.length}:${times[0].toFixed(5)}:${dtEst.toFixed(6)}:${times[times.length - 1].toFixed(5)}`;
    if (!timeAccessorCache.has(key)) {
      timeAccessorCache.set(key, { accIdx: appendFloat32Accessor(times, 'SCALAR'), duplicateSingle: false });
    }
    return timeAccessorCache.get(key);
  }

  for (const [nodeIdx, tr] of mergedNodeTracks.entries()) {
    for (const [pathName, spec] of [
      ['translation', { data: tr.translation, type: 'VEC3', comps: 3 }],
      ['rotation', { data: tr.rotation, type: 'VEC4', comps: 4 }],
      ['scale', { data: tr.scale, type: 'VEC3', comps: 3 }],
    ]) {
      if (!spec.data || spec.data.times.length === 0) continue;
      const tInfo = getOrAddTimeAccessor(spec.data.times);
      let outVals = spec.data.values;
      if (tInfo.duplicateSingle) {
        outVals = new Float32Array(spec.comps * 2);
        for (let c = 0; c < spec.comps; c++) {
          outVals[c] = spec.data.values[c];
          outVals[spec.comps + c] = spec.data.values[c];
        }
      }
      const outAcc = appendFloat32Accessor(outVals, spec.type);
      const sampIdx = samplers.length;
      samplers.push({
        input: tInfo.accIdx,
        interpolation: 'LINEAR',
        output: outAcc,
      });
      channels.push({
        sampler: sampIdx,
        target: { node: nodeIdx, path: pathName },
      });
    }
  }

  // Build compact 30 Hz sidecar morph timeline for BlendShapeControllerComponent (keeping gltfJson.animations[0]
  // 100% pure bone TRS channels so PICO Spatial SDK's C++ AnimationPlaybackController never conflicts on multi-primitive morph meshes!)
  const morphFps = 30;
  const morphFrameCount = Math.max(2, Math.min(900, Math.round(masterDuration * morphFps) + 1));
  const morphTimes = new Float32Array(morphFrameCount);
  for (let f = 0; f < morphFrameCount; f++) {
    morphTimes[f] = (f / (morphFrameCount - 1)) * masterDuration;
  }

  const sidecarMeshes = [];
  if (morphCurveMap.size > 0) {
    // Group active morph curves by morph mesh node
    const byNode = new Map();
    for (const item of morphCurveMap.values()) {
      const ni = item.curve.entry.nodeIdx;
      if (!byNode.has(ni)) byNode.set(ni, { entry: item.curve.entry, items: [] });
      byNode.get(ni).items.push(item);
    }

    for (const { entry, items } of byNode.values()) {
      const sidecarChannels = [];

      for (const { curve, clipDur } of items) {
        const mIdx = curve.morphIdx;
        const chFrames = new Array(morphFrameCount);
        for (let f = 0; f < morphFrameCount; f++) {
          const t = morphTimes[f];
          const sampleT =
            clipDur > 0.01 && clipDur < masterDuration - 0.02 ? t % clipDur : t;
          const rawW = sampleScalarCurve(curve.times, curve.values, sampleT);
          const w = Number.isFinite(rawW) ? Math.max(0, Math.min(1.5, rawW)) : 0;
          chFrames[f] = Math.round(w * 10000) / 10000;
        }
        sidecarChannels.push({
          index: mIdx,
          name: curve.channelName,
          weights: chFrames,
        });
      }

      sidecarMeshes.push({
        nodeName: entry.nodeName,
        meshName: entry.meshName,
        numTargets: entry.numTargets,
        channels: sidecarChannels,
      });
    }
  }

  // Ensure at least 1 valid rest-pose channel exists if T-pose / morph-only clip was chosen
  if (channels.length === 0) {
    const fallbackNi = rigCtx.defaultAnimTargetNode;
    const restQ = rigCtx.restTRS[fallbackNi]?.q || new THREE.Quaternion(0, 0, 0, 1);
    const tAcc = appendFloat32Accessor(new Float32Array([0, masterDuration]), 'SCALAR');
    const qAcc = appendFloat32Accessor(
      new Float32Array([restQ.x, restQ.y, restQ.z, restQ.w, restQ.x, restQ.y, restQ.z, restQ.w]),
      'VEC4'
    );
    samplers.push({ input: tAcc, interpolation: 'LINEAR', output: qAcc });
    channels.push({ sampler: 0, target: { node: fallbackNi, path: 'rotation' } });
  }

  gltfJson.animations = [
    {
      name: 'xr_active_clip',
      samplers,
      channels,
    },
  ];

  if (gltfJson.buffers?.[0]) {
    gltfJson.buffers[0].byteLength = binOffset;
  }

  const combinedBin = Buffer.concat([prepared.baseBinChunk, ...extraBuffers]);
  const glbBuffer = packGlbBuffer(gltfJson, combinedBin);

  const morphTimeline = {
    duration: +masterDuration.toFixed(4),
    fps: morphFps,
    frameCount: morphFrameCount,
    meshes: sidecarMeshes,
  };

  lastBundleCache = {
    key: bundleKey,
    glbBuffer,
    morphTimeline,
    duration: +masterDuration.toFixed(4),
    unscaledHeightMeters: rigCtx.unscaledHeightMeters,
  };
  return lastBundleCache;
}
