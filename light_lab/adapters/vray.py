"""V-Ray Maya adapter."""

from __future__ import annotations

from light_lab import maya_util as mu


def create_light(cmds, renderer_cfg, kind):
    return mu.create_light_node(cmds, renderer_cfg, kind)


def configure_light(cmds, renderer_cfg, kind, transform, shape, options=None, color=None):
    return mu.configure_light_node(
        cmds, renderer_cfg, kind, transform, shape, options=options, color=color)


def create_receiver_material(cmds, renderer_cfg, receiver, albedo=0.5, name="receiver_mat"):
    return mu.create_receiver_material_node(
        cmds, renderer_cfg, receiver, albedo=albedo, name=name)


def wire_dome_hdri(cmds, renderer_cfg, transform, shape, hdr_path, color_space, options=None):
    file_node = cmds.shadingNode("file", asTexture=True, name="domeHdrFile")
    mu.set_attr_value(cmds, file_node, "fileTextureName", hdr_path)
    mu.set_optional_attr_value(cmds, file_node, "colorSpace", color_space)
    mu.set_optional_attr_value(cmds, file_node, "colorManagementEnabled", True)
    place = cmds.shadingNode("VRayPlaceEnvTex", asUtility=True, name="domeEnvPlace")
    mu.set_attr_value(cmds, place, "mappingType", 2)
    mu.set_attr_value(cmds, place, "useTransform", True)
    mu.set_optional_attr_value(cmds, place, "horFlip", False)
    mu.set_optional_attr_value(cmds, place, "verFlip", False)
    cmds.connectAttr(transform + ".worldMatrix[0]", place + ".transform", force=True)
    cmds.connectAttr(place + ".outUV", file_node + ".uvCoord", force=True)
    dome_attrs = renderer_cfg["lights"]["dome"]["attributes"]
    cmds.connectAttr(
        file_node + ".outColor", shape + "." + dome_attrs.get("dome_texture", "domeTex"), force=True)
    mu.set_optional_attr_value(
        cmds, shape, dome_attrs.get("use_dome_texture", "useDomeTex"), True)
    mu.set_optional_attr_value(
        cmds, shape, dome_attrs.get("multiply_by_color", "multiplyByTheLightColor"), False)
    mu.set_optional_attr_value(
        cmds, shape, dome_attrs.get("dome_spherical", "domeSpherical"), True)
    return file_node, place


def configure_renderer(cmds, renderer_cfg, width, height, frame_count):
    import maya.mel as mel
    cfg = renderer_cfg["renderer_settings"]
    node = cfg["settings_node"]
    if not cmds.objExists(node):
        mel.eval("vrayCreateVRaySettingsNode()")
    context = {"width": width, "height": height, "frame_count": frame_count}
    settings = mu.format_setting_value(cfg["settings"], context)
    written, missing = {}, []
    for attr, value in settings.items():
        if mu.set_optional(cmds, node, attr, value):
            written[attr] = value
        else:
            missing.append(attr)
    cmds.setAttr("defaultRenderGlobals.imageFormat", cfg["image_format"])
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", cfg["imf_plugin_key"], type="string")
    mu.set_optional(cmds, "defaultRenderGlobals", "imfkey", cfg["imfkey"])
    return {
        "written": written, "missing_optional": missing,
        "readback": mu.readback(cmds, node, sorted(written)),
    }
