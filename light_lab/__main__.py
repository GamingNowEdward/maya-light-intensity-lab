"""Offline CLI for the light-intensity mapping model."""

from __future__ import annotations

import argparse
import json
import sys

from . import registry
from .model import (
    SPLIT_MODES, convert, load_mapping, native_effective,
    resolve_light_areas, to_arnold_equivalent,
)


def _print_params(params):
    parts = ["intensity=%r" % params["intensity"]]
    if "exposure" in params and params["exposure"] != 0.0:
        parts.append("exposure=%r" % params["exposure"])
    return ", ".join(parts)


def _renderers_payload():
    reg = registry.get_registry()
    payload = {"renderers": {}, "tokens": {}}
    for renderer in reg.renderer_ids():
        cfg = reg.renderer_config(renderer)
        modes = {}
        for mode in reg.mode_names(renderer):
            mode_cfg = reg.mode_config(renderer, mode)
            status = reg.calibration_status(renderer, mode)
            modes[mode] = {
                "label": mode_cfg.get("label"),
                "options": mode_cfg.get("options", {}),
                "area_behavior": mode_cfg.get("area_behavior", {}),
                "area_basis": status.get("area_basis"),
                "measurement_status": status.get("measurement_status"),
                "directly_validated": status.get("directly_validated"),
                "legacy_factor": status.get("legacy_factor"),
                "capabilities": mode_cfg.get("capabilities", {}),
                "calibrated": status["calibrated"],
                "calibration_reason": status["reason"],
            }
        payload["renderers"][renderer] = {
            "display_name": cfg.get("display_name", renderer),
            "plugin": reg.plugin(renderer),
            "capabilities": reg.capabilities(renderer),
            "default_mode": reg.default_mode(renderer),
            "lights": list(cfg.get("lights", {}).keys()),
            "adapter": cfg.get("adapter"),
            "modes": modes,
        }
    for token in reg.token_names():
        spec = reg.token_spec(token)
        status = reg.calibration_status(token)
        payload["tokens"][token] = {
            **spec,
            "calibrated": status["calibrated"],
            "measurement_status": status.get("measurement_status"),
            "directly_validated": status.get("directly_validated"),
            "area_basis": status.get("area_basis"),
            "calibration_reason": status["reason"],
        }
    return payload


def _area_arguments(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--area-cm2", dest="area_cm2", type=float, default=None,
        help="reference (nominal) rectangular light area in cm^2 relative to the "
             "1x1 cm reference light (default 1.0; legacy alias)")
    group.add_argument(
        "--reference-area-cm2", dest="area_cm2", type=float, default=None,
        help="reference area in the source/Arnold transform-scale convention "
             "(RenderMan mapped physical area = reference area x 4)")
    group.add_argument(
        "--physical-area-cm2", dest="physical_area_cm2", type=float, default=None,
        help="actual emitting area in cm^2 after size mapping; never multiplied "
             "by the reference-to-physical factor again")


def _area_payload_fields(src, dst, args):
    area_renderer = None
    if registry.area_size_mapping(registry.resolve_token(dst)[0]) is not None:
        area_renderer = dst
    elif registry.area_size_mapping(registry.resolve_token(src)[0]) is not None:
        area_renderer = src
    if area_renderer is None:
        reference = args.physical_area_cm2 if args.physical_area_cm2 is not None else (
            args.area_cm2 if args.area_cm2 is not None else 1.0)
        return {
            "area_cm2": reference,
            "reference_area_cm2": reference,
            "physical_area_cm2": reference,
            "area_parameter": (
                "physical_area_cm2" if args.physical_area_cm2 is not None
                else "reference_area_cm2"),
            "reference_area_to_physical_area_factor": None,
            "size_mapping": None,
        }
    areas = resolve_light_areas(
        area_renderer, area_cm2=args.area_cm2,
        physical_area_cm2=args.physical_area_cm2)
    return {
        "area_cm2": areas["reference_area_cm2"],
        "reference_area_cm2": areas["reference_area_cm2"],
        "physical_area_cm2": areas["physical_area_cm2"],
        "area_parameter": areas["area_parameter"],
        "reference_area_to_physical_area_factor": areas[
            "reference_area_to_physical_area_factor"],
        "size_mapping": areas["size_mapping"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m light_lab", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    tokens = registry.token_names()

    p_convert = sub.add_parser("convert", help="convert light parameters between renderers")
    p_convert.add_argument("--from", dest="src", required=True, choices=tokens)
    p_convert.add_argument("--to", dest="dst", required=True, choices=tokens)
    p_convert.add_argument("--intensity", type=float, required=True)
    p_convert.add_argument("--exposure", type=float, default=0.0)
    p_convert.add_argument("--mode", default="exposure", choices=SPLIT_MODES,
                           help="how to split a two-parameter target (default: intensity=1)")
    p_convert.add_argument("--fixed", type=float, default=None,
                           help="fixed target exposure or intensity for fixed_* modes")
    _area_arguments(p_convert)
    p_convert.add_argument("--json", action="store_true")

    p_show = sub.add_parser("constants", help="show measured mapping constants")
    p_show.add_argument("--json", action="store_true")

    p_eff = sub.add_parser("effective", help="show Arnold-equivalent brightness of native params")
    p_eff.add_argument("--renderer", required=True, choices=tokens)
    p_eff.add_argument("--intensity", type=float, required=True)
    p_eff.add_argument("--exposure", type=float, default=0.0)
    _area_arguments(p_eff)
    p_eff.add_argument("--json", action="store_true")

    p_renderers = sub.add_parser("renderers", help="show registered renderers, lights, modes and capabilities")
    p_renderers.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "convert":
        params = convert(args.src, args.intensity, args.exposure, args.dst,
                         mode=args.mode, fixed=args.fixed,
                         area_cm2=args.area_cm2,
                         physical_area_cm2=args.physical_area_cm2)
        if args.json:
            area_fields = _area_payload_fields(args.src, args.dst, args)
            print(json.dumps({"from": args.src, "to": args.dst,
                              "area_cm2": area_fields["area_cm2"],
                              "reference_area_cm2": area_fields["reference_area_cm2"],
                              "physical_area_cm2": area_fields["physical_area_cm2"],
                              "area_parameter": area_fields["area_parameter"],
                              "reference_area_to_physical_area_factor":
                                  area_fields["reference_area_to_physical_area_factor"],
                              "size_mapping": area_fields["size_mapping"],
                              **params}, indent=2))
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
        s = to_arnold_equivalent(
            args.renderer, args.intensity, args.exposure, area_cm2=args.area_cm2,
            physical_area_cm2=args.physical_area_cm2)
        if args.json:
            area_fields = _area_payload_fields(args.renderer, args.renderer, args)
            print(json.dumps({"native_effective": native_effective(
                                  args.renderer, args.intensity, args.exposure),
                              "arnold_equivalent": s,
                              "area_cm2": area_fields["area_cm2"],
                              "reference_area_cm2": area_fields["reference_area_cm2"],
                              "physical_area_cm2": area_fields["physical_area_cm2"],
                              "area_parameter": area_fields["area_parameter"],
                              "reference_area_to_physical_area_factor":
                                  area_fields["reference_area_to_physical_area_factor"]},
                             indent=2))
        else:
            print("native_effective=%r arnold_equivalent=%r" % (
                native_effective(args.renderer, args.intensity, args.exposure), s))
        return 0
    if args.command == "renderers":
        payload = _renderers_payload()
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            for renderer, info in payload["renderers"].items():
                print("%s (%s): lights=%s default_mode=%s modes=%s" % (
                    renderer, info["display_name"], ",".join(info["lights"]),
                    info["default_mode"], ",".join(info["modes"].keys())))
            for token, info in payload["tokens"].items():
                print("token %s -> %s/%s calibrated=%s" % (
                    token, info["renderer"], info["mode"], info["calibrated"]))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
