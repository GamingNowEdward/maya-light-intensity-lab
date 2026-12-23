"""Renderer-independent Maya helpers shared by builders and adapters."""

from __future__ import annotations

import os


def get_attr(cmds, plug):
    try:
        return cmds.getAttr(plug)
    except Exception as exc:
        return {"read_error": repr(exc)}


def readback(cmds, node, attrs):
    out = {}
    for attr in attrs:
        if cmds.objExists("%s.%s" % (node, attr)):
            out[attr] = get_attr(cmds, "%s.%s" % (node, attr))
        else:
            out[attr] = {"missing": True}
    return out


def set_optional(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        return False
    try:
        if isinstance(value, (tuple, list)):
            cmds.setAttr(plug, *value)
        elif isinstance(value, str):
            cmds.setAttr(plug, value, type="string")
        else:
            cmds.setAttr(plug, value)
        return True
    except Exception:
        return False


def set_required(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        raise RuntimeError("required attribute missing: %s" % plug)
    if isinstance(value, (tuple, list)):
        cmds.setAttr(plug, *value)
    elif isinstance(value, str):
        cmds.setAttr(plug, value, type="string")
    else:
        cmds.setAttr(plug, value)


def set_attr_value(cmds, node, attr, value):
    """Set an attribute using explicit type handling for compound values."""
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        raise RuntimeError("required attribute missing: %s" % plug)
    if isinstance(value, str):
        cmds.setAttr(plug, value, type="string")
    elif isinstance(value, (list, tuple)):
        if len(value) == 3:
            cmds.setAttr(plug, *[float(v) for v in value], type="double3")
        else:
            cmds.setAttr(plug, *[float(v) for v in value])
    elif isinstance(value, bool):
        cmds.setAttr(plug, bool(value))
    else:
        cmds.setAttr(plug, value)


def set_optional_attr_value(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        return False
    try:
        set_attr_value(cmds, node, attr, value)
        return True
    except Exception:
        return False


def connect_material(cmds, mesh_transform, material, out_attr="outColor"):
    shape = (cmds.listRelatives(mesh_transform, shapes=True, fullPath=True) or [None])[0]
    if not shape:
        raise RuntimeError("receiver mesh has no shape: %s" % mesh_transform)
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="receiver_sg")
    if not cmds.objExists("%s.surfaceShader" % sg):
        raise RuntimeError("shading group has no surfaceShader")
    cmds.connectAttr("%s.%s" % (material, out_attr), "%s.surfaceShader" % sg, force=True)
    cmds.sets(mesh_transform, edit=True, forceElement=sg)
    return sg, shape


def aim_transform(cmds, transform, position, target=(0.0, 0.0, 0.0)):
    cmds.xform(transform, worldSpace=True, translation=position)
    loc = cmds.spaceLocator()[0]
    cmds.xform(loc, worldSpace=True, translation=target)
    constraint = cmds.aimConstraint(
        loc, transform, aimVector=(0.0, 0.0, -1.0), upVector=(0.0, 1.0, 0.0),
        worldUpType="scene")[0]
    rotation = cmds.getAttr(transform + ".rotate")[0]
    cmds.delete(constraint)
    cmds.delete(loc)
    cmds.xform(transform, worldSpace=True, rotation=rotation)
    return rotation


def collect_environment(cmds, sys_module, renderer, plugin_name):
    info = {
        "maya_version": cmds.about(version=True),
        "maya_api_version": cmds.about(apiVersion=True),
        "maya_batch": cmds.about(batch=True),
        "python_version": sys_module.version,
        "python_executable": sys_module.executable,
        "maya_app_dir": os.environ.get("MAYA_APP_DIR"),
        "ocio_env": os.environ.get("OCIO"),
        "ocio_config": cmds.colorManagementPrefs(query=True, configFilePath=True),
        "color_management": {
            "cmEnabled": cmds.colorManagementPrefs(query=True, cmEnabled=True),
            "renderingSpaceName": cmds.colorManagementPrefs(query=True, renderingSpaceName=True),
            "displayName": cmds.colorManagementPrefs(query=True, displayName=True),
            "viewTransformName": cmds.colorManagementPrefs(query=True, viewTransformName=True),
            "inputSpaceNames_has_ACEScg": "ACEScg" in list(
                cmds.colorManagementPrefs(query=True, inputSpaceNames=True) or []),
        },
        "plugin": {},
    }
    try:
        info["plugin"] = {
            "name": plugin_name,
            "loaded": bool(cmds.pluginInfo(plugin_name, query=True, loaded=True)),
            "version": cmds.pluginInfo(plugin_name, query=True, version=True),
            "file": cmds.pluginInfo(plugin_name, query=True, path=True),
        }
    except Exception as exc:
        info["plugin"] = {"name": plugin_name, "error": repr(exc)}
    return info


def configure_color_management(cmds):
    available = list(cmds.colorManagementPrefs(query=True, inputSpaceNames=True) or [])
    if "ACEScg" not in available:
        raise RuntimeError("ACEScg not available in OCIO config")
    if not cmds.colorManagementPrefs(query=True, cmEnabled=True):
        cmds.colorManagementPrefs(edit=True, cmEnabled=True)
    if cmds.colorManagementPrefs(query=True, renderingSpaceName=True) != "ACEScg":
        cmds.colorManagementPrefs(edit=True, renderingSpaceName="ACEScg")
    if not cmds.colorManagementPrefs(query=True, cmEnabled=True) or \
            cmds.colorManagementPrefs(query=True, renderingSpaceName=True) != "ACEScg":
        raise RuntimeError("color management configuration failed")


def configure_resolution(cmds, width, height):
    if not cmds.objExists("defaultResolution"):
        cmds.createNode("resolution", name="defaultResolution", shared=True)
    cmds.setAttr("defaultResolution.width", width)
    cmds.setAttr("defaultResolution.height", height)
    cmds.setAttr("defaultResolution.pixelAspect", 1.0)
    cmds.setAttr("defaultResolution.deviceAspectRatio", float(width) / float(height))
    return readback(cmds, "defaultResolution", ["width", "height", "pixelAspect", "deviceAspectRatio"])


def configure_common_globals(cmds, renderer, frame_count):
    info = {}
    cmds.setAttr("defaultRenderGlobals.currentRenderer", renderer, type="string")
    cmds.setAttr("defaultRenderGlobals.startFrame", 1)
    cmds.setAttr("defaultRenderGlobals.endFrame", frame_count)
    cmds.setAttr("defaultRenderGlobals.animation", 1)
    set_optional(cmds, "defaultRenderGlobals", "putFrameBeforeExt", True)
    set_optional(cmds, "defaultRenderGlobals", "useFrameExt", True)
    set_optional(cmds, "defaultRenderGlobals", "outFormatControl", 0)
    set_optional(cmds, "defaultRenderGlobals", "imageFilePrefix", "lightlab")
    info["globals"] = readback(cmds, "defaultRenderGlobals", [
        "currentRenderer", "startFrame", "endFrame", "animation", "putFrameBeforeExt",
        "outFormatControl", "imageFilePrefix", "imageFormat", "imfPluginKey", "imfkey",
        "colorProfileEnabled"])
    return info


def create_light_node(cmds, renderer_cfg, kind):
    """Create a light node from renderer configuration and return (transform, shape)."""
    light_cfg = renderer_cfg["lights"][kind]
    creation = light_cfg.get("creation", "shading_node")
    if creation == "shading_node":
        name = light_cfg.get("shading_node_name") or light_cfg.get("shape_name") or "lightShape"
        result = cmds.shadingNode(light_cfg["node_type"], asLight=True, name=name)
        shapes = cmds.listRelatives(result, shapes=True, fullPath=True) or [result]
        shape = shapes[0]
        parents = cmds.listRelatives(shape, parent=True, fullPath=True)
        transform = parents[0] if parents else result
        try:
            transform = cmds.rename(transform, light_cfg["transform_name"])
        except Exception:
            pass
        shapes = cmds.listRelatives(transform, shapes=True, fullPath=True) or [shape]
        shape = shapes[0]
        return transform, shape
    transform = cmds.createNode("transform", name=light_cfg["transform_name"])
    shape = cmds.createNode(
        light_cfg["node_type"], parent=transform,
        name=light_cfg.get("shape_name", light_cfg["transform_name"] + "Shape"))
    return transform, shape


def configure_light_node(cmds, renderer_cfg, kind, transform, shape, options=None, color=None):
    """Apply configured light attributes/options and return a readback report."""
    light_cfg = renderer_cfg["lights"][kind]
    conf = light_cfg.get("configure", {})
    options = dict(options or {})
    configured = {}
    if color is not None:
        color_attr = light_cfg["attributes"]["color"]
        set_attr_value(cmds, shape, color_attr, color)
        configured[color_attr] = list(color) if isinstance(color, (list, tuple)) else color
    for attr, value in conf.get("static", {}).items():
        set_optional_attr_value(cmds, shape, attr, value)
        configured[attr] = value
    required_options = set(conf.get("required_option_attrs", []))
    for option_key, attr_names in conf.get("option_attrs", {}).items():
        if option_key not in options or options[option_key] is None:
            continue
        value = options[option_key]
        for attr in attr_names:
            if attr in required_options:
                set_attr_value(cmds, shape, attr, value)
            else:
                set_optional_attr_value(cmds, shape, attr, value)
            configured[attr] = value
    for attr, value in conf.get("required_static", {}).items():
        set_attr_value(cmds, shape, attr, value)
    readback_attrs = conf.get("readback_attrs", [])
    return {
        "configured": configured,
        "readback": readback(cmds, shape, readback_attrs),
    }


def _resolve_material_value(value, albedo):
    if isinstance(value, str):
        return albedo if value == "albedo" else value
    if isinstance(value, (list, tuple)):
        return [_resolve_material_value(item, albedo) for item in value]
    if isinstance(value, dict):
        return {key: _resolve_material_value(item, albedo) for key, item in value.items()}
    return value


def create_receiver_material_node(cmds, renderer_cfg, receiver, albedo=0.5, name="receiver_mat"):
    material_cfg = renderer_cfg["receiver_material"]
    creation = material_cfg.get("creation", "shading_node")
    if creation == "shading_node":
        mat = cmds.shadingNode(material_cfg["node_type"], asShader=True, name=name)
    else:
        mat = cmds.createNode(material_cfg["node_type"], name=name)
    params = _resolve_material_value(material_cfg.get("params", {}), albedo)
    for attr, value in params.items():
        set_required(cmds, mat, attr, tuple(value) if isinstance(value, list) else value)
    optional = _resolve_material_value(material_cfg.get("optional_params", {}), albedo)
    for attr, value in optional.items():
        set_optional(cmds, mat, attr, tuple(value) if isinstance(value, list) else value)
    out_attr = material_cfg.get("out_attr", "outColor")
    sg, shape = connect_material(cmds, receiver, mat, out_attr=out_attr)
    return {
        "material_node": mat,
        "material_type": cmds.nodeType(mat),
        "material_out": out_attr,
        "shading_group": sg,
        "shape": shape,
        "material_readback": readback(cmds, mat, sorted(params.keys())),
    }


def format_setting_value(value, context):
    if isinstance(value, str) and value.startswith("{") and value.endswith("}"):
        key = value[1:-1]
        if key in context:
            return context[key]
    if isinstance(value, str) and "{" in value and "}" in value:
        return value.format(**context)
    if isinstance(value, list):
        return [format_setting_value(v, context) for v in value]
    if isinstance(value, dict):
        return {k: format_setting_value(v, context) for k, v in value.items()}
    return value
