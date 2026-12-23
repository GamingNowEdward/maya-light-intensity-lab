"""Lightweight per-renderer Maya adapters.

Each adapter module implements the renderer-specific Maya operations used by
the generic builders:

* create_light(cmds, renderer_cfg, kind)
* configure_light(cmds, renderer_cfg, kind, transform, shape, options=None, color=None)
* create_receiver_material(cmds, renderer_cfg, receiver, albedo=0.5, name="receiver_mat")
* wire_dome_hdri(cmds, renderer_cfg, transform, shape, hdr_path, color_space, options=None)
* configure_renderer(cmds, renderer_cfg, width, height, frame_count)

Adapters are imported lazily from the dotted module path in each renderer's
configuration (``adapter`` field). New renderers only need a config and an
adapter implementing this small interface.
"""
