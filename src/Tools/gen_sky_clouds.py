#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Generates the soft cloud textures of the Open Sky themes into src/Gui/Stylesheets/.

Usage: python3 gen_sky_clouds.py [OUTPUT_DIR]     (needs numpy and Pillow)

The result is a sparse layer of wide, soft cloud banks, thin near the top and denser towards the
horizon, as transparent 2048x1280 PNG files: sky_clouds_light.png (white) and
sky_clouds_dusk.png (warm lavender). The same fixed seed always gives the same picture.
"""
import os
import sys

import numpy as np
from PIL import Image

W, H = 2048, 1280


def value_noise(rng, cells_x, cells_y):
    grid = rng.random((cells_y + 3, cells_x + 3))
    ys = np.linspace(1, cells_y + 1, H, endpoint=False)
    xs = np.linspace(1, cells_x + 1, W, endpoint=False)
    y0 = np.floor(ys).astype(int)
    x0 = np.floor(xs).astype(int)
    fy = ys - y0
    fx = xs - x0
    fy = fy * fy * (3 - 2 * fy)
    fx = fx * fx * (3 - 2 * fx)
    a = grid[np.ix_(y0, x0)]
    b = grid[np.ix_(y0, x0 + 1)]
    c = grid[np.ix_(y0 + 1, x0)]
    d = grid[np.ix_(y0 + 1, x0 + 1)]
    top = a + (b - a) * fx[None, :]
    bottom = c + (d - c) * fx[None, :]
    return top + (bottom - top) * fy[:, None]


def clouds(seed):
    rng = np.random.default_rng(seed)
    n = np.zeros((H, W))
    amplitude, total = 1.0, 0.0
    for octave, (cx, cy) in enumerate(((3, 8), (6, 17), (12, 36), (24, 70))):
        n += amplitude * value_noise(rng, cx, cy)
        total += amplitude
        amplitude *= 0.5
    n /= total
    y = np.linspace(0.0, 1.0, H)[:, None]
    # sparse at the top, denser towards the horizon
    threshold = 0.52 - 0.10 * y
    t = np.clip((n - threshold) / 0.22, 0.0, 1.0)
    t = t * t * (3 - 2 * t)
    return t * (0.22 + 0.5 * y)


def write(path, alpha, rgb):
    # a few passes of box blur keep the edges soft
    for _ in range(3):
        k = 9
        pad = np.pad(alpha, ((k, k), (k, k)), mode="edge")
        c = np.cumsum(np.cumsum(pad, axis=0), axis=1)
        s = c[2 * k:, 2 * k:] - c[:-2 * k, 2 * k:] - c[2 * k:, :-2 * k] + c[:-2 * k, :-2 * k]
        alpha = s / ((2 * k) ** 2)
    img = np.zeros((H, W, 4), dtype=np.uint8)
    img[..., 0], img[..., 1], img[..., 2] = rgb
    img[..., 3] = np.clip(alpha * 255, 0, 255).astype(np.uint8)
    Image.fromarray(img, "RGBA").save(path, optimize=True)


def main():
    default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Gui", "Stylesheets")
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else default)
    base = clouds(20261219)
    write(os.path.join(out, "sky_clouds_light.png"), base * 0.95, (255, 255, 255))
    write(os.path.join(out, "sky_clouds_dusk.png"), base * 0.55, (255, 226, 214))


if __name__ == "__main__":
    main()
