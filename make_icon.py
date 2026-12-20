"""Генерирует фирменную иконку NightTG (night_tg.ico и night_tg_logo.png)."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

OUT_DIR = Path(__file__).resolve().parent


def build_logo(size: int = 512) -> Image.Image:
    # Supersampled 4x-style canvas for crisp anti-aliased edges
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Diagonal midnight-indigo -> Telegram electric-blue gradient
    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad)
    c1 = (18, 28, 62)      # deep indigo
    c2 = (42, 171, 238)    # Telegram electric blue
    c3 = (139, 92, 246)    # night violet glow
    for y in range(size):
        t = y / (size - 1)
        if t < 0.55:
            k = t / 0.55
            r = int(c1[0] + (c3[0] - c1[0]) * k * 0.55)
            g = int(c1[1] + (c3[1] - c1[1]) * k * 0.55)
            b = int(c1[2] + (c3[2] - c1[2]) * k * 0.75)
        else:
            k = (t - 0.55) / 0.45
            mid_r = int(c1[0] + (c3[0] - c1[0]) * 0.55)
            mid_g = int(c1[1] + (c3[1] - c1[1]) * 0.55)
            mid_b = int(c1[2] + (c3[2] - c1[2]) * 0.75)
            r = int(mid_r + (c2[0] - mid_r) * k)
            g = int(mid_g + (c2[1] - mid_g) * k)
            b = int(mid_b + (c2[2] - mid_b) * k)
        gdraw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    # Rounded squircle mask
    pad = int(size * 0.04)
    radius = int(size * 0.24)
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle((pad, pad, size - pad, size - pad), radius=radius, fill=255)
    base.paste(grad, (0, 0), mask)

    # Subtle glossy inner rim
    rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rdraw = ImageDraw.Draw(rim)
    rdraw.rounded_rectangle(
        (pad + 4, pad + 4, size - pad - 4, size - pad - 4),
        radius=radius - 4,
        outline=(255, 255, 255, 55),
        width=max(2, size // 96),
    )
    base = Image.alpha_composite(base, rim)

    # Soft cyan radial halo behind moon
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gl_draw = ImageDraw.Draw(glow)
    cx, cy = int(size * 0.49), int(size * 0.50)
    for step in range(8, 0, -1):
        rad = int(size * (0.20 + step * 0.025))
        alpha = int(14 - step * 1.3)
        gl_draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(86, 204, 242, max(2, alpha)))
    base = Image.alpha_composite(base, glow)

    # Crescent moon (cutout via temporary alpha layer)
    moon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    m_draw = ImageDraw.Draw(moon)
    outer_r = int(size * 0.24)
    mx, my = int(size * 0.47), int(size * 0.51)
    m_draw.ellipse((mx - outer_r, my - outer_r, mx + outer_r, my + outer_r), fill=(248, 250, 252, 255))
    cut_r = int(size * 0.20)
    kx, ky = int(size * 0.57), int(size * 0.43)
    m_draw.ellipse((kx - cut_r, ky - cut_r, kx + cut_r, ky + cut_r), fill=(0, 0, 0, 0))
    base = Image.alpha_composite(base, moon)

    # Crisp 4-point star sparkle (top-right inside crescent curve)
    star = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(star)

    def draw_spark(scx: float, scy: float, sr: float, color: tuple[int, int, int, int]) -> None:
        inner = sr * 0.28
        pts = [
            (scx, scy - sr),
            (scx + inner, scy - inner),
            (scx + sr, scy),
            (scx + inner, scy + inner),
            (scx, scy + sr),
            (scx - inner, scy + inner),
            (scx - sr, scy),
            (scx - inner, scy - inner),
        ]
        sdraw.polygon(pts, fill=color)

    draw_spark(size * 0.67, size * 0.30, size * 0.085, (125, 211, 252, 255))
    draw_spark(size * 0.74, size * 0.45, size * 0.036, (224, 242, 254, 240))
    base = Image.alpha_composite(base, star)

    return base


def main() -> None:
    logo = build_logo(512)
    png_path = OUT_DIR / "night_tg_logo.png"
    ico_path = OUT_DIR / "night_tg.ico"
    logo.resize((128, 128), Image.Resampling.LANCZOS).save(png_path, format="PNG")
    logo.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Saved {png_path} and {ico_path}")


if __name__ == "__main__":
    main()
