"""放大查看海豚区域的轮廓（把海豚掩码区域单独渲染成 ASCII）。"""
import sys
import numpy as np
from PIL import Image

path = sys.argv[1]
im = Image.open(path).convert("RGB")
a = np.asarray(im).astype(np.float32).astype(np.int16)  # placeholder to keep dtype simple
a = np.asarray(im).astype(np.int16)
im2 = Image.open(path).convert("RGB")
arr = np.asarray(im2).astype(np.float32)

lum = arr.mean(2)
mx, mn = arr.max(2), arr.min(2)
sat = (mx - mn) / np.maximum(mx, 1e-6)
# 灰色躯体（低饱和）像素
body = sat < 0.22

ys, xs = np.where(body)
if len(xs) == 0:
    print("no gray body found")
    sys.exit()
y0, y1 = ys.min(), ys.max()
x0, x1 = xs.min(), xs.max()
print("body bbox(norm): x %.3f-%.3f  y %.3f-%.3f  area=%.2f%%"
      % (x0 / arr.shape[1], x1 / arr.shape[1], y0 / arr.shape[0], y1 / arr.shape[0],
         body.mean() * 100))

cols, rows = 110, 40
sb = np.asarray(Image.fromarray((body * 255).astype(np.uint8))
                .resize((cols, rows), Image.BILINEAR)) > 110
sl = np.asarray(Image.fromarray((lum * 255).astype(np.uint8))
                .resize((cols, rows), Image.BILINEAR))
chars = " .:-=+*#%@"
for y in range(rows):
    line = ""
    for x in range(cols):
        if sb[y, x]:
            v = sl[y, x] / 255.0
            line += chars[min(9, 4 + int(v * 6))]   # 躯体：用较亮的字符级别
        else:
            line += " " if sl[y, x] < 150 else "."
    print(line)
