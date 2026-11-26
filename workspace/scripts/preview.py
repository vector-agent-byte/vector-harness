"""更直观的预览：把亮/低饱和区域（海豚）与蓝色水体区分开。"""
import sys
from PIL import Image
import numpy as np

path = sys.argv[1]
im = Image.open(path).convert("RGB")
cols = int(sys.argv[2]) if len(sys.argv) > 2 else 100
rows = int(sys.argv[3]) if len(sys.argv) > 3 else 40
a = np.asarray(im.resize((cols, rows), Image.LANCZOS)).astype(np.float32) / 255.0
mx = a.max(axis=2)
mn = a.min(axis=2)
sat = (mx - mn) / np.maximum(mx, 1e-6)
lum = a.mean(axis=2)
lines = []
for y in range(rows):
    row = ""
    for x in range(cols):
        l, s = lum[y, x], sat[y, x]
        if l > 0.72 and s < 0.30:
            row += "@"        # 很亮的腹部/高光
        elif l > 0.45 and s < 0.45:
            row += "#"        # 海豚主体
        elif l > 0.30 and s < 0.55:
            row += "+"        # 海豚阴影/鳍
        elif l > 0.55:
            row += ":"        # 亮水/光柱
        elif l > 0.25:
            row += "."
        else:
            row += " "
    lines.append(row)
print("\n".join(lines))
print("mean RGB:", np.round(a.reshape(-1, 3).mean(axis=0) * 255, 1))
