# NeroGameResource — Interactive 3D Character, Body & Facial Animation Web Showcase

An interactive **Node.js + Three.js (WebGL2)** web service that renders all **37 playable operators** and streams any of their **18,570 animations** (**11,562** body motions + **7,008** FACS facial & ear morph animations) directly from `../arknights-endfield-resources/models/`.

---

## Features

- **Full 37-Operator Roster:** Searchable and body-type-filterable (`Girl`, `Lady`, `Boy`, `Gentleman`, `TallMale`, `LittleBoy`, `Loli`, `Panda`) operator directory with live vertex, bone, and clip telemetry.
- **Live FACS Facial Animation & Simultaneous Facial-over-Body Layering:**
  - Dedicated **`Facial`** category tab with sub-filters for **Emotions** (`Happy`, `Angry`, `Tsundere`, `Shy`, `Sad`, `Surprised`...), **Phonemes & Lip-Sync Visemes** (`A, I, U, E, O`), **Blinks & Speak Loops**, **Combat Facial Expressions**, **Ear Morphs**, and **Story / Cutscene Performances**.
  - **Layer Facial on Body** mode overlays any facial & ear clip simultaneously onto any active locomotion, idle, UI, or battle body motion at 60 FPS, with dynamic `Bip001_Head`-targeted **`Face`** camera framing.
- **In-Game Anime Cel Shader + Outlines in WebGL2:**
  - Toggle live between **Anime Cel** (custom cel ramp with warm subsurface shadow terminator, luminous iris pass, and stylized Fresnel rim light) and **Standard PBR**.
  - Real-time **Inverted-Hull Ink Outlines** (`OutlineEffect`) with adjustable outline width and thinner delicate lines on character faces.
  - Adjustable **Key Light Angle** (`-180°` to `+180°`), **Camera Presets** (`Full`, `Face`, `Wide`), **Turntable**, **Skeleton Bone Overlay**, and **Lock Root XZ** (in-place locomotion inspection).
- **Zero-Duplication Fast Motion Streaming (`EFA2` -> `EFC1`):**
  - `server.mjs` gunzips and LRU-caches both `animations.efanim.gz` and `facial_animations.efanim.gz` on demand, decoding requested clips (~85 FACS facial joints + ear bones + BlendShape morph tracks) into 4-byte-aligned `Float32Array` binary streams in `< 2 ms`.
  - Exact 4x4 rest-pose basis conjugation ($M_{\text{glb}} = L \cdot M_{\text{efa}} \cdot R$) drives `THREE.AnimationMixer` at 60 FPS with play/pause, timeline scrubbing, loop toggle, and playback speed (`0.25x`–`2.0x`).

---

## Running Locally

```powershell
cd web-showcase
npm install
npm start
```

Then open **http://localhost:3000** in your browser (or set `PORT=8080` to use a custom port).

---

## REST API Endpoints

| Endpoint | Description |
| :--- | :--- |
| `GET /api/characters` | Master manifest of all 37 playable characters, rig stats, and file paths. |
| `GET /api/characters/:charId/model.glb` | Streams the upright rigged `LOD0` glTF 2.0 binary (`model/gltf-binary`). |
| `GET /api/characters/:charId/animations` | Returns the rig rest-frame table (`frames`) and full clip list (`clips`: `3c`, `battle`, `ui`, `interact`). |
| `GET /api/characters/:charId/animations/:clipName` | Streams the decoded `EFC1` binary keyframe buffer (`Float32Array` bone + morph tracks). |
| `GET /api/characters/:charId/materials.json` | Original extracted in-game shader properties and texture bindings. |
