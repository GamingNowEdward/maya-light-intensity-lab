"""RenderMan for Maya adapter (Maya 2027 / RenderMan 28)."""

from __future__ import annotations

import os

from light_lab import maya_util as mu
from light_lab import renderman_runtime


def _project_root():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def thread_hook_mel(limit):
    limit = renderman_runtime.validate_thread_limit(int(limit))
    root = _project_root().replace("\\", "/")
    if '"' in root:
        raise RuntimeError("project path contains a double quote: %s" % root)
    code = (
        "import sys; sys.path.insert(0, '%s'); "
        "import light_lab.renderman_runtime as rt; rt.install_thread_limit(%d)"
        % (root, limit)
    )
    return 'python("%s")' % code


def create_light(cmds, renderer_cfg, kind):
    return mu.create_light_node(cmds, renderer_cfg, kind)


def configure_light(cmds, renderer_cfg, kind, transform, shape, options=None, color=None):
    return mu.configure_light_node(
        cmds, renderer_cfg, kind, transform, shape, options=options, color=color)


def create_receiver_material(cmds, renderer_cfg, receiver, albedo=0.5, name="receiver_mat"):
    material_cfg = renderer_cfg["receiver_material"]
    mat = cmds.shadingNode(material_cfg["node_type"], asShader=True, name=name)
    params = mu._resolve_material_value(material_cfg.get("params", {}), albedo)
    for attr, value in params.items():
        mu.set_required(cmds, mat, attr, tuple(value) if isinstance(value, list) else value)
    optional = mu._resolve_material_value(material_cfg.get("optional_params", {}), albedo)
    for attr, value in optional.items():
        mu.set_optional(cmds, mat, attr, tuple(value) if isinstance(value, list) else value)
    out_attr = material_cfg.get("out_attr", "outColor")
    shape = (cmds.listRelatives(receiver, shapes=True, fullPath=True) or [None])[0]
    if not shape:
        raise RuntimeError("receiver mesh has no shape: %s" % receiver)
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="receiver_sg")
    # RenderMan for Maya evaluates BxDF nodes through shadingEngine.rman__surface.
    if not cmds.objExists("%s.rman__surface" % sg):
        raise RuntimeError("shading group %s has no rman__surface plug" % sg)
    cmds.connectAttr("%s.%s" % (mat, out_attr), "%s.rman__surface" % sg, force=True)
    if cmds.objExists("%s.surfaceShader" % sg):
        try:
            cmds.connectAttr("%s.%s" % (mat, out_attr), "%s.surfaceShader" % sg, force=True)
        except Exception:
            pass
    cmds.sets(receiver, edit=True, forceElement=sg)
    readback_nodes = sorted(list(params.keys()) + list(optional.keys()))
    return {
        "material_node": mat,
        "material_type": cmds.nodeType(mat),
        "material_out": out_attr,
        "shading_group": sg,
        "shape": shape,
        "material_readback": mu.readback(cmds, mat, readback_nodes),
    }


def wire_dome_hdri(cmds, renderer_cfg, transform, shape, hdr_path, color_space, options=None):
    # PxrDomeLight reads an equirectangular texture natively via lightColorMap.
    # A Maya file node is kept only as read-only metadata (path/color space) for
    # the dome experiment report; RenderMan does not evaluate it through the
    # shading network because native file-node translation rendered black.
    file_node = cmds.shadingNode("file", asTexture=True, name="domeHdrFile")
    mu.set_attr_value(cmds, file_node, "fileTextureName", hdr_path)
    mu.set_optional_attr_value(cmds, file_node, "colorSpace", color_space)
    mu.set_optional_attr_value(cmds, file_node, "colorManagementEnabled", True)
    place = cmds.shadingNode("place2dTexture", asUtility=True, name="domeUvPlace")
    map_attr = renderer_cfg["lights"]["dome"].get("attributes", {}).get("texture", "lightColorMap")
    mu.set_attr_value(cmds, shape, map_attr, hdr_path.replace("\\", "/"))
    mu.set_optional_attr_value(cmds, shape, "colorMapGamma", [1.0, 1.0, 1.0])
    mu.set_optional_attr_value(cmds, shape, "colorMapSaturation", 1.0)
    return file_node, place


def _set_checked(cmds, node, attr, value, written, missing, required=True):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        if required:
            raise RuntimeError("required RenderMan attribute missing: %s" % plug)
        missing.append(plug)
        return False
    try:
        mu.set_attr_value(cmds, node, attr, value)
    except Exception as exc:
        if required:
            raise RuntimeError("failed to set %s: %s" % (plug, exc)) from exc
        missing.append(plug)
        return False
    written[plug] = value
    return True


def configure_renderer(cmds, renderer_cfg, width, height, frame_count):
    import rfm2.api.nodes as rman_nodes
    import rfm2.api.displays as rman_displays

    cfg = renderer_cfg["renderer_settings"]
    written = {}
    missing = []
    cmds.setAttr("defaultRenderGlobals.currentRenderer", "renderman", type="string")
    globals_name = rman_nodes.rman_globals(create=True)
    nodes = cmds.ls(type="rmanGlobals") or []
    if not nodes and globals_name:
        nodes = [globals_name.lstrip(":")]
    if not nodes:
        raise RuntimeError("RenderMan rmanGlobals node was not created")
    globals_node = nodes[0]

    for attr, value in cfg.get("globals_settings", {}).items():
        _set_checked(cmds, globals_node, attr, value, written, missing, required=True)

    integrator_type = cfg.get("integrator_node_type", "PxrPathTracer")
    integrators = cmds.listConnections(globals_node + ".ri_integrator", source=True, destination=False) or []
    if not integrators or cmds.nodeType(integrators[0]) != integrator_type:
        integrator = rman_nodes.create_node_connected_to(
            globals_node, "ri_integrator", unique=True, nodetype=integrator_type, force=True)
    else:
        integrator = integrators[0]
    if isinstance(integrator, list):
        integrator = integrator[0]
    if not integrator or not cmds.objExists(integrator):
        raise RuntimeError("failed to configure RenderMan integrator %s" % integrator_type)
    for attr, value in cfg.get("integrator_settings", {}).items():
        _set_checked(cmds, integrator, attr, value, written, missing, required=True)

    displays = cmds.listConnections(globals_node + ".displays", source=True, destination=False) or []
    if "rmanDefaultDisplay" in displays:
        display = "rmanDefaultDisplay"
    elif displays:
        display = displays[0]
    else:
        display = None
    if display is None:
        raise RuntimeError("RenderMan primary display node was not created")
    drivers = cmds.listConnections(display + ".displayType", source=True, destination=False) or []
    if not drivers:
        rman_displays.set_display_type("d_openexr", display=display)
        drivers = cmds.listConnections(display + ".displayType", source=True, destination=False) or []
    if not drivers:
        raise RuntimeError("RenderMan display %s has no display driver" % display)
    driver = drivers[0]
    if cmds.nodeType(driver) != "d_openexr":
        raise RuntimeError("RenderMan display driver is %s, expected d_openexr" % cmds.nodeType(driver))
    for attr, value in cfg.get("display_driver_settings", {}).items():
        _set_checked(cmds, driver, attr, value, written, missing, required=True)

    # RenderMan for Maya derives the orthographic screen window from Maya's
    # film aperture (default 1.41732 x 0.94488 in), so an orthographic camera
    # with orthographicWidth=10 renders a wider 14.11-unit window.  Aligning
    # renderable orthographic cameras to a 2.0 x 2.0 film aperture reproduces
    # Maya's configured orthographic width/aspect without touching perspective
    # cameras or other renderers.
    camera_aperture_readback = []
    for shape in cmds.ls(type="camera") or []:
        try:
            if not cmds.getAttr(shape + ".renderable"):
                continue
            if not cmds.getAttr(shape + ".orthographic"):
                continue
        except Exception:
            continue
        before = {
            "horizontalFilmAperture": mu.get_attr(cmds, shape + ".horizontalFilmAperture"),
            "verticalFilmAperture": mu.get_attr(cmds, shape + ".verticalFilmAperture"),
            "filmFit": mu.get_attr(cmds, shape + ".filmFit"),
        }
        cmds.setAttr(shape + ".horizontalFilmAperture", 2.0)
        cmds.setAttr(shape + ".verticalFilmAperture", 2.0)
        after = {
            "horizontalFilmAperture": mu.get_attr(cmds, shape + ".horizontalFilmAperture"),
            "verticalFilmAperture": mu.get_attr(cmds, shape + ".verticalFilmAperture"),
            "filmFit": mu.get_attr(cmds, shape + ".filmFit"),
        }
        camera_aperture_readback.append({"camera": shape, "before": before, "after": after})

    cmds.setAttr("defaultRenderGlobals.imageFormat", int(cfg["image_format"]))
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", cfg["imf_plugin_key"], type="string")
    mu.set_optional(cmds, "defaultRenderGlobals", "imfkey", cfg["imfkey"])

    limit = int(cfg.get("thread_limit", 20))
    hook_mel = thread_hook_mel(limit)
    hook_readback = {}
    for attr in ("preRenderMel", "preMel"):
        plug = "defaultRenderGlobals." + attr
        if cmds.objExists(plug):
            cmds.setAttr(plug, hook_mel, type="string")
            hook_readback[attr] = mu.get_attr(cmds, plug)
            written[plug] = hook_mel
        else:
            missing.append(plug)
    if not hook_readback:
        raise RuntimeError("defaultRenderGlobals has no pre-render hook attribute")

    return {
        "kind": cfg.get("kind", "renderman"),
        "globals_node": globals_node,
        "integrator": integrator,
        "integrator_type": cmds.nodeType(integrator),
        "display_node": display,
        "driver_node": driver,
        "written": written,
        "missing_optional": missing,
        "thread_limit": limit,
        "thread_hook_mel": hook_mel,
        "readback_globals_pre": hook_readback,
        "readback_rman_globals": mu.readback(
            cmds, globals_node,
            sorted(cfg.get("globals_settings", {}).keys()) + ["renderVariant", "imageFileFormat"]),
        "readback_integrator": mu.readback(
            cmds, integrator, sorted(cfg.get("integrator_settings", {}).keys())),
        "readback_driver": mu.readback(
            cmds, driver, sorted(cfg.get("display_driver_settings", {}).keys())),
        "readback_render_globals": mu.readback(
            cmds, "defaultRenderGlobals",
            ["currentRenderer", "imageFormat", "imfPluginKey", "imfkey", "preRenderMel", "preMel"]),
        "camera_film_aperture": camera_aperture_readback,
    }
