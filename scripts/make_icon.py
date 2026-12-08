"""Create the Windows app icon from a simple original brand mark."""

from pathlib import Path
import os

from PIL import Image, ImageDraw, ImageFont


root = Path(__file__).resolve().parent.parent
image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((10, 10, 246, 246), radius=52, fill=(27, 69, 151, 255))
font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "LeelawUI.ttf"
font = ImageFont.truetype(str(font_path), 164) if font_path.is_file() else ImageFont.load_default()
draw.text((128, 122), "ร", anchor="mm", font=font, fill=(255, 255, 255, 255), stroke_width=1)
image.save(root / "assets" / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
