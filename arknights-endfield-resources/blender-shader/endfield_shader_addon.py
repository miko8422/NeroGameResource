bl_info = {
    "name": "Arknights: Endfield Anime Shader & Animation Toolkit",
    "author": "NeroGameResource Pipeline",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > Endfield",
    "description": "In-game style Anime/Cel NPR-PBR Hybrid Shaders (SDF Face, Matcap Iris, Rim, Inverted-Hull Outlines) and EFA2 Animation Loader for Arknights: Endfield models",
    "category": "Material",
}

import bpy
import gzip
import json
import math
import os
import struct
import time
import numpy as np
from mathutils import Matrix, Vector, Quaternion


# ---------------------------------------------------------------------------
# Node Helper Utilities (Blender 4.2+ safe socket binding)
# ---------------------------------------------------------------------------

def _rgba_Mix(nt, blend_type: str, loc, fac=0.5):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = 'RGBA'
    m.blend_type = blend_type
    m.clamp_result = True
    m.location = loc
    m.inputs[0].default_value = fac
    rgba_in = [s for s in m.inputs if s.type == 'RGBA']
    rgba_out = [s for s in m.outputs if s.type == 'RGBA'][0]
    return m, m.inputs[0], rgba_in[0], rgba_in[1], rgba_out


def ensure_bc5_normal_reconstructed(img):
    """Reconstructs unit-sphere Z into Blue channel for Endfield 2-channel BC5 normal maps."""
    if img is None or img.get("ef_bc5_checked"):
        return
    w, h = img.size
    if w <= 0 or h <= 0:
        return
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    arr2d = arr.reshape(-1, 4)
    if float(arr2d[:, 2].max()) < 0.05:
        nx = arr2d[:, 0] * 2.0 - 1.0
        ny = arr2d[:, 1] * 2.0 - 1.0
        nz = np.sqrt(np.maximum(0.0, 1.0 - nx * nx - ny * ny))
        arr2d[:, 2] = nz * 0.5 + 0.5
        arr2d[:, 3] = 1.0
        img.pixels.foreach_set(arr)
        try:
            img.pack()
        except Exception:
            pass
    img["ef_bc5_checked"] = True


# ---------------------------------------------------------------------------
# Reusable Endfield Anime Cel Node Groups (EEVEE Next + Cycles Dual-Target!)
# ---------------------------------------------------------------------------

def ensure_outline_material(mat_name="M_Endfield_Outline", color=(0.065, 0.052, 0.058, 1.0)):
    bmat = bpy.data.materials.get(mat_name)
    if bmat is None:
        bmat = bpy.data.materials.new(mat_name)
    bmat.use_nodes = True
    bmat.use_backface_culling = True
    if hasattr(bmat, "use_backface_culling_shadow"):
        bmat.use_backface_culling_shadow = True
    if hasattr(bmat, "surface_render_method"):
        bmat.surface_render_method = 'BLENDED'

    nt = bmat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (520, 0)

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    geom.location = (-360, 160)

    lp = nt.nodes.new("ShaderNodeLightPath")
    lp.location = (-360, -40)

    vis_mul = nt.nodes.new("ShaderNodeMath")
    vis_mul.operation = 'MULTIPLY'
    vis_mul.location = (-100, 100)
    nt.links.new(geom.outputs["Backfacing"], vis_mul.inputs[0])
    nt.links.new(lp.outputs["Is Camera Ray"], vis_mul.inputs[1])

    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.location = (60, 120)

    emis = nt.nodes.new("ShaderNodeEmission")
    emis.location = (60, -60)
    emis.inputs["Color"].default_value = color
    emis.inputs["Strength"].default_value = 1.0

    mix_sh = nt.nodes.new("ShaderNodeMixShader")
    mix_sh.location = (300, 40)
    nt.links.new(vis_mul.outputs["Value"], mix_sh.inputs[0])
    nt.links.new(trans.outputs["BSDF"], mix_sh.inputs[1])
    nt.links.new(emis.outputs["Emission"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])

    bmat["endfield_is_outline"] = True
    return bmat


def ensure_endfield_cel_cloth_group():
    gname = "NG_Endfield_Cel_Surface"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Base Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.9, 0.9, 0.9, 1.0)
    iface.new_socket("Shadow Tint", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.76, 0.68, 0.78, 1.0)
    s_thr = iface.new_socket("Cel Threshold", in_out='INPUT', socket_type='NodeSocketFloat')
    s_thr.default_value = 0.42; s_thr.min_value = 0.0; s_thr.max_value = 1.0
    s_sft = iface.new_socket("Cel Softness", in_out='INPUT', socket_type='NodeSocketFloat')
    s_sft.default_value = 0.07; s_sft.min_value = 0.001; s_sft.max_value = 0.5
    s_ao = iface.new_socket("AO", in_out='INPUT', socket_type='NodeSocketFloat')
    s_ao.default_value = 1.0; s_ao.min_value = 0.0; s_ao.max_value = 1.0
    s_met = iface.new_socket("Metallic", in_out='INPUT', socket_type='NodeSocketFloat')
    s_met.default_value = 0.0; s_met.min_value = 0.0; s_met.max_value = 1.0
    s_rgh = iface.new_socket("Roughness", in_out='INPUT', socket_type='NodeSocketFloat')
    s_rgh.default_value = 0.55; s_rgh.min_value = 0.04; s_rgh.max_value = 1.0
    s_rim = iface.new_socket("Rim Strength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_rim.default_value = 0.28; s_rim.min_value = 0.0; s_rim.max_value = 2.0
    iface.new_socket("Normal", in_out='INPUT', socket_type='NodeSocketVector')
    iface.new_socket("Emission", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.0, 0.0, 0.0, 1.0)
    s_alp = iface.new_socket("Alpha", in_out='INPUT', socket_type='NodeSocketFloat')
    s_alp.default_value = 1.0; s_alp.min_value = 0.0; s_alp.max_value = 1.0

    iface.new_socket("EEVEE Cel Shader", in_out='OUTPUT', socket_type='NodeSocketShader')
    iface.new_socket("Cycles Stylized Shader", in_out='OUTPUT', socket_type='NodeSocketShader')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-1100, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (950, 0)

    # 1. Saturated Shadow Color in HSV (Endfield anime style: richer saturation + warm/cool shadow tint)
    sep_hsv = ng.nodes.new("ShaderNodeSeparateColor"); sep_hsv.mode = 'HSV'; sep_hsv.location = (-800, 320)
    ng.links.new(n_in.outputs["Base Color"], sep_hsv.inputs["Color"])

    sat_mul = ng.nodes.new("ShaderNodeMath"); sat_mul.operation = 'MULTIPLY'; sat_mul.use_clamp = True; sat_mul.location = (-600, 340)
    sat_mul.inputs[1].default_value = 1.24
    ng.links.new(sep_hsv.outputs[1], sat_mul.inputs[0])

    val_mul = ng.nodes.new("ShaderNodeMath"); val_mul.operation = 'MULTIPLY'; val_mul.use_clamp = True; val_mul.location = (-600, 220)
    val_mul.inputs[1].default_value = 0.72
    ng.links.new(sep_hsv.outputs[2], val_mul.inputs[0])

    comb_hsv = ng.nodes.new("ShaderNodeCombineColor"); comb_hsv.mode = 'HSV'; comb_hsv.location = (-400, 300)
    ng.links.new(sep_hsv.outputs[0], comb_hsv.inputs[0])
    ng.links.new(sat_mul.outputs["Value"], comb_hsv.inputs[1])
    ng.links.new(val_mul.outputs["Value"], comb_hsv.inputs[2])

    _, _, sh_a, sh_b, shadow_col_out = _rgba_Mix(ng, 'MULTIPLY', (-180, 300), fac=0.85)
    ng.links.new(comb_hsv.outputs["Color"], sh_a)
    ng.links.new(n_in.outputs["Shadow Tint"], sh_b)

    # 2. EEVEE Diffuse -> ShaderToRGB -> AO-modulated Smoothstep Cel Factor
    diff = ng.nodes.new("ShaderNodeBsdfDiffuse"); diff.location = (-820, -20)
    diff.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    ng.links.new(n_in.outputs["Normal"], diff.inputs["Normal"])

    s2rgb = ng.nodes.new("ShaderNodeShaderToRGB"); s2rgb.location = (-620, -20)
    ng.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])

    sep_l = ng.nodes.new("ShaderNodeSeparateColor"); sep_l.mode = 'HSV'; sep_l.location = (-440, -20)
    ng.links.new(s2rgb.outputs["Color"], sep_l.inputs["Color"])

    ao_mul = ng.nodes.new("ShaderNodeMath"); ao_mul.operation = 'MULTIPLY'; ao_mul.location = (-260, -20)
    ng.links.new(sep_l.outputs[2], ao_mul.inputs[0])
    ng.links.new(n_in.outputs["AO"], ao_mul.inputs[1])

    sub_min = ng.nodes.new("ShaderNodeMath"); sub_min.operation = 'SUBTRACT'; sub_min.location = (-440, -180)
    ng.links.new(n_in.outputs["Cel Threshold"], sub_min.inputs[0])
    ng.links.new(n_in.outputs["Cel Softness"], sub_min.inputs[1])

    add_max = ng.nodes.new("ShaderNodeMath"); add_max.operation = 'ADD'; add_max.location = (-440, -300)
    ng.links.new(n_in.outputs["Cel Threshold"], add_max.inputs[0])
    ng.links.new(n_in.outputs["Cel Softness"], add_max.inputs[1])

    cel_step = ng.nodes.new("ShaderNodeMapRange"); cel_step.interpolation_type = 'SMOOTHSTEP'; cel_step.clamp = True; cel_step.location = (-80, -80)
    ng.links.new(ao_mul.outputs["Value"], cel_step.inputs["Value"])
    ng.links.new(sub_min.outputs["Value"], cel_step.inputs["From Min"])
    ng.links.new(add_max.outputs["Value"], cel_step.inputs["From Max"])

    # Mix Shadow Color <-> Warm Terminator Band <-> Lit Base Color
    # Endfield _DiffRampMap (_RD.png) signature: subtle warm subsurface band right along the cel transition edge (4 * s * (1 - s))
    inv_step = ng.nodes.new("ShaderNodeMath"); inv_step.operation = 'SUBTRACT'; inv_step.inputs[0].default_value = 1.0; inv_step.location = (-80, -240)
    ng.links.new(cel_step.outputs["Result"], inv_step.inputs[1])
    edge_band = ng.nodes.new("ShaderNodeMath"); edge_band.operation = 'MULTIPLY'; edge_band.location = (80, -240)
    ng.links.new(cel_step.outputs["Result"], edge_band.inputs[0])
    ng.links.new(inv_step.outputs["Value"], edge_band.inputs[1])
    edge_gain = ng.nodes.new("ShaderNodeMath"); edge_gain.operation = 'MULTIPLY'; edge_gain.use_clamp = True; edge_gain.inputs[1].default_value = 0.75; edge_gain.location = (220, -240)
    ng.links.new(edge_band.outputs["Value"], edge_gain.inputs[0])

    _, cel_fac, cel_a, cel_b, raw_cel_rgb = _rgba_Mix(ng, 'MIX', (100, 180))
    ng.links.new(cel_step.outputs["Result"], cel_fac)
    ng.links.new(shadow_col_out, cel_a)
    ng.links.new(n_in.outputs["Base Color"], cel_b)

    _, term_fac, term_a, term_b, warm_term_col = _rgba_Mix(ng, 'MULTIPLY', (100, 20), fac=0.35)
    ng.links.new(n_in.outputs["Base Color"], term_a)
    term_b.default_value = (1.0, 0.72, 0.62, 1.0)

    _, eb_fac, eb_a, eb_b, cel_rgb = _rgba_Mix(ng, 'MIX', (250, 180))
    ng.links.new(edge_gain.outputs["Value"], eb_fac)
    ng.links.new(raw_cel_rgb, eb_a)
    ng.links.new(warm_term_col, eb_b)

    # 3. Stylized Anime Fresnel Rim Light (masked to lit side so back-shadows stay clean)
    lw = ng.nodes.new("ShaderNodeLayerWeight"); lw.inputs["Blend"].default_value = 0.28; lw.location = (-440, -460)
    ng.links.new(n_in.outputs["Normal"], lw.inputs["Normal"])

    rim_step = ng.nodes.new("ShaderNodeMapRange"); rim_step.interpolation_type = 'SMOOTHSTEP'; rim_step.clamp = True; rim_step.location = (-240, -460)
    rim_step.inputs["From Min"].default_value = 0.62
    rim_step.inputs["From Max"].default_value = 0.78
    ng.links.new(lw.outputs["Facing"], rim_step.inputs["Value"])

    rim_mask = ng.nodes.new("ShaderNodeMath"); rim_mask.operation = 'MULTIPLY'; rim_mask.location = (-40, -440)
    ng.links.new(rim_step.outputs["Result"], rim_mask.inputs[0])
    ng.links.new(cel_step.outputs["Result"], rim_mask.inputs[1])

    rim_gain = ng.nodes.new("ShaderNodeMath"); rim_gain.operation = 'MULTIPLY'; rim_gain.use_clamp = True; rim_gain.location = (120, -440)
    ng.links.new(rim_mask.outputs["Value"], rim_gain.inputs[0])
    ng.links.new(n_in.outputs["Rim Strength"], rim_gain.inputs[1])

    _, rim_fac, rim_a, rim_b, rimmed_rgb = _rgba_Mix(ng, 'SCREEN', (300, 140))
    ng.links.new(rim_gain.outputs["Value"], rim_fac)
    ng.links.new(cel_rgb, rim_a)
    rim_b.default_value = (0.96, 0.97, 1.0, 1.0)

    # Add Emission
    _, _, em_a, em_b, final_cel_rgb = _rgba_Mix(ng, 'ADD', (460, 140), fac=1.0)
    ng.links.new(rimmed_rgb, em_a)
    ng.links.new(n_in.outputs["Emission"], em_b)

    # Blend Cel Emission with Metallic Principled reflection when Metallic > 0 (armor/buckles/weapons!)
    emis_cel = ng.nodes.new("ShaderNodeEmission"); emis_cel.location = (600, 180)
    ng.links.new(final_cel_rgb, emis_cel.inputs["Color"])

    p_bsdf = ng.nodes.new("ShaderNodeBsdfPrincipled"); p_bsdf.location = (300, -240)
    ng.links.new(n_in.outputs["Base Color"], p_bsdf.inputs["Base Color"])
    ng.links.new(n_in.outputs["Metallic"], p_bsdf.inputs["Metallic"])
    ng.links.new(n_in.outputs["Roughness"], p_bsdf.inputs["Roughness"])
    ng.links.new(n_in.outputs["Normal"], p_bsdf.inputs["Normal"])
    ng.links.new(n_in.outputs["Alpha"], p_bsdf.inputs["Alpha"])
    if "Emission Color" in p_bsdf.inputs:
        ng.links.new(n_in.outputs["Emission"], p_bsdf.inputs["Emission Color"])
        p_bsdf.inputs["Emission Strength"].default_value = 1.4

    met_blend = ng.nodes.new("ShaderNodeMath"); met_blend.operation = 'MULTIPLY'; met_blend.location = (580, 20)
    met_blend.inputs[1].default_value = 0.65
    ng.links.new(n_in.outputs["Metallic"], met_blend.inputs[0])

    mix_met = ng.nodes.new("ShaderNodeMixShader"); mix_met.location = (740, 120)
    ng.links.new(met_blend.outputs["Value"], mix_met.inputs[0])
    ng.links.new(emis_cel.outputs["Emission"], mix_met.inputs[1])
    ng.links.new(p_bsdf.outputs["BSDF"], mix_met.inputs[2])

    # Alpha support on EEVEE Cel output
    trans_sh = ng.nodes.new("ShaderNodeBsdfTransparent"); trans_sh.location = (740, 260)
    mix_alp = ng.nodes.new("ShaderNodeMixShader"); mix_alp.location = (860, 180)
    ng.links.new(n_in.outputs["Alpha"], mix_alp.inputs[0])
    ng.links.new(trans_sh.outputs["BSDF"], mix_alp.inputs[1])
    ng.links.new(mix_met.outputs["Shader"], mix_alp.inputs[2])

    ng.links.new(mix_alp.outputs["Shader"], n_out.inputs["EEVEE Cel Shader"])
    ng.links.new(p_bsdf.outputs["BSDF"], n_out.inputs["Cycles Stylized Shader"])
    return ng


def ensure_endfield_sdf_face_group():
    """Authentic SDF Anime Face Lighting group using T_actor_common_*_face_01_SDF.png!"""
    gname = "NG_Endfield_Cel_Face_SDF"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Base Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.95, 0.85, 0.82, 1.0)
    iface.new_socket("Shadow Tint", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.91, 0.72, 0.70, 1.0)
    s_sdf = iface.new_socket("SDF Value", in_out='INPUT', socket_type='NodeSocketFloat')
    s_sdf.default_value = 0.65; s_sdf.min_value = 0.0; s_sdf.max_value = 1.0
    s_sdfm = iface.new_socket("SDF Mirrored", in_out='INPUT', socket_type='NodeSocketFloat')
    s_sdfm.default_value = 0.65; s_sdfm.min_value = 0.0; s_sdfm.max_value = 1.0
    s_ang = iface.new_socket("Sun Horizontal (-1..1)", in_out='INPUT', socket_type='NodeSocketFloat')
    s_ang.default_value = 0.26; s_ang.min_value = -1.0; s_ang.max_value = 1.0
    s_hl = iface.new_socket("Highlight Mask", in_out='INPUT', socket_type='NodeSocketFloat')
    s_hl.default_value = 0.0; s_hl.min_value = 0.0; s_hl.max_value = 1.0
    iface.new_socket("Normal", in_out='INPUT', socket_type='NodeSocketVector')

    iface.new_socket("EEVEE Cel Shader", in_out='OUTPUT', socket_type='NodeSocketShader')
    iface.new_socket("Cycles Stylized Shader", in_out='OUTPUT', socket_type='NodeSocketShader')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-900, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (760, 0)

    # Pick SDF or Mirrored SDF based on sign of Sun Horizontal
    gt_side = ng.nodes.new("ShaderNodeMath"); gt_side.operation = 'GREATER_THAN'; gt_side.inputs[1].default_value = 0.0; gt_side.location = (-640, 80)
    ng.links.new(n_in.outputs["Sun Horizontal (-1..1)"], gt_side.inputs[0])

    mix_sdf = ng.nodes.new("ShaderNodeMix"); mix_sdf.data_type = 'FLOAT'; mix_sdf.location = (-440, 80)
    ng.links.new(gt_side.outputs["Value"], mix_sdf.inputs[0])
    ng.links.new(n_in.outputs["SDF Value"], mix_sdf.inputs[2])
    ng.links.new(n_in.outputs["SDF Mirrored"], mix_sdf.inputs[3])

    # Threshold = abs(Sun Horizontal) * 0.42 + 0.08
    # (At 0 deg front light: threshold=0.08 -> both cheeks lit; at 45 deg: 0.29 -> classic anime cheek triangle; at 90 deg: 0.50 -> nose bridge split!)
    abs_ang = ng.nodes.new("ShaderNodeMath"); abs_ang.operation = 'ABSOLUTE'; abs_ang.location = (-640, -100)
    ng.links.new(n_in.outputs["Sun Horizontal (-1..1)"], abs_ang.inputs[0])

    thr_mul = ng.nodes.new("ShaderNodeMath"); thr_mul.operation = 'MULTIPLY_ADD'; thr_mul.location = (-440, -100)
    thr_mul.inputs[1].default_value = 0.42
    thr_mul.inputs[2].default_value = 0.08
    ng.links.new(abs_ang.outputs["Value"], thr_mul.inputs[0])

    sub_s = ng.nodes.new("ShaderNodeMath"); sub_s.operation = 'SUBTRACT'; sub_s.inputs[1].default_value = 0.03; sub_s.location = (-240, -80)
    ng.links.new(thr_mul.outputs["Value"], sub_s.inputs[0])
    add_s = ng.nodes.new("ShaderNodeMath"); add_s.operation = 'ADD'; add_s.inputs[1].default_value = 0.03; add_s.location = (-240, -190)
    ng.links.new(thr_mul.outputs["Value"], add_s.inputs[0])

    sdf_step = ng.nodes.new("ShaderNodeMapRange"); sdf_step.interpolation_type = 'SMOOTHSTEP'; sdf_step.clamp = True; sdf_step.location = (-40, 20)
    ng.links.new(mix_sdf.outputs[0], sdf_step.inputs["Value"])
    ng.links.new(sub_s.outputs["Value"], sdf_step.inputs["From Min"])
    ng.links.new(add_s.outputs["Value"], sdf_step.inputs["From Max"])

    # Warm subsurface terminator band along SDF shadow contour (matching T_actor_common_face_01_RD.png)
    inv_fs = ng.nodes.new("ShaderNodeMath"); inv_fs.operation = 'SUBTRACT'; inv_fs.inputs[0].default_value = 1.0; inv_fs.location = (-40, -200)
    ng.links.new(sdf_step.outputs["Result"], inv_fs.inputs[1])
    f_band = ng.nodes.new("ShaderNodeMath"); f_band.operation = 'MULTIPLY'; f_band.location = (100, -200)
    ng.links.new(sdf_step.outputs["Result"], f_band.inputs[0])
    ng.links.new(inv_fs.outputs["Value"], f_band.inputs[1])
    f_gain = ng.nodes.new("ShaderNodeMath"); f_gain.operation = 'MULTIPLY'; f_gain.use_clamp = True; f_gain.inputs[1].default_value = 0.9; f_gain.location = (220, -200)
    ng.links.new(f_band.outputs["Value"], f_gain.inputs[0])

    _, _, sh_a, sh_b, face_shadow_col = _rgba_Mix(ng, 'MULTIPLY', (-40, 240), fac=1.0)
    ng.links.new(n_in.outputs["Base Color"], sh_a)
    ng.links.new(n_in.outputs["Shadow Tint"], sh_b)

    _, fac_s, fa, fb, raw_lit_face = _rgba_Mix(ng, 'MIX', (140, 140))
    ng.links.new(sdf_step.outputs["Result"], fac_s)
    ng.links.new(face_shadow_col, fa)
    ng.links.new(n_in.outputs["Base Color"], fb)

    _, _, wta, wtb, warm_face_edge = _rgba_Mix(ng, 'MULTIPLY', (140, -20), fac=0.45)
    ng.links.new(n_in.outputs["Base Color"], wta)
    wtb.default_value = (1.0, 0.68, 0.56, 1.0)

    _, fac_wb, wba, wbb, lit_face = _rgba_Mix(ng, 'MIX', (270, 140))
    ng.links.new(f_gain.outputs["Value"], fac_wb)
    ng.links.new(raw_lit_face, wba)
    ng.links.new(warm_face_edge, wbb)

    # Nose/lip anime highlight dot
    hl_gain = ng.nodes.new("ShaderNodeMath"); hl_gain.operation = 'MULTIPLY'; hl_gain.inputs[1].default_value = 0.22; hl_gain.location = (180, -80)
    ng.links.new(n_in.outputs["Highlight Mask"], hl_gain.inputs[0])

    _, fac_h, ha, hb, final_face = _rgba_Mix(ng, 'SCREEN', (380, 140))
    ng.links.new(hl_gain.outputs["Value"], fac_h)
    ng.links.new(lit_face, ha)
    hb.default_value = (1.0, 0.96, 0.94, 1.0)

    emis = ng.nodes.new("ShaderNodeEmission"); emis.location = (560, 140)
    emis.inputs["Strength"].default_value = 1.02
    ng.links.new(final_face, emis.inputs["Color"])

    # Cycles stylized skin fallback (uses SDF shadow blended softly into Base Color so Cycles ALSO gets clean anime SDF cheek shading!)
    p_bsdf = ng.nodes.new("ShaderNodeBsdfPrincipled"); p_bsdf.location = (560, -140)
    p_bsdf.inputs["Roughness"].default_value = 0.76
    if "Specular IOR Level" in p_bsdf.inputs:
        p_bsdf.inputs["Specular IOR Level"].default_value = 0.18
    ng.links.new(final_face, p_bsdf.inputs["Base Color"])

    ng.links.new(emis.outputs["Emission"], n_out.inputs["EEVEE Cel Shader"])
    ng.links.new(p_bsdf.outputs["BSDF"], n_out.inputs["Cycles Stylized Shader"])
    return ng


def ensure_endfield_iris_group():
    """Anime Eye Iris + Camera-Space Matcap Sparkle shader!"""
    gname = "NG_Endfield_Cel_Iris"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Iris Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.3, 0.6, 0.95, 1.0)
    iface.new_socket("Matcap Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.0, 0.0, 0.0, 1.0)
    s_mc = iface.new_socket("Matcap Strength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_mc.default_value = 0.38; s_mc.min_value = 0.0; s_mc.max_value = 1.5

    iface.new_socket("EEVEE Cel Shader", in_out='OUTPUT', socket_type='NodeSocketShader')
    iface.new_socket("Cycles Stylized Shader", in_out='OUTPUT', socket_type='NodeSocketShader')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-500, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (520, 0)

    _, fac_m, ma, mb, iris_sparkle = _rgba_Mix(ng, 'SCREEN', (-160, 60))
    ng.links.new(n_in.outputs["Matcap Strength"], fac_m)
    ng.links.new(n_in.outputs["Iris Color"], ma)
    ng.links.new(n_in.outputs["Matcap Color"], mb)

    emis = ng.nodes.new("ShaderNodeEmission"); emis.location = (180, 120)
    emis.inputs["Strength"].default_value = 1.08
    ng.links.new(iris_sparkle, emis.inputs["Color"])

    p_bsdf = ng.nodes.new("ShaderNodeBsdfPrincipled"); p_bsdf.location = (180, -100)
    p_bsdf.inputs["Roughness"].default_value = 0.12
    ng.links.new(iris_sparkle, p_bsdf.inputs["Base Color"])
    if "Emission Color" in p_bsdf.inputs:
        ng.links.new(iris_sparkle, p_bsdf.inputs["Emission Color"])
        p_bsdf.inputs["Emission Strength"].default_value = 0.45

    ng.links.new(emis.outputs["Emission"], n_out.inputs["EEVEE Cel Shader"])
    ng.links.new(p_bsdf.outputs["BSDF"], n_out.inputs["Cycles Stylized Shader"])
    return ng


# ---------------------------------------------------------------------------
# Apply Endfield Anime Cel Shader + Outlines to Character Materials & Meshes
# ---------------------------------------------------------------------------

def _load_tex(tex_dir: str, filename: str, colorspace: str, cache: dict):
    if not filename or not tex_dir:
        return None
    fp = os.path.join(tex_dir, filename)
    if not os.path.isfile(fp):
        # Also check already-packed bpy.data.images by filename!
        existing = bpy.data.images.get(filename)
        if existing is not None:
            existing.colorspace_settings.name = colorspace
            return existing
        return None
    key = (fp, colorspace)
    if key in cache:
        return cache[key]
    img = bpy.data.images.load(fp, check_existing=True)
    img.colorspace_settings.name = colorspace
    img.alpha_mode = 'CHANNEL_PACKED'
    cache[key] = img
    return img


def apply_endfield_anime_shaders(extracted_dir: str = "", add_outlines: bool = True, outline_thickness: float = 0.0011):
    """Configures all scene materials with Endfield's dual-target Anime Cel Shader (EEVEE Next + Cycles) and Inverted-Hull Outlines."""
    ng_surf = ensure_endfield_cel_cloth_group()
    ng_face = ensure_endfield_sdf_face_group()
    ng_iris = ensure_endfield_iris_group()
    outline_mat = ensure_outline_material()

    mat_metas = {}
    tex_dir = ""
    if extracted_dir:
        mat_json = os.path.join(extracted_dir, "materials.json")
        tex_dir = os.path.join(extracted_dir, "Textures")
        if os.path.isfile(mat_json):
            with open(mat_json, "r", encoding="utf-8") as f:
                mat_metas = {m["Name"]: m for m in json.load(f)}

    img_cache = {}
    configured = 0

    for obj in bpy.data.objects:
        if obj.type == 'MESH':
            onl = obj.name.lower()
            if any(k in onl for k in ("eyeshadow", "hairshadow", "clothshadow", "eyewhiteshadow")):
                obj["endfield_stencil_shadow_mesh"] = True
                obj.hide_render = True
                obj.hide_viewport = True

    for bmat in list(bpy.data.materials):
        if bmat.get("endfield_is_outline"):
            continue

        base_name = bmat.name.split(".")[0]
        meta = mat_metas.get(bmat.name) or mat_metas.get(base_name)

        # Fallback: recover already-bound base/normal textures if running directly inside Blender without extracted_dir
        existing_imgs = {}
        if meta is None and bmat.use_nodes:
            for nd in bmat.node_tree.nodes:
                if nd.type == 'TEX_IMAGE' and nd.image is not None:
                    inl = nd.image.name.lower()
                    if "_n" in inl:
                        existing_imgs["normal"] = nd.image
                    elif "_p" in inl:
                        existing_imgs["param"] = nd.image
                    elif "_e" in inl:
                        existing_imgs["emissive"] = nd.image
                    elif "sdf" in inl:
                        existing_imgs["sdf"] = nd.image
                    elif "matcap" in inl:
                        existing_imgs["matcap"] = nd.image
                    else:
                        existing_imgs.setdefault("diffuse", nd.image)

        shader_name = meta.get("ShaderName", "") if meta else bmat.get("endfield_shader", "")
        floats = meta.get("Floats", {}) if meta else {}
        colors = meta.get("Colors", {}) if meta else {}
        textures = meta.get("Textures", []) if meta else []
        nl = bmat.name.lower()

        bmat.use_nodes = True
        bmat.use_backface_culling = (floats.get("_Cull", 2.0) == 2.0)
        nt = bmat.node_tree
        nt.nodes.clear()

        if any(k in nl for k in ("eyeshadow", "hairshadow", "clothshadow", "eyewhiteshadow")):
            out = nt.nodes.new("ShaderNodeOutputMaterial"); out.location = (300, 0)
            tr = nt.nodes.new("ShaderNodeBsdfTransparent"); tr.location = (80, 0)
            nt.links.new(tr.outputs["BSDF"], out.inputs["Surface"])
            if hasattr(bmat, "surface_render_method"):
                bmat.surface_render_method = 'BLENDED'
            configured += 1
            continue

        out_eevee = nt.nodes.new("ShaderNodeOutputMaterial")
        out_eevee.target = 'EEVEE'
        out_eevee.location = (520, 120)

        out_cycles = nt.nodes.new("ShaderNodeOutputMaterial")
        out_cycles.target = 'CYCLES'
        out_cycles.location = (520, -100)

        # Resolve textures from metadata
        t_diff = t_norm = t_param = t_emis = t_extra_a = t_furdye = t_sdf = t_hl = t_matcap = None
        for t in textures:
            pl = t["Property"].lower()
            tnl = t["TextureName"].lower()
            if pl == "_extraalphamask": t_extra_a = t
            elif pl == "_furdyemap": t_furdye = t
            elif pl == "_sdflightmap" or tnl.endswith("_sdf"): t_sdf = t
            elif pl == "_highlightmap" or tnl.endswith("_hl_m"): t_hl = t
            elif pl == "_matcaptex" or "matcap" in tnl: t_matcap = t
            elif t_diff is None and (pl in ("_basemap", "_maintex", "_basecolormap", "_albedomap", "_colormap", "_iriscolormap") or (tnl.endswith("_d") and not any(x in tnl for x in ("lut", "emotion", "matcap")))):
                t_diff = t
            elif t_norm is None and (pl in ("_bumpmap", "_normalmap") or tnl.endswith("_n")):
                t_norm = t
            elif t_param is None and (pl in ("_pbrmap", "_parammap", "_maskmap", "_metallicglossmap", "_pbrparammap") or tnl.endswith("_p")):
                t_param = t
            elif t_emis is None and tnl.endswith("_e"):
                t_emis = t

        if floats.get("_FurDyeEnable", 0.0) > 0.5 and t_furdye is not None:
            t_diff = t_furdye
        if t_diff is None:
            for t in textures:
                tnl = t["TextureName"].lower()
                if not any(tnl.endswith(s) for s in ("_n", "_p", "_m", "_rd", "_rs", "_hn", "_st")) and not any(k in tnl for k in ("ramp", "matcap", "lut", "sdf", "emotion")):
                    t_diff = t; break

        img_d = _load_tex(tex_dir, t_diff["TextureFile"], "sRGB", img_cache) if t_diff else existing_imgs.get("diffuse")

        # 1. IRIS SHADER (Anime Eye + Camera Matcap Sparkle)
        if "_iris" in nl:
            grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = ng_iris; grp.location = (180, 20)
            if img_d:
                td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-360, 140)
                nt.links.new(td.outputs["Color"], grp.inputs["Iris Color"])
            img_mc = _load_tex(tex_dir, t_matcap["TextureFile"], "sRGB", img_cache) if t_matcap else existing_imgs.get("matcap")
            if img_mc:
                gm = nt.nodes.new("ShaderNodeNewGeometry"); gm.location = (-880, -120)
                vt = nt.nodes.new("ShaderNodeVectorTransform"); vt.vector_type = 'NORMAL'; vt.convert_from = 'WORLD'; vt.convert_to = 'CAMERA'; vt.location = (-680, -120)
                nt.links.new(gm.outputs["Normal"], vt.inputs["Vector"])
                vm = nt.nodes.new("ShaderNodeVectorMath"); vm.operation = 'MULTIPLY_ADD'; vm.inputs[1].default_value = (0.5, 0.5, 0.0); vm.inputs[2].default_value = (0.5, 0.5, 0.0); vm.location = (-500, -120)
                nt.links.new(vt.outputs["Vector"], vm.inputs[0])
                tmc = nt.nodes.new("ShaderNodeTexImage"); tmc.image = img_mc; tmc.location = (-320, -120)
                nt.links.new(vm.outputs["Vector"], tmc.inputs["Vector"])
                nt.links.new(tmc.outputs["Color"], grp.inputs["Matcap Color"])
            nt.links.new(grp.outputs["EEVEE Cel Shader"], out_eevee.inputs["Surface"])
            nt.links.new(grp.outputs["Cycles Stylized Shader"], out_cycles.inputs["Surface"])
            configured += 1
            continue

        # 2. FACE SDF ANIME SHADER
        img_sdf = _load_tex(tex_dir, t_sdf["TextureFile"], "Non-Color", img_cache) if t_sdf else existing_imgs.get("sdf")
        if "_face" in nl and img_sdf is not None:
            grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = ng_face; grp.location = (180, 20)
            if img_d:
                td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-420, 240)
                nt.links.new(td.outputs["Color"], grp.inputs["Base Color"])

            uv_n = nt.nodes.new("ShaderNodeUVMap"); uv_n.location = (-900, -40)
            sep_uv = nt.nodes.new("ShaderNodeSeparateXYZ"); sep_uv.location = (-720, -120)
            nt.links.new(uv_n.outputs["UV"], sep_uv.inputs["Vector"])
            flip_x = nt.nodes.new("ShaderNodeMath"); flip_x.operation = 'SUBTRACT'; flip_x.inputs[0].default_value = 1.0; flip_x.location = (-560, -120)
            nt.links.new(sep_uv.outputs["X"], flip_x.inputs[1])
            comb_uv = nt.nodes.new("ShaderNodeCombineXYZ"); comb_uv.location = (-400, -120)
            nt.links.new(flip_x.outputs["Value"], comb_uv.inputs["X"])
            nt.links.new(sep_uv.outputs["Y"], comb_uv.inputs["Y"])

            tsdf1 = nt.nodes.new("ShaderNodeTexImage"); tsdf1.image = img_sdf; tsdf1.extension = 'EXTEND'; tsdf1.location = (-420, 60)
            tsdf2 = nt.nodes.new("ShaderNodeTexImage"); tsdf2.image = img_sdf; tsdf2.extension = 'EXTEND'; tsdf2.location = (-420, -160)
            nt.links.new(uv_n.outputs["UV"], tsdf1.inputs["Vector"])
            nt.links.new(comb_uv.outputs["Vector"], tsdf2.inputs["Vector"])
            # Endfield face _SDF.png stores the full 180-deg horizontal SDF in the Blue channel (0.5 at nose bridge)
            sep_sdf1 = nt.nodes.new("ShaderNodeSeparateColor"); sep_sdf1.location = (-140, 60)
            sep_sdf2 = nt.nodes.new("ShaderNodeSeparateColor"); sep_sdf2.location = (-140, -140)
            nt.links.new(tsdf1.outputs["Color"], sep_sdf1.inputs["Color"])
            nt.links.new(tsdf2.outputs["Color"], sep_sdf2.inputs["Color"])
            nt.links.new(sep_sdf1.outputs["Blue"], grp.inputs["SDF Value"])
            nt.links.new(sep_sdf2.outputs["Blue"], grp.inputs["SDF Mirrored"])

            img_hl = _load_tex(tex_dir, t_hl["TextureFile"], "Non-Color", img_cache) if t_hl else None
            if img_hl:
                thl = nt.nodes.new("ShaderNodeTexImage"); thl.image = img_hl; thl.location = (-420, -340)
                nt.links.new(thl.outputs["Color"], grp.inputs["Highlight Mask"])

            nt.links.new(grp.outputs["EEVEE Cel Shader"], out_eevee.inputs["Surface"])
            nt.links.new(grp.outputs["Cycles Stylized Shader"], out_cycles.inputs["Surface"])
            configured += 1
            continue

        # 3. GENERAL BODY / HAIR / OUTFIT / FUR ANIME CEL NPR-PBR SHADER
        grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = ng_surf; grp.location = (180, 20)
        if "_body" in nl or "_brow" in nl:
            grp.inputs["Shadow Tint"].default_value = (0.91, 0.73, 0.71, 1.0)
            grp.inputs["Roughness"].default_value = 0.72
            grp.inputs["Rim Strength"].default_value = 0.22
        elif "_hair" in nl:
            grp.inputs["Shadow Tint"].default_value = (0.78, 0.74, 0.84, 1.0)
            grp.inputs["Cel Softness"].default_value = 0.05
            grp.inputs["Roughness"].default_value = 0.46
            grp.inputs["Rim Strength"].default_value = 0.34
        else:
            grp.inputs["Shadow Tint"].default_value = (0.76, 0.74, 0.84, 1.0)
            smooth = floats.get("_Smoothness", 0.35)
            grp.inputs["Roughness"].default_value = max(0.15, min(0.92, 1.0 - smooth * 0.6))
            grp.inputs["Metallic"].default_value = max(0.0, min(1.0, floats.get("_Metallic", 0.0)))

        alpha_mode = 'NONE'
        if floats.get("_EnableAlphaTest", 0.0) > 0.5 or floats.get("_AlphaClip", 0.0) > 0.5:
            alpha_mode = 'CLIP'
        elif floats.get("_SurfaceType", 0.0) == 1.0 or floats.get("_BlendMode", 0.0) > 0.5 or any(k in nl for k in ("_hairt_", "_glass", "_trans", "_alpha")):
            alpha_mode = 'BLEND'

        if img_d:
            td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-520, 260)
            base_col = colors.get("_BaseColor") or colors.get("_Color")
            if base_col and any(abs(base_col[i] - 1.0) > 0.02 for i in range(3)):
                vm = nt.nodes.new("ShaderNodeVectorMath"); vm.operation = 'MULTIPLY'; vm.location = (-240, 260)
                vm.inputs[1].default_value = (base_col[0], base_col[1], base_col[2])
                nt.links.new(td.outputs["Color"], vm.inputs[0])
                nt.links.new(vm.outputs["Vector"], grp.inputs["Base Color"])
            else:
                nt.links.new(td.outputs["Color"], grp.inputs["Base Color"])

            alpha_out = td.outputs["Alpha"]
            if t_extra_a is not None:
                img_ea = _load_tex(tex_dir, t_extra_a["TextureFile"], "Non-Color", img_cache)
                if img_ea:
                    tea = nt.nodes.new("ShaderNodeTexImage"); tea.image = img_ea; tea.location = (-520, 60)
                    if floats.get("_UseUV2Color", 0.0) > 0.5:
                        uv1 = nt.nodes.new("ShaderNodeUVMap"); uv1.uv_map = "UV1"; uv1.location = (-720, 60)
                        nt.links.new(uv1.outputs["UV"], tea.inputs["Vector"])
                    sep_ea = nt.nodes.new("ShaderNodeSeparateColor"); sep_ea.location = (-280, 60)
                    nt.links.new(tea.outputs["Color"], sep_ea.inputs["Color"])
                    alpha_out = sep_ea.outputs["Red"]

            if alpha_mode == 'CLIP':
                gt = nt.nodes.new("ShaderNodeMath"); gt.operation = 'GREATER_THAN'; gt.inputs[1].default_value = floats.get("_AlphaClipThreshold", 0.5); gt.location = (-120, 80)
                nt.links.new(alpha_out, gt.inputs[0])
                nt.links.new(gt.outputs["Value"], grp.inputs["Alpha"])
                if hasattr(bmat, "surface_render_method"): bmat.surface_render_method = 'DITHERED'
            elif alpha_mode == 'BLEND':
                nt.links.new(alpha_out, grp.inputs["Alpha"])
                if hasattr(bmat, "surface_render_method"): bmat.surface_render_method = 'BLENDED'
            else:
                if hasattr(bmat, "surface_render_method"): bmat.surface_render_method = 'DITHERED'
        else:
            bc = colors.get("_BaseColor") or colors.get("_Color") or [0.85, 0.85, 0.85, 1.0]
            grp.inputs["Base Color"].default_value = (bc[0], bc[1], bc[2], 1.0)

        is_hair_or_face = any(k in nl for k in ("_face", "_hair", "_brow", "_iris"))
        img_p = _load_tex(tex_dir, t_param["TextureFile"], "Non-Color", img_cache) if (t_param and not is_hair_or_face and floats.get("_UseMetallicGlossMap", 1.0) > 0.5) else existing_imgs.get("param")
        if img_p and not is_hair_or_face:
            tp = nt.nodes.new("ShaderNodeTexImage"); tp.image = img_p; tp.location = (-580, -120)
            sp = nt.nodes.new("ShaderNodeSeparateColor"); sp.location = (-320, -100)
            nt.links.new(tp.outputs["Color"], sp.inputs["Color"])
            nt.links.new(sp.outputs["Red"], grp.inputs["Metallic"])
            nt.links.new(sp.outputs["Green"], grp.inputs["AO"])
            inv = nt.nodes.new("ShaderNodeMath"); inv.operation = 'SUBTRACT'; inv.inputs[0].default_value = 1.0; inv.location = (-140, -160)
            nt.links.new(tp.outputs["Alpha"], inv.inputs[1])
            nt.links.new(inv.outputs["Value"], grp.inputs["Roughness"])

        img_n = _load_tex(tex_dir, t_norm["TextureFile"], "Non-Color", img_cache) if (t_norm and floats.get("_UseBumpMap", 1.0) > 0.5) else existing_imgs.get("normal")
        if img_n:
            ensure_bc5_normal_reconstructed(img_n)
            tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = img_n; tn.location = (-580, -360)
            nm = nt.nodes.new("ShaderNodeNormalMap"); nm.location = (-220, -360)
            nm.inputs["Strength"].default_value = min(1.0, max(0.2, floats.get("_BumpScale", 0.75) * 0.75))
            nt.links.new(tn.outputs["Color"], nm.inputs["Color"])
            nt.links.new(nm.outputs["Normal"], grp.inputs["Normal"])

        img_e = _load_tex(tex_dir, t_emis["TextureFile"], "sRGB", img_cache) if t_emis else existing_imgs.get("emissive")
        if img_e:
            te = nt.nodes.new("ShaderNodeTexImage"); te.image = img_e; te.location = (-520, -600)
            ec = colors.get("_EmissionColor") or [1.0, 1.0, 1.0, 1.0]
            em_mul = nt.nodes.new("ShaderNodeVectorMath"); em_mul.operation = 'MULTIPLY'; em_mul.location = (-220, -600)
            em_mul.inputs[1].default_value = (ec[0] * 1.6, ec[1] * 1.6, ec[2] * 1.6)
            nt.links.new(te.outputs["Color"], em_mul.inputs[0])
            nt.links.new(em_mul.outputs["Vector"], grp.inputs["Emission"])

        nt.links.new(grp.outputs["EEVEE Cel Shader"], out_eevee.inputs["Surface"])
        nt.links.new(grp.outputs["Cycles Stylized Shader"], out_cycles.inputs["Surface"])
        configured += 1

    if add_outlines:
        apply_inverted_hull_outlines(outline_mat, outline_thickness)

    return configured


def apply_inverted_hull_outlines(outline_mat=None, thickness: float = 0.0011):
    """Adds clean anime inverted-hull Solidify outline modifiers to eligible character meshes."""
    if outline_mat is None:
        outline_mat = ensure_outline_material()

    count = 0
    for obj in bpy.data.objects:
        if obj.type != 'MESH' or obj.hide_render:
            continue
        nl = obj.name.lower()
        # Skip irises, eyebrows, furcards, and stencil shadow overlays from outline hull extrusion
        if any(k in nl for k in ("iris", "eyebrow", "brow", "furcard", "shadow", "hairt", "glass")):
            continue

        # Append outline material slot if not present
        mat_idx = -1
        for idx, m in enumerate(obj.data.materials):
            if m and m.get("endfield_is_outline"):
                mat_idx = idx
                break
        if mat_idx < 0:
            obj.data.materials.append(outline_mat)
            mat_idx = len(obj.data.materials) - 1

        mod = obj.modifiers.get("Endfield_Outline")
        if mod is None:
            mod = obj.modifiers.new(name="Endfield_Outline", type='SOLIDIFY')
        # Thinner delicate line on face, crisp line on hair/body/outfit
        mod.thickness = -(thickness * 0.45 if "face" in nl else thickness)
        mod.offset = 1.0
        mod.use_flip_normals = True
        mod.use_rim = False
        mod.material_offset = mat_idx
        count += 1
    return count


def set_outlines_enabled(enabled: bool, thickness: float = 0.0011):
    for obj in bpy.data.objects:
        if obj.type != 'MESH':
            continue
        mod = obj.modifiers.get("Endfield_Outline")
        if mod is not None:
            mod.show_viewport = enabled
            mod.show_render = enabled
            nl = obj.name.lower()
            mod.thickness = -(thickness * 0.45 if "face" in nl else thickness)


# ---------------------------------------------------------------------------
# Compact EFA2 (.efanim.gz) Animation Bank Reader & Loader for Blender
# ---------------------------------------------------------------------------

def _quat_xyzw_to_mat3_np(q_xyzw: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(q_xyzw, axis=-1, keepdims=True)
    q = q_xyzw / np.maximum(norm, 1e-12)
    x, y, z, w = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    m = np.empty((q.shape[0], 3, 3), dtype=np.float32)
    m[:, 0, 0] = 1.0 - 2.0 * (yy + zz); m[:, 0, 1] = 2.0 * (xy - wz); m[:, 0, 2] = 2.0 * (xz + wy)
    m[:, 1, 0] = 2.0 * (xy + wz); m[:, 1, 1] = 1.0 - 2.0 * (xx + zz); m[:, 1, 2] = 2.0 * (yz - wx)
    m[:, 2, 0] = 2.0 * (xz - wy); m[:, 2, 1] = 2.0 * (yz + wx); m[:, 2, 2] = 1.0 - 2.0 * (xx + yy)
    return m


def _mat3_to_quat_wxyz_np(R: np.ndarray) -> np.ndarray:
    K = R.shape[0]
    q = np.empty((K, 4), dtype=np.float32)
    tr = R[:, 0, 0] + R[:, 1, 1] + R[:, 2, 2]
    m0 = tr > 0.0
    if np.any(m0):
        s = np.sqrt(tr[m0] + 1.0) * 2.0
        q[m0, 0] = 0.25 * s
        q[m0, 1] = (R[m0, 2, 1] - R[m0, 1, 2]) / s
        q[m0, 2] = (R[m0, 0, 2] - R[m0, 2, 0]) / s
        q[m0, 3] = (R[m0, 1, 0] - R[m0, 0, 1]) / s
    m1 = (~m0) & (R[:, 0, 0] >= R[:, 1, 1]) & (R[:, 0, 0] >= R[:, 2, 2])
    if np.any(m1):
        s = np.sqrt(np.maximum(1.0 + R[m1, 0, 0] - R[m1, 1, 1] - R[m1, 2, 2], 1e-12)) * 2.0
        q[m1, 0] = (R[m1, 2, 1] - R[m1, 1, 2]) / s; q[m1, 1] = 0.25 * s
        q[m1, 2] = (R[m1, 0, 1] + R[m1, 1, 0]) / s; q[m1, 3] = (R[m1, 0, 2] + R[m1, 2, 0]) / s
    m2 = (~m0) & (~m1) & (R[:, 1, 1] >= R[:, 2, 2])
    if np.any(m2):
        s = np.sqrt(np.maximum(1.0 + R[m2, 1, 1] - R[m2, 0, 0] - R[m2, 2, 2], 1e-12)) * 2.0
        q[m2, 0] = (R[m2, 0, 2] - R[m2, 2, 0]) / s; q[m2, 1] = (R[m2, 0, 1] + R[m2, 1, 0]) / s
        q[m2, 2] = 0.25 * s; q[m2, 3] = (R[m2, 1, 2] + R[m2, 2, 1]) / s
    m3 = (~m0) & (~m1) & (~m2)
    if np.any(m3):
        s = np.sqrt(np.maximum(1.0 + R[m3, 2, 2] - R[m3, 0, 0] - R[m3, 1, 1], 1e-12)) * 2.0
        q[m3, 0] = (R[m3, 1, 0] - R[m3, 0, 1]) / s; q[m3, 1] = (R[m3, 0, 2] + R[m3, 2, 0]) / s
        q[m3, 2] = (R[m3, 1, 2] + R[m3, 2, 1]) / s; q[m3, 3] = 0.25 * s
    q /= np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), 1e-12)
    if K > 1:
        dots = np.sum(q[:-1] * q[1:], axis=-1)
        flips = np.cumprod(np.where(dots < 0.0, -1.0, 1.0)).astype(np.float32)
        q[1:] *= flips[:, None]
    return q


def list_efa2_clips(efa2_gz_path: str):
    """Returns list of clip names stored in an EFA2 (.efanim.gz) file."""
    if not os.path.isfile(efa2_gz_path):
        return []
    raw = gzip.open(efa2_gz_path, "rb").read()
    mv = memoryview(raw)
    pos = 0
    magic = bytes(mv[0:4])
    if magic != b"EFA2":
        return []
    _, fcount = struct.unpack_from("<II", mv, 4); pos = 12
    for _ in range(fcount):
        nl = struct.unpack_from("<i", mv, pos)[0]; pos += 4 + nl
        pl = struct.unpack_from("<i", mv, pos)[0]; pos += 4 + pl + 44
    ccount = struct.unpack_from("<I", mv, pos)[0]; pos += 4
    names = []
    for _ in range(ccount):
        cl = struct.unpack_from("<i", mv, pos)[0]; pos += 4
        cname = bytes(mv[pos:pos + cl]).decode("utf-8"); pos += cl
        _, bt_cnt, mt_cnt = struct.unpack_from("<fII", mv, pos); pos += 12
        names.append(cname)
        for _ in range(bt_cnt):
            pos += 4
            pk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12
            if pk == 1: pos += 12
            elif pk > 1: pos += 16 + (pk - 1) * 6
            rk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12
            if rk > 0: pos += rk * 8
            sk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12
            if sk > 0: pos += sk * 6
        for _ in range(mt_cnt):
            ml1 = struct.unpack_from("<i", mv, pos)[0]; pos += 4 + ml1
            ml2 = struct.unpack_from("<i", mv, pos)[0]; pos += 4 + ml2
            mk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12 + mk * 2
    return names


def load_efa2_animations(efa2_gz_path: str, arm_obj, filter_names=None):
    """Loads selected (or all if filter_names is None) clips from EFA2 (.efanim.gz) into Blender Actions."""
    if not os.path.isfile(efa2_gz_path) or arm_obj is None:
        return []

    raw = gzip.open(efa2_gz_path, "rb").read()
    mv = memoryview(raw)
    if bytes(mv[0:4]) != b"EFA2":
        raise ValueError("Not an EFA2 animation archive")

    _, fcount = struct.unpack_from("<II", mv, 4)
    pos = 12
    frames = []
    fbx_world_rest = [None] * fcount
    for i in range(fcount):
        nl = struct.unpack_from("<i", mv, pos)[0]; pos += 4
        nm = bytes(mv[pos:pos + nl]).decode("utf-8"); pos += nl
        pl = struct.unpack_from("<i", mv, pos)[0]; pos += 4
        fp = bytes(mv[pos:pos + pl]).decode("utf-8"); pos += pl
        pidx = struct.unpack_from("<i", mv, pos)[0]; pos += 4
        lp = struct.unpack_from("<3f", mv, pos); pos += 12
        lr = struct.unpack_from("<4f", mv, pos); pos += 16
        ls = struct.unpack_from("<3f", mv, pos); pos += 12
        frames.append((nm, fp, pidx, lp, lr, ls))
        q = Quaternion((lr[3], lr[0], lr[1], lr[2])).normalized()
        ml = Matrix.LocRotScale(Vector(lp), q, Vector(ls))
        fbx_world_rest[i] = ml if pidx < 0 else (fbx_world_rest[pidx] @ ml)

    # Because upright rest pose is baked (b_edit == b_init), L_B and R_B depend ONLY on edit-bone rest matrices!
    bone_adapters = [None] * fcount
    for i, (nm, fp, pidx, lp, lr, ls) in enumerate(frames):
        pb = arm_obj.pose.bones.get(nm)
        if pb is None:
            continue
        pb.rotation_mode = 'QUATERNION'
        b_edit = pb.bone.matrix_local
        w_rest = fbx_world_rest[i]
        w_rest_p = fbx_world_rest[pidx] if (pb.parent is not None and pidx >= 0) else Matrix.Identity(4)

        L_mat = np.array(b_edit.inverted() @ w_rest_p, dtype=np.float32)
        R_mat = np.array(w_rest.inverted() @ b_edit, dtype=np.float32)
        bone_adapters[i] = (
            nm, L_mat, R_mat,
            np.array(lp, dtype=np.float32),
            np.array(lr, dtype=np.float32),
            np.array(ls, dtype=np.float32),
            f'pose.bones["{nm}"].location',
            f'pose.bones["{nm}"].rotation_quaternion',
            f'pose.bones["{nm}"].scale',
        )

    linear_enum = bpy.types.Keyframe.bl_rna.properties['interpolation'].enum_items['LINEAR'].value
    bpy.context.scene.render.fps = 60
    fps_scene = 60.0
    want_set = set(filter_names) if filter_names is not None else None

    mesh_by_name = {o.name: o for o in bpy.data.objects if o.type == 'MESH' and o.data.shape_keys is not None}

    ccount = struct.unpack_from("<I", mv, pos)[0]; pos += 4
    loaded_actions = []

    for _ in range(ccount):
        cl = struct.unpack_from("<i", mv, pos)[0]; pos += 4
        cname = bytes(mv[pos:pos + cl]).decode("utf-8"); pos += cl
        rate, bt_cnt, mt_cnt = struct.unpack_from("<fII", mv, pos); pos += 12
        want = (want_set is None) or (cname in want_set)

        if not want:
            for _ in range(bt_cnt):
                pos += 4
                pk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12 + (12 if pk == 1 else (16 + (pk - 1) * 6 if pk > 1 else 0))
                rk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12 + rk * 8
                sk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12 + sk * 6
            for _ in range(mt_cnt):
                ml1 = struct.unpack_from("<i", mv, pos)[0]; pos += 4 + ml1
                ml2 = struct.unpack_from("<i", mv, pos)[0]; pos += 4 + ml2
                mk, _, _ = struct.unpack_from("<Iff", mv, pos); pos += 12 + mk * 2
            continue

        if cname in bpy.data.actions:
            bpy.data.actions.remove(bpy.data.actions[cname])
        act = bpy.data.actions.new(name=cname)
        act.use_fake_user = True
        fcs = act.fcurves

        for _ in range(bt_cnt):
            fidx = struct.unpack_from("<i", mv, pos)[0]; pos += 4

            pk, t0_p, dt_p = struct.unpack_from("<Iff", mv, pos); pos += 12
            if pk == 0:
                pv = None
            elif pk == 1:
                pv = np.frombuffer(mv, dtype=np.float32, count=3, offset=pos).reshape(1, 3); pos += 12
            else:
                p0 = np.frombuffer(mv, dtype=np.float32, count=3, offset=pos); pos += 12
                p_scale = struct.unpack_from("<f", mv, pos)[0]; pos += 4
                dqi = np.frombuffer(mv, dtype=np.uint16, count=3 * (pk - 1), offset=pos).reshape(3, pk - 1).T; pos += (pk - 1) * 6
                qi = np.cumsum(dqi, axis=0, dtype=np.uint16).view(np.int16)
                pv = np.empty((pk, 3), dtype=np.float32)
                pv[0] = p0
                pv[1:] = p0 + qi.astype(np.float32) * p_scale

            rk, t0_r, dt_r = struct.unpack_from("<Iff", mv, pos); pos += 12
            if rk == 0:
                rv = None
            else:
                dqu16 = np.frombuffer(mv, dtype=np.uint16, count=4 * rk, offset=pos).reshape(4, rk).T; pos += rk * 8
                qi16 = np.cumsum(dqu16, axis=0, dtype=np.uint16).view(np.int16)
                rv = qi16.astype(np.float32) / 32767.0

            sk, t0_s, dt_s = struct.unpack_from("<Iff", mv, pos); pos += 12
            if sk == 0:
                sv = None
            else:
                sv = np.frombuffer(mv, dtype=np.float16, count=3 * sk, offset=pos).reshape(sk, 3).astype(np.float32); pos += sk * 6

            ad = bone_adapters[fidx]
            if ad is None:
                continue
            bname, L_mat, R_mat, rest_lp, rest_lr, rest_ls, loc_dp, rot_dp, scl_dp = ad
            K = max(pk, rk, sk)
            if K == 0:
                continue

            if pk == K and K > 1: t0, dt = t0_p, dt_p
            elif rk == K and K > 1: t0, dt = t0_r, dt_r
            elif sk == K and K > 1: t0, dt = t0_s, dt_s
            else: t0, dt = (t0_p if pk > 0 else (t0_r if rk > 0 else t0_s)), 0.0

            times = (t0 + np.arange(K, dtype=np.float32) * dt) if K > 1 else np.array([t0], dtype=np.float32)
            p_arr = pv if pk == K else np.broadcast_to(pv[0] if pk == 1 else rest_lp, (K, 3))
            r_arr = rv if rk == K else np.broadcast_to(rv[0] if rk == 1 else rest_lr, (K, 4))
            s_arr = sv if sk == K else np.broadcast_to(sv[0] if sk == 1 else rest_ls, (K, 3))

            R3 = _quat_xyzw_to_mat3_np(r_arr)
            M = np.zeros((K, 4, 4), dtype=np.float32)
            M[:, :3, :3] = R3 * s_arr[:, None, :]
            M[:, :3, 3] = p_arr
            M[:, 3, 3] = 1.0

            X = L_mat @ M @ R_mat
            bl_loc = X[:, :3, 3]
            bl_scl = np.linalg.norm(X[:, :3, :3], axis=1)
            bl_rot_m = X[:, :3, :3] / np.maximum(bl_scl[:, None, :], 1e-8)
            bl_quat = _mat3_to_quat_wxyz_np(bl_rot_m)
            frame_nums = times * fps_scene + 1.0

            if K > 1 and np.max(np.abs(bl_loc - bl_loc[0])) > 1e-5:
                for c_i in range(3):
                    fc = fcs.new(loc_dp, index=c_i, action_group=bname)
                    fc.keyframe_points.add(K)
                    co = np.empty(K * 2, dtype=np.float32); co[0::2] = frame_nums; co[1::2] = bl_loc[:, c_i]
                    fc.keyframe_points.foreach_set("co", co)
                    fc.keyframe_points.foreach_set("interpolation", np.full(K, linear_enum, dtype=np.int32))
            elif np.max(np.abs(bl_loc[0])) > 1e-5:
                f0 = float(frame_nums[0])
                for c_i in range(3):
                    fc = fcs.new(loc_dp, index=c_i, action_group=bname)
                    fc.keyframe_points.add(1); fc.keyframe_points[0].co = (f0, float(bl_loc[0, c_i]))

            if K > 1 and (1.0 - float(np.min(np.abs(np.sum(bl_quat * bl_quat[0], axis=-1))))) > 2e-6:
                for c_i in range(4):
                    fc = fcs.new(rot_dp, index=c_i, action_group=bname)
                    fc.keyframe_points.add(K)
                    co = np.empty(K * 2, dtype=np.float32); co[0::2] = frame_nums; co[1::2] = bl_quat[:, c_i]
                    fc.keyframe_points.foreach_set("co", co)
                    fc.keyframe_points.foreach_set("interpolation", np.full(K, linear_enum, dtype=np.int32))
            elif abs(abs(float(bl_quat[0, 0])) - 1.0) > 2e-6:
                f0 = float(frame_nums[0])
                q0 = bl_quat[0] if bl_quat[0, 0] >= 0 else -bl_quat[0]
                for c_i in range(4):
                    fc = fcs.new(rot_dp, index=c_i, action_group=bname)
                    fc.keyframe_points.add(1); fc.keyframe_points[0].co = (f0, float(q0[c_i]))

            if K > 1 and np.max(np.abs(bl_scl - bl_scl[0])) > 1e-4:
                for c_i in range(3):
                    fc = fcs.new(scl_dp, index=c_i, action_group=bname)
                    fc.keyframe_points.add(K)
                    co = np.empty(K * 2, dtype=np.float32); co[0::2] = frame_nums; co[1::2] = bl_scl[:, c_i]
                    fc.keyframe_points.foreach_set("co", co)
                    fc.keyframe_points.foreach_set("interpolation", np.full(K, linear_enum, dtype=np.int32))
            elif np.max(np.abs(bl_scl[0] - 1.0)) > 1e-4:
                f0 = float(frame_nums[0])
                for c_i in range(3):
                    fc = fcs.new(scl_dp, index=c_i, action_group=bname)
                    fc.keyframe_points.add(1); fc.keyframe_points[0].co = (f0, float(bl_scl[0, c_i]))

        morph_by_mesh = {}
        for _ in range(mt_cnt):
            ml1 = struct.unpack_from("<i", mv, pos)[0]; pos += 4
            mpath = bytes(mv[pos:pos + ml1]).decode("utf-8"); pos += ml1
            ml2 = struct.unpack_from("<i", mv, pos)[0]; pos += 4
            ch_name = bytes(mv[pos:pos + ml2]).decode("utf-8"); pos += ml2
            mk, t0_m, dt_m = struct.unpack_from("<Iff", mv, pos); pos += 12
            mw = np.frombuffer(mv, dtype=np.float16, count=mk, offset=pos).astype(np.float32); pos += mk * 2
            if mk == 0:
                continue
            leaf_mesh = mpath.split("/")[-1]
            mobj = mesh_by_name.get(leaf_mesh)
            if mobj is not None and ch_name in mobj.data.shape_keys.key_blocks:
                mt = (t0_m + np.arange(mk, dtype=np.float32) * dt_m) if mk > 1 else np.array([t0_m], dtype=np.float32)
                morph_by_mesh.setdefault(mobj, []).append((ch_name, mt, mw))

        for mobj, ch_list in morph_by_mesh.items():
            kname = f"ShapeKey|{mobj.name}|{cname}"
            if kname in bpy.data.actions:
                bpy.data.actions.remove(bpy.data.actions[kname])
            kact = bpy.data.actions.new(name=kname)
            kact.id_root = 'KEY'
            kact.use_fake_user = True
            seen_channels = set()
            for ch_name, mt, mw in ch_list:
                if ch_name in seen_channels:
                    continue
                seen_channels.add(ch_name)
                fc = kact.fcurves.new(f'key_blocks["{ch_name}"].value')
                mk = len(mt)
                fc.keyframe_points.add(mk)
                co = np.empty(mk * 2, dtype=np.float32)
                co[0::2] = mt * fps_scene + 1.0
                co[1::2] = mw * 0.01
                fc.keyframe_points.foreach_set("co", co)
                fc.keyframe_points.foreach_set("interpolation", np.full(mk, linear_enum, dtype=np.int32))

        loaded_actions.append(act)

    return loaded_actions


# ---------------------------------------------------------------------------
# Blender UI Operators & Sidebar Panel (View3D > N > Endfield)
# ---------------------------------------------------------------------------

def _default_efa2_Next_to_blend(filename="animations.efanim.gz"):
    if bpy.data.filepath:
        cand = os.path.join(os.path.dirname(bpy.data.filepath), filename)
        if os.path.isfile(cand):
            return cand
    return ""


def _reset_facial_pose_bones(arm_obj):
    """Reset head child facial/ear control pose bones to rest before switching sparse facial clips."""
    if arm_obj is None or arm_obj.pose is None:
        return
    facial_tokens = ("eye", "brow", "lip", "jaw", "mouth", "nose", "tongue", "cheek", "chin", "face", "teeth", "ear_")
    for pb in arm_obj.pose.bones:
        nl = pb.name.lower()
        if any(t in nl for t in facial_tokens):
            pb.location = (0.0, 0.0, 0.0)
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.rotation_euler = (0.0, 0.0, 0.0)
            pb.scale = (1.0, 1.0, 1.0)


class ENDFIELD_OT_apply_anime_shader(bpy.types.Operator):
    bl_idname = "endfield.apply_anime_shader"
    bl_label = "Apply Endfield Anime Cel Shader"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ext_dir = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else ""
        cnt = apply_endfield_anime_shaders(
            extracted_dir=ext_dir,
            add_outlines=context.scene.endfield_use_outlines,
            outline_thickness=context.scene.endfield_outline_width,
        )
        self.report({'INFO'}, f"Applied Endfield Anime Cel Shader to {cnt} materials.")
        return {'FINISHED'}


class ENDFIELD_OT_toggle_outlines(bpy.types.Operator):
    bl_idname = "endfield.update_outlines"
    bl_label = "Update Anime Outlines"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        set_outlines_enabled(context.scene.endfield_use_outlines, context.scene.endfield_outline_width)
        return {'FINISHED'}


class ENDFIELD_OT_sync_sdf_sun(bpy.types.Operator):
    bl_idname = "endfield.sync_sdf_sun"
    bl_label = "Sync Sun Light to SDF Face"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sun = next((o for o in context.scene.objects if o.type == 'LIGHT' and o.data.type == 'SUN'), None)
        ng = bpy.data.node_groups.get("NG_Endfield_Cel_Face_SDF")
        if sun is None or ng is None:
            self.report({'WARNING'}, "Need a SUN light and NG_Endfield_Cel_Face_SDF in scene.")
            return {'CANCELLED'}
        # Sun forward direction in Blender world (-Z axis of sun object -> light vector toward sun is +Z)
        to_sun = (sun.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
        horiz = max(-1.0, min(1.0, float(to_sun.x)))
        for mat in bpy.data.materials:
            if not mat.use_nodes: continue
            for nd in mat.node_tree.nodes:
                if nd.type == 'GROUP' and nd.node_tree == ng:
                    nd.inputs["Sun Horizontal (-1..1)"].default_value = horiz
        self.report({'INFO'}, f"Synced SDF Face light horizontal angle to {horiz:.2f}")
        return {'FINISHED'}


class ENDFIELD_OT_load_animation(bpy.types.Operator):
    bl_idname = "endfield.load_animation"
    bl_label = "Load Animation Clip(s)"
    bl_options = {'REGISTER', 'UNDO'}

    load_all: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        arm = context.active_object if (context.active_object and context.active_object.type == 'ARMATURE') else next((o for o in context.scene.objects if o.type == 'ARMATURE'), None)
        if arm is None:
            self.report({'ERROR'}, "No Armature found in scene.")
            return {'CANCELLED'}
        path = bpy.path.abspath(context.scene.endfield_anim_bank) or _default_efa2_Next_to_blend()
        if not os.path.isfile(path):
            self.report({'ERROR'}, f"animations.efanim.gz not found: {path}")
            return {'CANCELLED'}

        t0 = time.time()
        filt = None if self.load_all else [context.scene.endfield_clip_name]
        acts = load_efa2_animations(path, arm, filter_names=filt)
        if not acts:
            self.report({'WARNING'}, "No matching animation clip found in archive.")
            return {'CANCELLED'}

        if arm.animation_data is None:
            arm.animation_data_create()
        for tr in list(arm.animation_data.nla_tracks):
            if tr.name.startswith("Endfield_"):
                arm.animation_data.nla_tracks.remove(tr)
        _reset_facial_pose_bones(arm)
        arm.animation_data.action = acts[0]
        # Auto-assign matching ShapeKey facial actions if present
        for o in context.scene.objects:
            if o.type == 'MESH' and o.data.shape_keys is not None:
                ka = bpy.data.actions.get(f"ShapeKey|{o.name}|{acts[0].name}")
                if ka is not None:
                    if o.data.shape_keys.animation_data is None:
                        o.data.shape_keys.animation_data_create()
                    o.data.shape_keys.animation_data.action = ka
                elif o.data.shape_keys.animation_data is not None:
                    o.data.shape_keys.animation_data.action = None
        context.scene.frame_start = int(round(acts[0].frame_range[0]))
        context.scene.frame_end = int(round(acts[0].frame_range[1]))
        context.scene.frame_set(context.scene.frame_start)
        self.report({'INFO'}, f"Loaded {len(acts)} animation(s) in {time.time() - t0:.2f}s.")
        return {'FINISHED'}


class ENDFIELD_OT_load_facial_animation(bpy.types.Operator):
    bl_idname = "endfield.load_facial_animation"
    bl_label = "Load Facial Animation(s)"
    bl_options = {'REGISTER', 'UNDO'}

    load_all: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        arm = context.active_object if (context.active_object and context.active_object.type == 'ARMATURE') else next((o for o in context.scene.objects if o.type == 'ARMATURE'), None)
        if arm is None:
            self.report({'ERROR'}, "No Armature found in scene.")
            return {'CANCELLED'}
        path = bpy.path.abspath(context.scene.endfield_facial_bank) or _default_efa2_Next_to_blend("facial_animations.efanim.gz")
        if not os.path.isfile(path):
            self.report({'ERROR'}, f"facial_animations.efanim.gz not found: {path}")
            return {'CANCELLED'}

        t0 = time.time()
        filt = None if self.load_all else [context.scene.endfield_facial_clip]
        acts = load_efa2_animations(path, arm, filter_names=filt)
        if not acts:
            self.report({'WARNING'}, "No matching facial clip found in archive.")
            return {'CANCELLED'}

        if arm.animation_data is None:
            arm.animation_data_create()
        _reset_facial_pose_bones(arm)

        f_act = acts[0]
        if context.scene.endfield_layer_facial:
            # Keep active body action on base NLA track "Endfield_Body" so facial action layers cleanly on top!
            cur_act = arm.animation_data.action
            if cur_act is not None and not cur_act.name.startswith("Facial_"):
                for tr in list(arm.animation_data.nla_tracks):
                    if tr.name == "Endfield_Body":
                        arm.animation_data.nla_tracks.remove(tr)
                ntr = arm.animation_data.nla_tracks.new()
                ntr.name = "Endfield_Body"
                b_start = max(1, int(round(cur_act.frame_range[0])))
                st = ntr.strips.new(cur_act.name, b_start, cur_act)
                st.blend_type = 'REPLACE'
                st.repeat = max(1.0, round(max(f_act.frame_range[1], cur_act.frame_range[1]) / max(1.0, cur_act.frame_range[1] - cur_act.frame_range[0]), 2))
            arm.animation_data.action = f_act
            arm.animation_data.action_blend_type = 'REPLACE'
        else:
            for tr in list(arm.animation_data.nla_tracks):
                if tr.name.startswith("Endfield_"):
                    arm.animation_data.nla_tracks.remove(tr)
            arm.animation_data.action = f_act
            context.scene.frame_start = int(round(f_act.frame_range[0]))
            context.scene.frame_end = int(round(f_act.frame_range[1]))
            context.scene.frame_set(context.scene.frame_start)

        for o in context.scene.objects:
            if o.type == 'MESH' and o.data.shape_keys is not None:
                ka = bpy.data.actions.get(f"ShapeKey|{o.name}|{f_act.name}")
                if ka is not None:
                    if o.data.shape_keys.animation_data is None:
                        o.data.shape_keys.animation_data_create()
                    o.data.shape_keys.animation_data.action = ka
                elif o.data.shape_keys.animation_data is not None:
                    o.data.shape_keys.animation_data.action = None
                for kb in o.data.shape_keys.key_blocks:
                    if ka is None:
                        kb.value = 0.0

        self.report({'INFO'}, f"Loaded {len(acts)} facial animation(s) in {time.time() - t0:.2f}s.")
        return {'FINISHED'}


class ENDFIELD_OT_clear_facial_layer(bpy.types.Operator):
    bl_idname = "endfield.clear_facial_layer"
    bl_label = "Clear Facial Layer"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object if (context.active_object and context.active_object.type == 'ARMATURE') else next((o for o in context.scene.objects if o.type == 'ARMATURE'), None)
        if arm is None or arm.animation_data is None:
            return {'CANCELLED'}
        _reset_facial_pose_bones(arm)
        restored_body = None
        for tr in list(arm.animation_data.nla_tracks):
            if tr.name == "Endfield_Body" and tr.strips:
                restored_body = tr.strips[0].action
                arm.animation_data.nla_tracks.remove(tr)
        arm.animation_data.action = restored_body
        for o in context.scene.objects:
            if o.type == 'MESH' and o.data.shape_keys is not None:
                if o.data.shape_keys.animation_data is not None:
                    o.data.shape_keys.animation_data.action = None
                for kb in o.data.shape_keys.key_blocks:
                    kb.value = 0.0
        self.report({'INFO'}, "Cleared facial animation layer.")
        return {'FINISHED'}


class ENDFIELD_PT_panel(bpy.types.Panel):
    bl_label = "Endfield Anime Shader & Motion"
    bl_idname = "ENDFIELD_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Endfield"

    def draw(self, context):
        layout = self.layout
        sc = context.scene

        box = layout.box()
        box.label(text="In-Game Anime Cel Shader", icon='SHADING_RENDERED')
        box.operator("endfield.apply_anime_shader", icon='MATERIAL')
        row = box.row(align=True)
        row.prop(sc, "endfield_use_outlines", text="Outlines")
        row.prop(sc, "endfield_outline_width", text="Width")
        box.operator("endfield.update_outlines", icon='MOD_SOLIDIFY')
        box.operator("endfield.sync_sdf_sun", icon='LIGHT_SUN')

        box2 = layout.box()
        box2.label(text="Avatar Animation Bank (.efanim.gz)", icon='ARMATURE_DATA')
        box2.prop(sc, "endfield_anim_bank", text="Archive")
        box2.prop(sc, "endfield_clip_name", text="Clip Name")
        row2 = box2.row(align=True)
        op1 = row2.operator("endfield.load_animation", text="Load & Play Clip", icon='PLAY')
        op1.load_all = False
        op2 = row2.operator("endfield.load_animation", text="Load All 300+", icon='IMPORT')
        op2.load_all = True

        box3 = layout.box()
        box3.label(text="Facial & Ear Morph Bank (.efanim.gz)", icon='MONKEY')
        box3.prop(sc, "endfield_facial_bank", text="Archive")
        box3.prop(sc, "endfield_facial_clip", text="Facial Clip")
        box3.prop(sc, "endfield_layer_facial", text="Layer Facial Over Active Body Motion")
        row3 = box3.row(align=True)
        fop1 = row3.operator("endfield.load_facial_animation", text="Play Facial", icon='PLAY')
        fop1.load_all = False
        fop2 = row3.operator("endfield.load_facial_animation", text="Load All Facial", icon='IMPORT')
        fop2.load_all = True
        box3.operator("endfield.clear_facial_layer", text="Clear Facial Layer", icon='X')


_CLASSES = (
    ENDFIELD_OT_apply_anime_shader,
    ENDFIELD_OT_toggle_outlines,
    ENDFIELD_OT_sync_sdf_sun,
    ENDFIELD_OT_load_animation,
    ENDFIELD_OT_load_facial_animation,
    ENDFIELD_OT_clear_facial_layer,
    ENDFIELD_PT_panel,
)


def register():
    for c in _CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.endfield_use_outlines = bpy.props.BoolProperty(name="Anime Outlines", default=True)
    bpy.types.Scene.endfield_outline_width = bpy.props.FloatProperty(name="Outline Width (m)", default=0.0011, min=0.0, max=0.01, precision=4)
    bpy.types.Scene.endfield_anim_bank = bpy.props.StringProperty(name="Animation Archive", subtype='FILE_PATH', default="//animations.efanim.gz")
    bpy.types.Scene.endfield_clip_name = bpy.props.StringProperty(name="Clip Name", default="A_actor_pelica_idle_loop")
    bpy.types.Scene.endfield_facial_bank = bpy.props.StringProperty(name="Facial Archive", subtype='FILE_PATH', default="//facial_animations.efanim.gz")
    bpy.types.Scene.endfield_facial_clip = bpy.props.StringProperty(name="Facial Clip", default="Facial_Emotion_happyl")
    bpy.types.Scene.endfield_layer_facial = bpy.props.BoolProperty(name="Layer Facial Over Body", default=True)


def unregister():
    for c in reversed(_CLASSES):
        bpy.utils.unregister_class(c)
    del bpy.types.Scene.endfield_use_outlines
    del bpy.types.Scene.endfield_outline_width
    del bpy.types.Scene.endfield_anim_bank
    del bpy.types.Scene.endfield_clip_name
    del bpy.types.Scene.endfield_facial_bank
    del bpy.types.Scene.endfield_facial_clip
    del bpy.types.Scene.endfield_layer_facial


if __name__ == "__main__":
    register()
