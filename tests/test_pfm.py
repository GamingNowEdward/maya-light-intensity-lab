import array
import math
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab.pfm import PfmError, image_stats, patch_grid_means, read_pfm  # noqa: E402


def write_pfm(path, width, height, pixels):
    """pixels: flat R,G,B float list, row-major top-to-bottom."""
    header = ("PF\n%d %d\n-1.0\n" % (width, height)).encode("ascii")
    data = array.array("f", pixels)
    with open(path, "wb") as handle:
        handle.write(header)
        handle.write(data.tobytes())


class PfmTests(unittest.TestCase):
    def test_constant_image_stats(self):
        width, height = 30, 20
        pixels = [0.2] * (width * height * 3)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "flat.pfm")
            write_pfm(path, width, height, pixels)
            w, h, rgb = read_pfm(path)
            self.assertEqual((w, h), (width, height))
            stats = image_stats(w, h, rgb, grid=5)
        for channel in stats["full"]["mean_rgb"]:
            self.assertAlmostEqual(channel, 0.2, places=6)
        self.assertAlmostEqual(stats["full"]["mean_luma"], 0.2, places=7)
        self.assertAlmostEqual(stats["center"]["mean_luma"], 0.2, places=7)
        self.assertAlmostEqual(stats["patch_grid"]["cell_mean_luma"], 0.2, places=7)
        self.assertLess(stats["patch_grid"]["cell_rel_std"], 1e-7)

    def test_patch_grid_means_gradient(self):
        width, height = 10, 10
        pixels = []
        for y in range(height):
            for x in range(width):
                v = float(x) / 9.0
                pixels.extend([v, v, v])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "grad.pfm")
            write_pfm(path, width, height, pixels)
            w, h, rgb = read_pfm(path)
            cells = patch_grid_means(w, h, rgb, grid=2)
        # Left column mean = mean of x=0..4 => 2/9; right = mean x=5..9 => 7/9
        self.assertAlmostEqual(cells[0], 2.0 / 9.0, places=5)
        self.assertAlmostEqual(cells[1], 7.0 / 9.0, places=5)
        self.assertAlmostEqual(cells[2], 2.0 / 9.0, places=5)

    def test_rejects_bad_header_and_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.pfm")
            with open(path, "wb") as handle:
                handle.write(b"P6\n1 1\n255\n")
            with self.assertRaises(PfmError):
                read_pfm(path)
            write_pfm(path, 2, 2, [0.1] * 3)
            with self.assertRaises(PfmError):
                read_pfm(path)

    def test_rejects_nonfinite_pixels(self):
        width, height = 4, 4
        pixels = [0.5] * (width * height * 3)
        pixels[0] = float("nan")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nan.pfm")
            write_pfm(path, width, height, pixels)
            w, h, rgb = read_pfm(path)
            with self.assertRaises(PfmError):
                image_stats(w, h, rgb, grid=2)


if __name__ == "__main__":
    unittest.main()
