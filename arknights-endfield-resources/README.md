# Arknights: Endfield — Playable Character 3D Models, Body & Facial Motions & Blender Anime Shader

This sub-project contains all **37 user-playable operators'** rigged `LOD0` 3D character models, **18,570 decoded animations** (**11,562** body avatar motions + **7,008** `SkeletalMorph` FACS facial & ear animations), and a custom **Blender 4.2+ NPR-PBR Anime / Cel Shader & Add-on** reproducing the game's visual rendering style.

![Endfield Blender Anime Cel Shader](./blender-shader/shader_comparison_preview.png)
![Endfield Decoded Facial Expressions](./blender-shader/facial_expression_preview.png)

---

## Directory Layout

```text
arknights-endfield-resources/
├── blender-shader/
│   ├── Endfield_Anime_Shader.blend      # Reusable Blender 4.2+ Asset Library (Cel, SDF Face, Matcap Iris, Outline)
│   ├── endfield_shader_addon.py         # Installable Blender 4.2+ Add-on (View3D > N > Endfield)
│   ├── shader_comparison_preview.png    # Headless BLENDER_EEVEE_NEXT shader verification render
│   ├── facial_expression_preview.png    # 4-panel FACS facial expression verification render (Happy, Angry, Blink, Combat)
│   └── README.md                        # Shader architecture & installation guide
└── models/
    ├── characters_manifest.json         # Master index of all 37 operators, stats & body/facial animation counts
    └── <char_id>_<OperatorName>/        # One folder per playable character (37 total)
        ├── <char_id>.blend              # Pre-shaded Blender 4.2+ model (Anime Cel Shader + Outlines + Packed PNGs + idle_loop)
        ├── <char_id>.glb                # Upright rigged glTF 2.0 binary (WebP textures + skinning + facial Shape Keys)
        ├── animations.efanim.gz         # Compact EFA2 body motion bank (291–382 locomotion, battle, UI & interact clips)
        ├── animations_index.json        # Searchable catalog of body clips, durations, frame counts & categories
        ├── facial_animations.efanim.gz  # Compact EFA2 FACS facial & ear bank (emotions, lip-sync phonemes, blinks, combat & story clips)
        ├── facial_animations_index.json # Searchable catalog of facial & ear morph clips and FACS controller counts
        └── materials.json               # Extracted in-game material parameters & texture slot mappings
```

---

## Using the Models, Shader & Body + Facial Animations in Blender 4.2+

1. **Immediate Rendering & Playback:**
   - Open any `models/<char_id>_<Name>/<char_id>.blend` in **Blender 4.2+**.
   - Switch viewport shading to **Material Preview** or **Rendered (`EEVEE Next`)** and press **`Spacebar`** — every `.blend` already has all textures packed, BC5 normal maps reconstructed, Endfield Anime Cel Shaders & Inverted-Hull Outlines applied, and the default `idle_loop` motion ready to play.
2. **Loading Body & Facial Animations (`animations.efanim.gz` & `facial_animations.efanim.gz`):**
   - Install `blender-shader/endfield_shader_addon.py` via **Edit > Preferences > Add-ons > Install from Disk...** (or run the embedded `endfield_shader_addon.py` text block inside the `.blend`).
   - Open the 3D Viewport sidebar (**`N` > `Endfield`**):
     - **Body Motions:** Browse clip names in `animations_index.json` (`3c`, `battle`, `ui`, `interact`) and click **Load & Play Clip** or **Load All 300+**.
     - **Facial & Ear Morph Layering:** Browse clip names in `facial_animations_index.json` (`Facial_Emotion_*`, `Facial_Pose_*`, `Facial_Anim_*`, `Facial_Battle_*`, `Facial_Ear_*`, `Facial_Story_*`), keep **Layer Facial Over Active Body Motion** checked, and click **Play Facial** to layer anime emotions, blinks, lip-sync phonemes, ear twitches, or story performances live over any body motion via Blender NLA!
