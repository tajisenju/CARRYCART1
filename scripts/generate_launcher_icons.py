#!/usr/bin/env python3
"""Create Android launcher resources from the owner-published CarryCart app icon."""
from __future__ import annotations

import io
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

DENSITIES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: generate_launcher_icons.py https://your-carrycart-domain")
    site = sys.argv[1].rstrip("/")
    parsed = urllib.parse.urlsplit(site)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        raise SystemExit("The CarryCart website must be an HTTPS origin.")
    url = site + "/app-icon/512.png"
    last_error = None
    for attempt in range(12):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "CarryCart-Android-Builder/1"}), timeout=25) as response:
                raw = response.read(5_000_001)
            if len(raw) > 5_000_000:
                raise ValueError("Owner icon exceeds 5 MB.")
            with Image.open(io.BytesIO(raw)) as source:
                source.verify()
            with Image.open(io.BytesIO(raw)) as source:
                artwork = source.convert("RGBA")
            break
        except (OSError, ValueError) as error:
            last_error = error
            if attempt == 11:
                raise SystemExit(f"Could not download published Owner Studio icon: {last_error}")
            time.sleep(6)
    res = Path(__file__).resolve().parents[1] / "android-wrapper" / "app" / "src" / "main" / "res"
    for density, size in DENSITIES.items():
        folder = res / f"mipmap-{density}"
        folder.mkdir(parents=True, exist_ok=True)
        square = ImageOps.fit(artwork, (size, size), method=Image.Resampling.LANCZOS)
        square.save(folder / "ic_launcher.png", format="PNG")
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        round_icon = square.copy()
        round_icon.putalpha(mask)
        round_icon.save(folder / "ic_launcher_round.png", format="PNG")
    manifest = res.parent / "AndroidManifest.xml"
    text = manifest.read_text(encoding="utf-8")
    text = text.replace('android:icon="@drawable/carrycart_default_icon"', 'android:icon="@mipmap/ic_launcher"')
    text = text.replace('android:roundIcon="@drawable/carrycart_default_icon"', 'android:roundIcon="@mipmap/ic_launcher_round"')
    manifest.write_text(text, encoding="utf-8")
    print(f"Generated Android launcher icons from {url}")


if __name__ == "__main__":
    main()
