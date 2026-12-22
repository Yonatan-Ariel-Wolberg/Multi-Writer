#!/usr/bin/env python3
"""
Multi-Writer — Cross-Platform Application Icon Generator
======================================================================
Module:       scripts/generate_icons.py
Layer:        Packaging & Scripts
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os); Pillow (PIL.Image, PIL.ImageDraw)

Purpose:
    Programmatically synthesizes the Multi-Writer fountain-pen emblem from a
    deterministic 512x512 RGBA master canvas and writes synchronized PNG,
    multi-resolution Windows ICO, macOS ICNS, and PWA web icons across the repo.

Key Invariants & Design Notes:
    - Generates icons deterministically with zero external vector dependencies
      so build scripts (`build_unix.sh`, `build_macos.sh`, `build_windows.bat`)
      can regenerate missing binaries on demand.
    - Keeps repository root, `multi_writer/ui/assets/`, and `docs/` PWA icons
      visually identical using Pillow's LANCZOS downsampling compatibility shim.
"""

import os
from PIL import Image, ImageDraw


ICON_RGBA_PALETTES = {
    "light": {
        "shield_bg": (239, 237, 231, 255),
        "shield_border": (43, 100, 168, 255),
        "card_bg": (253, 252, 249, 255),
        "nib_fill": (43, 100, 168, 255),
        "nib_highlight": (253, 252, 249, 245),
        "slit_ink": (23, 26, 32, 255),
        "collar_fill": (181, 116, 21, 255),
    },
    "dark": {
        "shield_bg": (15, 23, 42, 255),
        "shield_border": (92, 156, 230, 255),
        "card_bg": (30, 41, 59, 255),
        "nib_fill": (59, 130, 246, 255),
        "nib_highlight": (248, 250, 252, 245),
        "slit_ink": (15, 23, 42, 255),
        "collar_fill": (245, 158, 11, 255),
    },
    "sepia": {
        "shield_bg": (229, 220, 198, 255),
        "shield_border": (153, 76, 36, 255),
        "card_bg": (250, 244, 230, 255),
        "nib_fill": (153, 76, 36, 255),
        "nib_highlight": (251, 246, 234, 245),
        "slit_ink": (47, 37, 27, 255),
        "collar_fill": (166, 103, 18, 255),
    },
}


def _render_master_icon(theme: str = "light") -> Image.Image:
    """Render the 512x512 RGBA master icon canvas for 'light', 'dark', or 'sepia'."""
    pal = ICON_RGBA_PALETTES.get(str(theme).lower(), ICON_RGBA_PALETTES["light"])
    size = (512, 512)
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. Background rounded shield/canvas
    draw.rounded_rectangle(
        [32, 32, 480, 480],
        radius=96,
        fill=pal["shield_bg"],
        outline=pal["shield_border"],
        width=8,
    )

    # 2. Inner editorial card surface
    draw.rounded_rectangle([56, 56, 456, 456], radius=80, fill=pal["card_bg"])

    # 3. Stylized fountain pen nib motif
    pen_body = [
        (256, 110),  # Nib tip
        (340, 230),  # Right shoulder
        (300, 380),  # Right shaft
        (212, 380),  # Left shaft
        (172, 230),  # Left shoulder
    ]
    draw.polygon(pen_body, fill=pal["nib_fill"])

    # Inner nib highlight
    draw.polygon(
        [
            (256, 160),
            (290, 240),
            (270, 360),
            (242, 360),
            (222, 240),
        ],
        fill=pal["nib_highlight"],
    )

    # Nib breather hole & ink slit
    draw.ellipse([244, 250, 268, 274], fill=pal["slit_ink"])
    draw.line([(256, 120), (256, 250)], fill=pal["slit_ink"], width=6)

    # Metallic collar ring
    draw.rectangle([212, 380, 300, 410], fill=pal["collar_fill"])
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
