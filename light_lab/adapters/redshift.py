"""Redshift Maya adapter."""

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
    options = options or {}
    if options.get("redshift_map_source", "shader") == "texture":
        attrs = renderer_cfg["lights"]["dome"]["attributes"]
        mu.set_optional_attr_value(cmds, shape, attrs.get("map_source", "mapSource"), 0)
        mu.set_attr_value(cmds, shape, attrs.get("texture", "tex0"), hdr_path)
        mu.set_optional_attr_value(
            cmds, shape, attrs.get("texture_color_space", "tex0_colorSpace"), color_space)
        mu.set_optional_attr_value(cmds, shape, "flipHorizontal", False)
        mu.set_optional_attr_value(cmds, shape, "envType", 0)
        return None, None
    file_node = cmds.shadingNode("file", asTexture=True, name="domeHdrFile")
    mu.set_attr_value(cmds, file_node, "fileTextureName", hdr_path)
    mu.set_optional_attr_value(cmds, file_node, "colorSpace", color_space)
    mu.set_optional_attr_value(cmds, file_node, "colorManagementEnabled", True)
    place = cmds.shadingNode("place2dTexture", asUtility=True, name="domeUvPlace")
    cmds.connectAttr(place + ".outUV", file_node + ".uvCoord", force=True)
    attrs = renderer_cfg["lights"]["dome"]["attributes"]
    mu.set_optional_attr_value(cmds, shape, attrs.get("map_source", "mapSource"), 1)
    map_shader_attr = attrs.get("map_shader", "mapShader")
    cmds.connectAttr(file_node + ".outColor", shape + "." + map_shader_attr, force=True)
    mu.set_optional_attr_value(cmds, shape, "flipHorizontal", False)
    mu.set_optional_attr_value(cmds, shape, "envType", 0)
    return file_node, place


def configure_renderer(cmds, renderer_cfg, width, height, frame_count):
    cfg = renderer_cfg["renderer_settings"]
    opts = cfg["options_node"]
    if not cmds.objExists(opts):
        try:
            import maya.mel as mel
            mel.eval('createNode -shared -n "%s" RedshiftOptions' % opts)
        except Exception:
            pass
        if not cmds.objExists(opts):
            cmds.createNode("RedshiftOptions", name=opts, shared=True)
    settings = cfg["options_settings"]
    written, missing = {}, []
    for attr, value in settings.items():
        if mu.set_optional(cmds, opts, attr, value):
            written[attr] = value
        else:
            missing.append(attr)
    for attr, value in cfg.get("default_globals", {}).items():
        mu.set_optional(cmds, "defaultRenderGlobals", attr, value)
    cmds.setAttr("defaultRenderGlobals.imageFormat", cfg["image_format"])
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", cfg["imf_plugin_key"], type="string")
    return {
        "written": written, "missing_optional": missing,
        "readback": mu.readback(cmds, opts, sorted(written)),
    }
