# NeroGameResource

A multi-project game 3D character asset, custom Blender NPR-PBR anime shader, and interactive WebGL2 showcase monorepo (**58 playable characters** and **34,520 decoded body & facial animations** across two games).

---

## Sub-Projects in This Repository

Git natively supports organizing multiple independent sub-projects inside a single repository (**monorepo directory layout**), allowing extracted asset archives and interactive tools to share files directly without duplicating gigabytes of models or managing separate `git submodule` pointers:

| Sub-Project | Path | Description |
| :--- | :--- | :--- |
| **1. Arknights: Endfield Resources** | [`./arknights-endfield-resources`](./arknights-endfield-resources) | All **37 playable operators'** rigged `LOD0` `.blend` & `.glb` models, **18,570 total animations** (**11,562** body avatar motions in `animations.efanim.gz` + **7,008** FACS facial & ear morph animations in `facial_animations.efanim.gz`), and the custom **Blender 4.2+ Anime / Cel Shader & Add-on** (`blender-shader/`). |
| **2. Silver Palace (`白银之城`) Resources** | [`./silver-palace-resources`](./silver-palace-resources) | All **21 playable heroes'** unified UE5.4 `LOD0` `.blend` & `.glb` models, **15,950 total animations** (**12,709** ACL-decoded movement & combat animations in `animations.efanim.gz` + **3,241** in-game & FACS MorphTarget facial/lip-sync animations in `facial_animations.efanim.gz`), and the custom **Blender 4.2+ Silver Palace NPR-PBR Anime Shader & Add-on** (`blender-shader/`). |
| **3. Multi-Game Interactive 3D Web Showcase** | [`./web-showcase`](./web-showcase) | Live **Node.js + Three.js (WebGL2)** web demonstration service showcasing all **58 playable characters** across **Arknights: Endfield** and **Silver Palace**, streaming all **34,520 body & facial animations** at 60 FPS with a live **Game Switcher**, **Facial-over-Body Layering**, Anime Cel shading, and ink outlines. |

---

## Quick Start

### 1. Run the Multi-Game Interactive 3D Web Showcase
```powershell
cd web-showcase
npm install
npm start
```
Open **http://localhost:3000** in your browser and use the top **Game Switcher** (`Arknights: Endfield` | `Silver Palace`) to browse all 58 characters, toggle **Anime Cel** vs **Standard PBR** shading, adjust outlines/lighting, and layer facial expressions live on top of any movement or combat animation.

### 2. Open Models & Use the Anime Shaders in Blender 4.2+
- **Arknights: Endfield:** Open any `arknights-endfield-resources/models/<char_id>_<Name>/<char_id>.blend` and install `arknights-endfield-resources/blender-shader/endfield_shader_addon.py` (`View3D > N > Endfield`).
- **Silver Palace (`白银之城`):** Open any `silver-palace-resources/models/<char_id>_<HeroName>/<char_id>.blend` and install `silver-palace-resources/blender-shader/silver_palace_shader_addon.py` (`View3D > N > Silver Palace`).
