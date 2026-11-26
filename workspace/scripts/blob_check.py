"""连通域分析：找出图片里最像"海豚"的灰色细长块（用于无 GUI 环境下的客观检查）。"""
import sys
import numpy as np
from PIL import Image
from scipy import ndimage


def analyze(path, label):
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(np.float32) / 255.0
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    lum = a.mean(2)
    # 候选：低饱和（灰白）+ 亮度适中以上
    cand = (sat < 0.30) & (lum > 0.30)
    cand = ndimage.binary_opening(cand, np.ones((5, 5)))
    cand = ndimage.binary_closing(cand, np.ones((9, 9)))
    lab, n = ndimage.label(cand)
    if n == 0:
        print(f"{label}: 无灰色区域")
        return
    sizes = ndimage.sum(cand, lab, range(1, n + 1))
    order = np.argsort(sizes)[::-1][:4]
    h, w = cand.shape
    print(f"{label}: {im.size} 灰色连通域 {n} 个")
    for k in order:
        idx = k + 1
        ys, xs = np.where(lab == idx)
        bw = xs.max() - xs.min() + 1
        bh = ys.max() - ys.min() + 1
        fill = len(xs) / (bw * bh)
        print(f"   #{idx}: area={sizes[k]:.0f}px ({sizes[k]/(h*w)*100:.1f}%) "
              f"bbox={bw}x{bh} 长宽比={bw/bh:.2f} 填充率={fill:.2f} "
              f"中心=({xs.mean()/w:.2f},{ys.mean()/h:.2f})")


for i, p in enumerate(sys.argv[1:]):
    analyze(p, p)
