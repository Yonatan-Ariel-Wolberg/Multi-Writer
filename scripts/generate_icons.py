"""
Generates high-resolution multi-platform icons for Multi-Writer (PNG, ICO, ICNS).
"""

import os
from PIL import Image, ImageDraw


def generate_icons(output_dir: str):
    os.makedirs(output_dir, exist_ok=True)
    size = (512, 512)

    # Create high-res 512x512 image
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. Background rounded shield/canvas
    # Deep slate/blue gradient background
    draw.rounded_rectangle([32, 32, 480, 480], radius=96, fill=(15, 23, 42, 255), outline=(59, 130, 246, 255), width=8)

    # 2. Inner glow / accent banner
    draw.rounded_rectangle([56, 56, 456, 456], radius=80, fill=(30, 41, 59, 255))

    # 3. Stylized Pen Nib / Quill / Document Icon
    # Central Fountain Pen Nib & Parchment motif
    pen_body = [
        (256, 110),  # Nib tip
        (340, 230),  # Right shoulder
        (300, 380),  # Right shaft
        (212, 380),  # Left shaft
        (172, 230),  # Left shoulder
    ]
    draw.polygon(pen_body, fill=(59, 130, 246, 255))

    # Inner nib detail
    draw.polygon([
        (256, 160),
        (290, 240),
        (270, 360),
        (242, 360),
        (222, 240),
    ], fill=(255, 255, 255, 240))

    # Nib breather hole & ink slit
    draw.ellipse([244, 250, 268, 274], fill=(15, 23, 42, 255))
    draw.line([(256, 120), (256, 250)], fill=(15, 23, 42, 255), width=6)

    # Golden accent / ring
    draw.rectangle([212, 380, 300, 410], fill=(245, 158, 11, 255))

    # Save 512x512 PNG
    png_path = os.path.join(output_dir, "icon.png")
    img.save(png_path, "PNG")

    # Also save to project root
    root_png = os.path.join(output_dir, "..", "icon.png")
    img.save(root_png, "PNG")

    # Generate Windows multi-resolution .ico
    ico_path = os.path.join(output_dir, "icon.ico")
    icon_sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(ico_path, format="ICO", sizes=icon_sizes)

    print(f"Icons successfully generated:\n- {png_path}\n- {ico_path}")


if __name__ == "__main__":
    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "multi_writer", "ui", "assets"))
    generate_icons(base_dir)
