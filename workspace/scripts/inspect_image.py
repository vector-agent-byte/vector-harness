"""对生成的图片做基本校验：尺寸、色彩统计、粗略 ASCII 预览。"""
import sys
from PIL import Image

path = sys.argv[1] if len(sys.argv) > 1 else "dolphin_online.jpg"
im = Image.open(path).convert("RGB")
print("size:", im.size)
small = im.resize((24, 12))
px = list(small.getdata())
r = sum(p[0] for p in px) / len(px)
g = sum(p[1] for p in px) / len(px)
b = sum(p[2] for p in px) / len(px)
print("mean RGB: %.1f %.1f %.1f" % (r, g, b))
print("unique colors in full image:", len(set(im.getdata())))

chars = " .:-=+*#%@"
w, h = 64, 28
t = im.resize((w, h)).convert("L")
lines = []
for y in range(h):
    row = ""
    for x in range(w):
        v = t.getpixel((x, y))
        row += chars[min(len(chars) - 1, v * len(chars) // 256)]
    lines.append(row)
print("preview (luminance):")
print("\n".join(lines))
