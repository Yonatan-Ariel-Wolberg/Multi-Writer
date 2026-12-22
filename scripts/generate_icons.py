#!/usr/bin/env python3
"""
Generates high-resolution multi-platform icons for Multi-Writer:
- Repository root: icon.png (512x512), icon.ico (16-256px), icon.icns (macOS)
- Desktop UI assets: multi_writer/ui/assets/{icon.png, icon.ico, icon.icns}
- Web PWA assets: docs/icon.png, docs/assets/icon-192.png, docs/assets/icon-512.png
"""

import os
from PIL import Image, ImageDraw


def _render_master_icon() -> Image.Image:
    """Render the 512x512 RGBA master icon canvas."""
    size = (512, 512)
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. Background rounded shield/canvas (deep slate/blue)
    draw.rounded_rectangle(
        [32, 32, 480, 480],
        radius=96,
        fill=(15, 23, 42, 255),
        outline=(59, 130, 246, 255),
        width=8,
    )

    # 2. Inner slate card surface
    draw.rounded_rectangle([56, 56, 456, 456], radius=80, fill=(30, 41, 59, 255))

    # 3. Stylized fountain pen nib motif
    pen_body = [
        (256, 110),  # Nib tip
        (340, 230),  # Right shoulder
        (300, 380),  # Right shaft
        (212, 380),  # Left shaft
        (172, 230),  # Left shoulder
    ]
    draw.polygon(pen_body, fill=(59, 130, 246, 255))

    # Inner nib highlight
    draw.polygon(
        [
            (256, 160),
            (290, 240),
            (270, 360),
            (242, 360),
            (222, 240),
        ],
        fill=(255, 255, 255, 240),
    )

    # Nib breather hole & ink slit
    draw.ellipse([244, 250, 268, 274], fill=(15, 23, 42, 255))
    draw.line([(256, 120), (256, 250)], fill=(15, 23, 42, 255), width=6)

    # Golden collar ring
    draw.rectangle([212, 380, 300, 410], fill=(245, 158, 11, 255))
    return img


def generate_icons(repo_root: str) -> list[str]:
    """Generate PNG, ICO, ICNS, and PWA icons consistently across the repository."""
    repo_root = os.path.abspath(repo_root)
    assets_dir = os.path.join(repo_root, "multi_writer", "ui", "assets")
    docs_dir = os.path.join(repo_root, "docs")
    docs_assets_dir = os.path.join(docs_dir, "assets")

    for directory in (repo_root, assets_dir, docs_dir, docs_assets_dir):
        os.makedirs(directory, exist_ok=True)

    img = _render_master_icon()
    icon_sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    generated = []

    # 512x512 PNG outputs
    for png_path in (
        os.path.join(repo_root, "icon.png"),
        os.path.join(assets_dir, "icon.png"),
        os.path.join(docs_dir, "icon.png"),
        os.path.join(docs_assets_dir, "icon-512.png"),
    ):
        img.save(png_path, "PNG")
        generated.append(png_path)

    # 192x192 PWA PNG output
    pwa_192 = os.path.join(docs_assets_dir, "icon-192.png")
    img.resize((192, 192), resampling).save(pwa_192, "PNG")
    generated.append(pwa_192)

    # Windows multi-resolution .ico outputs
    for ico_path in (
        os.path.join(repo_root, "icon.ico"),
        os.path.join(assets_dir, "icon.ico"),
    ):
        img.save(ico_path, format="ICO", sizes=icon_sizes)
        generated.append(ico_path)

    # macOS .icns outputs
    for icns_path in (
        os.path.join(repo_root, "icon.icns"),
        os.path.join(assets_dir, "icon.icns"),
    ):
        img.save(icns_path, format="ICNS")
        generated.append(icns_path)

    print("Icons successfully generated:")
    for path in generated:
        print(f"- {path}")
    return generated


if __name__ == "__main__":
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    generate_icons(project_root)
