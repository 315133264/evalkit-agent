#!/usr/bin/env python3
"""Reference C2 solution: code-rendered 6s brand motion with Pillow + ffmpeg."""
from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, FPS, SECONDS = 1280, 720, 30, 6
FONT_CJK = "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"
FONT_LATIN = "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def centered(draw: ImageDraw.ImageDraw, text: str, y: int, f: ImageFont.FreeTypeFont, fill) -> None:
    box = draw.textbbox((0, 0), text, font=f)
    x = (W - (box[2] - box[0])) // 2
    draw.text((x, y), text, font=f, fill=fill)


def frame(index: int, total: int) -> Image.Image:
    t = index / FPS
    img = Image.new("RGB", (W, H), "#173D2D")
    draw = ImageDraw.Draw(img)

    # Subtle vertical bands.
    for y in range(H):
        shade = int(12 * (y / H))
        draw.line([(0, y), (W, y)], fill=(23 + shade, 61 + shade, 45 + shade))

    # Moving bean / circle.
    cx = 170 + (W - 340) * (0.5 - 0.5 * math.cos(math.pi * min(t / 4.0, 1.0)))
    cy = 335 + 30 * math.sin(t * math.pi)
    draw.ellipse((cx - 58, cy - 38, cx + 58, cy + 38), fill="#D9B382", outline="#F3E3C7", width=3)
    draw.arc((cx - 34, cy - 28, cx + 34, cy + 28), start=75, end=285, fill="#7A4A2A", width=5)

    # Steam curves.
    for k in range(3):
        phase = t * 1.8 + k * 1.2
        x0 = 250 + k * 46
        points = []
        for step in range(20):
            yy = 240 + step * 7
            xx = x0 + 10 * math.sin(phase + step * 0.5)
            points.append((xx, yy))
        draw.line(points, fill="#9FC6B1", width=3)

    # Title fades in around 1.8-3.2s.
    title_alpha = max(0.0, min(1.0, (t - 1.8) / 1.2))
    if title_alpha > 0:
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        centered(od, "慢岛咖啡", 430, font(FONT_CJK, 96), (241, 229, 205, int(255 * title_alpha)))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(img)

    # Tagline fades in around 3.6-4.8s.
    tag_alpha = max(0.0, min(1.0, (t - 3.6) / 1.2))
    if tag_alpha > 0:
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        centered(od, "给自己十分钟", 555, font(FONT_CJK, 46), (217, 199, 166, int(255 * tag_alpha)))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(img)

    # Small footer mark, always visible.
    draw.text((56, 640), "SLOW ISLAND / CODE MOTION", font=font(FONT_LATIN, 18), fill="#7FA18F")
    return img


def main() -> None:
    out = Path(__file__).resolve().parent / "output.mp4"
    with tempfile.TemporaryDirectory(prefix="c2-frames-") as tmp:
        tmp_path = Path(tmp)
        total = FPS * SECONDS
        for i in range(total):
            frame(i, total).save(tmp_path / f"frame-{i:04d}.png", "PNG")
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-framerate", str(FPS),
                "-i", str(tmp_path / "frame-%04d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-an", "-movflags", "+faststart",
                str(out),
            ],
            check=True,
        )
    print(out)


if __name__ == "__main__":
    main()
