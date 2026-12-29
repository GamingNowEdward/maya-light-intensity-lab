#!/usr/bin/env python
"""Generate deterministic dome case lists.

Writes the case JSON files consumed by scripts/run_dome_experiment.py. The
cases cover white and colored constant domes plus an HDRI, varying intensity
and exposure (for renderers with exposure) and available normalize modes.
Orientation cases rotate the same HDRI about world +Y.

Case grids, normalize modes and yaw values are configured in
config/renderers.json and per-renderer configs and generated through
``light_lab.experiments``; this script itself is renderer-agnostic.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import experiments  # noqa: E402
from light_lab import registry  # noqa: E402
from light_lab.curated_store import merge_case_list  # noqa: E402

RENDERERS = tuple(
    renderer for renderer in registry.renderer_ids()
    if registry.supports(renderer, "experiment", "dome")
)


def illumination_cases(renderers=None):
    return experiments.dome_illumination_cases(renderers)


def orientation_cases(renderers=None):
    return experiments.dome_orientation_cases(renderers)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "data"))
    parser.add_argument("--renderers", default=None,
                        help="comma separated registered dome-capable renderer subset (default: all)")
    args = parser.parse_args(argv)
    selected = None
    if args.renderers:
        selected = [item.strip().lower() for item in args.renderers.split(",") if item.strip()]
        registered = registry.renderer_ids()
        for renderer in selected:
            if renderer not in registered:
                parser.error("unknown renderer: %s" % renderer)
            if not registry.supports(renderer, "experiment", "dome"):
                parser.error("renderer does not support Dome experiments: %s" % renderer)
    illumination = illumination_cases(selected)
    orientation = orientation_cases(selected)
    managed = {case.get("renderer") for case in illumination + orientation}
    merge_case_list(
        os.path.join(args.out_dir, "dome_illumination_cases.json"),
        illumination, managed_renderers=managed)
    merge_case_list(
        os.path.join(args.out_dir, "dome_orientation_cases.json"),
        orientation, managed_renderers=managed)
    print("wrote %d illumination cases and %d orientation cases" % (
        len(illumination), len(orientation)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
