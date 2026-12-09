# -*- coding: utf-8 -*-
"""Generate Clipper's 1024x1024 source icon (pink rounded square, white C, cyan play).

Run once:  python make_icon.py   ->  icon-source.png  (then: npm run tauri icon icon-source.png)
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# pink rounded-square tile (Clipper brand pink)
margin = 72
d.rounded_rectangle([margin, margin, S - margin, S - margin], radius=210, fill=(255, 75, 165, 255))

# white bold C, centred
font_path = r"C:\Windows\Fonts\arialbd.ttf"
font = ImageFont.truetype(font_path, 560)
d.text((S / 2, S / 2 - 8), "C", font=font, fill=(255, 255, 255, 255), anchor="mm")

# cyan play triangle in the C's counter (centre-right)
cx, cy, r = S / 2 + 36, S / 2 - 6, 118
d.polygon([(cx - r * 0.72, cy - r), (cx - r * 0.72, cy + r), (cx + r * 0.95, cy)], fill=(88, 232, 247, 255))

out = Path(__file__).resolve().parent / "icon-source.png"
img.save(out)
print("wrote", out, img.size)
