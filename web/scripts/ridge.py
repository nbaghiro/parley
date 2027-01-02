"""Generates src/screens/marketing/ridge.webp, the landscape behind the product demo:

    python3 -m venv /tmp/ridge && /tmp/ridge/bin/pip install numpy pillow
    /tmp/ridge/bin/python scripts/ridge.py ridge.jpg 21
    cwebp -q 76 -resize 2400 0 ridge.jpg -o src/screens/marketing/ridge.webp

The video rows use variations: arguments are output, seed, streak count and tone (mist, dawn,
frost, dusk or gold), e.g. scripts/ridge.py dawn.jpg 5 140 dawn, then cwebp -q 72 -resize 1600 0.

An original landscape for the site's bands: misty mountain ridges with golden light
on the crests, dark forest, fog, and horizontal pixel-stretch streaks. Deterministic (seeded)."""

import sys

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageFilter

Array = NDArray[np.float32]

W, H = 2560, 1600
rng = np.random.default_rng(int(sys.argv[2]) if len(sys.argv) > 2 else 7)
yy = np.arange(H)[:, None].astype(np.float32)
xx = np.arange(W)[None, :].astype(np.float32)


def mix(a: Array, b: Array, t: Array | float) -> Array:
    t = np.clip(t, 0, 1)[..., None]
    return a * (1 - t) + b * t


def fractal(n: int, octaves: int, rough: float, seed_scale: float = 1.0) -> Array:
    out = np.zeros(n, np.float32)
    amp, freq = 1.0, 2
    for _ in range(octaves):
        pts = rng.normal(0, 1, freq + 2).astype(np.float32)
        x = np.linspace(0, freq, n)
        i = np.floor(x).astype(int)
        f = x - i
        f = f * f * (3 - 2 * f)
        out += amp * (pts[i] * (1 - f) + pts[i + 1] * f)
        amp *= rough
        freq *= 2
    return out / np.abs(out).max() * seed_scale


def col(*c: float) -> Array:
    return np.array(c, np.float32)


# Tones: sky top and horizon, then a gain and lift over the whole image. "mist" is the original.
TONES = {
    "mist": ((140, 156, 172), (192, 199, 203), (1.0, 1.0, 1.0), (0, 0, 0)),
    "dawn": ((156, 158, 178), (214, 200, 194), (1.02, 0.99, 0.98), (6, 2, 0)),
    "frost": ((176, 190, 202), (222, 228, 232), (0.98, 1.02, 1.06), (22, 26, 30)),
    "dusk": ((96, 110, 134), (176, 164, 160), (0.92, 0.94, 1.02), (-6, -4, 4)),
    "gold": ((152, 162, 170), (216, 206, 184), (1.03, 1.0, 0.95), (4, 2, -2)),
}
TONE = TONES[sys.argv[4] if len(sys.argv) > 4 else "mist"]

img = np.zeros((H, W, 3), np.float32)
# Sky: lighter toward the horizon
img[:] = mix(col(*TONE[0]), col(*TONE[1]), yy / (H * 0.3))


def layer(
    base: float,
    amp: float,
    octaves: int,
    rough: float,
    body: Array,
    crest: Array,
    gold: Array,
    gold_amt: float,
    trees: float,
    tree_dark: Array,
    spikes: float = 0.0,
    ridged: bool = False,
) -> Array:
    global img
    n = fractal(W, octaves, rough, 1.0)
    if ridged:
        # Sharp peaks: fold the noise so crests come to points.
        n = 1 - 2 * np.abs(n)
        n = n + 0.35 * fractal(W, octaves + 1, rough, 1.0)
    top = base * H - n * amp * H
    if spikes:
        # Tree tops along the ridge: a jagged sawtooth of small peaks.
        k = rng.integers(10, 22, W)
        saw = np.abs(((np.arange(W) / k) % 1.0) - 0.5) * 2
        top = top - spikes * H * saw * rng.uniform(0.4, 1.0, W)
    slope = np.gradient(top)
    depth = (yy - top[None, :]) / H  # 0 at the crest, growing downward
    inside = depth > 0
    # Body colour darkens a little with depth; crests lighter.
    c = mix(crest, body, depth / 0.08)
    # Golden light on faces turned to the light (left-facing slopes), near crests, in patches.
    patch = (fractal(W, 4, 0.5, 1.0) + 1) / 2
    lit = (
        np.clip(-slope * 0.9, 0, 1)[None, :]
        * np.clip(1 - depth / 0.07, 0, 1)
        * (patch[None, :] ** 2)
        * gold_amt
    )
    c = mix(c, gold, lit)
    # Forest speckle: dark flecks, streaked horizontally.
    noise = rng.random((H, W // 6)).astype(np.float32)
    noise = (
        np.array(
            Image.fromarray((noise * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR),
            np.float32,
        )
        / 255
    )
    fleck = (noise > 1 - trees) * np.clip(depth / 0.02, 0, 1)
    c = mix(c, tree_dark, fleck * 0.85)
    img = np.where(inside[..., None], c, img)
    return top


FOG_TINT = col(214, 219, 222)


def fog(center: float, spread: float, strength: float, tint: Array = FOG_TINT) -> None:
    global img
    t = np.exp(-(((yy - center * H) / (spread * H)) ** 2)) * strength
    wob = (fractal(W, 5, 0.6, 0.35) + 1)[None, :]
    img = mix(img, tint, t * wob)


# Ridges sit high in the frame, so the crests show above and beside the product window in the band.
layer(
    0.20,
    0.12,
    6,
    0.55,
    col(112, 124, 134),
    col(156, 162, 166),
    col(228, 182, 108),
    1.6,
    0.10,
    col(70, 78, 84),
    ridged=True,
)
fog(0.30, 0.06, 0.5)
layer(
    0.34,
    0.17,
    7,
    0.52,
    col(78, 86, 88),
    col(140, 138, 126),
    col(232, 172, 88),
    2.2,
    0.35,
    col(34, 40, 40),
    ridged=True,
)
fog(0.48, 0.07, 0.6)
layer(
    0.56,
    0.06,
    6,
    0.6,
    col(52, 60, 60),
    col(92, 98, 96),
    col(200, 150, 90),
    0.4,
    0.55,
    col(22, 28, 28),
    spikes=0.02,
)
fog(0.72, 0.07, 0.7, col(188, 196, 200))
layer(
    0.80,
    0.04,
    6,
    0.6,
    col(34, 40, 40),
    col(60, 66, 64),
    col(180, 140, 90),
    0.2,
    0.6,
    col(16, 20, 20),
    spikes=0.035,
)
fog(0.97, 0.06, 0.55, col(170, 178, 182))

# Pixel-stretch streaks: rows smeared sideways from a source column, fading out.
out = img.copy()
for _ in range(int(sys.argv[3]) if len(sys.argv) > 3 else 140):
    y0 = int(rng.uniform(0.10, 0.95) * H)
    h = int(rng.integers(2, 40))
    x0 = int(rng.integers(0, W))
    length = int(rng.integers(120, 900))
    d = 1 if rng.random() < 0.5 else -1
    xs = np.arange(length)
    xi = np.clip(x0 + d * xs, 0, W - 1)
    a = (1 - xs / length) ** 0.7 * rng.uniform(0.6, 1.0)
    for y in range(y0, min(H, y0 + h)):
        src = img[y, x0]
        out[y, xi] = out[y, xi] * (1 - a[:, None]) + src * a[:, None]
img = out

# Soft horizontal blur on everything, then grain.
pil = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
wide = pil.resize((W // 8, H), Image.BILINEAR).resize((W, H), Image.BILINEAR)
img = np.asarray(pil, np.float32) * 0.65 + np.asarray(wide, np.float32) * 0.35
img = img * np.array(TONE[2], np.float32) + np.array(TONE[3], np.float32)
img += rng.normal(0, 4, (H, W, 1))
Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).filter(ImageFilter.SMOOTH).save(
    sys.argv[1], quality=92
)
