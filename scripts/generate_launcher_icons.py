#!/usr/bin/env python3
"""Generate Android launcher icons from the bundled, cleaned RPF EATS artwork.

The Android APK icon must be compiled into the APK; changing Owner Studio
branding alone cannot update an icon already installed on a phone.
"""
from pathlib import Path
from PIL import Image, ImageOps

DENSITIES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}


def main() -> None:
    base = Path(__file__).resolve().parents[1]
    source = base / "android-wrapper/app/src/main/assets/rpf_eats_launcher.png"
    res = base / "android-wrapper/app/src/main/res"
    with Image.open(source) as original:
        artwork = original.convert("RGBA")
        for density, size in DENSITIES.items():
            folder = res / f"mipmap-{density}"
            folder.mkdir(parents=True, exist_ok=True)
            icon = ImageOps.fit(artwork, (size, size), method=Image.Resampling.LANCZOS)
            icon.save(folder / "ic_launcher.png")
            icon.save(folder / "ic_launcher_round.png")
    manifest = res.parent / "AndroidManifest.xml"
    contents = manifest.read_text(encoding="utf-8")
    contents = contents.replace('android:icon="@drawable/carrycart_default_icon"', 'android:icon="@mipmap/ic_launcher"')
    contents = contents.replace('android:roundIcon="@drawable/carrycart_default_icon"', 'android:roundIcon="@mipmap/ic_launcher_round"')
    manifest.write_text(contents, encoding="utf-8")
    print("Generated RPF EATS Android launcher icon from bundled black-and-gold artwork.")


if __name__ == "__main__":
    main()
