#!/usr/bin/env python3
"""Build the app icon masters from seal-color-1024.png (unaltered seal on a sand plate).

Usage: make_icon_master.py <out_dir>   (needs Pillow + numpy; dev-time tool, not part of the build)
Writes icon-mac-1024.png (macOS grid: 824 px plate, soft shadow) and icon-win-1024.png (960 px plate, seal 80 %, no shadow).
Plate = squircle (superellipse n=5, close to the Apple icon shape), colour sand #F4F1EA (CD palette, manual p. 10).
The seal is only scaled (76 % of the plate width on macOS, 80 % in the Windows variant), never recoloured or cropped.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
SAND = (244, 241, 234)
N = 5.0
SEAL_RATIO = 0.76


def plate_mask(size: int, plate: int, ss: int = 4) -> Image.Image:
    big = size * ss
    r = plate * ss / 2
    ys, xs = np.mgrid[0:big, 0:big]
    x = (xs + 0.5 - big / 2) / r
    y = (ys + 0.5 - big / 2) / r
    m = (np.abs(x) ** N + np.abs(y) ** N <= 1.0).astype(np.uint8) * 255
    return Image.fromarray(m, "L").resize((size, size), Image.LANCZOS)


def build(plate: int, shadow: bool, ratio: float = SEAL_RATIO) -> Image.Image:
    size = 1024
    mask = plate_mask(size, plate)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("L", (size, size), 0)
        sh.paste(mask, (0, 10))
        sh = sh.filter(ImageFilter.GaussianBlur(14)).point(lambda v: int(v * 0.28))
        canvas.paste(Image.new("RGBA", (size, size), (0, 0, 0, 255)), (0, 0), sh)
    plate_img = Image.new("RGBA", (size, size), SAND + (255,))
    plate_img.putalpha(mask)
    canvas.alpha_composite(plate_img)
    seal = Image.open(HERE / "seal-color-1024.png").convert("RGBA")
    seal = seal.crop(seal.getchannel("A").getbbox())
    d = round(plate * ratio)
    seal = seal.resize((d, round(d * seal.height / seal.width)), Image.LANCZOS)
    canvas.alpha_composite(seal, ((size - seal.width) // 2, (size - seal.height) // 2))
    return canvas


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    build(824, True).save(out / "icon-mac-1024.png")
    build(960, False, 0.80).save(out / "icon-win-1024.png")
