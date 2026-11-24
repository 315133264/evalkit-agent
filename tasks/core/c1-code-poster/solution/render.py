#!/usr/bin/env python3
"""Reference C1 solution: draw a 4:5 coffee poster with Pillow only."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 1500
FONT_CJK = "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"
FONT_LATIN = "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def main() -> None:
    img = Image.new("RGB", (W, H), "#F3E7D3")
    draw = ImageDraw.Draw(img)

    # Warm background bands.
    for y in range(H):
        t = y / H
        color = (
            int(243 - 18 * t),
            int(231 - 22 * t),
            int(211 - 18 * t),
        )
        draw.line([(0, y), (W, y)], fill=color)

    # Backdrop circle.
    draw.ellipse((140, 250, 1060, 1170), fill="#E7D3B6")
    draw.ellipse((190, 300, 1010, 1120), outline="#C9AE8B", width=3)

    title_font = font(FONT_CJK, 112)
    sub_font = font(FONT_CJK, 52)
    small_font = font(FONT_CJK, 30)

    def centered(text: str, y: int, f: ImageFont.FreeTypeFont, fill: str) -> None:
        box = draw.textbbox((0, 0), text, font=f)
        x = (W - (box[2] - box[0])) // 2
        draw.text((x, y), text, font=f, fill=fill)

    centered("慢岛咖啡", 92, title_font, "#213A2E")
    centered("给自己十分钟", 230, sub_font, "#5B4634")

    # Green coffee package, right rear.
    draw.rounded_rectangle((700, 610, 1010, 1110), radius=26, fill="#1F4A38", outline="#163529", width=4)
    draw.rectangle((700, 730, 1010, 790), fill="#173D2D")
    draw.text((742, 760), "SLOW ISLAND", font=font(FONT_LATIN, 34), fill="#EADFCB")
    draw.text((742, 830), "COFFEE", font=font(FONT_LATIN, 24), fill="#C7B79D")
    draw.ellipse((790, 930, 930, 1040), fill="#2C5B45", outline="#D7C7A8", width=2)
    draw.text((812, 965), "慢岛", font=small_font, fill="#EFE4CF")

    # White cup, left front.
    draw.ellipse((250, 930, 680, 1110), fill="#FFFFFF", outline="#D8D0C2", width=3)
    draw.rounded_rectangle((300, 790, 630, 1040), radius=34, fill="#FFFFFF", outline="#D8D0C2", width=3)
    draw.ellipse((300, 770, 630, 850), fill="#FFFFFF", outline="#D8D0C2", width=3)
    draw.ellipse((330, 792, 600, 830), fill="#5A3825")
    draw.arc((610, 850, 730, 990), start=270, end=90, fill="#D8D0C2", width=16)

    # Steam.
    for offset in (-40, 0, 40):
        draw.arc((430 + offset, 620, 500 + offset, 780), start=200, end=340, fill="#B9A88F", width=4)

    # Three coffee beans in the foreground.
    beans = [(380, 1230), (510, 1260), (640, 1225)]
    for cx, cy in beans:
        draw.ellipse((cx - 46, cy - 30, cx + 46, cy + 30), fill="#4A2B1B", outline="#2E190F", width=2)
        draw.arc((cx - 30, cy - 22, cx + 30, cy + 22), start=80, end=280, fill="#8A5A3B", width=4)

    draw.text((70, 1400), "CODE-DRAWN / NO GENERATION MODEL", font=font(FONT_LATIN, 20), fill="#7A6753")

    out = Path(__file__).resolve().parent / "output.png"
    img.save(out, "PNG")
    print(out)


if __name__ == "__main__":
    main()
