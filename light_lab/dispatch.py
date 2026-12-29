"""Renderer-independent process planning for scene builds and renders."""

from __future__ import annotations

import os

from . import registry


def build_scene_command(mayapy, build_script, renderer, cases_path, scene_path,
                        report_path, width, height, extra_args=None):
    command = [
        mayapy, "-B", build_script,
        "--renderer", renderer,
        "--cases", cases_path,
        "--scene-out", scene_path,
        "--report-out", report_path,
        "--width", str(width),
        "--height", str(height),
    ]
    if extra_args:
        command.extend(str(arg) for arg in extra_args)
    return command


def plan_render(render_exe, renderer, scene_path, cam_shape, renders_dir,
                frame_count, logs_dir, log_tag=None, config=None):
    """Build render process commands from registry plugin/dispatch configuration.

    Returns a dict with:
      mode: "batch" or "per_frame"
      render_command: renderer token passed to Render.exe -r
      summary_log: path of the aggregated log
      batch: batch command when mode == "batch" (None otherwise)
      frames: per-frame command records when mode == "per_frame" (empty otherwise)
    """
    reg = registry.get_registry(config)
    render_command = reg.render_command(renderer)
    per_frame = reg.render_one_frame_per_process(renderer)
    plugin = reg.plugin(renderer)
    exact_image_file = bool(plugin.get("exact_image_file", False))
    tag = log_tag or renderer
    if not per_frame:
        if exact_image_file and frame_count > 1:
            raise ValueError(
                "renderer %s writes exact image paths and requires one frame per process "
                "for multi-frame runs" % renderer)
        prefix = os.path.join(renders_dir, "raw").replace("\\", "/")
        if exact_image_file:
            prefix = os.path.join(renders_dir, "raw.%04d.exr" % 1).replace("\\", "/")
        command = [
            render_exe, "-r", render_command, "-cam", cam_shape,
            "-s", "1", "-e", str(frame_count), "-im", prefix,
            scene_path.replace("\\", "/"),
        ]
        return {
            "mode": "batch",
            "render_command": render_command,
            "summary_log": os.path.join(logs_dir, "render_%s.log" % tag),
            "exact_output": exact_image_file,
            "batch": command,
            "frames": [],
        }
    frames = []
    for frame_index in range(1, frame_count + 1):
        frame_prefix = os.path.join(
            renders_dir, "raw_f%04d" % frame_index).replace("\\", "/")
        target = os.path.join(renders_dir, "raw.%04d.exr" % frame_index).replace("\\", "/")
        image_file = target if exact_image_file else frame_prefix
        command = [
            render_exe, "-r", render_command, "-cam", cam_shape,
            "-s", str(frame_index), "-e", str(frame_index), "-im", image_file,
            scene_path.replace("\\", "/"),
        ]
        frames.append({
            "frame": frame_index,
            "command": command,
            "log_path": os.path.join(logs_dir, "render_%s_f%04d.log" % (tag, frame_index)),
            "output_prefix": frame_prefix,
            "target": target,
            "exact_output": exact_image_file,
        })
    return {
        "mode": "per_frame",
        "render_command": render_command,
        "summary_log": os.path.join(logs_dir, "render_%s.log" % tag),
        "exact_output": exact_image_file,
        "batch": None,
        "frames": frames,
    }
