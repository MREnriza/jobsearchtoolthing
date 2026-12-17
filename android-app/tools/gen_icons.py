"""Generate PWA/Capacitor icons into www/icons/ from the desktop .ico.

Writes icon-512.png, icon-192.png, icon-maskable-512.png (80% safe-zone
padding) and apple-touch-icon.png (180px). Requires Pillow
(`py -m pip install pillow`). Run from android-app/:
    py tools/gen_icons.py
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "android-app" / "www" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

src = Image.open(ROOT / "assets" / "job_tracker_icon.ico").convert("RGBA")
print("source:", src.size)


def pad(img: Image.Image, size: int, bg=(255, 255, 255, 255)) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), bg)
    inner = size * 4 // 5  # 80% for maskable safe zone
    resized = img.resize((inner, inner), Image.LANCZOS)
    canvas.paste(resized, ((size - inner) // 2, (size - inner) // 2), resized)
    return canvas


for name, size in [("icon-512.png", 512), ("icon-192.png", 192)]:
    src.resize((size, size), Image.LANCZOS).save(OUT / name)
    print("wrote", name)
pad(src, 512).save(OUT / "icon-maskable-512.png")
print("wrote icon-maskable-512.png")
src.resize((180, 180), Image.LANCZOS).save(OUT / "apple-touch-icon.png")
print("wrote apple-touch-icon.png")
