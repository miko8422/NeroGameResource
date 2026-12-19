bl_info = {
    "name": "Silver Palace Anime Shader & Animation Toolkit",
    "author": "NeroGameResource Pipeline",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > Silver Palace",
    "description": "In-game style Anime NPR-PBR Hybrid Shaders (SDF Face + DynAO, Kajiya Hair, Cornea Matcap Eye, DirectX->OpenGL Normal, Eye-Masked Outlines) and EFA2 Body/Facial Layering Loader for Silver Palace models",
    "category": "Material",
}

import bpy
import gzip
import hashlib
import json
import math
import os
import struct
import time
import numpy as np
from mathutils import Matrix, Vector, Quaternion
from mathutils.kdtree import KDTree


# ---------------------------------------------------------------------------
# Node Helper Utilities (Blender 4.2+ safe socket binding)
# ---------------------------------------------------------------------------

def _rgba_mix(nt, blend_type: str, loc, fac=0.5):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = 'RGBA'
    m.blend_type = blend_type
    m.clamp_result = True
    m.location = loc
    m.inputs[0].default_value = fac
    rgba_in = [s for s in m.inputs if s.type == 'RGBA']
    rgba_out = [s for s in m.outputs if s.type == 'RGBA'][0]
    return m, m.inputs[0], rgba_in[0], rgba_in[1], rgba_out


def _clean_mat_key(name: str) -> str:
    if not name:
        return ""
    c = name.strip()
    if c.startswith("SP - "):
        c = c[5:]
    if len(c) > 4 and c[-4] == "." and c[-3:].isdigit():
        c = c[:-4]
    return c.strip()


def _load_tex_image(tex_dir: str, filename: str, colorspace: str, cache: dict, channel_packed: bool = False):
    if not filename:
        return None
    key = (filename.lower(), colorspace, channel_packed)
    if key in cache:
        return cache[key]

    cand = os.path.join(tex_dir, filename) if tex_dir else ""
    img = None
    if cand and os.path.isfile(cand):
        img = bpy.data.images.load(cand, check_existing=True)
    else:
        # Check already packed images in .blend by name/stem
        stem = os.path.splitext(filename)[0].lower()
        for existing in bpy.data.images:
            en = os.path.splitext(existing.name)[0].lower()
            if en == stem or existing.name.lower() == filename.lower():
                img = existing
                break

    if img is not None:
        try:
            img.colorspace_settings.name = colorspace
        except Exception:
            pass
        try:
            img.alpha_mode = 'CHANNEL_PACKED' if channel_packed else 'STRAIGHT'
        except Exception:
            pass
        cache[key] = img
    return img


# ---------------------------------------------------------------------------
# Reusable Silver Palace Anime NPR-PBR Node Groups (EEVEE Next + Cycles!)
# ---------------------------------------------------------------------------

def ensure_sp_dx_normal_group():
    """Converts UE5 DirectX tangent-space normal map (Y- green) to OpenGL/Blender (Y+ green)."""
    gname = "NG_SP_DX_Normal"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Normal Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.5, 0.5, 1.0, 1.0)
    s_str = iface.new_socket("Strength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_str.default_value = 0.80; s_str.min_value = 0.0; s_str.max_value = 2.0
    iface.new_socket("Normal", in_out='OUTPUT', socket_type='NodeSocketVector')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-520, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (320, 0)

    sep = ng.nodes.new("ShaderNodeSeparateColor"); sep.location = (-320, 40)
    ng.links.new(n_in.outputs["Normal Color"], sep.inputs["Color"])

    inv_g = ng.nodes.new("ShaderNodeMath"); inv_g.operation = 'SUBTRACT'; inv_g.location = (-140, 20)
    inv_g.inputs[0].default_value = 1.0
    ng.links.new(sep.outputs["Green"], inv_g.inputs[1])

    comb = ng.nodes.new("ShaderNodeCombineColor"); comb.location = (20, 40)
    ng.links.new(sep.outputs["Red"], comb.inputs["Red"])
    ng.links.new(inv_g.outputs["Value"], comb.inputs["Green"])
    ng.links.new(sep.outputs["Blue"], comb.inputs["Blue"])

    nm = ng.nodes.new("ShaderNodeNormalMap"); nm.location = (170, 0)
    ng.links.new(n_in.outputs["Strength"], nm.inputs["Strength"])
    ng.links.new(comb.outputs["Color"], nm.inputs["Color"])
    ng.links.new(nm.outputs["Normal"], n_out.inputs["Normal"])
    return ng


def ensure_sp_outline_material(mat_name="M_SP_Outline", color=(0.062, 0.050, 0.056, 1.0)):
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

    out = nt.nodes.new("ShaderNodeOutputMaterial"); out.location = (520, 0)
    geom = nt.nodes.new("ShaderNodeNewGeometry"); geom.location = (-360, 160)
    lp = nt.nodes.new("ShaderNodeLightPath"); lp.location = (-360, -40)

    vis_mul = nt.nodes.new("ShaderNodeMath"); vis_mul.operation = 'MULTIPLY'; vis_mul.location = (-100, 100)
    nt.links.new(geom.outputs["Backfacing"], vis_mul.inputs[0])
    nt.links.new(lp.outputs["Is Camera Ray"], vis_mul.inputs[1])

    trans = nt.nodes.new("ShaderNodeBsdfTransparent"); trans.location = (60, 120)
    emis = nt.nodes.new("ShaderNodeEmission"); emis.location = (60, -60)
    emis.inputs["Color"].default_value = color
    emis.inputs["Strength"].default_value = 1.0

    mix_sh = nt.nodes.new("ShaderNodeMixShader"); mix_sh.location = (300, 40)
    nt.links.new(vis_mul.outputs["Value"], mix_sh.inputs[0])
    nt.links.new(trans.outputs["BSDF"], mix_sh.inputs[1])
    nt.links.new(emis.outputs["Emission"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])

    bmat["sp_is_outline"] = True
    return bmat


def ensure_sp_cel_body_group():
    """Silver Palace NPR-PBR Hybrid Cel Shader for Body, Outfit, Leather, Metal, Skin & Hat."""
    gname = "NG_SP_Cel_Surface"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Base Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.9, 0.9, 0.9, 1.0)
    iface.new_socket("Shadow Tint", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.76, 0.71, 0.80, 1.0)
    iface.new_socket("DividingLine Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.96, 0.68, 0.60, 1.0)
    s_thr = iface.new_socket("Cel Threshold", in_out='INPUT', socket_type='NodeSocketFloat')
    s_thr.default_value = 0.40; s_thr.min_value = 0.0; s_thr.max_value = 1.0
    s_sft = iface.new_socket("Cel Softness", in_out='INPUT', socket_type='NodeSocketFloat')
    s_sft.default_value = 0.075; s_sft.min_value = 0.002; s_sft.max_value = 0.5
    s_ao = iface.new_socket("AO", in_out='INPUT', socket_type='NodeSocketFloat')
    s_ao.default_value = 1.0; s_ao.min_value = 0.0; s_ao.max_value = 1.0
    s_met = iface.new_socket("Metallic", in_out='INPUT', socket_type='NodeSocketFloat')
    s_met.default_value = 0.0; s_met.min_value = 0.0; s_met.max_value = 1.0
    s_rgh = iface.new_socket("Roughness", in_out='INPUT', socket_type='NodeSocketFloat')
    s_rgh.default_value = 0.55; s_rgh.min_value = 0.04; s_rgh.max_value = 1.0
    s_ani = iface.new_socket("AnisoStrength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_ani.default_value = 0.0; s_ani.min_value = 0.0; s_ani.max_value = 1.5
    iface.new_socket("Aniso Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (1.0, 0.98, 0.95, 1.0)
    s_rim = iface.new_socket("Rim Strength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_rim.default_value = 0.25; s_rim.min_value = 0.0; s_rim.max_value = 2.0
    iface.new_socket("Normal", in_out='INPUT', socket_type='NodeSocketVector')
    iface.new_socket("Emission", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.0, 0.0, 0.0, 1.0)
    s_alp = iface.new_socket("Alpha", in_out='INPUT', socket_type='NodeSocketFloat')
    s_alp.default_value = 1.0; s_alp.min_value = 0.0; s_alp.max_value = 1.0

    iface.new_socket("EEVEE Cel Shader", in_out='OUTPUT', socket_type='NodeSocketShader')
    iface.new_socket("Cycles Stylized Shader", in_out='OUTPUT', socket_type='NodeSocketShader')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-1150, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (1020, 0)

    # 1. Rich HSV Shadow Color
    sep_hsv = ng.nodes.new("ShaderNodeSeparateColor"); sep_hsv.mode = 'HSV'; sep_hsv.location = (-840, 320)
    ng.links.new(n_in.outputs["Base Color"], sep_hsv.inputs["Color"])

    sat_mul = ng.nodes.new("ShaderNodeMath"); sat_mul.operation = 'MULTIPLY'; sat_mul.use_clamp = True; sat_mul.location = (-640, 340)
    sat_mul.inputs[1].default_value = 1.20
    ng.links.new(sep_hsv.outputs[1], sat_mul.inputs[0])

    val_mul = ng.nodes.new("ShaderNodeMath"); val_mul.operation = 'MULTIPLY'; val_mul.use_clamp = True; val_mul.location = (-640, 220)
    val_mul.inputs[1].default_value = 0.72
    ng.links.new(sep_hsv.outputs[2], val_mul.inputs[0])

    comb_hsv = ng.nodes.new("ShaderNodeCombineColor"); comb_hsv.mode = 'HSV'; comb_hsv.location = (-440, 300)
    ng.links.new(sep_hsv.outputs[0], comb_hsv.inputs[0])
    ng.links.new(sat_mul.outputs["Value"], comb_hsv.inputs[1])
    ng.links.new(val_mul.outputs["Value"], comb_hsv.inputs[2])

    _, _, sh_a, sh_b, shadow_col_out = _rgba_mix(ng, 'MULTIPLY', (-220, 300), fac=0.85)
    ng.links.new(comb_hsv.outputs["Color"], sh_a)
    ng.links.new(n_in.outputs["Shadow Tint"], sh_b)

    # 2. Diffuse -> ShaderToRGB -> AO-modulated Cel Step
    diff = ng.nodes.new("ShaderNodeBsdfDiffuse"); diff.location = (-840, -20)
    diff.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    ng.links.new(n_in.outputs["Normal"], diff.inputs["Normal"])

    s2rgb = ng.nodes.new("ShaderNodeShaderToRGB"); s2rgb.location = (-640, -20)
    ng.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])

    sep_l = ng.nodes.new("ShaderNodeSeparateColor"); sep_l.mode = 'HSV'; sep_l.location = (-460, -20)
    ng.links.new(s2rgb.outputs["Color"], sep_l.inputs["Color"])

    ao_lift = ng.nodes.new("ShaderNodeMapRange"); ao_lift.clamp = True; ao_lift.location = (-460, -140)
    ao_lift.inputs["To Min"].default_value = 0.35
    ao_lift.inputs["To Max"].default_value = 1.0
    ng.links.new(n_in.outputs["AO"], ao_lift.inputs["Value"])

    ao_mul = ng.nodes.new("ShaderNodeMath"); ao_mul.operation = 'MULTIPLY'; ao_mul.location = (-280, -20)
    ng.links.new(sep_l.outputs[2], ao_mul.inputs[0])
    ng.links.new(ao_lift.outputs["Result"], ao_mul.inputs[1])

    sub_min = ng.nodes.new("ShaderNodeMath"); sub_min.operation = 'SUBTRACT'; sub_min.location = (-460, -280)
    ng.links.new(n_in.outputs["Cel Threshold"], sub_min.inputs[0])
    ng.links.new(n_in.outputs["Cel Softness"], sub_min.inputs[1])

    add_max = ng.nodes.new("ShaderNodeMath"); add_max.operation = 'ADD'; add_max.location = (-460, -380)
    ng.links.new(n_in.outputs["Cel Threshold"], add_max.inputs[0])
    ng.links.new(n_in.outputs["Cel Softness"], add_max.inputs[1])

    cel_step = ng.nodes.new("ShaderNodeMapRange"); cel_step.interpolation_type = 'SMOOTHSTEP'; cel_step.clamp = True; cel_step.location = (-100, -80)
    ng.links.new(ao_mul.outputs["Value"], cel_step.inputs["Value"])
    ng.links.new(sub_min.outputs["Value"], cel_step.inputs["From Min"])
    ng.links.new(add_max.outputs["Value"], cel_step.inputs["From Max"])

    # Warm DividingLine band right along cel boundary: 4 * s * (1 - s)
    inv_step = ng.nodes.new("ShaderNodeMath"); inv_step.operation = 'SUBTRACT'; inv_step.inputs[0].default_value = 1.0; inv_step.location = (-100, -250)
    ng.links.new(cel_step.outputs["Result"], inv_step.inputs[1])
    edge_band = ng.nodes.new("ShaderNodeMath"); edge_band.operation = 'MULTIPLY'; edge_band.location = (60, -250)
    ng.links.new(cel_step.outputs["Result"], edge_band.inputs[0])
    ng.links.new(inv_step.outputs["Value"], edge_band.inputs[1])
    edge_gain = ng.nodes.new("ShaderNodeMath"); edge_gain.operation = 'MULTIPLY'; edge_gain.use_clamp = True; edge_gain.inputs[1].default_value = 0.72; edge_gain.location = (200, -250)
    ng.links.new(edge_band.outputs["Value"], edge_gain.inputs[0])

    _, cel_fac, cel_a, cel_b, raw_cel_rgb = _rgba_mix(ng, 'MIX', (80, 180))
    ng.links.new(cel_step.outputs["Result"], cel_fac)
    ng.links.new(shadow_col_out, cel_a)
    ng.links.new(n_in.outputs["Base Color"], cel_b)

    _, _, term_a, term_b, warm_term_col = _rgba_mix(ng, 'MULTIPLY', (80, 20), fac=0.45)
    ng.links.new(n_in.outputs["Base Color"], term_a)
    ng.links.new(n_in.outputs["DividingLine Color"], term_b)

    _, eb_fac, eb_a, eb_b, cel_rgb = _rgba_mix(ng, 'MIX', (240, 180))
    ng.links.new(edge_gain.outputs["Value"], eb_fac)
    ng.links.new(raw_cel_rgb, eb_a)
    ng.links.new(warm_term_col, eb_b)

    # 3. Optional Silk/Anisotropy Highlight + Stylized Fresnel Rim
    lw = ng.nodes.new("ShaderNodeLayerWeight"); lw.inputs["Blend"].default_value = 0.28; lw.location = (-460, -520)
    ng.links.new(n_in.outputs["Normal"], lw.inputs["Normal"])

    # Aniso sheen band around mid-facing angles on lit side
    aniso_band = ng.nodes.new("ShaderNodeMapRange"); aniso_band.interpolation_type = 'SMOOTHSTEP'; aniso_band.clamp = True; aniso_band.location = (-240, -640)
    aniso_band.inputs["From Min"].default_value = 0.15
    aniso_band.inputs["From Max"].default_value = 0.55
    ng.links.new(lw.outputs["Facing"], aniso_band.inputs["Value"])
    aniso_mul = ng.nodes.new("ShaderNodeMath"); aniso_mul.operation = 'MULTIPLY'; aniso_mul.use_clamp = True; aniso_mul.location = (-40, -620)
    ng.links.new(aniso_band.outputs["Result"], aniso_mul.inputs[0])
    ng.links.new(n_in.outputs["AnisoStrength"], aniso_mul.inputs[1])
    aniso_lit = ng.nodes.new("ShaderNodeMath"); aniso_lit.operation = 'MULTIPLY'; aniso_lit.use_clamp = True; aniso_lit.location = (120, -620)
    ng.links.new(aniso_mul.outputs["Value"], aniso_lit.inputs[0])
    ng.links.new(cel_step.outputs["Result"], aniso_lit.inputs[1])

    _, ani_fac, ani_a, ani_b, aniso_rgb = _rgba_mix(ng, 'SCREEN', (340, 160))
    ng.links.new(aniso_lit.outputs["Value"], ani_fac)
    ng.links.new(cel_rgb, ani_a)
    ng.links.new(n_in.outputs["Aniso Color"], ani_b)

    rim_step = ng.nodes.new("ShaderNodeMapRange"); rim_step.interpolation_type = 'SMOOTHSTEP'; rim_step.clamp = True; rim_step.location = (-240, -480)
    rim_step.inputs["From Min"].default_value = 0.62
    rim_step.inputs["From Max"].default_value = 0.80
    ng.links.new(lw.outputs["Facing"], rim_step.inputs["Value"])

    rim_mask = ng.nodes.new("ShaderNodeMath"); rim_mask.operation = 'MULTIPLY'; rim_mask.location = (-40, -460)
    ng.links.new(rim_step.outputs["Result"], rim_mask.inputs[0])
    ng.links.new(cel_step.outputs["Result"], rim_mask.inputs[1])

    rim_gain = ng.nodes.new("ShaderNodeMath"); rim_gain.operation = 'MULTIPLY'; rim_gain.use_clamp = True; rim_gain.location = (120, -460)
    ng.links.new(rim_mask.outputs["Value"], rim_gain.inputs[0])
    ng.links.new(n_in.outputs["Rim Strength"], rim_gain.inputs[1])

    _, rim_fac, rim_a, rim_b, rimmed_rgb = _rgba_mix(ng, 'SCREEN', (480, 150))
    ng.links.new(rim_gain.outputs["Value"], rim_fac)
    ng.links.new(aniso_rgb, rim_a)
    rim_b.default_value = (0.95, 0.97, 1.0, 1.0)

    # Add Emission
    _, _, em_a, em_b, final_cel_rgb = _rgba_mix(ng, 'ADD', (620, 150), fac=1.0)
    ng.links.new(rimmed_rgb, em_a)
    ng.links.new(n_in.outputs["Emission"], em_b)

    emis_cel = ng.nodes.new("ShaderNodeEmission"); emis_cel.location = (740, 190)
    ng.links.new(final_cel_rgb, emis_cel.inputs["Color"])

    # Metallic / Glossy Principled reflection blend for Victorian brass, buckles, gems & silk luster
    p_bsdf = ng.nodes.new("ShaderNodeBsdfPrincipled"); p_bsdf.location = (380, -240)
    ng.links.new(n_in.outputs["Base Color"], p_bsdf.inputs["Base Color"])
    ng.links.new(n_in.outputs["Metallic"], p_bsdf.inputs["Metallic"])
    ng.links.new(n_in.outputs["Roughness"], p_bsdf.inputs["Roughness"])
    ng.links.new(n_in.outputs["Normal"], p_bsdf.inputs["Normal"])
    ng.links.new(n_in.outputs["Alpha"], p_bsdf.inputs["Alpha"])
    if "Emission Color" in p_bsdf.inputs:
        ng.links.new(n_in.outputs["Emission"], p_bsdf.inputs["Emission Color"])
        p_bsdf.inputs["Emission Strength"].default_value = 1.3

    met_blend = ng.nodes.new("ShaderNodeMath"); met_blend.operation = 'MULTIPLY'; met_blend.location = (700, 20)
    met_blend.inputs[1].default_value = 0.68
    ng.links.new(n_in.outputs["Metallic"], met_blend.inputs[0])

    mix_met = ng.nodes.new("ShaderNodeMixShader"); mix_met.location = (840, 120)
    ng.links.new(met_blend.outputs["Value"], mix_met.inputs[0])
    ng.links.new(emis_cel.outputs["Emission"], mix_met.inputs[1])
    ng.links.new(p_bsdf.outputs["BSDF"], mix_met.inputs[2])

    trans_sh = ng.nodes.new("ShaderNodeBsdfTransparent"); trans_sh.location = (840, 260)
    mix_alp = ng.nodes.new("ShaderNodeMixShader"); mix_alp.location = (940, 180)
    ng.links.new(n_in.outputs["Alpha"], mix_alp.inputs[0])
    ng.links.new(trans_sh.outputs["BSDF"], mix_alp.inputs[1])
    ng.links.new(mix_met.outputs["Shader"], mix_alp.inputs[2])

    ng.links.new(mix_alp.outputs["Shader"], n_out.inputs["EEVEE Cel Shader"])
    ng.links.new(p_bsdf.outputs["BSDF"], n_out.inputs["Cycles Stylized Shader"])
    return ng


def ensure_sp_cel_hair_group():
    """Silver Palace Kajiya-Kay Anisotropic Anime Hair Shader (CHANNEL_PACKED BaseMap safe)."""
    gname = "NG_SP_Cel_Hair"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Base Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.35, 0.30, 0.38, 1.0)
    iface.new_socket("Shadow Tint", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.76, 0.72, 0.84, 1.0)
    iface.new_socket("Kajiya1 Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.95, 0.92, 1.0, 1.0)
    iface.new_socket("Kajiya2 Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.75, 0.78, 0.92, 1.0)
    s_k1 = iface.new_socket("Kajiya1 Strength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_k1.default_value = 0.42; s_k1.min_value = 0.0; s_k1.max_value = 1.5
    s_k2 = iface.new_socket("Kajiya2 Strength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_k2.default_value = 0.22; s_k2.min_value = 0.0; s_k2.max_value = 1.5
    s_sh1 = iface.new_socket("Kajiya1 Shift", in_out='INPUT', socket_type='NodeSocketFloat')
    s_sh1.default_value = 0.08; s_sh1.min_value = -1.0; s_sh1.max_value = 1.0
    s_msk = iface.new_socket("Aniso Mask", in_out='INPUT', socket_type='NodeSocketColor')
    s_msk.default_value = (0.85, 0.5, 1.0, 1.0)
    s_rim = iface.new_socket("Rim Strength", in_out='INPUT', socket_type='NodeSocketFloat')
    s_rim.default_value = 0.28; s_rim.min_value = 0.0; s_rim.max_value = 1.5
    iface.new_socket("Normal", in_out='INPUT', socket_type='NodeSocketVector')
    iface.new_socket("EEVEE Cel Shader", in_out='OUTPUT', socket_type='NodeSocketShader')
    iface.new_socket("Cycles Stylized Shader", in_out='OUTPUT', socket_type='NodeSocketShader')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-1050, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (900, 0)

    # 1. Hair Shadow Color
    sep_hsv = ng.nodes.new("ShaderNodeSeparateColor"); sep_hsv.mode = 'HSV'; sep_hsv.location = (-780, 280)
    ng.links.new(n_in.outputs["Base Color"], sep_hsv.inputs["Color"])
    sat_m = ng.nodes.new("ShaderNodeMath"); sat_m.operation = 'MULTIPLY'; sat_m.use_clamp = True; sat_m.inputs[1].default_value = 1.18; sat_m.location = (-580, 300)
    ng.links.new(sep_hsv.outputs[1], sat_m.inputs[0])
    val_m = ng.nodes.new("ShaderNodeMath"); val_m.operation = 'MULTIPLY'; val_m.use_clamp = True; val_m.inputs[1].default_value = 0.74; val_m.location = (-580, 190)
    ng.links.new(sep_hsv.outputs[2], val_m.inputs[0])
    comb_hsv = ng.nodes.new("ShaderNodeCombineColor"); comb_hsv.mode = 'HSV'; comb_hsv.location = (-400, 260)
    ng.links.new(sep_hsv.outputs[0], comb_hsv.inputs[0])
    ng.links.new(sat_m.outputs["Value"], comb_hsv.inputs[1])
    ng.links.new(val_m.outputs["Value"], comb_hsv.inputs[2])

    _, _, sha, shb, sh_col = _rgba_mix(ng, 'MULTIPLY', (-200, 260), fac=0.82)
    ng.links.new(comb_hsv.outputs["Color"], sha)
    ng.links.new(n_in.outputs["Shadow Tint"], shb)

    # 2. Cel Light Factor
    diff = ng.nodes.new("ShaderNodeBsdfDiffuse"); diff.location = (-780, -20)
    ng.links.new(n_in.outputs["Normal"], diff.inputs["Normal"])
    s2rgb = ng.nodes.new("ShaderNodeShaderToRGB"); s2rgb.location = (-580, -20)
    ng.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])
    sep_l = ng.nodes.new("ShaderNodeSeparateColor"); sep_l.mode = 'HSV'; sep_l.location = (-400, -20)
    ng.links.new(s2rgb.outputs["Color"], sep_l.inputs["Color"])

    cel_step = ng.nodes.new("ShaderNodeMapRange"); cel_step.interpolation_type = 'SMOOTHSTEP'; cel_step.clamp = True; cel_step.location = (-200, -20)
    cel_step.inputs["From Min"].default_value = 0.34
    cel_step.inputs["From Max"].default_value = 0.45
    ng.links.new(sep_l.outputs[2], cel_step.inputs["Value"])

    _, cfac, ca, cb, hair_cel = _rgba_mix(ng, 'MIX', (20, 160))
    ng.links.new(cel_step.outputs["Result"], cfac)
    ng.links.new(sh_col, ca)
    ng.links.new(n_in.outputs["Base Color"], cb)

    # 3. Kajiya-Kay Anisotropic Angel-Ring Band (view-normal Y + SpecularMask G shift, masked by R & lit factor)
    geom = ng.nodes.new("ShaderNodeNewGeometry"); geom.location = (-820, -320)
    vtrans = ng.nodes.new("ShaderNodeVectorTransform"); vtrans.vector_type = 'NORMAL'; vtrans.convert_from = 'WORLD'; vtrans.convert_to = 'CAMERA'; vtrans.location = (-620, -320)
    ng.links.new(geom.outputs["Normal"], vtrans.inputs["Vector"])
    sep_vn = ng.nodes.new("ShaderNodeSeparateXYZ"); sep_vn.location = (-430, -320)
    ng.links.new(vtrans.outputs["Vector"], sep_vn.inputs["Vector"])

    sep_m = ng.nodes.new("ShaderNodeSeparateColor"); sep_m.location = (-620, -480)
    ng.links.new(n_in.outputs["Aniso Mask"], sep_m.inputs["Color"])

    # Shift view-normal vertical component by jitter mask (G - 0.5) * 0.35 + Kajiya1 Shift
    jit = ng.nodes.new("ShaderNodeMath"); jit.operation = 'MULTIPLY_ADD'; jit.location = (-430, -480)
    jit.inputs[1].default_value = 0.34; jit.inputs[2].default_value = -0.17
    ng.links.new(sep_m.outputs["Green"], jit.inputs[0])

    add_sh = ng.nodes.new("ShaderNodeMath"); add_sh.operation = 'ADD'; add_sh.location = (-250, -380)
    ng.links.new(sep_vn.outputs["Y"], add_sh.inputs[0])
    ng.links.new(jit.outputs["Value"], add_sh.inputs[1])

    sub_k1 = ng.nodes.new("ShaderNodeMath"); sub_k1.operation = 'SUBTRACT'; sub_k1.location = (-90, -380)
    ng.links.new(add_sh.outputs["Value"], sub_k1.inputs[0])
    ng.links.new(n_in.outputs["Kajiya1 Shift"], sub_k1.inputs[1])

    abs_k1 = ng.nodes.new("ShaderNodeMath"); abs_k1.operation = 'ABSOLUTE'; abs_k1.location = (60, -380)
    ng.links.new(sub_k1.outputs["Value"], abs_k1.inputs[0])

    band1 = ng.nodes.new("ShaderNodeMapRange"); band1.interpolation_type = 'SMOOTHSTEP'; band1.clamp = True; band1.location = (210, -380)
    band1.inputs["From Min"].default_value = 0.22
    band1.inputs["From Max"].default_value = 0.03
    ng.links.new(abs_k1.outputs["Value"], band1.inputs["Value"])

    k1_m1 = ng.nodes.new("ShaderNodeMath"); k1_m1.operation = 'MULTIPLY'; k1_m1.location = (380, -360)
    ng.links.new(band1.outputs["Result"], k1_m1.inputs[0])
    ng.links.new(sep_m.outputs["Red"], k1_m1.inputs[1])

    k1_m2 = ng.nodes.new("ShaderNodeMath"); k1_m2.operation = 'MULTIPLY'; k1_m2.location = (380, -240)
    ng.links.new(k1_m1.outputs["Value"], k1_m2.inputs[0])
    ng.links.new(cel_step.outputs["Result"], k1_m2.inputs[1])

    k1_str = ng.nodes.new("ShaderNodeMath"); k1_str.operation = 'MULTIPLY'; k1_str.use_clamp = True; k1_str.location = (520, -240)
    ng.links.new(k1_m2.outputs["Value"], k1_str.inputs[0])
    ng.links.new(n_in.outputs["Kajiya1 Strength"], k1_str.inputs[1])

    _, kfac, ka, kb, hair_spec = _rgba_mix(ng, 'SCREEN', (300, 160))
    ng.links.new(k1_str.outputs["Value"], kfac)
    ng.links.new(hair_cel, ka)
    ng.links.new(n_in.outputs["Kajiya1 Color"], kb)

    # 4. Rim Light
    lw = ng.nodes.new("ShaderNodeLayerWeight"); lw.inputs["Blend"].default_value = 0.26; lw.location = (-200, -600)
    ng.links.new(n_in.outputs["Normal"], lw.inputs["Normal"])
    r_step = ng.nodes.new("ShaderNodeMapRange"); r_step.interpolation_type = 'SMOOTHSTEP'; r_step.clamp = True; r_step.location = (0, -600)
    r_step.inputs["From Min"].default_value = 0.64; r_step.inputs["From Max"].default_value = 0.82
    ng.links.new(lw.outputs["Facing"], r_step.inputs["Value"])
    r_mul = ng.nodes.new("ShaderNodeMath"); r_mul.operation = 'MULTIPLY'; r_mul.location = (200, -600)
    ng.links.new(r_step.outputs["Result"], r_mul.inputs[0])
    ng.links.new(cel_step.outputs["Result"], r_mul.inputs[1])
    r_gain = ng.nodes.new("ShaderNodeMath"); r_gain.operation = 'MULTIPLY'; r_gain.use_clamp = True; r_gain.location = (380, -600)
    ng.links.new(r_mul.outputs["Value"], r_gain.inputs[0])
    ng.links.new(n_in.outputs["Rim Strength"], r_gain.inputs[1])

    _, rfac, ra, rb, hair_final = _rgba_mix(ng, 'SCREEN', (560, 160))
    ng.links.new(r_gain.outputs["Value"], rfac)
    ng.links.new(hair_spec, ra)
    rb.default_value = (0.95, 0.96, 1.0, 1.0)

    emis = ng.nodes.new("ShaderNodeEmission"); emis.location = (720, 180)
    ng.links.new(hair_final, emis.inputs["Color"])

    p_bsdf = ng.nodes.new("ShaderNodeBsdfPrincipled"); p_bsdf.location = (560, -80)
    p_bsdf.inputs["Roughness"].default_value = 0.42
    ng.links.new(n_in.outputs["Base Color"], p_bsdf.inputs["Base Color"])
    ng.links.new(n_in.outputs["Normal"], p_bsdf.inputs["Normal"])

    ng.links.new(emis.outputs["Emission"], n_out.inputs["EEVEE Cel Shader"])
    ng.links.new(p_bsdf.outputs["BSDF"], n_out.inputs["Cycles Stylized Shader"])
    return ng


def ensure_sp_sdf_face_group():
    """Silver Palace Authentic SDF Face + DynAO + Lip Specular Anime Shader."""
    gname = "NG_SP_Cel_Face_SDF"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Base Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.97, 0.88, 0.85, 1.0)
    iface.new_socket("Shadow Tint", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.92, 0.75, 0.73, 1.0)
    iface.new_socket("SDF DividingLine Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.98, 0.74, 0.68, 1.0)
    s_sdf = iface.new_socket("SDF Value", in_out='INPUT', socket_type='NodeSocketFloat')
    s_sdf.default_value = 0.65; s_sdf.min_value = 0.0; s_sdf.max_value = 1.0
    s_sdfm = iface.new_socket("SDF Mirrored", in_out='INPUT', socket_type='NodeSocketFloat')
    s_sdfm.default_value = 0.65; s_sdfm.min_value = 0.0; s_sdfm.max_value = 1.0
    s_ao = iface.new_socket("DynAO", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.0, 0.0, 0.0, 1.0)
    s_spec = iface.new_socket("SDF Specular", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.0, 0.0, 0.0, 1.0)
    s_ang = iface.new_socket("Sun Horizontal (-1..1)", in_out='INPUT', socket_type='NodeSocketFloat')
    s_ang.default_value = 0.24; s_ang.min_value = -1.0; s_ang.max_value = 1.0
    s_alp = iface.new_socket("Alpha", in_out='INPUT', socket_type='NodeSocketFloat')
    s_alp.default_value = 1.0; s_alp.min_value = 0.0; s_alp.max_value = 1.0

    iface.new_socket("EEVEE Cel Shader", in_out='OUTPUT', socket_type='NodeSocketShader')
    iface.new_socket("Cycles Stylized Shader", in_out='OUTPUT', socket_type='NodeSocketShader')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-980, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (860, 0)

    # Select SDF side based on Sun Horizontal sign (>0 right light, <0 left light)
    gt_zero = ng.nodes.new("ShaderNodeMath"); gt_zero.operation = 'GREATER_THAN'; gt_zero.inputs[1].default_value = 0.0; gt_zero.location = (-720, 40)
    ng.links.new(n_in.outputs["Sun Horizontal (-1..1)"], gt_zero.inputs[0])

    mix_sdf = ng.nodes.new("ShaderNodeMix"); mix_sdf.data_type = 'FLOAT'; mix_sdf.location = (-520, -40)
    ng.links.new(gt_zero.outputs["Value"], mix_sdf.inputs[0])
    ng.links.new(n_in.outputs["SDF Mirrored"], mix_sdf.inputs[2])
    ng.links.new(n_in.outputs["SDF Value"], mix_sdf.inputs[3])

    # Threshold = |Sun Horizontal| * 0.45 + 0.14 (keeps front-lit face bright and clean like in-game!)
    abs_ang = ng.nodes.new("ShaderNodeMath"); abs_ang.operation = 'ABSOLUTE'; abs_ang.location = (-720, -220)
    ng.links.new(n_in.outputs["Sun Horizontal (-1..1)"], abs_ang.inputs[0])

    thr = ng.nodes.new("ShaderNodeMath"); thr.operation = 'MULTIPLY_ADD'; thr.location = (-520, -220)
    thr.inputs[1].default_value = 0.44
    thr.inputs[2].default_value = 0.14
    ng.links.new(abs_ang.outputs["Value"], thr.inputs[0])

    t_min = ng.nodes.new("ShaderNodeMath"); t_min.operation = 'SUBTRACT'; t_min.inputs[1].default_value = 0.035; t_min.location = (-320, -180)
    ng.links.new(thr.outputs["Value"], t_min.inputs[0])
    t_max = ng.nodes.new("ShaderNodeMath"); t_max.operation = 'ADD'; t_max.inputs[1].default_value = 0.035; t_max.location = (-320, -300)
    ng.links.new(thr.outputs["Value"], t_max.inputs[0])

    sdf_step = ng.nodes.new("ShaderNodeMapRange"); sdf_step.interpolation_type = 'SMOOTHSTEP'; sdf_step.clamp = True; sdf_step.location = (-120, -100)
    ng.links.new(mix_sdf.outputs[0], sdf_step.inputs["Value"])
    ng.links.new(t_min.outputs["Value"], sdf_step.inputs["From Min"])
    ng.links.new(t_max.outputs["Value"], sdf_step.inputs["From Max"])

    # Soft DynAO ambient darkening (DynAO stores subtle left/right nose/brow occlusion in R/B, 0 = unoccluded)
    sep_ao = ng.nodes.new("ShaderNodeSeparateColor"); sep_ao.location = (-520, 260)
    ng.links.new(n_in.outputs["DynAO"], sep_ao.inputs["Color"])
    mix_ao = ng.nodes.new("ShaderNodeMix"); mix_ao.data_type = 'FLOAT'; mix_ao.location = (-320, 260)
    ng.links.new(gt_zero.outputs["Value"], mix_ao.inputs[0])
    ng.links.new(sep_ao.outputs["Blue"], mix_ao.inputs[2])
    ng.links.new(sep_ao.outputs["Red"], mix_ao.inputs[3])

    ao_atten = ng.nodes.new("ShaderNodeMath"); ao_atten.operation = 'MULTIPLY_ADD'; ao_atten.use_clamp = True; ao_atten.location = (-120, 260)
    ao_atten.inputs[1].default_value = -0.35
    ao_atten.inputs[2].default_value = 1.0
    ng.links.new(mix_ao.outputs[0], ao_atten.inputs[0])

    lit_fac = ng.nodes.new("ShaderNodeMath"); lit_fac.operation = 'MULTIPLY'; lit_fac.use_clamp = True; lit_fac.location = (60, -20)
    ng.links.new(sdf_step.outputs["Result"], lit_fac.inputs[0])
    ng.links.new(ao_atten.outputs["Value"], lit_fac.inputs[1])

    _, _, sh_a, sh_b, face_sh = _rgba_mix(ng, 'MULTIPLY', (-120, 110), fac=0.88)
    ng.links.new(n_in.outputs["Base Color"], sh_a)
    ng.links.new(n_in.outputs["Shadow Tint"], sh_b)

    _, f_fac, f_a, f_b, face_lit = _rgba_mix(ng, 'MIX', (240, 80))
    ng.links.new(lit_fac.outputs["Value"], f_fac)
    ng.links.new(face_sh, f_a)
    ng.links.new(n_in.outputs["Base Color"], f_b)

    # Subtle lip / nose tip highlight from SDF Specular Map
    sep_sp = ng.nodes.new("ShaderNodeSeparateColor"); sep_sp.location = (60, -240)
    ng.links.new(n_in.outputs["SDF Specular"], sep_sp.inputs["Color"])
    hl_mul = ng.nodes.new("ShaderNodeMath"); hl_mul.operation = 'MULTIPLY'; hl_mul.use_clamp = True; hl_mul.location = (240, -220)
    ng.links.new(sep_sp.outputs["Red"], hl_mul.inputs[0])
    ng.links.new(lit_fac.outputs["Value"], hl_mul.inputs[1])
    hl_gain = ng.nodes.new("ShaderNodeMath"); hl_gain.operation = 'MULTIPLY'; hl_gain.inputs[1].default_value = 0.20; hl_gain.location = (380, -220)
    ng.links.new(hl_mul.outputs["Value"], hl_gain.inputs[0])

    _, hl_fac, hl_a, hl_b, face_final = _rgba_mix(ng, 'SCREEN', (480, 80))
    ng.links.new(hl_gain.outputs["Value"], hl_fac)
    ng.links.new(face_lit, hl_a)
    hl_b.default_value = (1.0, 0.96, 0.94, 1.0)

    emis = ng.nodes.new("ShaderNodeEmission"); emis.location = (620, 120)
    ng.links.new(face_final, emis.inputs["Color"])

    trans = ng.nodes.new("ShaderNodeBsdfTransparent"); trans.location = (620, 240)
    mix_alp = ng.nodes.new("ShaderNodeMixShader"); mix_alp.location = (740, 160)
    ng.links.new(n_in.outputs["Alpha"], mix_alp.inputs[0])
    ng.links.new(trans.outputs["BSDF"], mix_alp.inputs[1])
    ng.links.new(emis.outputs["Emission"], mix_alp.inputs[2])

    p_bsdf = ng.nodes.new("ShaderNodeBsdfPrincipled"); p_bsdf.location = (620, -100)
    p_bsdf.inputs["Roughness"].default_value = 0.72
    ng.links.new(face_final, p_bsdf.inputs["Base Color"])
    ng.links.new(n_in.outputs["Alpha"], p_bsdf.inputs["Alpha"])

    ng.links.new(mix_alp.outputs["Shader"], n_out.inputs["EEVEE Cel Shader"])
    ng.links.new(p_bsdf.outputs["BSDF"], n_out.inputs["Cycles Stylized Shader"])
    return ng


def ensure_sp_eye_pupil_group():
    """Silver Palace Vivid Anime Iris / Pupil Shader (BaseMap + EmissiveMap + Caustic lift)."""
    gname = "NG_SP_Eye_Pupil"
    if gname in bpy.data.node_groups:
        return bpy.data.node_groups[gname]

    ng = bpy.data.node_groups.new(gname, "ShaderNodeTree")
    iface = ng.interface
    iface.new_socket("Base Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.4, 0.5, 0.7, 1.0)
    iface.new_socket("Emissive Color", in_out='INPUT', socket_type='NodeSocketColor').default_value = (0.0, 0.0, 0.0, 1.0)
    s_alp = iface.new_socket("Alpha", in_out='INPUT', socket_type='NodeSocketFloat')
    s_alp.default_value = 1.0; s_alp.min_value = 0.0; s_alp.max_value = 1.0
    iface.new_socket("EEVEE Cel Shader", in_out='OUTPUT', socket_type='NodeSocketShader')
    iface.new_socket("Cycles Stylized Shader", in_out='OUTPUT', socket_type='NodeSocketShader')

    n_in = ng.nodes.new("NodeGroupInput"); n_in.location = (-520, 0)
    n_out = ng.nodes.new("NodeGroupOutput"); n_out.location = (520, 0)

    hsv = ng.nodes.new("ShaderNodeHueSaturation"); hsv.location = (-280, 100)
    hsv.inputs["Saturation"].default_value = 1.12
    hsv.inputs["Value"].default_value = 1.08
    ng.links.new(n_in.outputs["Base Color"], hsv.inputs["Color"])

    _, _, a1, b1, eye_rgb = _rgba_mix(ng, 'ADD', (-60, 80), fac=0.85)
    ng.links.new(hsv.outputs["Color"], a1)
    ng.links.new(n_in.outputs["Emissive Color"], b1)

    emis = ng.nodes.new("ShaderNodeEmission"); emis.location = (140, 120)
    emis.inputs["Strength"].default_value = 1.04
    ng.links.new(eye_rgb, emis.inputs["Color"])

    trans = ng.nodes.new("ShaderNodeBsdfTransparent"); trans.location = (140, 240)
    mix_alp = ng.nodes.new("ShaderNodeMixShader"); mix_alp.location = (320, 150)
    ng.links.new(n_in.outputs["Alpha"], mix_alp.inputs[0])
    ng.links.new(trans.outputs["BSDF"], mix_alp.inputs[1])
    ng.links.new(emis.outputs["Emission"], mix_alp.inputs[2])

    ng.links.new(mix_alp.outputs["Shader"], n_out.inputs["EEVEE Cel Shader"])
    ng.links.new(mix_alp.outputs["Shader"], n_out.inputs["Cycles Stylized Shader"])
    return ng


# ---------------------------------------------------------------------------
# Material Classification & Automatic Application
# ---------------------------------------------------------------------------

def classify_sp_material_slot(mat_name: str, meta: dict) -> str:
    low = _clean_mat_key(mat_name).lower()
    bm = str(meta.get("BlendMode", "")) if meta else ""
    props = meta.get("Properties", {}) if meta else {}
    bpo = props.get("BasePropertyOverrides", {}) if isinstance(props, dict) else {}
    toon = str(bpo.get("LocalLightToonType", "")) if isinstance(bpo, dict) else ""
    texs = meta.get("Textures", {}) if meta else {}

    if meta and meta.get("IsNull"):
        return "NULL"
    if bm == "BLEND_Modulate" or "lashshadow" in low:
        return "LASH_SHADOW"
    if bm == "BLEND_Additive" or "irisring" in low or "eyetrans" in low:
        return "EYE_TRANS"
    if "cornea" in low or (bm == "BLEND_Translucent" and "MatcapMap" in texs):
        return "CORNEA"
    if "pupil" in low or "eye" in low:
        return "EYE"
    if "face" in low or ("SDF Shadow Map" in texs and "pupil" not in low and "cornea" not in low):
        return "FACE"
    if "skin" in low or "NPR1" in toon or "Skin Mask" in texs:
        return "SKIN"
    if "hair" in low or "NPR0" in toon:
        return "HAIR"
    if bm == "BLEND_Translucent" and ("ColorTex2" in texs or "MergeTex2" in texs) and "BaseMap" not in texs:
        return "VEIL_FX"
    if bm == "BLEND_Translucent":
        return "TRANSLUCENT"
    return "BODY"


def _set_mat_blend(bmat, mode: str, two_sided: bool = False):
    bmat.use_backface_culling = not two_sided
    if hasattr(bmat, "use_backface_culling_shadow"):
        bmat.use_backface_culling_shadow = not two_sided
    if hasattr(bmat, "surface_render_method"):
        bmat.surface_render_method = 'BLENDED' if mode == 'BLEND' else 'DITHERED'


def apply_silver_palace_anime_shaders(extracted_dir: str = "", add_outlines: bool = True, outline_thickness: float = 0.0010):
    """Applies Silver Palace Anime NPR-PBR Shaders + Eye-Masked Outlines to all scene character materials."""
    mat_metas = {}
    tex_dir = ""
    if extracted_dir and os.path.isdir(extracted_dir):
         cand_tex = os.path.join(extracted_dir, "Textures")
         tex_dir = cand_tex if os.path.isdir(cand_tex) else extracted_dir
         mj = os.path.join(extracted_dir, "materials.json")
         if os.path.isfile(mj):
             with open(mj, "r", encoding="utf-8") as f:
                 for item in json.load(f):
                     mat_metas[item["Name"].lower()] = item

    ng_dx_norm = ensure_sp_dx_normal_group()
    ng_body = ensure_sp_cel_body_group()
    ng_hair = ensure_sp_cel_hair_group()
    ng_face = ensure_sp_sdf_face_group()
    ng_eye = ensure_sp_eye_pupil_group()
    outline_mat = ensure_sp_outline_material() if add_outlines else None

    img_cache = {}
    configured = 0

    for bmat in list(bpy.data.materials):
        if bmat.get("sp_is_outline"):
            continue
        clean_name = _clean_mat_key(bmat.name)
        meta = mat_metas.get(clean_name.lower())
        kind = classify_sp_material_slot(clean_name, meta)

        texs = meta.get("Textures", {}) if meta else {}
        colors = meta.get("Colors", {}) if meta else {}
        scalars = meta.get("Scalars", {}) if meta else {}
        props = meta.get("Properties", {}) if meta else {}
        bpo = props.get("BasePropertyOverrides", {}) if isinstance(props, dict) else {}
        two_sided = bool(bpo.get("TwoSided", False)) if isinstance(bpo, dict) else False
        clip_thr = float(bpo.get("OpacityMaskClipValue", 0.3333)) if isinstance(bpo, dict) else 0.3333
        bm_str = str(meta.get("BlendMode", "BLEND_Opaque")) if meta else "BLEND_Opaque"

        def _col_tuple(key, default=(1.0, 1.0, 1.0, 1.0)):
            c = colors.get(key)
            if isinstance(c, dict):
                return (float(c.get("R", default[0])), float(c.get("G", default[1])), float(c.get("B", default[2])), float(c.get("A", default[3])))
            return default

        def _tex_img(keys, cs="sRGB", packed=False):
            for k in keys:
                if k in texs:
                    return _load_tex_image(tex_dir, texs[k], cs, img_cache, channel_packed=packed)
            return None

        # Preserve already-packed textures if re-running inside a saved .blend without raw folder
        existing_base = None
        if bmat.use_nodes:
            for nd in bmat.node_tree.nodes:
                if nd.type == 'TEX_IMAGE' and nd.image and existing_base is None:
                    existing_base = nd.image

        bmat.use_nodes = True
        bmat["sp_mat_kind"] = kind
        nt = bmat.node_tree
        nt.nodes.clear()

        out_eevee = nt.nodes.new("ShaderNodeOutputMaterial"); out_eevee.target = 'EEVEE'; out_eevee.location = (560, 80)
        out_cycles = nt.nodes.new("ShaderNodeOutputMaterial"); out_cycles.target = 'CYCLES'; out_cycles.location = (560, -100)

        # 1. NULL HELPER SLOT -> Pure Transparent
        if kind == "NULL":
            tr = nt.nodes.new("ShaderNodeBsdfTransparent"); tr.location = (200, 0)
            nt.links.new(tr.outputs["BSDF"], out_eevee.inputs["Surface"])
            nt.links.new(tr.outputs["BSDF"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'BLEND', two_sided=True)
            bmat["sp_skip_outline"] = True
            configured += 1
            continue

        # 2. LASH SHADOW (BLEND_Modulate upper-eyelid soft anime shadow)
        if kind == "LASH_SHADOW":
            img_d = _tex_img(("BaseMap", "PM_Diffuse"), "sRGB") or existing_base
            tr = nt.nodes.new("ShaderNodeBsdfTransparent"); tr.location = (120, 120)
            em = nt.nodes.new("ShaderNodeEmission"); em.location = (120, -60)
            em.inputs["Color"].default_value = (0.28, 0.20, 0.23, 1.0)
            em.inputs["Strength"].default_value = 1.0
            mix_sh = nt.nodes.new("ShaderNodeMixShader"); mix_sh.location = (340, 40)
            mix_sh.inputs[0].default_value = 0.28
            if img_d:
                td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-260, 0)
                # Modulate map darkens where RGB < 1 or Alpha > 0; use (1 - R) * Alpha * 0.38
                sep = nt.nodes.new("ShaderNodeSeparateColor"); sep.location = (-20, -40)
                nt.links.new(td.outputs["Color"], sep.inputs["Color"])
                inv = nt.nodes.new("ShaderNodeMath"); inv.operation = 'SUBTRACT'; inv.inputs[0].default_value = 1.0; inv.location = (140, -180)
                nt.links.new(sep.outputs["Red"], inv.inputs[1])
                mul_a = nt.nodes.new("ShaderNodeMath"); mul_a.operation = 'MULTIPLY'; mul_a.location = (140, -300)
                nt.links.new(inv.outputs["Value"], mul_a.inputs[0])
                nt.links.new(td.outputs["Alpha"], mul_a.inputs[1])
                fac_m = nt.nodes.new("ShaderNodeMath"); fac_m.operation = 'MULTIPLY'; fac_m.use_clamp = True; fac_m.inputs[1].default_value = 0.38; fac_m.location = (200, 220)
                nt.links.new(mul_a.outputs["Value"], fac_m.inputs[0])
                nt.links.new(fac_m.outputs["Value"], mix_sh.inputs[0])
            nt.links.new(tr.outputs["BSDF"], mix_sh.inputs[1])
            nt.links.new(em.outputs["Emission"], mix_sh.inputs[2])
            nt.links.new(mix_sh.outputs["Shader"], out_eevee.inputs["Surface"])
            nt.links.new(mix_sh.outputs["Shader"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'BLEND', two_sided=False)
            bmat["sp_skip_outline"] = True
            configured += 1
            continue

        # 3. CORNEA (Translucent Matcap + Catchlight Sparkle overlay over Pupil!)
        if kind == "CORNEA":
            img_mc = _tex_img(("MatcapMap",), "sRGB")
            img_em = _tex_img(("EmissiveMap", "PM_Emissive"), "sRGB")
            tr = nt.nodes.new("ShaderNodeBsdfTransparent"); tr.location = (140, 140)
            em = nt.nodes.new("ShaderNodeEmission"); em.location = (140, -60)
            em.inputs["Strength"].default_value = 1.15

            # View-space normal -> Matcap UV
            geom = nt.nodes.new("ShaderNodeNewGeometry"); geom.location = (-840, 60)
            vt = nt.nodes.new("ShaderNodeVectorTransform"); vt.vector_type = 'NORMAL'; vt.convert_from = 'WORLD'; vt.convert_to = 'CAMERA'; vt.location = (-660, 60)
            nt.links.new(geom.outputs["Normal"], vt.inputs["Vector"])
            vm_mul = nt.nodes.new("ShaderNodeVectorMath"); vm_mul.operation = 'MULTIPLY_ADD'; vm_mul.location = (-480, 60)
            vm_mul.inputs[1].default_value = (0.49, 0.49, 0.0)
            vm_mul.inputs[2].default_value = (0.5, 0.5, 0.0)
            nt.links.new(vt.outputs["Vector"], vm_mul.inputs[0])

            mc_col = None
            if img_mc:
                tmc = nt.nodes.new("ShaderNodeTexImage"); tmc.image = img_mc; tmc.extension = 'EXTEND'; tmc.location = (-280, 80)
                nt.links.new(vm_mul.outputs["Vector"], tmc.inputs["Vector"])
                mc_col = tmc.outputs["Color"]

            em_col = None
            if img_em:
                tem = nt.nodes.new("ShaderNodeTexImage"); tem.image = img_em; tem.location = (-280, -160)
                em_col = tem.outputs["Color"]

            if mc_col and em_col:
                _, _, ca, cb, c_sum = _rgba_mix(nt, 'ADD', (-20, -40), fac=1.0)
                nt.links.new(mc_col, ca)
                nt.links.new(em_col, cb)
                nt.links.new(c_sum, em.inputs["Color"])
            elif em_col:
                nt.links.new(em_col, em.inputs["Color"])
            elif mc_col:
                nt.links.new(mc_col, em.inputs["Color"])
            else:
                em.inputs["Color"].default_value = (0.85, 0.90, 1.0, 1.0)

            # Driven opacity: strong on white catchlights (EmissiveMap luminance), sheer 0.16 glass sheen elsewhere
            mix_sh = nt.nodes.new("ShaderNodeMixShader"); mix_sh.location = (360, 40)
            if em_col:
                sep_e = nt.nodes.new("ShaderNodeSeparateColor"); sep_e.mode = 'HSV'; sep_e.location = (-20, -240)
                nt.links.new(em_col, sep_e.inputs["Color"])
                op_add = nt.nodes.new("ShaderNodeMath"); op_add.operation = 'MULTIPLY_ADD'; op_add.use_clamp = True; op_add.location = (160, -220)
                op_add.inputs[1].default_value = 0.85
                op_add.inputs[2].default_value = 0.14
                nt.links.new(sep_e.outputs[2], op_add.inputs[0])
                nt.links.new(op_add.outputs["Value"], mix_sh.inputs[0])
            else:
                mix_sh.inputs[0].default_value = 0.16

            nt.links.new(tr.outputs["BSDF"], mix_sh.inputs[1])
            nt.links.new(em.outputs["Emission"], mix_sh.inputs[2])
            nt.links.new(mix_sh.outputs["Shader"], out_eevee.inputs["Surface"])
            nt.links.new(mix_sh.outputs["Shader"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'BLEND', two_sided=False)
            bmat["sp_skip_outline"] = True
            configured += 1
            continue

        # 4. EYE_TRANS (IrisRing subtle additive glow)
        if kind == "EYE_TRANS":
            img_d = _tex_img(("BaseMap", "PM_Diffuse"), "sRGB") or existing_base
            tr = nt.nodes.new("ShaderNodeBsdfTransparent"); tr.location = (140, 120)
            em = nt.nodes.new("ShaderNodeEmission"); em.location = (140, -60)
            mix_sh = nt.nodes.new("ShaderNodeMixShader"); mix_sh.location = (340, 40)
            mix_sh.inputs[0].default_value = 0.08
            if img_d:
                td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-200, -40)
                nt.links.new(td.outputs["Color"], em.inputs["Color"])
                op_m = nt.nodes.new("ShaderNodeMath"); op_m.operation = 'MULTIPLY'; op_m.use_clamp = True; op_m.inputs[1].default_value = 0.12; op_m.location = (120, 220)
                nt.links.new(td.outputs["Alpha"], op_m.inputs[0])
                nt.links.new(op_m.outputs["Value"], mix_sh.inputs[0])
            nt.links.new(tr.outputs["BSDF"], mix_sh.inputs[1])
            nt.links.new(em.outputs["Emission"], mix_sh.inputs[2])
            nt.links.new(mix_sh.outputs["Shader"], out_eevee.inputs["Surface"])
            nt.links.new(mix_sh.outputs["Shader"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'BLEND', two_sided=False)
            bmat["sp_skip_outline"] = True
            configured += 1
            continue

        # 5. EYE / PUPIL
        if kind == "EYE":
            img_d = _tex_img(("BaseMap", "PM_Diffuse"), "sRGB") or existing_base
            img_e = _tex_img(("EmissiveMap", "PM_Emissive"), "sRGB")
            grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = ng_eye; grp.location = (200, 20)
            if img_d:
                td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-260, 120)
                nt.links.new(td.outputs["Color"], grp.inputs["Base Color"])
                if bm_str == "BLEND_Masked":
                    gt = nt.nodes.new("ShaderNodeMath"); gt.operation = 'GREATER_THAN'; gt.inputs[1].default_value = clip_thr; gt.location = (-40, 20)
                    nt.links.new(td.outputs["Alpha"], gt.inputs[0])
                    nt.links.new(gt.outputs["Value"], grp.inputs["Alpha"])
            if img_e:
                te = nt.nodes.new("ShaderNodeTexImage"); te.image = img_e; te.location = (-260, -140)
                nt.links.new(te.outputs["Color"], grp.inputs["Emissive Color"])
            nt.links.new(grp.outputs["EEVEE Cel Shader"], out_eevee.inputs["Surface"])
            nt.links.new(grp.outputs["Cycles Stylized Shader"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'CLIP', two_sided=False)
            bmat["sp_skip_outline"] = True
            configured += 1
            continue

        # 6. FACE SDF + DynAO + Lip Specular
        if kind == "FACE":
            img_d = _tex_img(("BaseMap", "PM_Diffuse"), "sRGB") or existing_base
            img_sdf = _tex_img(("SDF Shadow Map",), "Non-Color")
            img_ao = _tex_img(("DynamicallyAO",), "Non-Color")
            img_spec = _tex_img(("SDF Specular Map", "PM_SpecularMasks"), "Non-Color")

            grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = ng_face; grp.location = (240, 20)
            if "SDF DividingLine Color" in colors:
                grp.inputs["SDF DividingLine Color"].default_value = _col_tuple("SDF DividingLine Color", (0.98, 0.74, 0.68, 1.0))

            if img_d:
                td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-420, 260)
                nt.links.new(td.outputs["Color"], grp.inputs["Base Color"])
                if bm_str == "BLEND_Masked":
                    gt = nt.nodes.new("ShaderNodeMath"); gt.operation = 'GREATER_THAN'; gt.inputs[1].default_value = clip_thr; gt.location = (-140, 220)
                    nt.links.new(td.outputs["Alpha"], gt.inputs[0])
                    nt.links.new(gt.outputs["Value"], grp.inputs["Alpha"])

            if img_sdf:
                uv_n = nt.nodes.new("ShaderNodeUVMap"); uv_n.location = (-940, -20)
                sep_uv = nt.nodes.new("ShaderNodeSeparateXYZ"); sep_uv.location = (-760, -100)
                nt.links.new(uv_n.outputs["UV"], sep_uv.inputs["Vector"])
                flip_x = nt.nodes.new("ShaderNodeMath"); flip_x.operation = 'SUBTRACT'; flip_x.inputs[0].default_value = 1.0; flip_x.location = (-600, -100)
                nt.links.new(sep_uv.outputs["X"], flip_x.inputs[1])
                comb_uv = nt.nodes.new("ShaderNodeCombineXYZ"); comb_uv.location = (-440, -100)
                nt.links.new(flip_x.outputs["Value"], comb_uv.inputs["X"])
                nt.links.new(sep_uv.outputs["Y"], comb_uv.inputs["Y"])

                ts1 = nt.nodes.new("ShaderNodeTexImage"); ts1.image = img_sdf; ts1.extension = 'EXTEND'; ts1.location = (-420, 40)
                ts2 = nt.nodes.new("ShaderNodeTexImage"); ts2.image = img_sdf; ts2.extension = 'EXTEND'; ts2.location = (-420, -180)
                nt.links.new(uv_n.outputs["UV"], ts1.inputs["Vector"])
                nt.links.new(comb_uv.outputs["Vector"], ts2.inputs["Vector"])

                # Silver Palace _SDF.png stores the primary SDF ramp in Green (and secondary mask in Red; Blue is 0)
                sc1 = nt.nodes.new("ShaderNodeSeparateColor"); sc1.location = (-150, 40)
                sc2 = nt.nodes.new("ShaderNodeSeparateColor"); sc2.location = (-150, -160)
                nt.links.new(ts1.outputs["Color"], sc1.inputs["Color"])
                nt.links.new(ts2.outputs["Color"], sc2.inputs["Color"])
                mx1 = nt.nodes.new("ShaderNodeMath"); mx1.operation = 'MAXIMUM'; mx1.location = (20, 40)
                mx2 = nt.nodes.new("ShaderNodeMath"); mx2.operation = 'MAXIMUM'; mx2.location = (20, -160)
                nt.links.new(sc1.outputs["Green"], mx1.inputs[0]); nt.links.new(sc1.outputs["Red"], mx1.inputs[1])
                nt.links.new(sc2.outputs["Green"], mx2.inputs[0]); nt.links.new(sc2.outputs["Red"], mx2.inputs[1])
                nt.links.new(mx1.outputs["Value"], grp.inputs["SDF Value"])
                nt.links.new(mx2.outputs["Value"], grp.inputs["SDF Mirrored"])

            if img_ao:
                tao = nt.nodes.new("ShaderNodeTexImage"); tao.image = img_ao; tao.location = (-420, -380)
                nt.links.new(tao.outputs["Color"], grp.inputs["DynAO"])

            if img_spec:
                tsp = nt.nodes.new("ShaderNodeTexImage"); tsp.image = img_spec; tsp.location = (-420, -580)
                nt.links.new(tsp.outputs["Color"], grp.inputs["SDF Specular"])

            nt.links.new(grp.outputs["EEVEE Cel Shader"], out_eevee.inputs["Surface"])
            nt.links.new(grp.outputs["Cycles Stylized Shader"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'CLIP', two_sided=two_sided)
            configured += 1
            continue

        # 7. HAIR (Kajiya Anisotropy + CHANNEL_PACKED BaseMap so OpacityBrow alpha never darkens bangs!)
        if kind == "HAIR":
            img_d = _tex_img(("BaseMap", "PM_Diffuse"), "sRGB", packed=True) or existing_base
            if img_d:
                try:
                    img_d.alpha_mode = 'CHANNEL_PACKED'
                except Exception:
                    pass
            img_n = _tex_img(("NormalMap", "PM_Normals"), "Non-Color")
            img_aniso = _tex_img(("SpecularMask", "Anisotropy Mask", "PM_SpecularMasks"), "Non-Color")

            grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = ng_hair; grp.location = (220, 20)
            if "Kajiya1_Inner Color" in colors:
                r, g, b, _ = _col_tuple("Kajiya1_Inner Color")
                grp.inputs["Kajiya1 Color"].default_value = (min(1.0, r * 1.25), min(1.0, g * 1.25), min(1.0, b * 1.25), 1.0)
            if "Kajiya2_Color" in colors:
                grp.inputs["Kajiya2 Color"].default_value = _col_tuple("Kajiya2_Color")
            if "Kajiya1_Specular Shift" in scalars:
                grp.inputs["Kajiya1 Shift"].default_value = float(scalars["Kajiya1_Specular Shift"]) * 0.25
            if "Kajiya1 ON-OFF" in scalars and float(scalars["Kajiya1 ON-OFF"]) < 0.5:
                grp.inputs["Kajiya1 Strength"].default_value = 0.0

            if img_d:
                td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-360, 200)
                nt.links.new(td.outputs["Color"], grp.inputs["Base Color"])
            if img_aniso:
                ta = nt.nodes.new("ShaderNodeTexImage"); ta.image = img_aniso; ta.location = (-360, -40)
                nt.links.new(ta.outputs["Color"], grp.inputs["Aniso Mask"])
            if img_n:
                tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = img_n; tn.location = (-440, -280)
                dx = nt.nodes.new("ShaderNodeGroup"); dx.node_tree = ng_dx_norm; dx.location = (-160, -280)
                dx.inputs["Strength"].default_value = 0.65
                nt.links.new(tn.outputs["Color"], dx.inputs["Normal Color"])
                nt.links.new(dx.outputs["Normal"], grp.inputs["Normal"])

            nt.links.new(grp.outputs["EEVEE Cel Shader"], out_eevee.inputs["Surface"])
            nt.links.new(grp.outputs["Cycles Stylized Shader"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'OPAQUE', two_sided=two_sided)
            configured += 1
            continue

        # 8. IRIDESCENT TRANSLUCENT FX VEIL (e.g. Gratia Equip01_C)
        if kind == "VEIL_FX":
            img_c2 = _tex_img(("ColorTex2", "MergeTex1"), "sRGB")
            img_m2 = _tex_img(("MergeTex2",), "Non-Color")
            tr = nt.nodes.new("ShaderNodeBsdfTransparent"); tr.location = (180, 120)
            em = nt.nodes.new("ShaderNodeEmission"); em.location = (180, -60)
            em.inputs["Color"].default_value = (0.84, 0.91, 1.0, 1.0)
            em.inputs["Strength"].default_value = 1.05
            if img_c2:
                tc = nt.nodes.new("ShaderNodeTexImage"); tc.image = img_c2; tc.location = (-340, -60)
                _, _, la, lb, lifted = _rgba_mix(nt, 'MIX', (-80, -60), fac=0.45)
                la.default_value = (0.85, 0.92, 1.0, 1.0)
                nt.links.new(tc.outputs["Color"], lb)
                nt.links.new(lifted, em.inputs["Color"])
            lw = nt.nodes.new("ShaderNodeLayerWeight"); lw.inputs["Blend"].default_value = 0.35; lw.location = (-340, 180)
            op_f = nt.nodes.new("ShaderNodeMath"); op_f.operation = 'MULTIPLY_ADD'; op_f.use_clamp = True; op_f.location = (-80, 180)
            op_f.inputs[1].default_value = 0.42; op_f.inputs[2].default_value = 0.32
            nt.links.new(lw.outputs["Facing"], op_f.inputs[0])
            op_out = op_f.outputs["Value"]
            if img_m2:
                tm = nt.nodes.new("ShaderNodeTexImage"); tm.image = img_m2; tm.location = (-340, 340)
                sep_m = nt.nodes.new("ShaderNodeSeparateColor"); sep_m.location = (-80, 340)
                nt.links.new(tm.outputs["Color"], sep_m.inputs["Color"])
                mul_m = nt.nodes.new("ShaderNodeMath"); mul_m.operation = 'MULTIPLY'; mul_m.use_clamp = True; mul_m.location = (120, 260)
                nt.links.new(sep_m.outputs["Green"], mul_m.inputs[0])
                nt.links.new(op_f.outputs["Value"], mul_m.inputs[1])
                op_out = mul_m.outputs["Value"]
            mix_sh = nt.nodes.new("ShaderNodeMixShader"); mix_sh.location = (380, 40)
            nt.links.new(op_out, mix_sh.inputs[0])
            nt.links.new(tr.outputs["BSDF"], mix_sh.inputs[1])
            nt.links.new(em.outputs["Emission"], mix_sh.inputs[2])
            nt.links.new(mix_sh.outputs["Shader"], out_eevee.inputs["Surface"])
            nt.links.new(mix_sh.outputs["Shader"], out_cycles.inputs["Surface"])
            _set_mat_blend(bmat, 'BLEND', two_sided=True)
            bmat["sp_skip_outline"] = True
            configured += 1
            continue

        # 9. SKIN / BODY / OUTFIT / HAT / GEMS / TRANSLUCENT CLOTH
        img_d = _tex_img(("BaseMap", "PM_Diffuse", "Central Tex"), "sRGB") or existing_base
        img_mra = _tex_img(("MRA Map", "Skin Mask", "PM_SpecularMasks"), "Non-Color")
        img_n = _tex_img(("NormalMap", "PM_Normals"), "Non-Color")
        img_aniso = _tex_img(("Anisotropy Mask",), "Non-Color")
        img_em = _tex_img(("EmissiveMap", "PM_Emissive"), "sRGB")

        grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = ng_body; grp.location = (240, 20)
        if kind == "SKIN":
            grp.inputs["Shadow Tint"].default_value = (0.92, 0.75, 0.73, 1.0)
            grp.inputs["Roughness"].default_value = 0.70
            grp.inputs["Rim Strength"].default_value = 0.18
            if "DividingLine Color" in colors:
                grp.inputs["DividingLine Color"].default_value = _col_tuple("DividingLine Color", (0.96, 0.70, 0.64, 1.0))
        else:
            grp.inputs["Shadow Tint"].default_value = (0.76, 0.73, 0.83, 1.0)
            grp.inputs["Rim Strength"].default_value = 0.24

        if img_d:
            td = nt.nodes.new("ShaderNodeTexImage"); td.image = img_d; td.location = (-520, 260)
            nt.links.new(td.outputs["Color"], grp.inputs["Base Color"])
            if kind == "TRANSLUCENT" or bm_str == "BLEND_Translucent":
                nt.links.new(td.outputs["Alpha"], grp.inputs["Alpha"])
                _set_mat_blend(bmat, 'BLEND', two_sided=True)
                bmat["sp_skip_outline"] = True
            elif bm_str == "BLEND_Masked" and kind != "SKIN":
                gt = nt.nodes.new("ShaderNodeMath"); gt.operation = 'GREATER_THAN'; gt.inputs[1].default_value = clip_thr; gt.location = (-200, 140)
                nt.links.new(td.outputs["Alpha"], gt.inputs[0])
                nt.links.new(gt.outputs["Value"], grp.inputs["Alpha"])
                _set_mat_blend(bmat, 'CLIP', two_sided=two_sided)
            else:
                _set_mat_blend(bmat, 'OPAQUE', two_sided=two_sided)
        else:
            # Gem / Crystal / Tinted procedural material (e.g. Munin Body01_C ruby jewel)
            gem_c = colors.get("Center Color Tint") or colors.get("Base Color") or colors.get("BaseMap Color")
            if isinstance(gem_c, dict):
                r, g, b = float(gem_c.get("R", 0.7)), float(gem_c.get("G", 0.15)), float(gem_c.get("B", 0.2))
                if max(r, g, b) < 0.08:
                    r, g, b = min(1.0, r * 3.5 + 0.06), min(1.0, g * 3.5 + 0.015), min(1.0, b * 3.5 + 0.015)
                grp.inputs["Base Color"].default_value = (r, g, b, 1.0)
            grp.inputs["Roughness"].default_value = float(scalars.get("Roughness", 0.15))
            grp.inputs["Metallic"].default_value = float(scalars.get("Metallic", 0.35))
            _set_mat_blend(bmat, 'OPAQUE', two_sided=two_sided)

        if img_mra and kind != "SKIN":
            tm = nt.nodes.new("ShaderNodeTexImage"); tm.image = img_mra; tm.location = (-520, -20)
            sm = nt.nodes.new("ShaderNodeSeparateColor"); sm.location = (-260, -20)
            nt.links.new(tm.outputs["Color"], sm.inputs["Color"])
            # Silver Palace _MRA: R = Metallic, G = Roughness, B = AO
            nt.links.new(sm.outputs["Red"], grp.inputs["Metallic"])
            nt.links.new(sm.outputs["Green"], grp.inputs["Roughness"])
            nt.links.new(sm.outputs["Blue"], grp.inputs["AO"])

        if img_aniso:
            ta = nt.nodes.new("ShaderNodeTexImage"); ta.image = img_aniso; ta.location = (-520, -260)
            sa = nt.nodes.new("ShaderNodeSeparateColor"); sa.location = (-260, -260)
            nt.links.new(ta.outputs["Color"], sa.inputs["Color"])
            ani_m = nt.nodes.new("ShaderNodeMath"); ani_m.operation = 'MULTIPLY'; ani_m.inputs[1].default_value = 0.45; ani_m.location = (-80, -260)
            nt.links.new(sa.outputs["Red"], ani_m.inputs[0])
            nt.links.new(ani_m.outputs["Value"], grp.inputs["AnisoStrength"])
            if "AnisotropyHighLight01 Color" in colors:
                grp.inputs["Aniso Color"].default_value = _col_tuple("AnisotropyHighLight01 Color")

        if img_n:
            tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = img_n; tn.location = (-520, -480)
            dx = nt.nodes.new("ShaderNodeGroup"); dx.node_tree = ng_dx_norm; dx.location = (-220, -480)
            dx.inputs["Strength"].default_value = 0.78
            nt.links.new(tn.outputs["Color"], dx.inputs["Normal Color"])
            nt.links.new(dx.outputs["Normal"], grp.inputs["Normal"])

        if img_em:
            te = nt.nodes.new("ShaderNodeTexImage"); te.image = img_em; te.location = (-520, -700)
            nt.links.new(te.outputs["Color"], grp.inputs["Emission"])

        nt.links.new(grp.outputs["EEVEE Cel Shader"], out_eevee.inputs["Surface"])
        nt.links.new(grp.outputs["Cycles Stylized Shader"], out_cycles.inputs["Surface"])
        configured += 1

    if add_outlines:
        apply_sp_inverted_hull_outlines(outline_mat, outline_thickness)

    return configured


def _ensure_face_eye_outline_vgroup(face_obj) -> str:
    """Builds a 'SP_OutlineMask' vertex group (1.0 on face skin, 0.0 on eyes/pupils/cornea/lashes) so Solidify outlines never blacken eyes!"""
    me = face_obj.data
    n_verts = len(me.vertices)
    if n_verts == 0:
        return ""

    mask = [1.0] * n_verts
    eye_slot_indices = set()
    for idx, slot in enumerate(face_obj.material_slots):
        m = slot.material
        if not m:
            continue
        kind = m.get("sp_mat_kind", "")
        low = m.name.lower()
        if kind in ("EYE", "CORNEA", "EYE_TRANS", "LASH_SHADOW", "NULL") or any(
            k in low for k in ("pupil", "cornea", "irisring", "eyetrans", "lashshadow")
        ):
            eye_slot_indices.add(idx)

    eye_pts = []
    for poly in me.polygons:
        if poly.material_index in eye_slot_indices:
            for vi in poly.vertices:
                mask[vi] = 0.0
                eye_pts.append(me.vertices[vi].co.copy())

    for vg in face_obj.vertex_groups:
        low = vg.name.lower()
        if any(k in low for k in ("eyeball", "pupil", "iris", "highlight")) and "brow" not in low:
            vgi = vg.index
            for v in me.vertices:
                for g in v.groups:
                    if g.group == vgi and g.weight > 0.08:
                        mask[v.index] = 0.0
                        eye_pts.append(v.co.copy())
                        break

    if eye_pts:
        kd = KDTree(len(eye_pts))
        for i, p in enumerate(eye_pts):
            kd.insert(p, i)
        kd.balance()
        # Small 4mm clearance around eye socket rim so lash tips stay super clean
        for v in me.vertices:
            if mask[v.index] > 0.0 and kd.find(v.co)[2] <= 0.0045:
                mask[v.index] = 0.0

    vg_name = "SP_OutlineMask"
    vg = face_obj.vertex_groups.get(vg_name)
    if vg is not None:
        face_obj.vertex_groups.remove(vg)
    vg = face_obj.vertex_groups.new(name=vg_name)
    keep_indices = [i for i, w in enumerate(mask) if w > 0.5]
    if keep_indices:
        vg.add(keep_indices, 1.0, 'REPLACE')
    return vg_name


def apply_sp_inverted_hull_outlines(outline_mat=None, thickness: float = 0.0010):
    if outline_mat is None:
        outline_mat = ensure_sp_outline_material()

    count = 0
    for obj in bpy.data.objects:
        if obj.type != 'MESH' or obj.hide_render:
            continue
        # Skip pure translucent / helper meshes if every slot skips outlines
        non_outline_mats = [m for m in obj.data.materials if m and not m.get("sp_is_outline")]
        if non_outline_mats and all(m.get("sp_skip_outline") for m in non_outline_mats):
            continue

        is_face = "face" in obj.name.lower() or any(m and m.get("sp_mat_kind") == "FACE" for m in non_outline_mats)
        vg_name = _ensure_face_eye_outline_vgroup(obj) if is_face else ""

        mat_idx = -1
        for idx, m in enumerate(obj.data.materials):
            if m and m.get("sp_is_outline"):
                mat_idx = idx
                break
        if mat_idx < 0:
            obj.data.materials.append(outline_mat)
            mat_idx = len(obj.data.materials) - 1

        mod = obj.modifiers.get("SP_Outline")
        if mod is None:
            mod = obj.modifiers.new(name="SP_Outline", type='SOLIDIFY')
        mod.thickness = -(thickness * 0.45 if is_face else thickness)
        mod.offset = 1.0
        mod.use_flip_normals = True
        mod.use_rim = False
        mod.material_offset = mat_idx
        if vg_name:
            mod.vertex_group = vg_name
        count += 1
    return count


def set_sp_outlines_enabled(enabled: bool, thickness: float = 0.0010):
    for obj in bpy.data.objects:
        if obj.type != 'MESH':
            continue
        mod = obj.modifiers.get("SP_Outline")
        if mod is not None:
            mod.show_viewport = enabled
            mod.show_render = enabled
            is_face = "face" in obj.name.lower()
            mod.thickness = -(thickness * 0.45 if is_face else thickness)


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


def shapekey_action_name(mesh_name: str, clip_name: str) -> str:
    """Builds a Blender 63-byte MAX_ID_NAME-safe unique Action name for ShapeKey tracks."""
    raw = f"SK|{mesh_name}|{clip_name}"
    if len(raw.encode("utf-8")) <= 62:
        return raw
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:8]
    prefix = f"SK|{clip_name}"
    while len(f"{prefix}|{digest}".encode("utf-8")) > 62 and len(prefix) > 8:
        prefix = prefix[:-1]
    return f"{prefix}|{digest}"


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
    efa_world_raw = [None] * fcount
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
        efa_world_raw[i] = ml if pidx < 0 else (efa_world_raw[pidx] @ ml)

    # Auto-detect glTF Y-up EFA2 space (head Y > head Z) vs Blender Z-up armature space (head Z > head Y)
    c_to_arm = Matrix.Identity(4)
    head_idx = next((i for i, f in enumerate(frames) if f[0].lower() == "head"), -1)
    if head_idx >= 0 and "head" in [b.name.lower() for b in arm_obj.data.bones]:
        bl_head = next(b for b in arm_obj.data.bones if b.name.lower() == "head")
        efa_t = efa_world_raw[head_idx].to_translation()
        bl_t = bl_head.matrix_local.to_translation()
        if abs(efa_t.y) > abs(efa_t.z) and abs(bl_t.z) > abs(bl_t.y):
            # Exact glTF Y-up -> Blender Z-up world basis transform: R_X(+90 deg)
            c_to_arm = Matrix.Rotation(math.pi * 0.5, 4, 'X')

    efa_world_rest = [c_to_arm @ m for m in efa_world_raw]

    bone_adapters = [None] * fcount
    for i, (nm, fp, pidx, lp, lr, ls) in enumerate(frames):
        pb = arm_obj.pose.bones.get(nm)
        if pb is None:
            continue
        pb.rotation_mode = 'QUATERNION'
        b_edit = pb.bone.matrix_local
        w_rest = efa_world_rest[i]
        w_rest_p = efa_world_rest[pidx] if (pb.parent is not None and pidx >= 0) else c_to_arm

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

    mesh_by_name = {}
    for o in bpy.data.objects:
        if o.type == 'MESH' and o.data.shape_keys is not None:
            mesh_by_name[o.name] = o
            mesh_by_name[o.name.split(".")[0]] = o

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

            ad = bone_adapters[fidx] if 0 <= fidx < len(bone_adapters) else None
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
            if mobj is None:
                mobj = next((o for o in mesh_by_name.values() if ch_name in o.data.shape_keys.key_blocks), None)
            if mobj is not None and ch_name in mobj.data.shape_keys.key_blocks:
                mt = (t0_m + np.arange(mk, dtype=np.float32) * dt_m) if mk > 1 else np.array([t0_m], dtype=np.float32)
                morph_by_mesh.setdefault(mobj, []).append((ch_name, mt, mw))

        for mobj, ch_list in morph_by_mesh.items():
            kname = shapekey_action_name(mobj.name, cname)
            if kname in bpy.data.actions:
                bpy.data.actions.remove(bpy.data.actions[kname])
            kact = bpy.data.actions.new(name=kname)
            kact.id_root = 'KEY'
            kact.use_fake_user = True
            act[f"sp_ka_{mobj.name}"] = kact.name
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
# Blender UI Operators & Sidebar Panel (View3D > N > Silver Palace)
# ---------------------------------------------------------------------------

def _default_efa2_next_to_blend(filename="animations.efanim.gz"):
    if bpy.data.filepath:
        cand = os.path.join(os.path.dirname(bpy.data.filepath), filename)
        if os.path.isfile(cand):
            return cand
    return ""


def _reset_facial_pose_bones(arm_obj):
    if arm_obj is None or arm_obj.pose is None:
        return
    facial_tokens = ("eye", "pupil", "iris", "highlight", "lid", "brow", "lip", "jaw", "mouth", "nose", "tongue", "cheek", "face", "teeth", "lash")
    for pb in arm_obj.pose.bones:
        nl = pb.name.lower()
        if any(t in nl for t in facial_tokens) and not nl.startswith("dyn_"):
            pb.location = (0.0, 0.0, 0.0)
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.rotation_euler = (0.0, 0.0, 0.0)
            pb.scale = (1.0, 1.0, 1.0)


class SP_OT_apply_anime_shader(bpy.types.Operator):
    bl_idname = "silverpalace.apply_anime_shader"
    bl_label = "Apply Silver Palace Anime Shader"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ext_dir = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else ""
        cnt = apply_silver_palace_anime_shaders(
            extracted_dir=ext_dir,
            add_outlines=context.scene.sp_use_outlines,
            outline_thickness=context.scene.sp_outline_width,
        )
        self.report({'INFO'}, f"Applied Silver Palace Anime Shader to {cnt} materials.")
        return {'FINISHED'}


class SP_OT_update_outlines(bpy.types.Operator):
    bl_idname = "silverpalace.update_outlines"
    bl_label = "Update Anime Outlines"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        set_sp_outlines_enabled(context.scene.sp_use_outlines, context.scene.sp_outline_width)
        return {'FINISHED'}


class SP_OT_sync_sdf_sun(bpy.types.Operator):
    bl_idname = "silverpalace.sync_sdf_sun"
    bl_label = "Sync Sun Light to SDF Face"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sun = next((o for o in context.scene.objects if o.type == 'LIGHT' and o.data.type == 'SUN'), None)
        ng = bpy.data.node_groups.get("NG_SP_Cel_Face_SDF")
        if sun is None or ng is None:
            self.report({'WARNING'}, "Need a SUN light and NG_SP_Cel_Face_SDF in scene.")
            return {'CANCELLED'}
        to_sun = (sun.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
        horiz = max(-1.0, min(1.0, float(to_sun.x)))
        for mat in bpy.data.materials:
            if not mat.use_nodes:
                continue
            for nd in mat.node_tree.nodes:
                if nd.type == 'GROUP' and nd.node_tree == ng:
                    nd.inputs["Sun Horizontal (-1..1)"].default_value = horiz
        self.report({'INFO'}, f"Synced Silver Palace SDF Face light angle to {horiz:.2f}")
        return {'FINISHED'}


class SP_OT_load_animation(bpy.types.Operator):
    bl_idname = "silverpalace.load_animation"
    bl_label = "Load Movement Clip(s)"
    bl_options = {'REGISTER', 'UNDO'}

    load_all: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        arm = context.active_object if (context.active_object and context.active_object.type == 'ARMATURE') else next((o for o in context.scene.objects if o.type == 'ARMATURE'), None)
        if arm is None:
            self.report({'ERROR'}, "No Armature found in scene.")
            return {'CANCELLED'}
        path = bpy.path.abspath(context.scene.sp_anim_bank) or _default_efa2_next_to_blend()
        if not os.path.isfile(path):
            self.report({'ERROR'}, f"animations.efanim.gz not found: {path}")
            return {'CANCELLED'}

        t0 = time.time()
        filt = None if self.load_all else [context.scene.sp_clip_name]
        acts = load_efa2_animations(path, arm, filter_names=filt)
        if not acts:
            self.report({'WARNING'}, "No matching animation clip found in archive.")
            return {'CANCELLED'}

        if arm.animation_data is None:
            arm.animation_data_create()
        for tr in list(arm.animation_data.nla_tracks):
            if tr.name.startswith("SP_"):
                arm.animation_data.nla_tracks.remove(tr)
        _reset_facial_pose_bones(arm)
        arm.animation_data.action = acts[0]
        for o in context.scene.objects:
            if o.type == 'MESH' and o.data.shape_keys is not None:
                ka = bpy.data.actions.get(shapekey_action_name(o.name, acts[0].name))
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


class SP_OT_load_facial_animation(bpy.types.Operator):
    bl_idname = "silverpalace.load_facial_animation"
    bl_label = "Load Facial Animation(s)"
    bl_options = {'REGISTER', 'UNDO'}

    load_all: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        arm = context.active_object if (context.active_object and context.active_object.type == 'ARMATURE') else next((o for o in context.scene.objects if o.type == 'ARMATURE'), None)
        if arm is None:
            self.report({'ERROR'}, "No Armature found in scene.")
            return {'CANCELLED'}
        path = bpy.path.abspath(context.scene.sp_facial_bank) or _default_efa2_next_to_blend("facial_animations.efanim.gz")
        if not os.path.isfile(path):
            self.report({'ERROR'}, f"facial_animations.efanim.gz not found: {path}")
            return {'CANCELLED'}

        t0 = time.time()
        filt = None if self.load_all else [context.scene.sp_facial_clip]
        acts = load_efa2_animations(path, arm, filter_names=filt)
        if not acts:
            self.report({'WARNING'}, "No matching facial clip found in archive.")
            return {'CANCELLED'}

        if arm.animation_data is None:
            arm.animation_data_create()
        _reset_facial_pose_bones(arm)

        f_act = acts[0]
        max_f_end = f_act.frame_range[1] if len(f_act.fcurves) > 0 else 1.0
        min_f_start = f_act.frame_range[0] if len(f_act.fcurves) > 0 else 1.0
        for o in context.scene.objects:
            if o.type == 'MESH' and o.data.shape_keys is not None:
                ka_chk = bpy.data.actions.get(shapekey_action_name(o.name, f_act.name))
                if ka_chk is not None and len(ka_chk.fcurves) > 0:
                    min_f_start = min(min_f_start, ka_chk.frame_range[0])
                    max_f_end = max(max_f_end, ka_chk.frame_range[1])

        if context.scene.sp_layer_facial:
            cur_act = arm.animation_data.action
            if cur_act is not None and not cur_act.name.startswith("Facial_"):
                for tr in list(arm.animation_data.nla_tracks):
                    if tr.name == "SP_Body":
                        arm.animation_data.nla_tracks.remove(tr)
                ntr = arm.animation_data.nla_tracks.new()
                ntr.name = "SP_Body"
                b_start = max(1, int(round(cur_act.frame_range[0])))
                st = ntr.strips.new(cur_act.name, b_start, cur_act)
                st.blend_type = 'REPLACE'
                st.repeat = max(1.0, round(max(max_f_end, cur_act.frame_range[1]) / max(1.0, cur_act.frame_range[1] - cur_act.frame_range[0]), 2))
            arm.animation_data.action = f_act
            arm.animation_data.action_blend_type = 'REPLACE'
        else:
            for tr in list(arm.animation_data.nla_tracks):
                if tr.name.startswith("SP_"):
                    arm.animation_data.nla_tracks.remove(tr)
            arm.animation_data.action = f_act
            context.scene.frame_start = max(1, int(round(min_f_start)))
            context.scene.frame_end = max(2, int(round(max_f_end)))
            context.scene.frame_set(context.scene.frame_start)

        for o in context.scene.objects:
            if o.type == 'MESH' and o.data.shape_keys is not None:
                ka = bpy.data.actions.get(shapekey_action_name(o.name, f_act.name))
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


class SP_OT_clear_facial_layer(bpy.types.Operator):
    bl_idname = "silverpalace.clear_facial_layer"
    bl_label = "Clear Facial Layer"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object if (context.active_object and context.active_object.type == 'ARMATURE') else next((o for o in context.scene.objects if o.type == 'ARMATURE'), None)
        if arm is None or arm.animation_data is None:
            return {'CANCELLED'}
        _reset_facial_pose_bones(arm)
        restored_body = None
        for tr in list(arm.animation_data.nla_tracks):
            if tr.name == "SP_Body" and tr.strips:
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


class SP_PT_panel(bpy.types.Panel):
    bl_label = "Silver Palace Anime Shader & Motion"
    bl_idname = "SP_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Silver Palace"

    def draw(self, context):
        layout = self.layout
        sc = context.scene

        box = layout.box()
        box.label(text="In-Game Anime NPR-PBR Shader", icon='SHADING_RENDERED')
        box.operator("silverpalace.apply_anime_shader", icon='MATERIAL')
        row = box.row(align=True)
        row.prop(sc, "sp_use_outlines", text="Outlines")
        row.prop(sc, "sp_outline_width", text="Width")
        box.operator("silverpalace.update_outlines", icon='MOD_SOLIDIFY')
        box.operator("silverpalace.sync_sdf_sun", icon='LIGHT_SUN')

        box2 = layout.box()
        box2.label(text="Movement Animation Bank (.efanim.gz)", icon='ARMATURE_DATA')
        box2.prop(sc, "sp_anim_bank", text="Archive")
        box2.prop(sc, "sp_clip_name", text="Clip Name")
        row2 = box2.row(align=True)
        op1 = row2.operator("silverpalace.load_animation", text="Load & Play Clip", icon='PLAY')
        op1.load_all = False
        op2 = row2.operator("silverpalace.load_animation", text="Load All Clips", icon='IMPORT')
        op2.load_all = True

        box3 = layout.box()
        box3.label(text="Facial & Morph Bank (.efanim.gz)", icon='MONKEY')
        box3.prop(sc, "sp_facial_bank", text="Archive")
        box3.prop(sc, "sp_facial_clip", text="Facial Clip")
        box3.prop(sc, "sp_layer_facial", text="Layer Facial Over Active Body Motion")
        row3 = box3.row(align=True)
        fop1 = row3.operator("silverpalace.load_facial_animation", text="Play Facial", icon='PLAY')
        fop1.load_all = False
        fop2 = row3.operator("silverpalace.load_facial_animation", text="Load All Facial", icon='IMPORT')
        fop2.load_all = True
        box3.operator("silverpalace.clear_facial_layer", text="Clear Facial Layer", icon='X')


_CLASSES = (
    SP_OT_apply_anime_shader,
    SP_OT_update_outlines,
    SP_OT_sync_sdf_sun,
    SP_OT_load_animation,
    SP_OT_load_facial_animation,
    SP_OT_clear_facial_layer,
    SP_PT_panel,
)


def register():
    for c in _CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.sp_use_outlines = bpy.props.BoolProperty(name="Anime Outlines", default=True)
    bpy.types.Scene.sp_outline_width = bpy.props.FloatProperty(name="Outline Width (m)", default=0.0010, min=0.0, max=0.01, precision=4)
    bpy.types.Scene.sp_anim_bank = bpy.props.StringProperty(name="Animation Archive", subtype='FILE_PATH', default="//animations.efanim.gz")
    bpy.types.Scene.sp_clip_name = bpy.props.StringProperty(name="Clip Name", default="AN_Munin_N_P_StandIdle01")
    bpy.types.Scene.sp_facial_bank = bpy.props.StringProperty(name="Facial Archive", subtype='FILE_PATH', default="//facial_animations.efanim.gz")
    bpy.types.Scene.sp_facial_clip = bpy.props.StringProperty(name="Facial Clip", default="Facial_Emotion_Preset_Happy_Smile")
    bpy.types.Scene.sp_layer_facial = bpy.props.BoolProperty(name="Layer Facial Over Body", default=True)


def unregister():
    for c in reversed(_CLASSES):
        bpy.utils.unregister_class(c)
    del bpy.types.Scene.sp_use_outlines
    del bpy.types.Scene.sp_outline_width
    del bpy.types.Scene.sp_anim_bank
    del bpy.types.Scene.sp_clip_name
    del bpy.types.Scene.sp_facial_bank
    del bpy.types.Scene.sp_facial_clip
    del bpy.types.Scene.sp_layer_facial


if __name__ == "__main__":
    register()
