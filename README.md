# NeroGameResource

A multi-project game 3D character asset, custom Blender NPR-PBR anime shader, and interactive WebGL2 showcase monorepo (**58 playable characters** and **34,520 decoded body & facial animations** across two games).

---

## Sub-Projects in This Repository

Git natively supports organizing multiple independent sub-projects inside a single repository (**monorepo directory layout**), allowing extracted asset archives and interactive tools to share files directly without duplicating gigabytes of models or managing separate `git submodule` pointers:

| Sub-Project | Path | Description |
| :--- | :--- | :--- |
| **1. Arknights: Endfield Resources** | [`./arknights-endfield-resources`](./arknights-endfield-resources) | All **37 playable operators'** rigged `LOD0` `.blend` & `.glb` models, **18,570 total animations** (**11,562** body avatar motions in `animations.efanim.gz` + **7,008** FACS facial & ear morph animations in `facial_animations.efanim.gz`), and the custom **Blender 4.2+ Anime / Cel Shader & Add-on** (`blender-shader/`). |
| **2. Silver Palace (`白银之城`) Resources** | [`./silver-palace-resources`](./silver-palace-resources) | All **21 playable heroes'** unified UE5.4 `LOD0` `.blend` & `.glb` models, **15,950 total animations** (**12,709** ACL-decoded movement & combat animations in `animations.efanim.gz` + **3,241** in-game & FACS MorphTarget facial/lip-sync animations in `facial_animations.efanim.gz`), and the custom **Blender 4.2+ Silver Palace NPR-PBR Anime Shader & Add-on** (`blender-shader/`). |
| **3. Multi-Game Interactive 3D Web Showcase** | [`./web-showcase`](./web-showcase) | Live **Node.js + Three.js (WebGL2)** web demonstration & PICO XR companion service showcasing all **58 playable characters** across **Arknights: Endfield** and **Silver Palace**, streaming all **34,520 body & facial animations** at 60 FPS with live **PICO Shared-Space XR Sync** (`/api/xr/*`). |
| **4. PICO OS 6 Shared-Space Volumetric Showcase** | [`./pico-spatial-showcase`](./pico-spatial-showcase) | Native **Kotlin + Jetpack Compose (`PICO Spatial SDK 6.3.4`) Shared-Space Volumetric (`Form.Volumetric`)** VR/MR app that floats a transparent stereoscopic 3D avatar stage **right alongside PICO Connect / Virtual Desktop PC Streaming**, syncing live with `web-showcase` (`:3000`). |

---

## Quick Start

### 1. Run the Multi-Game Interactive 3D Web Showcase
```powershell
cd web-showcase
npm install
npm start
```
Open **http://localhost:3000** in your browser and use the top **Game Switcher** (`Arknights: Endfield` | `Silver Palace`) to browse all 58 characters, toggle **Anime Cel** vs **Standard PBR** shading, adjust outlines/lighting, and layer facial expressions live on top of any movement or combat animation.

### 2. Run Alongside PC Streaming in PICO OS 6 Headset (`pico-spatial-showcase`)
While `web-showcase` is running on port `3000` and you are streaming your PC desktop into your PICO headset:
```powershell
cd pico-spatial-showcase
.\deploy-pico.ps1 -TargetIpPort <PICO_WIFI_IP>:5555
```
Place the transparent Shared-Space 3D avatar stage right beside your streamed PC window — clicking any character, motion, facial expression, shader mode, or timeline position on your streamed PC browser updates the 3D stereoscopic avatar in VR automatically.

### 3. Open Models & Use the Anime Shaders in Blender 4.2+
- **Arknights: Endfield:** Open any `arknights-endfield-resources/models/<char_id>_<Name>/<char_id>.blend` and install `arknights-endfield-resources/blender-shader/endfield_shader_addon.py` (`View3D > N > Endfield`).
- **Silver Palace (`白银之城`):** Open any `silver-palace-resources/models/<char_id>_<HeroName>/<char_id>.blend` and install `silver-palace-resources/blender-shader/silver_palace_shader_addon.py` (`View3D > N > Silver Palace`).
