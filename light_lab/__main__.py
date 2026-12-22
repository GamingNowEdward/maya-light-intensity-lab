"""Offline CLI for the light-intensity mapping model."""

from __future__ import annotations

import argparse
import json
import sys

from .model import (
    RENDERER_TOKENS, SPLIT_MODES, convert, load_mapping, native_effective,
    params_for_arnold_equivalent, to_arnold_equivalent,
)


def _print_params(params):
    parts = ["intensity=%r" % params["intensity"]]
    if "exposure" in params and params["exposure"] != 0.0:
        parts.append("exposure=%r" % params["exposure"])
    return ", ".join(parts)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m light_lab", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_convert = sub.add_parser("convert", help="convert light parameters between renderers")
    p_convert.add_argument("--from", dest="src", required=True, choices=RENDERER_TOKENS)
    p_convert.add_argument("--to", dest="dst", required=True, choices=RENDERER_TOKENS)
    p_convert.add_argument("--intensity", type=float, required=True)
    p_convert.add_argument("--exposure", type=float, default=0.0)
    p_convert.add_argument("--mode", default="exposure", choices=SPLIT_MODES,
                           help="how to split a two-parameter target (default: intensity=1)")
    p_convert.add_argument("--fixed", type=float, default=None,
                           help="fixed target exposure or intensity for fixed_* modes")
    p_convert.add_argument("--area-cm2", type=float, default=1.0,
                           help="rectangular light emitting area in cm^2 relative to the 1x1 cm reference (default 1.0)")
    p_convert.add_argument("--json", action="store_true")

    p_show = sub.add_parser("constants", help="show measured mapping constants")
    p_show.add_argument("--json", action="store_true")

    p_eff = sub.add_parser("effective", help="show Arnold-equivalent brightness of native params")
    p_eff.add_argument("--renderer", required=True, choices=RENDERER_TOKENS)
    p_eff.add_argument("--intensity", type=float, required=True)
    p_eff.add_argument("--exposure", type=float, default=0.0)
    p_eff.add_argument("--area-cm2", type=float, default=1.0,
                       help="rectangular light emitting area in cm^2 relative to the 1x1 cm reference (default 1.0)")
    p_eff.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "convert":
        params = convert(args.src, args.intensity, args.exposure, args.dst,
                         mode=args.mode, fixed=args.fixed, area_cm2=args.area_cm2)
        if args.json:
            print(json.dumps({"from": args.src, "to": args.dst,
                              "area_cm2": args.area_cm2, **params}, indent=2))
        else:
            src = {"intensity": args.intensity, "exposure": args.exposure}
            print("%s (%s) -> %s: %s" % (
                args.src, _print_params(src), args.dst, _print_params(params)))
        return 0
    if args.command == "constants":
        doc = load_mapping()
        if args.json:
            print(json.dumps(doc, indent=2))
        else:
            print("[primary: redshift = fresh-node default normalize=False]")
            for key in ("arnold_per_redshift", "arnold_per_vray", "redshift_per_vray",
                        "redshift_per_arnold", "vray_per_arnold", "vray_per_redshift"):
                print("%-34s %r" % (key, doc["constants"][key]))
            variant_section = (doc.get("variants") or {}).get("redshift_normalize_true")
            if variant_section:
                variant = variant_section.get("constants", variant_section)
                print("[variant: redshift_normalized = normalize=True]")
                for key in ("arnold_per_redshift_normalized", "redshift_normalized_per_arnold",
                            "redshift_normalized_per_vray", "vray_per_redshift_normalized"):
                    if key in variant:
                        print("%-34s %r" % (key, variant[key]))
        return 0
    if args.command == "effective":
        s = to_arnold_equivalent(args.renderer, args.intensity, args.exposure, area_cm2=args.area_cm2)
        if args.json:
            print(json.dumps({"native_effective": native_effective(args.renderer, args.intensity, args.exposure),
                              "arnold_equivalent": s, "area_cm2": args.area_cm2}, indent=2))
        else:
            print("native_effective=%r arnold_equivalent=%r" % (
                native_effective(args.renderer, args.intensity, args.exposure), s))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
