# NeroGameResource

A multi-project game 3D asset, custom shader, and interactive web showcase monorepo.

---

## Sub-Projects in This Repository

Git natively supports organizing multiple independent sub-projects inside a single repository (**monorepo directory layout**), allowing extracted asset archives and interactive tools to share files directly without duplicating gigabytes of models or managing separate `git submodule` pointers:

| Sub-Project | Path | Description |
| :--- | :--- | :--- |
| **1. Arknights: Endfield Resources** | [`./arknights-endfield-resources`](./arknights-endfield-resources) | All **37 playable operators'** rigged `LOD0` `.blend` & `.glb` models, **18,570 total animations** (**11,562** body avatar motions in `animations.efanim.gz` + **7,008** FACS facial & ear morph animations in `facial_animations.efanim.gz`), and the custom **Blender 4.2+ Anime / Cel Shader & Add-on** (`blender-shader/`). |
| **2. Interactive 3D Web Showcase** | [`./web-showcase`](./web-showcase) | Live **Node.js + Three.js (WebGL2)** web demonstration service showcasing all 37 character models and streaming all 18,570 body & facial animations at 60 FPS with real-time **Facial-over-Body Layering**, Anime Cel shading, and ink outlines. |

*(Additional game resource sub-projects can be added alongside `arknights-endfield-resources/` as sibling folders.)*

---

## Quick Start

### 1. Run the Interactive 3D Web Showcase
```powershell
cd web-showcase
npm install
npm start
```
Open **http://localhost:3000** in your browser to browse all 37 operators, switch between **Anime Cel** and **Standard PBR** shading, adjust outlines/lighting, and play or scrub through any of the 11,562 motions.

### 2. Open Models & Use the Anime Shader in Blender 4.2+
- Open any `arknights-endfield-resources/models/<char_id>_<Name>/<char_id>.blend` directly in **Blender 4.2+ (`EEVEE Next`)**.
- Install `arknights-endfield-resources/blender-shader/endfield_shader_addon.py` in Blender (**Edit > Preferences > Add-ons > Install from Disk...**) to adjust outlines, sync SDF face shadows to your Sun light, or load any animation clip from `animations.efanim.gz` via **`View3D > N > Endfield`**.
- Or append the standalone shader node groups (`NG_Endfield_Cel_Surface`, `NG_Endfield_Cel_Face_SDF`, `NG_Endfield_Cel_Iris`, `M_Endfield_Outline`) from `arknights-endfield-resources/blender-shader/Endfield_Anime_Shader.blend` into your own projects.
