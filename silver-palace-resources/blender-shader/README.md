# Silver Palace — Blender 4.2+ NPR-PBR Anime Shader & EFA2 Motion Add-on

This folder provides a complete, dual-target (**`BLENDER_EEVEE_NEXT`** + **`Cycles`**) shader library and add-on faithfully reproducing **Silver Palace** (`白银之城`, Unreal Engine 5.4) character rendering in Blender 4.2+.

![Silver Palace Shader Preview](./shader_comparison_preview.png)
![Silver Palace Facial Expressions](./facial_expression_preview.png)

## Shader Node Groups Included

- **`NG_SP_Cel_Surface`**: Hybrid Anime Cel + Victorian PBR surface shader consuming `_D` (`BaseMap`), `_MRA` (`R=Metallic`, `G=Roughness`, `B=AO`), DirectX `_N` (`NormalMap`), `Anisotropy Mask` silk sheen, warm `DividingLine Color` subsurface terminator band, stylized Fresnel rim light, and metallic Principled reflection blending for brass/silver filigree and jewels.
- **`NG_SP_Cel_Face_SDF`**: Authentic anime SDF face shadow shader consuming `_SDF` (Green/Red distance fields + mirrored UV horizontal light interpolation), `_DynAO` left/right nose & brow dynamic ambient occlusion, and `_Specular` lip/nose highlight mask.
- **`NG_SP_Cel_Hair`**: Kajiya-Kay anisotropic anime hair shader with `CHANNEL_PACKED` `BaseMap` alpha handling (preventing UE5's `OpacityBrow` bangs translucency mask from darkening RGB) and view-space shifted angel-ring highlights.
- **`NG_SP_Eye_Pupil` + Cornea Matcap + LashShadow**: Multi-layer anime eye setup combining vivid unshadowed iris/pupil emission, view-space `MatcapMap` + catchlight `Cornea` translucent overlay, subtle `IrisRing` glow, and soft `BLEND_Modulate`-equivalent `LashShadow` upper-eyelid shading.
- **`NG_SP_DX_Normal`**: DirectX (`Y-`) to OpenGL/Blender (`Y+`, `1.0 - G`) tangent-space normal map converter.
- **`M_SP_Outline` + `SP_OutlineMask`**: Camera-ray backface-culled inverted-hull `Solidify` ink outlines with automatic KDTree eye/cornea/eyelash vertex-group masking so facial outlines stay delicate around the jaw and cheeks without darkening eyes.

## Add-on Installation (`silver_palace_shader_addon.py`)

1. In Blender 4.2+, open **Edit > Preferences > Add-ons > Install from Disk...** and select `silver_palace_shader_addon.py`.
2. Open **`View3D > Sidebar (N) > Silver Palace`** to:
   - Re-apply or customize **Silver Palace Anime Shaders** and **Outlines**.
   - Click **Sync Sun Light to SDF Face** to match facial SDF shadow direction to your scene's `SUN` light.
   - Load any body animation from `animations.efanim.gz` or layer any facial/morph animation from `facial_animations.efanim.gz` on top of active body motion via NLA.
