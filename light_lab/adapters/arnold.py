"""Arnold Maya adapter."""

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
    place = cmds.shadingNode("place2dTexture", asUtility=True, name="domeUvPlace")
    cmds.connectAttr(place + ".outUV", file_node + ".uvCoord", force=True)
    color_attr = renderer_cfg["lights"]["dome"]["attributes"].get("color", "color")
    cmds.connectAttr(file_node + ".outColor", shape + "." + color_attr, force=True)
    mu.set_optional_attr_value(cmds, shape, "format", 2)
    return file_node, place


def configure_renderer(cmds, renderer_cfg, width, height, frame_count):
    import mtoa.core
    mtoa.core.createOptions()
    cfg = renderer_cfg["renderer_settings"]
    opts = cfg["options_node"]
    driver = cfg["driver_node"]
    opts_settings = cfg["options_settings"]
    driver_settings = cfg["driver_settings"]
    written, missing = {}, []
    for attr, value in opts_settings.items():
        if mu.set_optional(cmds, opts, attr, value):
            written["%s.%s" % (opts, attr)] = value
        else:
            missing.append("%s.%s" % (opts, attr))
    for attr, value in driver_settings.items():
        if mu.set_optional(cmds, driver, attr, value):
            written["%s.%s" % (driver, attr)] = value
        else:
            missing.append("%s.%s" % (driver, attr))
    # Disconnect imagers; keep/hide any imager switches off; never enable license skips.
    imager_connections_before = []
    if cmds.objExists(opts + ".imagers"):
        imager_connections_before = cmds.listConnections(
            opts + ".imagers", source=True, destination=True, plugs=True, connections=True) or []
        pairs = list(zip(imager_connections_before[0::2], imager_connections_before[1::2]))
        for left, right in pairs:
            try:
                if left.startswith(opts + ".imagers"):
                    cmds.disconnectAttr(right, left)
                elif right.startswith(opts + ".imagers"):
                    cmds.disconnectAttr(left, right)
            except Exception:
                pass
    for name in sorted({a.split("[")[0] for a in (cmds.listAttr(opts) or [])
                        if "imager" in a.split("[")[0].lower()}):
        if name.lower() in ("enableimagers", "useimagers", "enableimager"):
            mu.set_optional(cmds, opts, name, False)
    license_guard = {}
    for attr in cfg.get("license_guard_attrs", ["skipLicenseCheck", "skip_license_check"]):
        if cmds.objExists("%s.%s" % (opts, attr)):
            license_guard[attr] = mu.get_attr(cmds, "%s.%s" % (opts, attr))
            if license_guard[attr]:
                raise RuntimeError("refusing to run with %s enabled" % attr)
    cmds.setAttr("defaultRenderGlobals.imageFormat", cfg["image_format"])
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", cfg["imf_plugin_key"], type="string")
    mu.set_optional(cmds, "defaultRenderGlobals", "imfkey", cfg["imfkey"])
    return {
        "written": written, "missing_optional": missing,
        "readback_opts": mu.readback(
            cmds, opts, sorted({a.split(".")[1] for a in written if a.startswith(opts)})),
        "readback_driver": mu.readback(
            cmds, driver, sorted({a.split(".")[1] for a in written if a.startswith(driver)})),
        "imager_connections_before": imager_connections_before,
        "imager_connections_after": (
            cmds.listConnections(opts + ".imagers", source=True, destination=True, plugs=True) or []
            if cmds.objExists(opts + ".imagers") else []),
        "license_guard": license_guard,
    }
