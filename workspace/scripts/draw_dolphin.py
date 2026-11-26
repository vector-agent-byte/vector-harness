"""用 Pillow + numpy 手工绘制一张"大海豚"插画（矢量风格，超采样抗锯齿）。

输出: dolphin_vector.png (1280x800)
"""
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H, S = 1280, 800, 3          # 输出尺寸与超采样倍数
WP, HP = W * S, H * S

# 构图留白：把归一化坐标整体缩放一点点，避免尾鳍贴到画面边缘
PAD_SX, PAD_SY, PAD_OX, PAD_OY = 0.94, 0.92, 0.035, 0.04


def T(pts):
    return [(PAD_OX + p[0] * PAD_SX, PAD_OY + p[1] * PAD_SY) for p in pts]


def rect(pts):
    """归一化坐标 -> 像素矩形 [x0,y0,x1,y1]（已应用留白变换）"""
    p = T(pts)
    return [p[0][0] * WP, p[0][1] * HP, p[1][0] * WP, p[1][1] * HP]



# ---------------------------------------------------------------- 基础工具
def catmull_closed(points, samples=26):
    """闭合 Catmull-Rom 样条采样，points 为归一化坐标。"""
    pts = np.asarray(points, dtype=np.float64)
    n = len(pts)
    out = []
    for i in range(n):
        p0, p1, p2, p3 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        for t in np.linspace(0.0, 1.0, samples, endpoint=False):
            t2, t3 = t * t, t * t * t
            q = 0.5 * ((2 * p1) + (-p0 + p2) * t
                       + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                       + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            out.append((q[0] * WP, q[1] * HP))
    return out


def catmull_open(points, samples=26):
    pts = np.asarray(points, dtype=np.float64)
    ext = np.vstack([pts[0] * 2 - pts[1], pts, pts[-1] * 2 - pts[-2]])
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for t in np.linspace(0.0, 1.0, samples, endpoint=False):
            t2, t3 = t * t, t * t * t
            q = 0.5 * ((2 * p1) + (-p0 + p2) * t
                       + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                       + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            out.append((q[0] * WP, q[1] * HP))
    out.append((pts[-1][0] * WP, pts[-1][1] * HP))
    return out


def shape_mask(points, blur=0.0, closed=True, samples=26):
    m = Image.new("L", (WP, HP), 0)
    pts0 = T(points)
    pts = catmull_closed(pts0, samples) if closed else catmull_open(pts0, samples)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    if blur:
        m = m.filter(ImageFilter.GaussianBlur(blur))
    return m


def arr(mask):
    return np.asarray(mask, dtype=np.float32) / 255.0


def vgrad(stops):
    """按 y 归一化位置的竖向渐变，返回 (HP, WP, 3) float32。"""
    ys = np.linspace(0.0, 1.0, HP, dtype=np.float32)
    pos = np.array([s[0] for s in stops], dtype=np.float32)
    cols = np.array([s[1] for s in stops], dtype=np.float32)
    img = np.empty((HP, WP, 3), np.float32)
    for c in range(3):
        img[:, :, c] = np.interp(ys, pos, cols[:, c])[:, None]
    return img


def over(dst, color, alpha):
    """把 color(标量3元组 或 (HP,WP,3) 数组) 以 alpha 叠加到 dst 上。"""
    a = alpha[..., None]
    if np.isscalar(color):
        color = np.array([color] * 3, np.float32)
    dst *= (1.0 - a)
    dst += np.asarray(color, np.float32) * a
    return dst


# ---------------------------------------------------------------- 背景
yy, xx = np.mgrid[0:HP, 0:WP].astype(np.float32)
xn = xx / WP
yn = yy / HP

bg = vgrad([
    (0.00, (0.22, 0.68, 0.85)),   # 接近水面：亮青色
    (0.22, (0.10, 0.47, 0.72)),
    (0.52, (0.05, 0.27, 0.50)),
    (0.78, (0.02, 0.13, 0.30)),
    (1.00, (0.01, 0.05, 0.14)),   # 深海
])

# 上方光晕（太阳透入水面的光斑）
glow = np.exp(-(((xn - 0.42) ** 2) / 0.075 + ((yn - 0.02) ** 2) / 0.035)).astype(np.float32)
bg = over(bg, (0.75, 0.97, 1.00), np.clip(glow * 0.50, 0, 1))

# 水下光柱
rays = Image.new("L", (WP, HP), 0)
rd = ImageDraw.Draw(rays)
rng = np.random.default_rng(2024)
for i in range(9):
    top_x = 0.05 + 0.11 * i + rng.uniform(-0.02, 0.02)
    width = rng.uniform(0.012, 0.045)
    skew = rng.uniform(0.05, 0.30) * (1 if rng.random() > 0.35 else -1)
    poly = [(top_x * WP, -0.02 * HP),
            ((top_x + width) * WP, -0.02 * HP),
            ((top_x + width + skew) * WP, 1.02 * HP),
            ((top_x + skew) * WP, 1.02 * HP)]
    rd.polygon(poly, fill=int(rng.uniform(30, 70)))
rays = rays.filter(ImageFilter.GaussianBlur(0.022 * WP))
bg = over(bg, (0.80, 0.97, 1.00), arr(rays) * 20.0 * 0.045)

# 水面波纹（顶部几条柔和的亮带）
waves = Image.new("L", (WP, HP), 0)
wd = ImageDraw.Draw(waves)
for k in range(14):
    base = 0.02 + 0.011 * k
    pts = [(x * WP, (base + 0.006 * np.sin(x * 11 + k * 1.7)) * HP)
           for x in np.linspace(0, 1, 160)]
    wd.line(pts, fill=int(90 - 4 * k), width=int(2.2 * S))
waves = waves.filter(ImageFilter.GaussianBlur(0.006 * WP))
bg = over(bg, (0.85, 0.98, 1.00), arr(waves) * 0.32)

# ---------------------------------------------------------------- 海豚几何
BODY = [  # 从吻端出发，沿背部到尾柄，再沿腹部回到吻端
    (0.048, 0.508),   # 吻端
    (0.115, 0.478),   # 上颌
    (0.168, 0.443),   # 额隆
    (0.232, 0.398),
    (0.320, 0.365),
    (0.430, 0.344),
    (0.530, 0.337),   # 背鳍前
    (0.630, 0.345),
    (0.725, 0.368),
    (0.800, 0.396),
    (0.848, 0.414),   # 尾柄
    (0.812, 0.443),
    (0.742, 0.462),
    (0.655, 0.480),
    (0.560, 0.494),
    (0.462, 0.506),
    (0.372, 0.518),
    (0.296, 0.530),
    (0.228, 0.541),
    (0.165, 0.549),   # 下颌
    (0.104, 0.540),
    (0.068, 0.526),
]

DORSAL = [  # 背鳍
    (0.470, 0.349),
    (0.505, 0.300),
    (0.536, 0.240),
    (0.566, 0.183),
    (0.590, 0.196),
    (0.578, 0.243),
    (0.560, 0.300),
    (0.552, 0.348),
]

FLUKE = [  # 尾鳍（两叶 + 中间缺刻）
    (0.836, 0.398),
    (0.892, 0.372),
    (0.948, 0.330),
    (0.982, 0.318),
    (0.962, 0.372),
    (0.912, 0.418),
    (0.874, 0.428),   # 缺刻
    (0.918, 0.470),
    (0.966, 0.520),
    (0.984, 0.548),
    (0.938, 0.528),
    (0.884, 0.482),
    (0.842, 0.446),
]

PECTORAL = [  # 胸鳍
    (0.300, 0.508),
    (0.318, 0.566),
    (0.352, 0.628),
    (0.392, 0.664),
    (0.410, 0.646),
    (0.386, 0.590),
    (0.356, 0.532),
    (0.348, 0.500),
]

body_m = shape_mask(BODY, blur=0.0008 * WP, samples=30)
dorsal_m = shape_mask(DORSAL, blur=0.0006 * WP, samples=26)
fluke_m = shape_mask(FLUKE, blur=0.0006 * WP, samples=26)
pect_m = shape_mask(PECTORAL, blur=0.0006 * WP, samples=26)

body_a, dorsal_a, fluke_a, pect_a = arr(body_m), arr(dorsal_m), arr(fluke_m), arr(pect_m)

# 身体配色：背部深灰 → 腹部乳白（中性灰，避免与蓝色海水混淆）
body_col = vgrad([
    (0.320, (0.16, 0.18, 0.21)),
    (0.380, (0.27, 0.30, 0.34)),
    (0.440, (0.42, 0.45, 0.49)),
    (0.500, (0.60, 0.63, 0.66)),
    (0.560, (0.80, 0.82, 0.84)),
    (0.660, (0.94, 0.95, 0.96)),
])

# 阴影：整体略微受光自左上
shade = np.clip(0.72 + 0.55 * (0.55 - yn) / 0.35 + 0.16 * (0.5 - xn), 0.55, 1.20)
body_col = np.clip(body_col * shade[..., None], 0, 1)

bg_draw = bg
bg_draw = over(bg_draw, body_col, body_a)

# 腹部/下颌高光块
belly = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(belly).ellipse(
    [0.09 * WP, 0.470 * HP, 0.62 * WP, 0.600 * HP], fill=255)
belly_a = arr(belly.filter(ImageFilter.GaussianBlur(0.020 * WP))) * body_a * 0.55
bg_draw = over(bg_draw, (1.0, 1.0, 1.0), belly_a)

# 背脊高光（沿背部的亮带）
hi = Image.new("L", (WP, HP), 0)
hi_pts = catmull_open([(0.09, 0.492), (0.17, 0.455), (0.25, 0.408), (0.35, 0.378),
                       (0.47, 0.357), (0.60, 0.356), (0.71, 0.376), (0.80, 0.402)],
                      samples=30)
ImageDraw.Draw(hi).line(hi_pts, fill=255, width=int(0.012 * WP), joint="curve")
hi_a = arr(hi.filter(ImageFilter.GaussianBlur(0.007 * WP))) * body_a * 0.30
bg_draw = over(bg_draw, (0.92, 0.98, 1.0), hi_a)

# 鳍：略深一档的颜色 + 边缘提亮
def fin_layer(mask_a, dark=0.80):
    base = vgrad([
        (0.170, (0.13, 0.15, 0.18)),
        (0.300, (0.24, 0.27, 0.31)),
        (0.460, (0.38, 0.41, 0.45)),
        (0.660, (0.56, 0.59, 0.62)),
    ]) * dark
    over(bg_draw, base, mask_a)


fin_layer(fluke_a, 0.74)
fin_layer(dorsal_a, 0.84)

# 胸鳍置于身体之上，带一点阴影投影
shadow = Image.fromarray((np.clip(pect_a, 0, 1) * 255).astype(np.uint8))
shadow = shadow.transform(shadow.size, Image.AFFINE, (1, 0, -0.018 * WP, 0, 1, 0.012 * HP))
over(bg_draw, (0.05, 0.14, 0.24), arr(shadow.filter(ImageFilter.GaussianBlur(0.012 * WP))) * 0.35)
fin_layer(pect_a, 0.80)

# ---------------------------------------------------------------- 边缘线 & 细节
all_mask = np.clip(body_a + dorsal_a + fluke_a + pect_a, 0, 1)
m_img = Image.fromarray((all_mask * 255).astype(np.uint8))
edge = np.clip(all_mask - arr(m_img.filter(ImageFilter.MinFilter(7))), 0, 1)
edge = arr(Image.fromarray((edge * 255).astype(np.uint8))
           .filter(ImageFilter.GaussianBlur(0.0016 * WP)))
over(bg_draw, (0.04, 0.11, 0.19), edge * 0.55)

# 背光轮廓光：让深色背部与水体分离
rim_band = np.clip(all_mask - arr(m_img.filter(ImageFilter.MinFilter(9))), 0, 1)
rim_top = rim_band * np.clip((0.40 - yn) / 0.06, 0, 1)
rim_top = arr(Image.fromarray((rim_top * 255).astype(np.uint8))
              .filter(ImageFilter.GaussianBlur(0.004 * WP)))
over(bg_draw, (0.62, 0.93, 1.00), rim_top * 0.55)

# 眼睛
eye = Image.new("L", (WP, HP), 0)
ed = ImageDraw.Draw(eye)
ex, ey = 0.196 * WP, 0.4625 * HP
er = 0.0125 * WP
ed.ellipse([ex - er, ey - er * 0.92, ex + er, ey + er * 0.92], fill=255)
eye_a = arr(eye.filter(ImageFilter.GaussianBlur(0.0007 * WP)))
over(bg_draw, (0.03, 0.07, 0.13), eye_a * 0.95)

glint = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(glint).ellipse(
    [ex - er * 0.62, ey - er * 0.62, ex - er * 0.02, ey - er * 0.02], fill=255)
over(bg_draw, (1, 1, 1), arr(glint.filter(ImageFilter.GaussianBlur(0.0012 * WP))) * 0.9)

# 嘴线
mouth = Image.new("L", (WP, HP), 0)
md = ImageDraw.Draw(mouth)
md.line(catmull_open([(0.050, 0.5105), (0.098, 0.5185), (0.148, 0.5215), (0.196, 0.5195)],
                     samples=30), fill=255, width=int(0.0042 * WP), joint="curve")
mouth_a = arr(mouth.filter(ImageFilter.GaussianBlur(0.0012 * WP)))
over(bg_draw, (0.10, 0.18, 0.26), mouth_a * 0.55)

# 呼吸孔
blow = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(blow).ellipse([0.238 * WP, 0.3815 * HP, 0.252 * WP, 0.3925 * HP], fill=255)
over(bg_draw, (0.10, 0.18, 0.26),
     arr(blow.filter(ImageFilter.GaussianBlur(0.0018 * WP))) * 0.45)

# ---------------------------------------------------------------- 气泡
bubbles = Image.new("L", (WP, HP), 0)
bd = ImageDraw.Draw(bubbles)
rng = np.random.default_rng(11)
for i in range(46):
    cx = rng.uniform(0.02, 0.99)
    cy = rng.uniform(0.05, 0.98)
    r = rng.uniform(0.0022, 0.0092) * WP
    bd.ellipse([cx * WP - r, cy * HP - r, cx * WP + r, cy * HP + r],
               outline=int(rng.uniform(120, 235)), width=max(2, int(r * 0.16)))
bub_a = arr(bubbles.filter(ImageFilter.GaussianBlur(0.0009 * WP)))
over(bg_draw, (0.90, 0.99, 1.00), bub_a * 0.65)

# ---------------------------------------------------------------- 远处小鱼群（增加空间层次）
fish = Image.new("L", (WP, HP), 0)
fd = ImageDraw.Draw(fish)
rng2 = np.random.default_rng(77)
for i in range(11):
    fx = rng2.uniform(0.06, 0.34)
    fy = rng2.uniform(0.62, 0.90)
    s_ = rng2.uniform(0.010, 0.020)
    body_pts = [(fx, fy), (fx + s_ * 1.5, fy - s_ * 0.38), (fx + s_ * 2.4, fy),
                (fx + s_ * 1.5, fy + s_ * 0.38)]
    fd.polygon([(p[0] * WP, p[1] * HP) for p in body_pts], fill=200)
    fd.polygon([((fx + s_ * 2.25) * WP, fy * HP),
                ((fx + s_ * 2.95) * WP, (fy - s_ * 0.42) * HP),
                ((fx + s_ * 2.95) * WP, (fy + s_ * 0.42) * HP)], fill=200)
fish_a = arr(fish.filter(ImageFilter.GaussianBlur(0.005 * WP)))
over(bg_draw, (0.02, 0.10, 0.20), fish_a * 0.42)

# ---------------------------------------------------------------- 暗角
r2 = ((xn - 0.5) ** 2 / 0.30 + (yn - 0.46) ** 2 / 0.34)
vig = np.clip(1.0 - 0.42 * np.clip(r2, 0, 1.6) ** 1.5, 0, 1)
bg_draw *= vig[..., None]

# ---------------------------------------------------------------- 输出
out = Image.fromarray((np.clip(bg_draw, 0, 1) * 255).astype(np.uint8))
out = out.resize((W, H), Image.LANCZOS)
out.save("dolphin_vector.png")
print("saved dolphin_vector.png", out.size)

# 可选：打印轮廓 ASCII，便于无 GUI 环境下核对造型
if "--masks" in sys.argv:
    sil = Image.fromarray((np.clip(all_mask, 0, 1) * 255).astype(np.uint8))
    cols, rows = 120, 34
    small = np.asarray(sil.resize((cols, rows), Image.BILINEAR)) > 100
    print("\n海豚轮廓（# = 躯体/鳍）:")
    for y in range(rows):
        print("".join("#" if small[y, x] else "." for x in range(cols)))

