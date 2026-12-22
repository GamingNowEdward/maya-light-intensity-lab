#!/usr/bin/env python
"""Generate independent validation cases from the measured mapping constants.

The generated data/validation_cases.json is checked in and kept fixed, so the
validation render set does not change if constants are refit later.
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab.cases import VALIDATION_LEVELS  # noqa: E402
from light_lab.model import params_for_arnold_equivalent  # noqa: E402


def main():
    cases = []
    for group, level in VALIDATION_LEVELS.items():
        for renderer in ("arnold", "redshift"):
            canonical = params_for_arnold_equivalent(renderer, level, mode="exposure")
            cases.append({
                "id": "val_%s_%s_exposure" % (group, renderer),
                "renderer": renderer, "role": "validation", "group": group,
                "split_mode": "exposure", "arnold_equivalent": level,
                "intensity": canonical["intensity"],
                "exposure": round(canonical["exposure"], 12),
                "light_scale": 1.0,
            })
            alternate = params_for_arnold_equivalent(
                renderer, level, mode="fixed_intensity", fixed=4.0)
            cases.append({
                "id": "val_%s_%s_fixed_i4" % (group, renderer),
                "renderer": renderer, "role": "validation", "group": group,
                "split_mode": "fixed_intensity", "arnold_equivalent": level,
                "intensity": alternate["intensity"],
                "exposure": round(alternate["exposure"], 12),
                "light_scale": 1.0,
            })
        vray = params_for_arnold_equivalent("vray", level, mode="intensity")
        cases.append({
            "id": "val_%s_vray_intensity" % group,
            "renderer": "vray", "role": "validation", "group": group,
            "split_mode": "intensity_only", "arnold_equivalent": level,
            "intensity": round(vray["intensity"], 12), "exposure": 0.0,
            "light_scale": 1.0,
        })
    out_path = os.path.join(ROOT, "data", "validation_cases.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(cases, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
    os.replace(tmp, out_path)
    print("WROTE %s (%d cases)" % (out_path, len(cases)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
