# Silver Palace (`白银之城`) — Playable Hero 3D Models, Movement & Facial Animations & Blender Anime Shader

This sub-project contains all **21 user-playable heroes'** unified `LOD0` rigged 3D character models unpacked from **Silver Palace** (`白银之城`, Unreal Engine 5.4), their complete **ACL-decoded movement & combat animations** (`animations.efanim.gz`), **in-game + FACS MorphTarget facial expressions & lip-sync animations** (`facial_animations.efanim.gz`), and a custom **Blender 4.2+ NPR-PBR Anime Shader & Add-on** reproducing Silver Palace's Victorian anime rendering style.

![Silver Palace Blender Anime Shader](./blender-shader/shader_comparison_preview.png)
![Silver Palace Facial Expressions](./blender-shader/facial_expression_preview.png)

---

## Directory Layout

```text
silver-palace-resources/
├── blender-shader/
│   ├── SilverPalace_Anime_Shader.blend  # Reusable Blender 4.2+ Asset Library (Surface, Kajiya Hair, SDF Face, Eye, DX->GL Normal, Outline)
│   ├── silver_palace_shader_addon.py    # Installable Blender 4.2+ Add-on (View3D > N > Silver Palace)
│   ├── shader_comparison_preview.png    # Headless BLENDER_EEVEE_NEXT 4-panel shader & motion render
│   ├── facial_expression_preview.png    # 4-panel facial MorphTarget expression verification render (Laugh, Angry, Wink, Shock)
│   └── README.md                        # Silver Palace shader architecture & usage guide
└── models/
    ├── characters_manifest.json         # Master index of all 21 playable heroes, stats & animation counts
    └── <char_id>_<HeroName>/            # One folder per playable hero (21 total)
        ├── <char_id>.blend              # Unified Blender 4.2+ model (Anime Shader + Eye-Masked Outlines + Packed PNGs + StandIdle)
        ├── <char_id>.glb                # Upright rigged glTF 2.0 binary (WebP textures + OpenGL Y+ normals + 85–145 facial Shape Keys)
        ├── animations.efanim.gz         # Compact EFA2 movement bank (locomotion, battle skills, UI & plot interactions)
        ├── animations_index.json        # Searchable catalog of movement clips, durations, frame counts & categories
        ├── facial_animations.efanim.gz  # Compact EFA2 facial bank (in-game facial/brow/mouth/pupil clips + FACS emotion & phoneme presets)
        ├── facial_animations_index.json # Searchable catalog of facial clips & MorphTarget track counts
        └── materials.json               # Extracted UE5 MaterialInstance parameters, colors, scalars & texture slot mappings
```

---

## Playable Hero Roster (21 Heroes)

| ID | Hero Name | CN Name | Body Type |
| :--- | :--- | :--- | :--- |
| `sp_1001_munin` | **Munin** (Detective F) | 雾宁·侦探 | Maiden |
| `sp_1002_hugin` | **Hugin** (Detective M) | 海基·侦探 | Guy |
| `sp_1003_firtho` | **Firtho** | 法索·医生 | Lady |
| `sp_1004_alf` | **Alf** | 阿芙·女仆 | Girl |
| `sp_1005_grimm` | **Grimm** | 格林·记者 | Boy |
| `sp_1006_lorin` | **Lorin** | 劳伦·警长 | Man |
| `sp_1007_argos` | **Argos** | 尔阁·酒保 | Guy |
| `sp_1008_bentham` | **Bentham** | 边沁·秘书 | Lady |
| `sp_1009_lisa` | **Captain Kaboom** (`Lisa`) | 咯噔队长·维修工 | Child |
| `sp_1010_skink` | **Skink** | 蓝舌·军师 | Man |
| `sp_1011_cordelia` | **Cordelia** | 考狄莱·坏学生 | Girl |
| `sp_1013_susan` | **Susan** | 梭闪·信使 | Maiden |
| `sp_1014_faessy` | **Feys** (`Faessy`) | 菲斯·招待 | Maiden |
| `sp_1016_guna` | **Gucia** (`Guna`) | 古科·学徒 | Girl |
| `sp_1501_ashley` | **Ashley** | 安希尔·灰姑娘 | Lady |
| `sp_1502_gratia` | **Gratia** | 库拉蒂·骑士 | Lady |
| `sp_1503_rex` | **Rex** | 雷可司·督察 | Guy |
| `sp_1504_rosy` | **Red Rose** (`Rosy`) | 红蔷薇·舞者 | Lady |
| `sp_1505_cynthia` | **Cynthia II** | 馨西亚二世·千金 | Child |
| `sp_1507_morgane` | **Morgane** | 摩戈·守墓人 | Lady |
| `sp_1509_tinsley` | **Tinsley** | 汀思黎·优等生 | Girl |

---

## Using the Models, Shader & Animations in Blender 4.2+

1. **Immediate Rendering & Playback:**
   - Open any `models/<char_id>_<HeroName>/<char_id>.blend` in **Blender 4.2+**.
   - Switch viewport shading to **Material Preview** or **Rendered (`EEVEE Next`)** and press **`Spacebar`** — every `.blend` merges all modular UE5 character parts (`Body01`, `Face01`, `Hair01`, `Hat01`/`Fur01`) onto one unified skeleton, packs all textures, applies Silver Palace NPR-PBR Anime Shaders & Eye-Masked Outlines, and pre-loads the hero's `StandIdle` motion.
2. **Loading Movement & Layered Facial Animations (`View3D > N > Silver Palace`):**
   - Install `blender-shader/silver_palace_shader_addon.py` via **Edit > Preferences > Add-ons > Install from Disk...**.
   - Open the 3D Viewport sidebar (**`N` > `Silver Palace`**):
     - **Movement Animations:** Pick any clip name from `animations_index.json` (`3c`, `battle`, `ui`, `interact`) and click **Load & Play Clip** or **Load All Clips**.
     - **Facial & Morph Layering:** Pick any clip name from `facial_animations_index.json` (`Facial_Emotion_*`, `Facial_Blink_*`, `Facial_Pose_*`, `Facial_Story_*`), keep **Layer Facial Over Active Body Motion** checked, and click **Play Facial** to layer facial expressions, eye gaze/pupil motions, blinks, and lip-sync visemes live on top of any movement clip!
