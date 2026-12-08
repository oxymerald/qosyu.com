"""Builds every app icon from the site logo. Run after changing the logo:

    python3 android/tools/make_icons.py

Needs Pillow (pip install pillow). Writes the Android launcher icons and splash
into android/app/src/main/res and the PWA icons into app/static/brand/app.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
LOGO = ROOT / "app/static/brand/qosyu-symbol.png"
RES = ROOT / "android/app/src/main/res"
WEB = ROOT / "app/static/brand/app"
BACKGROUND = (255, 255, 255, 255)  # keep in sync with backgroundColor in android/app/build.gradle

# Android density buckets: legacy icon is 48dp, adaptive foreground is 108dp.
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def logo_on(size: int, logo_share: float, background=BACKGROUND) -> Image.Image:
    """The logo centred on a square canvas, taking ``logo_share`` of its side."""
    canvas = Image.new("RGBA", (size, size), background)
    logo = Image.open(LOGO).convert("RGBA")
    logo = logo.crop(logo.getbbox())
    side = round(size * logo_share)
    logo.thumbnail((side, side), Image.LANCZOS)
    canvas.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
    return canvas


def save(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)


def main() -> None:
    for name, scale in DENSITIES.items():
        folder = RES / f"mipmap-{name}"
        save(logo_on(round(48 * scale), 0.78), folder / "ic_launcher.png")
        # Adaptive icons are cropped to a circle/squircle: the safe zone is the inner 66dp of 108dp.
        save(logo_on(round(108 * scale), 0.56, (0, 0, 0, 0)), folder / "ic_launcher_foreground.png")
    save(logo_on(512, 0.9, (0, 0, 0, 0)), RES / "drawable/splash.png")
    save(logo_on(192, 0.8), WEB / "icon-192.png")
    save(logo_on(512, 0.8), WEB / "icon-512.png")
    save(logo_on(512, 0.6), WEB / "icon-maskable-512.png")


if __name__ == "__main__":
    main()
