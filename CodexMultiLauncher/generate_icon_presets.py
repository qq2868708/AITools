"""Derive launcher presets from the installed Codex tray artwork.

Build-time only: python generate_icon_presets.py --resources <Codex app/resources>
Requires Pillow; the launcher itself still uses the Python standard library.
"""
import argparse
import shutil
from pathlib import Path

from PIL import Image, ImageDraw


TINTS = {
    "codex-blue": "#2f80ed",
    "codex-green": "#27ae60",
    "codex-orange": "#dd7a24",
    "codex-purple": "#9254d5",
    "codex-pink": "#d64787",
}


def generate(resources: Path, target: Path):
    target.mkdir(parents=True, exist_ok=True)
    source_path = resources / "chatgpt-tray-light.ico"
    source = Image.open(source_path)
    image = source.ico.getimage(max(source.ico.sizes(), key=lambda size: size[0])).convert("RGBA")
    # Preserve the exact original multi-resolution ICO for the default preset.
    shutil.copyfile(source_path, target / "codex-original.ico")
    image.save(target / "codex-original.png")
    alpha = image.getchannel("A")
    variants = {"codex-original": image}
    for key, color in TINTS.items():
        tinted = Image.new("RGBA", image.size, color)
        tinted.putalpha(alpha)
        tinted.save(target / f"{key}.png")
        tinted.save(target / f"{key}.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        variants[key] = tinted
    preview = Image.new("RGB", (600, 126), "#f2f4f8")
    draw = ImageDraw.Draw(preview)
    for index, (key, icon) in enumerate(variants.items()):
        preview.paste(icon.resize((64, 64), Image.Resampling.LANCZOS), (18 + index * 100, 16), icon.resize((64, 64), Image.Resampling.LANCZOS))
        draw.text((8 + index * 100, 96), key.replace("codex-", ""), fill="#243049")
    preview.save(target / "presets-preview.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "icons")
    args = parser.parse_args()
    generate(args.resources, args.output)
