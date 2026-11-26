"""按颜色类别输出 ASCII 场景图，便于判断构图。"""
import sys
import colorsys
import numpy as np
from PIL import Image

path = sys.argv[1]
cols = int(sys.argv[2]) if len(sys.argv) > 2 else 100
rows = int(sys.argv[3]) if len(sys.argv) > 3 else 40
im = Image.open(path).convert("RGB").resize((cols, rows), Image.LANCZOS)
a = np.asarray(im).astype(np.float32) / 255.0
out = []
for y in range(rows):
    line = ""
    for x in range(cols):
        r, g, b = a[y, x]
        h, l, s = colorsys.rgb_to_hls(float(r), float(g), float(b))
        hd = h * 360
        if l < 0.12:
            c = " "
        elif s < 0.18:
            c = "W" if l > 0.72 else ("w" if l > 0.42 else "d")   # 白/灰/深灰（海豚/天空/浪花）
        elif 170 <= hd <= 260:
            c = "B" if l > 0.55 else ("b" if l > 0.30 else "n")   # 蓝：亮/中/暗（天空-海水）
        elif 30 <= hd < 170:
            c = "Y" if l > 0.55 else "y"                          # 青绿/黄
        else:
            c = "?"                                               # 暖色（夕阳等）
        line += c
    out.append(line)
print("\n".join(out))
print("图例: W=亮白 w=浅灰 d=深灰 B=亮蓝 b=中蓝 n=暗蓝 Y=亮青绿 y=青绿 ?=其他")
