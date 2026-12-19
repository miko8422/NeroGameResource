# Arknights: Endfield — Blender 4.2+ Anime / Cel Shader & Animation Toolkit

This directory provides a custom **NPR-PBR Hybrid Anime / Cel Shader Library** and **Blender Add-on** designed to reproduce the in-game visual style of *Arknights: Endfield* inside **Blender 4.2+ (`EEVEE Next` & `Cycles`)**, alongside an instant loader for each character's 300+ avatar animation clips (`animations.efanim.gz`).

![Endfield Anime Shader Preview](./shader_comparison_preview.png)

---

## Included Files

| File | Description |
| :--- | :--- |
| `Endfield_Anime_Shader.blend` | Standalone Blender 4.2+ Asset Library containing reusable Shader Node Groups (`NG_Endfield_Cel_Surface`, `NG_Endfield_Cel_Face_SDF`, `NG_Endfield_Cel_Iris`, `M_Endfield_Outline`) marked as Blender Assets, plus 3 demo shader spheres. |
| `endfield_shader_addon.py` | Installable Blender 4.2+ Add-on (`View3D > Sidebar (N) > Endfield`) providing 1-click material setup, inverted-hull outline controls, Sun-to-SDF face light syncing, and `animations.efanim.gz` (`EFA2`) clip loading. |
| `shader_comparison_preview.png` | Headless `BLENDER_EEVEE_NEXT` verification render showing SDF anime face lighting, eye matcap catchlights, cel-stepped outfit PBR/metallic shading, and ink outlines across portrait, idle, run, and battle poses. |

---

## Key Visual Features (Matching In-Game Rendering)

1. **`NG_Endfield_Cel_Face_SDF` (Authentic SDF Anime Face Shading):**
   - Samples the game's directional signed-distance face lightmap (`*_face_01_SDF.png`, Blue 180° channel + mirrored UV) and `*_face_01_hl_M.png` highlight mask.
   - Produces clean anime triangle cheek shadows and warm subsurface shadow terminators without mesh-normal artifacts around the nose or mouth.
   - Syncs dynamically to your scene's `SUN` key light via **Sync Sun Light to SDF Face** in the add-on panel.
2. **`NG_Endfield_Cel_Iris` (Luminous Anime Eyes + Camera Matcap Sparkle):**
   - Transforms surface normals from `WORLD` to `CAMERA` space to project `T_actor_common_matcap_*_D.png` specular eye sparkles onto the iris regardless of viewing angle.
3. **`NG_Endfield_Cel_Surface` (Hybrid Cel + Metallic PBR + Rim Light):**
   - **EEVEE Next:** Evaluates lighting via `Diffuse BSDF -> Shader to RGB`, modulates by `_MetallicGlossMap` (`*_P.png` Green = AO), applies smoothstepped cel-band thresholding with HSV saturation-boosted shadows and a warm subsurface terminator band, blends metallic armor/weapon reflections (`*_P.png` Red = Metallic, `1 - Alpha` = Roughness), adds lit-side Fresnel rim highlights, and reconstructs 2-channel BC5 tangent normal maps (`*_N.png`).
   - **Cycles Fallback:** Dual-target Material Output automatically routes to a stylized Principled BSDF fallback when switching the render engine to Cycles.
4. **`M_Endfield_Outline` (Camera-Ray Inverted-Hull Ink Outlines):**
   - Applies backface-culled `Solidify` modifiers (finer `0.45x` line weight on faces, crisp `1.0x` ink outlines on hair and outfits) gated by `Geometry.Backfacing * LightPath.IsCameraRay` so outlines never cast unwanted self-shadows in EEVEE Next or Cycles.

---

## Quick Start in Blender 4.2+

### Option A: Open Any Pre-Shaded Character `.blend` Directly
Every character `.blend` in `../models/<char_id>_<Name>/<char_id>.blend` comes **pre-configured** with:
- All Endfield Anime Cel Shaders, packed textures, and Inverted-Hull Outlines applied.
- Default `idle_loop` animation loaded (press `Spacebar` in `Material Preview` or `Rendered` viewport mode to play immediately).
- `endfield_shader_addon.py` embedded in the `.blend` Text Editor.

### Option B: Install the Add-on & Load Any of the 300+ Animations
1. Open Blender 4.2+, go to **Edit > Preferences > Add-ons > Install from Disk...**, and select `endfield_shader_addon.py`.
2. Enable **Arknights: Endfield Anime Shader & Animation Toolkit**.
3. Open a character `.blend` and press **`N`** in the 3D Viewport to open the **Endfield** sidebar tab:
   - **Apply Endfield Anime Cel Shader:** Re-builds or refreshes all character materials and outlines.
   - **Outlines / Width:** Toggle anime ink outlines on/off or adjust line thickness in real time.
   - **Sync Sun Light to SDF Face:** Aligns the SDF cheek shadow threshold to your active `SUN` light direction.
   - **Avatar Animation Bank (`animations.efanim.gz`):** Enter any clip name (listed in `animations_index.json`, e.g. `A_actor_pelica_battle_attack_01` or `A_actor_girl_run_loop`) and click **Load & Play Clip**, or click **Load All 300+** to unpack every motion clip into Blender Actions at once.

### Option C: Reuse the Shader Node Groups on Your Own Models
1. In your own Blender project, go to **File > Append...** (or add this folder as an **Asset Library** in Preferences > File Paths).
2. Open `Endfield_Anime_Shader.blend > NodeTree` and append:
   - `NG_Endfield_Cel_Surface` (hair, skin, clothing, armor, props)
   - `NG_Endfield_Cel_Face_SDF` (anime faces with an SDF map)
   - `NG_Endfield_Cel_Iris` (eyes with camera-space matcap catchlight)
   - `Material > M_Endfield_Outline` (for inverted-hull `Solidify` outlines with `Offset = 1.0`, `Flip Normals = True`, `Fill Rim = False`)
