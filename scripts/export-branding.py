"""Deterministic format/size exports of the approved generated master artwork.

Requires ImageMagick 7. Optional argument exports native packaging assets too.
No image generation API or credentials are needed to reproduce these exports.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "camera_control/static"
MASTER = ROOT / "ui/branding/aperture-master.png"


def png(size, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "magick", str(MASTER), "-resize", f"{size}x{size}",
        "-colorspace", "sRGB", "-strip", f"PNG24:{destination}",
    ], check=True)


for size in (16, 32, 48, 120, 144, 150, 152, 167, 180, 192, 256, 310, 512):
    png(size, STATIC / f"aperture-{size}.png")
# The master is opaque; its mark fits inside the central 80% circular safe zone.
shutil.copyfile(STATIC / "aperture-512.png", STATIC / "aperture-maskable-512.png")
subprocess.run([
    "magick", str(MASTER), "-define", "icon:auto-resize=256,48,32,16",
    str(STATIC / "favicon.ico"),
], check=True)
subprocess.run([
    "magick", str(ROOT / "ui/branding/share-master.png"), "-resize", "1200x630!",
    "-colorspace", "sRGB", "-strip", "-quality", "88",
    str(STATIC / "camera-control-share.jpg"),
], check=True)

if len(sys.argv) > 1:
    bundle = Path(sys.argv[1]).resolve()
    for folder in ("web", "masters", "android", "windows", "macos"):
        (bundle / folder).mkdir(parents=True, exist_ok=True)
    for p in STATIC.iterdir():
        if p.name.startswith("aperture-") or p.name in {
            "favicon.ico", "camera-control-share.jpg", "manifest.webmanifest", "browserconfig.xml"
        }:
            shutil.copyfile(p, bundle / "web" / p.name)
    for p in (ROOT / "ui/branding").iterdir():
        shutil.copyfile(p, bundle / "masters" / p.name)
    for density, size in [("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)]:
        png(size, bundle / "android" / f"mipmap-{density}" / "ic_launcher.png")
    png(512, bundle / "android" / "play-store-512.png")
    shutil.copyfile(STATIC / "favicon.ico", bundle / "windows" / "Camera Control.ico")
    # Complete conventional iPhone/iPad icon catalog for future native wrappers.
    catalog = bundle / "apple" / "AppIcon.appiconset"
    images = []
    for idiom, sizes, scales in [
        ("iphone", (20, 29, 40, 60), (2, 3)),
        ("ipad", (20, 29, 40, 76), (1, 2)),
        ("ipad", (83.5,), (2,)),
        ("ios-marketing", (1024,), (1,)),
    ]:
        for size in sizes:
            for scale in scales:
                filename = f"{idiom}-{size}@{scale}x.png"
                png(round(size * scale), catalog / filename)
                images.append(dict(idiom=idiom, size=f"{size}x{size}", scale=f"{scale}x", filename=filename))
    (catalog / "Contents.json").write_text(json.dumps({"images": images, "info": {"version": 1, "author": "Camera Control"}}, indent=2) + "\n")
    iconset = bundle / "macos" / "Camera Control.iconset"
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            png(size * scale, iconset / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png")
    if shutil.which("iconutil"):
        subprocess.run(["iconutil", "-c", "icns", str(iconset)], check=True)
