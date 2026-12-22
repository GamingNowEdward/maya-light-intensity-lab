"""Offline fitting and validation helpers for light-intensity measurements."""

from __future__ import annotations

import json
import math


def mean(values):
    values = list(values)
    return sum(values) / float(len(values))


def solve_linear(matrix, rhs):
    """Solve a small dense linear system with partial pivoting (float64)."""
    n = len(rhs)
    a = [list(map(float, matrix[i])) + [float(rhs[i])] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-18:
            raise ValueError("singular normal equations")
        a[col], a[pivot] = a[pivot], a[col]
        pv = a[col][col]
        for j in range(col, n + 1):
            a[col][j] /= pv
        for r in range(n):
            if r == col:
                continue
            factor = a[r][col]
            if factor:
                for j in range(col, n + 1):
                    a[r][j] -= factor * a[col][j]
    return [a[i][n] for i in range(n)]


def invert_matrix(matrix):
    n = len(matrix)
    a = [list(map(float, matrix[i])) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-18:
            raise ValueError("singular matrix")
        a[col], a[pivot] = a[pivot], a[col]
        pv = a[col][col]
        for j in range(2 * n):
            a[col][j] /= pv
        for r in range(n):
            if r == col:
                continue
            factor = a[r][col]
            if factor:
                for j in range(2 * n):
                    a[r][j] -= factor * a[col][j]
    return [row[n:] for row in a]


def ols(rows, target):
    """Ordinary least squares. rows: list of feature lists, target: list of y.

    Returns coefficients, standard errors, residuals, rms residual.
    """
    n = len(target)
    p = len(rows[0])
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for x, y in zip(rows, target):
        for i in range(p):
            xty[i] += x[i] * y
            for j in range(p):
                xtx[i][j] += x[i] * x[j]
    beta = solve_linear(xtx, xty)
    residuals = [y - sum(b * v for b, v in zip(beta, x)) for x, y in zip(rows, target)]
    rss = sum(r * r for r in residuals)
    dof = n - p
    sigma2 = rss / dof if dof > 0 else 0.0
    inv = invert_matrix(xtx)
    stderr = [math.sqrt(max(0.0, sigma2 * inv[i][i])) for i in range(p)]
    return {
        "coefficients": beta,
        "stderr": stderr,
        "residuals": residuals,
        "rms_residual": math.sqrt(rss / n) if n else 0.0,
        "dof": dof,
        "rss": rss,
    }


def is_two_param(renderer):
    return renderer in ("arnold", "redshift")


def native_effective(case):
    intensity = float(case["intensity"])
    if case["renderer"] in ("arnold", "redshift"):
        return intensity * (2.0 ** float(case.get("exposure", 0.0)))
    return intensity


def fit_through_origin(records):
    """Fit Y = g * J for records (each needs intensity/exposure/renderer + stats)."""
    js = [native_effective(r) for r in records]
    ys = [float(r["stats"]["full"]["mean_luma"]) for r in records]
    g = sum(j * y for j, y in zip(js, ys)) / sum(j * j for j in js)
    rel = [(g * j - y) / y for j, y in zip(js, ys)]
    abs_rel = [abs(v) for v in rel]
    return {
        "g": g,
        "n": len(records),
        "max_abs_rel_error": max(abs_rel),
        "mean_abs_rel_error": mean(abs_rel),
        "rms_rel_error": math.sqrt(mean([v * v for v in rel])),
        "residuals_rel": rel,
        "native_effective": js,
        "measured_mean_luma": ys,
    }


def fit_free_law(records):
    """Log-linear law check.

    Arnold/Redshift: ln Y = c0 + a ln(intensity) + b * exposure
    V-Ray:           ln Y = c0 + a ln(intensity)          (b = ln 2 by convention)
    """
    renderer = records[0]["renderer"]
    rows, target = [], []
    for rec in records:
        log_y = math.log(float(rec["stats"]["full"]["mean_luma"]))
        log_i = math.log(float(rec["intensity"]))
        if is_two_param(renderer):
            rows.append([1.0, log_i, float(rec.get("exposure", 0.0))])
        else:
            rows.append([1.0, log_i])
        target.append(log_y)
    result = ols(rows, target)
    beta = result["coefficients"]
    rel_resid = [math.exp(r) - 1.0 for r in result["residuals"]]
    out = {
        "renderer": renderer,
        "n": len(records),
        "c0": beta[0],
        "intensity_exponent": beta[1],
        "intensity_exponent_stderr": result["stderr"][1],
        "rms_ln_residual": result["rms_residual"],
        "max_abs_rel_residual": max(abs(v) for v in rel_resid),
        "mean_abs_rel_residual": mean([abs(v) for v in rel_resid]),
        "residuals_rel": rel_resid,
    }
    if is_two_param(renderer):
        out["exposure_coefficient"] = beta[2]
        out["exposure_coefficient_stderr"] = result["stderr"][2]
        out["implied_exposure_base"] = math.exp(beta[2])
        out["expected_exposure_coefficient_ln2"] = math.log(2.0)
    return out


def pick_role(records, role):
    return [r for r in records if r.get("role") == role]


def group_by_renderer(records):
    groups = {}
    for rec in records:
        groups.setdefault(rec["renderer"], []).append(rec)
    return groups


def calibration_report(records):
    """Fit per-renderer law + cross constants from calibration records."""
    cal = [r for r in records if r.get("role") == "calibration" and float(r.get("light_scale", 1.0)) == 1.0]
    groups = group_by_renderer(cal)
    out = {"per_renderer": {}, "constants": {}}
    g = {}
    for renderer in ("arnold", "redshift", "vray"):
        recs = groups.get(renderer, [])
        if len(recs) < 3:
            raise ValueError("not enough calibration records for %s" % renderer)
        free = fit_free_law(recs)
        origin = fit_through_origin(recs)
        out["per_renderer"][renderer] = {"free_law": free, "through_origin": origin}
        g[renderer] = origin["g"]
    g_a, g_r, g_v = g["arnold"], g["redshift"], g["vray"]
    out["constants"] = {
        "g_arnold": g_a, "g_redshift": g_r, "g_vray": g_v,
        "arnold_per_redshift": g_r / g_a,
        "arnold_per_vray": g_v / g_a,
        "redshift_per_vray": g_v / g_r,
        "redshift_per_arnold": g_a / g_r,
        "vray_per_arnold": g_a / g_v,
        "vray_per_redshift": g_r / g_v,
    }
    return out
