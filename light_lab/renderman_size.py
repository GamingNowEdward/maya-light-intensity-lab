"""Shared helpers for RenderMan area-light size alignment and derivation.

Convention measured for Maya 2027 / RenderMan 28 and historical Arnold data:

* Historical Arnold ``aiAreaLight`` (``normalize=True``) uses a physical
  rectangle whose side length is ``2 x`` the Maya transform scale.
* RenderMan ``PxrRectLight`` uses a physical rectangle whose side length is
  ``1 x`` the Maya transform scale.

A converted PxrRectLight therefore applies an xy scale multiplier of 2 to the
source Arnold transform scale (z is unchanged).  The helper module also
contains a small, dependency-free Lambert rectangle-light kernel quadrature
used to derive the normalized constant ratio and validate the size model.
"""

from __future__ import annotations

import functools
import math


def _matmul3(a, b):
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
        for i in range(3)
    )


def rot_xyz(rx, ry, rz):
    """3x3 rotation matrix Rz @ Ry @ Rx (degrees), as used in the lab scenes."""
    rx, ry, rz = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    r_x = ((1.0, 0.0, 0.0), (0.0, cx, -sx), (0.0, sx, cx))
    r_y = ((cy, 0.0, sy), (0.0, 1.0, 0.0), (-sy, 0.0, cy))
    r_z = ((cz, -sz, 0.0), (sz, cz, 0.0), (0.0, 0.0, 1.0))
    return _matmul3(_matmul3(r_z, r_y), r_x)


@functools.lru_cache(maxsize=None)
def gauss_legendre_nodes(n):
    """Gauss-Legendre nodes and weights on [-1, 1] (stdlib Newton iteration)."""
    if n <= 0:
        raise ValueError("quadrature order must be positive")
    nodes = [0.0] * n
    weights = [0.0] * n
    m = (n + 1) // 2
    for i in range(m):
        z = math.cos(math.pi * (i + 0.75) / (n + 0.5))
        for _ in range(100):
            p1 = 1.0
            p2 = 0.0
            for j in range(1, n + 1):
                p3 = p2
                p2 = p1
                p1 = ((2.0 * j - 1.0) * z * p2 - (j - 1.0) * p3) / j
            derivative = n * (z * p1 - p2) / (z * z - 1.0)
            step = p1 / derivative
            z -= step
            if abs(step) < 1e-15:
                break
        nodes[i] = -z
        nodes[n - 1 - i] = z
        w = 2.0 / ((1.0 - z * z) * derivative * derivative)
        weights[i] = w
        weights[n - 1 - i] = w
    return tuple(nodes), tuple(weights)


def gauss_1d(n, a, b):
    nodes, weights = gauss_legendre_nodes(n)
    half = 0.5 * (b - a)
    mid = 0.5 * (a + b)
    return tuple(mid + half * x for x in nodes), tuple(half * w for w in weights)


@functools.lru_cache(maxsize=None)
def _kernel_average_cached(light_pos, light_rot, light_w, light_h, view_width,
                           n_view, n_light, receiver_z):
    rotation = rot_xyz(*light_rot)
    x_axis = (rotation[0][0], rotation[1][0], rotation[2][0])
    y_axis = (rotation[0][1], rotation[1][1], rotation[2][1])
    z_axis = (rotation[0][2], rotation[1][2], rotation[2][2])
    light_normal = (-z_axis[0], -z_axis[1], -z_axis[2])
    u, wu = gauss_1d(n_light, -0.5 * light_w, 0.5 * light_w)
    v, wv = gauss_1d(n_light, -0.5 * light_h, 0.5 * light_h)
    light_points = []
    for iu, xu in enumerate(u):
        wx = wu[iu]
        for iv, xv in enumerate(v):
            w = wx * wv[iv]
            lx = light_pos[0] + xu * x_axis[0] + xv * y_axis[0]
            ly = light_pos[1] + xu * x_axis[1] + xv * y_axis[1]
            lz = light_pos[2] + xu * x_axis[2] + xv * y_axis[2]
            light_points.append((lx, ly, lz, w))
    p, wp = gauss_1d(n_view, -0.5 * view_width, 0.5 * view_width)
    receiver_points = []
    total_weight = 0.0
    for iy, py in enumerate(p):
        wy = wp[iy]
        for ix, px in enumerate(p):
            w = wp[ix] * wy
            receiver_points.append((px, py, receiver_z, w))
            total_weight += w
    total = 0.0
    for px, py, pz, rw in receiver_points:
        acc = 0.0
        for lx, ly, lz, lw in light_points:
            dx = px - lx
            dy = py - ly
            dz = pz - lz
            r2 = dx * dx + dy * dy + dz * dz
            if r2 <= 1e-30:
                continue
            r = math.sqrt(r2)
            cos_l = (dx * light_normal[0] + dy * light_normal[1] + dz * light_normal[2]) / r
            if cos_l <= 0.0:
                continue
            cos_r = (-dz) / r
            if cos_r <= 0.0:
                continue
            acc += (cos_l * cos_r / r2) * lw
        total += rw * acc
    return total / total_weight / (float(light_w) * float(light_h))


def kernel_average(light_pos, light_rot, light_w, light_h, view_width,
                   n_view=24, n_light=32, receiver_z=0.0):
    """Average Lambert kernel cos_l*cos_r/r^2 over a square orthographic view."""
    key_pos = tuple(round(float(value), 12) for value in light_pos)
    key_rot = tuple(round(float(value), 12) for value in light_rot)
    return _kernel_average_cached(
        key_pos, key_rot, round(float(light_w), 12), round(float(light_h), 12),
        round(float(view_width), 12), int(n_view), int(n_light),
        round(float(receiver_z), 12))


def kernel_integral(light_pos, light_rot, light_w, light_h, view_width,
                    n_view=24, n_light=32, receiver_z=0.0):
    """Integral of the Lambert kernel over the rectangle (no area division)."""
    return kernel_average(light_pos, light_rot, light_w, light_h, view_width,
                          n_view=n_view, n_light=n_light, receiver_z=receiver_z) * (
        float(light_w) * float(light_h))


def derive_lab_normalized_ratio(g_renderman, g_arnold,
                                lab_position=(-2.8, 2.8, 3.5),
                                lab_rotation=(-31.99281700018172, -38.65980825409009, 0.0),
                                lab_view_width=1.6,
                                n_view=24, n_light=32):
    """Derive C_R/C_A from measured 1x1 lab luma values and numeric kernels.

    RenderMan unit transform scale (physical 1x1) maps to Arnold unit
    transform scale (physical 2x2); dividing observed Y/J by each average
    kernel yields the normalized absolute constants C_R and C_A.
    """
    g_renderman = float(g_renderman)
    g_arnold = float(g_arnold)
    rm_unit = kernel_average(lab_position, lab_rotation, 1.0, 1.0,
                             lab_view_width, n_view=n_view, n_light=n_light)
    arn_unit = kernel_average(lab_position, lab_rotation, 2.0, 2.0,
                              lab_view_width, n_view=n_view, n_light=n_light)
    c_r = g_renderman / rm_unit
    c_a = g_arnold / arn_unit
    kernel_ratio = rm_unit / arn_unit
    legacy_k = g_renderman / g_arnold
    return {
        "rm_avg_kernel_unit1": rm_unit,
        "arn_avg_kernel_unit2": arn_unit,
        "C_R_abs_per_J": c_r,
        "C_A_abs_per_J": c_a,
        "C_R_over_C_A": c_r / c_a,
        "kernel_ratio_rm_same_scale_over_arn_physical": kernel_ratio,
        "historical_same_scale_k": legacy_k,
        "decomposition_residual_pct": (
            (kernel_ratio * (c_r / c_a)) / legacy_k - 1.0) * 100.0,
        "quadrature": {"n_view": int(n_view), "n_light": int(n_light)},
        "formula": (
            "C_R = g_R / K_avg(RenderMan 1x1 physical); "
            "C_A = g_A / K_avg(Arnold 2x2 physical); "
            "k_legacy = g_R/g_A = (C_R/C_A) * K_avg(1x1)/K_avg(2x2)"),
    }


def size_multiplier_from_mapping(size_mapping):
    """Return (x, y, z) scale multiplier tuple from a renderer size_mapping."""
    if not isinstance(size_mapping, dict):
        raise ValueError("size_mapping must be an object")
    mult = size_mapping.get("scale_multiplier")
    if not isinstance(mult, dict):
        raise ValueError("size_mapping.scale_multiplier must be an object")
    values = []
    for axis in ("x", "y", "z"):
        value = mult.get(axis)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("size_mapping.scale_multiplier.%s must be numeric" % axis)
        value = float(value)
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("size_mapping.scale_multiplier.%s must be finite and > 0" % axis)
        values.append(value)
    return tuple(values)


def apply_size_mapping(scale, size_mapping):
    """Apply the reference-to-target transform scale mapping to an xyz scale."""
    if not isinstance(scale, (list, tuple)) or len(scale) != 3:
        raise ValueError("light scale must have three components")
    mx, my, mz = size_multiplier_from_mapping(size_mapping)
    return [float(scale[0]) * mx, float(scale[1]) * my, float(scale[2]) * mz]


def convert_arnold_normalized_light(source_scale, source_intensity, source_exposure,
                                    factor, size_mapping):
    """Compute size-aligned PxrRectLight transform scale and exposure.

    The source is a historical Arnold normalized area light; ``factor`` is the
    measured/validated normalized constant C_R/C_A.  Returns the applied scale,
    reference/physical areas and target exposure (intensity 1).
    """
    intensity = float(source_intensity)
    if not math.isfinite(intensity) or intensity <= 0.0:
        raise ValueError("source intensity must be finite and > 0")
    if not math.isfinite(float(source_exposure)):
        raise ValueError("source exposure must be finite")
    if not math.isfinite(float(factor)) or float(factor) <= 0.0:
        raise ValueError("conversion factor must be finite and > 0")
    applied_scale = apply_size_mapping(source_scale, size_mapping)
    reference_area = float(source_scale[0]) * float(source_scale[1])
    physical_area = applied_scale[0] * applied_scale[1]
    effective = intensity * (2.0 ** float(source_exposure))
    exposure_renderman = math.log2(effective / float(factor))
    return {
        "reference_scale": [float(value) for value in source_scale],
        "applied_scale": applied_scale,
        "reference_area_cm2": reference_area,
        "physical_area_cm2": physical_area,
        "source_exposure": float(source_exposure),
        "source_intensity": intensity,
        "exposure_renderman": exposure_renderman,
    }
