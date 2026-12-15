"""Resize the source illustration to AstrBot's 512x512 plugin icon size."""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "resources" / "alice-logo-source.png"
TARGET = ROOT / "logo.png"
SIZE = (512, 512)


def main() -> None:
    with Image.open(SOURCE) as image:
        if image.width != image.height:
            raise ValueError(f"Logo source must be square: {image.size}")
        image.convert("RGBA").resize(SIZE, Image.Resampling.LANCZOS).save(
            TARGET, "PNG", optimize=True
        )
    print(f"logo written: {TARGET}")


if __name__ == "__main__":
    main()
