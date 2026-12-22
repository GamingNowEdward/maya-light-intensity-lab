"""Minimal PFM reader and image patch statistics (stdlib only).

Renderer EXR files are converted to PFM with oiiotool first; PFM stores
little-endian float32 RGB. PFM rows are bottom-up, which does not matter for
full-frame means or a symmetric patch grid.
"""

from __future__ import annotations

import array
import math
import struct
import sys

LUMA_WEIGHTS = (0.2126, 0.7152, 0.0722)


class PfmError(ValueError):
    """Raised for malformed or non-finite PFM input."""


def read_pfm(path):
    with open(path, "rb") as handle:
        header = handle.readline()
        if header.strip() != b"PF":
            raise PfmError("not a color PFM (expected PF header): %s" % path)
        dims = handle.readline().split()
        if len(dims) != 2:
            raise PfmError("malformed PFM dimensions: %s" % path)
        width, height = int(dims[0]), int(dims[1])
        if width <= 0 or height <= 0 or width * height > 16_000_000:
            raise PfmError("unsupported PFM dimensions %dx%d" % (width, height))
        scale_line = handle.readline().strip()
        scale = float(scale_line)
        if scale == 0.0 or not math.isfinite(scale):
            raise PfmError("invalid PFM scale %r" % scale)
        endian = "<" if scale < 0 else ">"
        payload = handle.read()
    expected = width * height * 3 * 4
    if len(payload) != expected:
        raise PfmError("PFM payload size mismatch: expected %d got %d" % (expected, len(payload)))
    data = array.array("f")
    data.frombytes(payload)
    if sys.byteorder != ("little" if endian == "<" else "big"):
        data.byteswap()
    return width, height, data


def _mean(values):
    return sum(values) / float(len(values))


def patch_grid_means(width, height, rgb, grid=5):
    """Mean luminance per cell of a grid x grid partition of the image.

    A symmetric grid is used so bottom-up PFM row order does not affect the
    result. Returns cells in row-major order (top-to-bottom after flipping).
    """
    if grid < 1 or width < grid or height < grid:
        raise PfmError("invalid patch grid %r for %dx%d" % (grid, width, height))
    cells = []
    for row in range(grid):
        y0 = (row * height) // grid
        y1 = ((row + 1) * height) // grid
        for col in range(grid):
            x0 = (col * width) // grid
            x1 = ((col + 1) * width) // grid
            total = 0.0
            count = 0
            for y in range(y0, y1):
                base = y * width * 3
                for x in range(x0, x1):
                    i = base + 3 * x
                    total += (LUMA_WEIGHTS[0] * rgb[i] +
                              LUMA_WEIGHTS[1] * rgb[i + 1] +
                              LUMA_WEIGHTS[2] * rgb[i + 2])
                    count += 1
            cells.append(total / float(count))
    return cells


def image_stats(width, height, rgb, grid=5):
    """Full-frame and patch luminance statistics for one PFM image."""
    n = width * height
    if len(rgb) != n * 3:
        raise PfmError("RGB payload length mismatch")
    sum_r = sum_g = sum_b = sum_y = 0.0
    min_rgb = float("inf")
    max_rgb = float("-inf")
    nonfinite = 0
    # Center third (symmetric, orientation-independent).
    cx0, cx1 = width // 3, width - width // 3
    cy0, cy1 = height // 3, height - height // 3
    sum_r_c = sum_g_c = sum_b_c = sum_y_c = 0.0
    count_c = 0
    for y in range(height):
        base = y * width * 3
        in_y = cy0 <= y < cy1
        for x in range(width):
            i = base + 3 * x
            r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
            if not (math.isfinite(r) and math.isfinite(g) and math.isfinite(b)):
                nonfinite += 1
                continue
            yv = LUMA_WEIGHTS[0] * r + LUMA_WEIGHTS[1] * g + LUMA_WEIGHTS[2] * b
            sum_r += r
            sum_g += g
            sum_b += b
            sum_y += yv
            if r < min_rgb:
                min_rgb = r
            if g < min_rgb:
                min_rgb = g
            if b < min_rgb:
                min_rgb = b
            if r > max_rgb:
                max_rgb = r
            if g > max_rgb:
                max_rgb = g
            if b > max_rgb:
                max_rgb = b
            if in_y and cx0 <= x < cx1:
                sum_r_c += r
                sum_g_c += g
                sum_b_c += b
                sum_y_c += yv
                count_c += 1
    if nonfinite:
        raise PfmError("image contains %d non-finite pixels" % nonfinite)
    if n <= 0 or count_c <= 0:
        raise PfmError("empty image")
    cells = patch_grid_means(width, height, rgb, grid=grid)
    cell_mean = _mean(cells)
    cell_std = math.sqrt(sum((v - cell_mean) ** 2 for v in cells) / len(cells))
    return {
        "width": width,
        "height": height,
        "full": {
            "mean_rgb": [sum_r / n, sum_g / n, sum_b / n],
            "mean_luma": sum_y / n,
            "min_rgb": min_rgb,
            "max_rgb": max_rgb,
        },
        "center": {
            "mean_rgb": [sum_r_c / count_c, sum_g_c / count_c, sum_b_c / count_c],
            "mean_luma": sum_y_c / count_c,
        },
        "patch_grid": {
            "grid": grid,
            "mean_luma_cells": cells,
            "cell_mean_luma": cell_mean,
            "cell_std_luma": cell_std,
            "cell_rel_std": (cell_std / cell_mean) if cell_mean else None,
        },
        "nonfinite_pixels": 0,
    }
