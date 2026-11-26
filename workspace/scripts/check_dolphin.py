"""对图片做"海豚显著性"粗判：灰色、较亮的躯体像素占比 & 分布。"""
import sys
import numpy as np
from PIL import Image

for path in sys.argv[1:]:
    im = Image.open(path).convert("RGB")
    a = np.asarray(im.resize((160, 100), Image.LANCZOS)).astype(np.float32) / 255.0
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    lum = a.mean(2)
    gray_body = (sat < 0.28) & (lum > 0.35) & (lum < 0.95)
    print(f"{path}: size={im.size} gray_body={gray_body.mean()*100:.1f}% "
          f"blue_dom={(a[...,2] > a[...,0] + 0.06).mean()*100:.1f}% "
          f"contrast={lum.std():.3f}")
    # 灰度躯体像素在画面中的大致分布（3x3 网格占比）
    h, w = gray_body.shape
    grid = [[gray_body[i*h//3:(i+1)*h//3, j*w//3:(j+1)*w//3].mean() for j in range(3)]
            for i in range(3)]
    print("   body分布(3x3 %):", [[round(v * 100, 1) for v in r] for r in grid])
