# Arknights: Endfield — Playable Character 3D Models, Motions & Blender Anime Shader

This sub-project contains all **37 user-playable operators'** rigged `LOD0` 3D character models, **11,562 decoded avatar animations**, and a custom **Blender 4.2+ NPR-PBR Anime / Cel Shader & Add-on** reproducing the game's visual rendering style.

![Endfield Blender Anime Cel Shader](./blender-shader/shader_comparison_preview.png)

---

## Directory Layout

```text
arknights-endfield-resources/
├── blender-shader/
│   ├── Endfield_Anime_Shader.blend      # Reusable Blender 4.2+ Asset Library (Cel, SDF Face, Matcap Iris, Outline)
│   ├── endfield_shader_addon.py         # Installable Blender 4.2+ Add-on (View3D > N > Endfield)
│   ├── shader_comparison_preview.png    # Headless BLENDER_EEVEE_NEXT verification render
│   └── README.md                        # Shader architecture & installation guide
└── models/
    ├── characters_manifest.json         # Master index of all 37 operators, stats & animation counts
    └── <char_id>_<OperatorName>/        # One folder per playable character (37 total)
        ├── <char_id>.blend              # Pre-shaded Blender 4.2+ model (Anime Cel Shader + Outlines + Packed PNGs + idle_loop)
        ├── <char_id>.glb                # Upright rigged glTF 2.0 binary (WebP textures + skinning + facial Shape Keys)
        ├── animations.efanim.gz         # Compact EFA2 motion bank containing all 291–382 avatar animations
        ├── animations_index.json        # Full searchable catalog of clips, durations, frame counts & categories
        └── materials.json               # Extracted in-game material parameters & texture slot mappings
```

---

## Using the Models, Shader & Animations in Blender 4.2+

1. **Immediate Rendering & Playback:**
   - Open any `models/<char_id>_<Name>/<char_id>.blend` in **Blender 4.2+**.
   - Switch viewport shading to **Material Preview** or **Rendered (`EEVEE Next`)** and press **`Spacebar`** — every `.blend` already has all textures packed, BC5 normal maps reconstructed, Endfield Anime Cel Shaders & Inverted-Hull Outlines applied, and the default `idle_loop` motion ready to play.
2. **Loading Any of the 300+ Avatar Animations (`animations.efanim.gz`):**
   - Install `blender-shader/endfield_shader_addon.py` via **Edit > Preferences > Add-ons > Install from Disk...** (or run the embedded `endfield_shader_addon.py` text block inside the `.blend`).
   - Open the 3D Viewport sidebar (**`N` > `Endfield`**):
     - Browse clip names in `animations_index.json` (categories: `3c` locomotion, `battle` attacks/skills/ultimates, `ui` character screen/gacha poses, `interact`).
     - Paste a clip name and click **Load & Play Clip**, or click **Load All 300+** to unpack the entire motion bank into Blender Armature & ShapeKey Actions in seconds.
