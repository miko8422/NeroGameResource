# NeroGameResource — Multi-Game Interactive 3D Character, Shader & Motion Web Showcase

An interactive **Node.js + Three.js (WebGL2)** web service that renders all **58 playable characters** and streams all **34,520 body & facial animations** across both **Arknights: Endfield** (`37` operators, `18,570` animations) and **Silver Palace / 白银之城** (`21` heroes, `15,950` animations).

---

## Features

- **Instant Multi-Game Switcher:** Toggle live in the top header between **Arknights: Endfield** (`../arknights-endfield-resources/models/`) and **Silver Palace** (`../silver-palace-resources/models/`), or deep-link directly via `?game=silver-palace` or `?game=endfield`.
- **Searchable & Body-Type-Filterable Roster (58 Characters Total):** Live vertex, bone, mesh, and clip telemetry for every playable character.
- **Simultaneous Facial-over-Body Animation Layering:**
  - Dedicated **`Facial`** category tab with sub-filters for **Emotions**, **Phonemes & Lip-Sync Visemes**, **Blinks & Speak Loops**, **Combat Expressions**, **Ear Morphs**, and **Story / Cutscene Performances**.
  - **Layer Facial on Body** mode overlays any facial clip simultaneously onto any active locomotion, idle, UI, or battle body motion at 60 FPS, with dynamic head-bone-targeted **`Face`** camera framing.
- **In-Game Anime Cel Shader + Outlines in WebGL2:**
  - Toggle live between **Anime Cel** (custom cel ramp, warm subsurface shadow terminator, luminous iris + translucent cornea catchlight pass, and stylized Fresnel rim light) and **Standard PBR**.
  - Real-time **Inverted-Hull Ink Outlines** (`OutlineEffect`), adjustable **Key Light Angle**, **Camera Presets** (`Full`, `Face`, `Wide`), **Turntable**, **Skeleton Bone Overlay**, and **Lock Root XZ**.

---

## Running Locally

```powershell
cd web-showcase
npm install
npm start
```

Open **http://localhost:3000** in your browser (or `http://localhost:3000/?game=silver-palace`).

---

## REST API Endpoints

| Endpoint | Description |
| :--- | :--- |
| `GET /api/games` | List of configured game archives (`endfield`, `silver-palace`), character counts, and animation totals. |
| `GET /api/characters?game=<gameId>` | Master manifest of playable characters, rig stats, and file paths for the selected game. |
| `GET /api/characters/:charId/model.glb?game=<gameId>` | Streams the upright rigged `LOD0` glTF 2.0 binary (`model/gltf-binary`). |
| `GET /api/characters/:charId/animations?game=<gameId>` | Returns the rig rest-frame table (`frames`) and full body + facial clip catalog (`clips`). |
| `GET /api/characters/:charId/animations/:clipName?game=<gameId>` | Streams the decoded `EFC1` binary keyframe buffer (`Float32Array` bone + morph tracks). |
| `GET /api/characters/:charId/materials.json?game=<gameId>` | Original extracted in-game shader properties and texture bindings. |
