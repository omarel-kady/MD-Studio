"""Generate the MD Studio application icon (assets/mdstudio.ico).

Run once to refresh the icon: python make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent
ASSETS = BASE / "assets"
ASSETS.mkdir(exist_ok=True)

BLUE = (37, 99, 235)
BLUE_DARK = (29, 78, 216)
GREY = (148, 163, 184)
WHITE = (255, 255, 255)


def draw_icon(size: int, running: bool = True) -> Image.Image:
    scale = 8
    canvas = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    radius = int(size * scale * 0.22)
    fill = BLUE if running else GREY
    draw.rounded_rectangle(
        [(0, 0), (size * scale - 1, size * scale - 1)], radius=radius, fill=fill
    )
    # a subtle band at the bottom for depth
    draw.rounded_rectangle(
        [(0, int(size * scale * 0.72)), (size * scale - 1, size * scale - 1)],
        radius=radius, fill=BLUE_DARK if running else GREY,
    )
    text = "MD"
    font_size = int(size * scale * 0.44)
    font = None
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:\\Windows\\Fonts\\segoeuib.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf",
    ):
        try:
            font = ImageFont.truetype(candidate, font_size)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(
        ((size * scale - tw) / 2 - bbox[0], (size * scale - th) / 2 - bbox[1] - size * scale * 0.06),
        text, font=font, fill=WHITE,
    )
    # down-arrow, the "convert down to markdown" mark
    cx = size * scale / 2
    top = size * scale * 0.70
    draw.line([(cx, top), (cx, top + size * scale * 0.10)], fill=WHITE, width=max(2, size * scale // 22))
    draw.polygon(
        [(cx - size * scale * 0.06, top + size * scale * 0.09),
         (cx + size * scale * 0.06, top + size * scale * 0.09),
         (cx, top + size * scale * 0.17)],
        fill=WHITE,
    )
    return canvas.resize((size, size), Image.LANCZOS)


def main() -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    draw_icon(256, True).save(ASSETS / "mdstudio.ico", format="ICO", sizes=[(s, s) for s in sizes])
    draw_icon(256, False).save(ASSETS / "mdstudio-stopped.ico", format="ICO", sizes=[(s, s) for s in sizes])
    draw_icon(256, True).save(ASSETS / "mdstudio.png")
    draw_icon(256, False).save(ASSETS / "mdstudio-stopped.png")
    print("wrote", ASSETS / "mdstudio.ico")


if __name__ == "__main__":
    main()
