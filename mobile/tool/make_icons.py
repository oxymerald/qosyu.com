"""Builds the app icons from the site logo (app/static/brand/qosyu-symbol.png).

    python3 mobile/tool/make_icons.py          # needs Pillow
    cd mobile && dart run flutter_launcher_icons

Writes mobile/assets (app icon, adaptive foreground, logo for the login screen)
and the PWA icons of the site (app/static/brand/app).
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
LOGO = ROOT / "app/static/brand/qosyu-symbol.png"
ASSETS = ROOT / "mobile/assets"
WEB = ROOT / "app/static/brand/app"
WHITE = (255, 255, 255, 255)
CLEAR = (0, 0, 0, 0)


def logo_on(size: int, share: float, background) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), background)
    logo = Image.open(LOGO).convert("RGBA")
    logo = logo.crop(logo.getbbox())
    side = round(size * share)
    logo.thumbnail((side, side), Image.LANCZOS)
    canvas.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
    return canvas


def save(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)


def main() -> None:
    save(logo_on(1024, 0.78, WHITE), ASSETS / "icon/icon.png")
    # Adaptive icons are cropped to the launcher's shape: keep the logo in the inner ~60%.
    save(logo_on(1024, 0.56, CLEAR), ASSETS / "icon/foreground.png")
    save(logo_on(512, 1.0, CLEAR), ASSETS / "brand/logo.png")
    save(logo_on(192, 0.8, WHITE), WEB / "icon-192.png")
    save(logo_on(512, 0.8, WHITE), WEB / "icon-512.png")
    save(logo_on(512, 0.6, WHITE), WEB / "icon-maskable-512.png")


if __name__ == "__main__":
    main()
