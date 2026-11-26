"""程序化绘制一张"大海豚"插画（Pillow + numpy，超采样抗锯齿）。

造型方法：沿体轴给出中心线与半厚度剖面（beak → melon → 最大围度 → 尾柄），
左右轮廓由剖面生成，再叠加背鳍 / 胸鳍 / 尾鳍，最后做渐变着色、轮廓光与水景合成。

用法:
    python scripts/draw_dolphin2.py [--masks]
输出:
    dolphin_vector.png (1280x800)
"""
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1280, 800
S = 3                              # 超采样倍数
WP, HP = W * S, H * S

# 海豚在画面中的水平跨度（归一化 x）
X0, X1 = 0.052, 0.798

# 中心线: u -> y（1.0 = 画面高）
AXIS_U = [0.00, 0.12, 0.30, 0.50, 0.70, 0.88, 1.00]
AXIS_Y = [0.516, 0.494, 0.470, 0.460, 0.464, 0.480, 0.496]

# 半厚度剖面: u -> 半厚（1.0 = 画面高）。前段细长吻部 → 额隆隆起 → 最大围度 → 尾柄
TH_U = [0.000, 0.020, 0.060, 0.100, 0.135, 0.160, 0.185, 0.220,
        0.300, 0.420, 0.540, 0.660, 0.780, 0.880, 0.950, 1.000]
TH_Y = [0.005, 0.006, 0.008, 0.011, 0.019, 0.042, 0.066, 0.088,
        0.108, 0.121, 0.117, 0.100, 0.071, 0.042, 0.022, 0.010]

N = 460                            # 轮廓采样点数


def smoothstep_interp(u_grid, xs, ys):
    """控制点线性插值 + 轻度平滑，让剖面曲线更顺滑。"""
    xs = np.asarray(xs, float)
    ys = np.asarray(ys, float)
    lin = np.interp(u_grid, xs, ys)
    pad = np.pad(lin, 2, mode="edge")
    sm = np.convolve(pad, np.array([0.25, 0.5, 0.25]), mode="valid")
    sm = np.resize(sm, lin.shape)
    edge = (u_grid <= xs[0]) | (u_grid >= xs[-1])
    return np.where(edge, lin, sm)


U = np.linspace(0.0, 1.0, N)
XC = X0 + (X1 - X0) * U                      # 体轴 x
YC = smoothstep_interp(U, AXIS_U, AXIS_Y)     # 体轴 y
TH = smoothstep_interp(U, TH_U, TH_Y)         # 半厚度

# 背侧略窄、腹侧更饱满（海豚腹部圆润）
TOP_Y = YC - TH
BOT_Y = YC + TH * 1.10 + 0.004

TOP_PTS = np.stack([XC, TOP_Y], axis=1)
BOT_PTS = np.stack([XC[::-1], BOT_Y[::-1]], axis=1)


def px(pts):
    """归一化坐标 (N,2) -> 像素坐标列表。"""
    return [(float(x) * WP, float(y) * HP) for x, y in pts]


BODY = np.vstack([TOP_PTS, BOT_PTS])


def surface_top(u):
    return float(np.interp(u, U, TOP_Y))


def surface_bot(u):
    return float(np.interp(u, U, BOT_Y))


def axis_y(u):
    return float(np.interp(u, U, YC))


def axis_x(u):
    return float(np.interp(u, U, XC))


# ---------------------------------------------------------------- 鳍的几何
def dorsal_fin():
    """背鳍：位于体背 0.46~0.60 处，后掠的镰刀形。"""
    b0, b1, tip = 0.450, 0.615, 0.590
    h = 0.100
    base0 = (axis_x(b0), surface_top(b0) + 0.002)
    base1 = (axis_x(b1), surface_top(b1) + 0.002)
    apex = (axis_x(tip) + 0.020, surface_top(tip) - h)
    lead = [base0,
            (base0[0] + 0.040, surface_top(0.500) - 0.048),
            (apex[0] - 0.036, apex[1] + 0.024),
            apex]
    trail = [base1,
             (base1[0] - 0.010, surface_top(0.578) - 0.038),
             (apex[0] + 0.002, apex[1] + 0.008)]
    return np.array(lead + trail[::-1][1:])


def fluke():
    """尾鳍：两叶展开、中央深缺刻。"""
    u_end = 0.998
    xr, yr = axis_x(u_end), axis_y(u_end)
    sx, sy = 0.170, 0.078
    pts = [
        (xr - 0.014, yr - 0.016),
        (xr + sx * 0.28, yr - sy * 0.66),
        (xr + sx * 0.68, yr - sy * 1.00),
        (xr + sx * 1.00, yr - sy * 1.10),
        (xr + sx * 0.86, yr - sy * 0.60),
        (xr + sx * 0.52, yr - 0.002),          # 缺刻
        (xr + sx * 0.86, yr + sy * 0.56),
        (xr + sx * 1.00, yr + sy * 1.06),
        (xr + sx * 0.66, yr + sy * 0.96),
        (xr + sx * 0.26, yr + sy * 0.62),
        (xr - 0.014, yr + 0.016),
    ]
    return np.array(pts)


def pectoral_fin():
    """胸鳍：基部沿体侧 0.19~0.30，向后下方伸展的宽阔镰刀形。"""
    u0, u1 = 0.190, 0.300
    r_front = (axis_x(u0), surface_bot(u0) - 0.006)      # 基部前缘
    r_back = (axis_x(u1), surface_bot(u1) - 0.010)       # 基部后缘
    tip = (r_back[0] + 0.052, r_back[1] + 0.088)         # 鳍尖
    lead_mid = (r_front[0] + 0.030, r_front[1] + 0.062)  # 前缘外凸
    trail_mid = (tip[0] - 0.026, tip[1] - 0.052)         # 后缘
    pts = [r_front, lead_mid, tip, trail_mid, r_back]
    return np.array(pts)


DORSAL = dorsal_fin()
FLUKE = fluke()
PECT = pectoral_fin()


# ---------------------------------------------------------------- 工具
def spline(pts, samples=18, closed=True):
    """闭合/开放 Catmull-Rom 样条（输入归一化坐标 -> 输出像素坐标）。"""
    p = np.asarray(pts, float)
    if closed:
        ext = np.vstack([p[-1], p, p[0], p[1]])
    else:
        ext = np.vstack([p[0] * 2 - p[1], p, p[-1] * 2 - p[-2]])
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for t in np.linspace(0, 1, samples, endpoint=False):
            t2, t3 = t * t, t * t * t
            q = 0.5 * ((2 * p1) + (-p0 + p2) * t
                       + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                       + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            out.append((q[0] * WP, q[1] * HP))
    if not closed:
        out.append((p[-1][0] * WP, p[-1][1] * HP))
    return out


def mask_from(points, blur=0.0, closed=True, smooth=True):
    m = Image.new("L", (WP, HP), 0)
    pts = spline(points, 20, closed) if smooth else [(x * WP, y * HP) for x, y in points]
    ImageDraw.Draw(m).polygon(pts, fill=255)
    if blur:
        m = m.filter(ImageFilter.GaussianBlur(blur))
    return m


def a(mask):
    return np.asarray(mask, np.float32) / 255.0


def vgrad(stops, y0=0.0, y1=1.0):
    ys = np.linspace(0.0, 1.0, HP, dtype=np.float32)
    pos, col = [], []
    for p_, c_ in stops:
        pos.append((p_ - y0) / (y1 - y0))
        col.append(c_)
    pos = np.array(pos, np.float32)
    col = np.array(col, np.float32)
    img = np.empty((HP, WP, 3), np.float32)
    for c in range(3):
        img[:, :, c] = np.interp(ys, pos, col[:, c])[:, None]
    return img


def over(dst, color, alpha):
    """把 color 以 alpha 叠加到 dst（原地修改并返回 dst）。

    color 可以是标量三元组，也可以是 (HP, WP, 3) 的逐像素颜色数组。
    """
    al = np.asarray(alpha, np.float32)
    if al.ndim == 2:
        al = al[..., None]
    col = np.asarray(color, np.float32)
    dst *= (1.0 - al)
    dst += col * al
    return dst


# ---------------------------------------------------------------- 背景
yy, xx = np.mgrid[0:HP, 0:WP].astype(np.float32)
xn, yn = xx / WP, yy / HP

bg = vgrad([
    (0.00, (0.30, 0.74, 0.88)),
    (0.20, (0.13, 0.53, 0.76)),
    (0.48, (0.06, 0.31, 0.55)),
    (0.76, (0.03, 0.15, 0.33)),
    (1.00, (0.01, 0.06, 0.16)),
])

# 水面光斑
glow = np.exp(-(((xn - 0.44) ** 2) / 0.10 + ((yn + 0.02) ** 2) / 0.05))
bg = over(bg, (0.80, 0.97, 1.00), np.clip(glow * 0.55, 0, 1))

# 水下光柱
rays = Image.new("L", (WP, HP), 0)
rd = ImageDraw.Draw(rays)
rng = np.random.default_rng(7)
for i in range(10):
    top = 0.02 + 0.105 * i + rng.uniform(-0.02, 0.02)
    wdt = rng.uniform(0.014, 0.042)
    skew = rng.uniform(0.06, 0.26)
    rd.polygon([(top * WP, -0.02 * HP), ((top + wdt) * WP, -0.02 * HP),
                ((top + wdt + skew) * WP, 1.02 * HP), ((top + skew) * WP, 1.02 * HP)],
               fill=int(rng.uniform(40, 80)))
rays = rays.filter(ImageFilter.GaussianBlur(0.020 * WP))
bg = over(bg, (0.82, 0.98, 1.00), a(rays) * 0.055)

# 水面波纹
waves = Image.new("L", (WP, HP), 0)
wd = ImageDraw.Draw(waves)
for k in range(12):
    base = 0.015 + 0.012 * k
    pts = [((x / 159) * WP, (base + 0.005 * np.sin(x / 12.0 + k)) * HP) for x in range(160)]
    wd.line(pts, fill=int(85 - 5 * k), width=int(2.0 * S))
waves = waves.filter(ImageFilter.GaussianBlur(0.005 * WP))
bg = over(bg, (0.88, 0.99, 1.00), a(waves) * 0.30)

# ---------------------------------------------------------------- 海豚
body_m = mask_from(BODY, blur=0.0009 * WP, closed=True, smooth=False)
dorsal_m = mask_from(DORSAL, blur=0.0008 * WP, closed=True, smooth=True)
fluke_m = mask_from(FLUKE, blur=0.0008 * WP, closed=True, smooth=True)
pect_m = mask_from(PECT, blur=0.0008 * WP, closed=True, smooth=True)

if "--masks" in sys.argv:
    for nm, mm in [("body", body_m), ("dorsal", dorsal_m), ("fluke", fluke_m), ("pect", pect_m)]:
        bb = mm.getbbox()
        print("  %-7s bbox(norm) x %.3f-%.3f y %.3f-%.3f  area %.2f%%"
              % (nm, bb[0] / WP, bb[2] / WP, bb[1] / HP, bb[3] / HP,
                 (np.asarray(mm, np.float32).mean() / 255.0) * 100), flush=True)

body_a, dorsal_a, fluke_a, pect_a = a(body_m), a(dorsal_m), a(fluke_m), a(pect_m)
all_a = np.clip(body_a + dorsal_a + fluke_a + pect_a, 0, 1)

# 体色：背深腹浅（中性灰蓝，避免与海水撞色）
# 体色：背深腹浅（银灰），相对躯体纵向范围 0.338~0.605 做映射
BODY_Y0, BODY_Y1 = 0.335, 0.610
body_col = vgrad([
    (0.00, (0.13, 0.16, 0.20)),
    (0.10, (0.17, 0.20, 0.25)),
    (0.24, (0.25, 0.29, 0.34)),
    (0.40, (0.38, 0.43, 0.49)),
    (0.56, (0.55, 0.60, 0.66)),
    (0.72, (0.72, 0.77, 0.81)),
    (0.88, (0.87, 0.90, 0.93)),
    (1.00, (0.96, 0.97, 0.98)),
], y0=BODY_Y0, y1=BODY_Y1)

# 环境光衰减：左上更亮
shade = np.clip(0.86 + 0.34 * (0.40 - yn) / 0.28 + 0.10 * (0.45 - xn), 0.62, 1.16)
body_col = np.clip(body_col * shade[..., None], 0, 1)
over(bg, body_col, body_a)

# 腹部高光（下颌到胸鳍之间）
belly = Image.new("L", (WP, HP), 0)
bl_pts = spline([(0.105, 0.530), (0.16, 0.556), (0.24, 0.566), (0.34, 0.560),
                 (0.44, 0.545), (0.40, 0.520), (0.30, 0.520), (0.20, 0.518)],
                samples=24, closed=True)
ImageDraw.Draw(belly).polygon(bl_pts, fill=255)
belly_a = a(belly.filter(ImageFilter.GaussianBlur(0.016 * WP))) * body_a * 0.55
over(bg, (1.0, 1.0, 1.0), belly_a)

# 背脊反光
hi = Image.new("L", (WP, HP), 0)
hi_pts = [(axis_x(u) * WP, (surface_top(u) + 0.012) * HP) for u in np.linspace(0.13, 0.97, 120)]
ImageDraw.Draw(hi).line(hi_pts, fill=255, width=int(0.009 * WP), joint="curve")
hi_a = a(hi.filter(ImageFilter.GaussianBlur(0.006 * WP))) * body_a * 0.26
over(bg, (0.93, 0.99, 1.0), hi_a)

# 鳍：同色系略深，附一层投影
FIN_COL = vgrad([
    (0.00, (0.11, 0.14, 0.18)),
    (0.20, (0.19, 0.23, 0.28)),
    (0.42, (0.32, 0.37, 0.43)),
    (0.62, (0.50, 0.55, 0.61)),
    (0.82, (0.68, 0.73, 0.78)),
    (1.00, (0.85, 0.89, 0.92)),
], y0=BODY_Y0, y1=BODY_Y1)


def fin(mask_a, dark=0.92, shadow=(0.006, 0.010), shadow_a=0.30):
    sh = Image.fromarray((np.clip(mask_a, 0, 1) * 255).astype(np.uint8))
    sh = sh.transform(sh.size, Image.AFFINE,
                      (1, 0, -shadow[0] * WP, 0, 1, shadow[1] * HP))
    over(bg, (0.04, 0.12, 0.22),
         a(sh.filter(ImageFilter.GaussianBlur(0.010 * WP))) * shadow_a)
    over(bg, np.clip(FIN_COL * dark, 0, 1), mask_a)


fin(fluke_a, 0.90, shadow=(0.010, 0.006), shadow_a=0.22)
fin(dorsal_a, 0.92, shadow=(0.004, 0.012), shadow_a=0.25)
fin(pect_a, 0.96, shadow=(0.010, 0.014), shadow_a=0.34)

# 轮廓线（背光剪影感）
m_img = Image.fromarray((all_a * 255).astype(np.uint8))
edge = np.clip(all_a - a(m_img.filter(ImageFilter.MinFilter(7))), 0, 1)
edge = a(Image.fromarray((edge * 255).astype(np.uint8))
         .filter(ImageFilter.GaussianBlur(0.0015 * WP)))
over(bg, (0.03, 0.09, 0.17), edge * 0.50)

# 顶部轮廓光
rim = np.clip(all_a - a(m_img.filter(ImageFilter.MinFilter(11))), 0, 1)
rim = rim * np.clip((0.46 - yn) / 0.10, 0, 1)
rim = a(Image.fromarray((np.clip(rim, 0, 1) * 255).astype(np.uint8))
        .filter(ImageFilter.GaussianBlur(0.005 * WP)))
over(bg, (0.70, 0.95, 1.00), rim * 0.50)

# ---------------------------------------------------------------- 细节：眼 / 嘴 / 呼吸孔
def at_body(u, frac):
    """取体表上（顶=0，底=1）某个纵向相对位置的归一化坐标。"""
    return axis_x(u), surface_top(u) + (surface_bot(u) - surface_top(u)) * frac


u_eye = 0.150
ex_n, ey_n = at_body(u_eye, 0.30)
ex_n += 0.006
er = 0.0110

eye = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(eye).ellipse([(ex_n - er) * WP, (ey_n - er * 0.95) * HP,
                             (ex_n + er) * WP, (ey_n + er * 0.95) * HP], fill=255)
over(bg, (0.03, 0.06, 0.11), a(eye.filter(ImageFilter.GaussianBlur(0.0007 * WP))) * 0.96)

glint = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(glint).ellipse([(ex_n - er * 0.70) * WP, (ey_n - er * 0.72) * HP,
                               (ex_n - er * 0.10) * WP, (ey_n - er * 0.10) * HP], fill=255)
over(bg, (1, 1, 1), a(glint.filter(ImageFilter.GaussianBlur(0.0013 * WP))) * 0.95)

# 嘴线：从吻端沿下颌向后（保持在体表内侧）
mouth_u = np.linspace(0.010, 0.140, 60)
mouth_pts = [(at_body(u, 0.62 + 0.25 * u)[0] * WP,
              at_body(u, 0.62 + 0.25 * u)[1] * HP) for u in mouth_u]
mouth = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(mouth).line(mouth_pts, fill=255, width=int(0.0036 * WP), joint="curve")
over(bg, (0.08, 0.14, 0.22),
     a(mouth.filter(ImageFilter.GaussianBlur(0.0011 * WP))) * 0.55)

# 呼吸孔
u_bl = 0.185
bl_n = at_body(u_bl, 0.06)
blow = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(blow).ellipse([(bl_n[0] - 0.007) * WP, (bl_n[1] - 0.005) * HP,
                              (bl_n[0] + 0.007) * WP, (bl_n[1] + 0.005) * HP], fill=255)
over(bg, (0.09, 0.16, 0.24), a(blow.filter(ImageFilter.GaussianBlur(0.0018 * WP))) * 0.45)

# 胸鳍基部阴影（增加体积感）
pit = Image.new("L", (WP, HP), 0)
ImageDraw.Draw(pit).ellipse([(axis_x(0.16)) * WP, (surface_bot(0.16) - 0.016) * HP,
                             (axis_x(0.34)) * WP, (surface_bot(0.34) + 0.020) * HP], fill=255)
over(bg, (0.10, 0.16, 0.24),
     a(pit.filter(ImageFilter.GaussianBlur(0.012 * WP))) * body_a * 0.28)

# ---------------------------------------------------------------- 环境元素
bubbles = Image.new("L", (WP, HP), 0)
bd = ImageDraw.Draw(bubbles)
rng = np.random.default_rng(21)
for _ in range(52):
    cx, cy = rng.uniform(0.02, 0.99), rng.uniform(0.05, 0.98)
    r = rng.uniform(0.0020, 0.0085) * WP
    bd.ellipse([cx * WP - r, cy * HP - r, cx * WP + r, cy * HP + r],
               outline=int(rng.uniform(130, 240)), width=max(2, int(r * 0.15)))
over(bg, (0.90, 0.99, 1.00), a(bubbles.filter(ImageFilter.GaussianBlur(0.0009 * WP))) * 0.60)

fish = Image.new("L", (WP, HP), 0)
fd = ImageDraw.Draw(fish)
rng2 = np.random.default_rng(99)
for _ in range(12):
    fx, fy = rng2.uniform(0.05, 0.30), rng2.uniform(0.66, 0.92)
    s_ = rng2.uniform(0.008, 0.017)
    fd.polygon([(fx * WP, fy * HP), ((fx + s_ * 1.5) * WP, (fy - s_ * 0.36) * HP),
                ((fx + s_ * 2.3) * WP, fy * HP), ((fx + s_ * 1.5) * WP, (fy + s_ * 0.36) * HP)],
               fill=190)
    fd.polygon([((fx + s_ * 2.2) * WP, fy * HP),
                ((fx + s_ * 2.9) * WP, (fy - s_ * 0.40) * HP),
                ((fx + s_ * 2.9) * WP, (fy + s_ * 0.40) * HP)], fill=190)
over(bg, (0.02, 0.10, 0.20), a(fish.filter(ImageFilter.GaussianBlur(0.005 * WP))) * 0.40)

# 暗角
r2 = (xn - 0.5) ** 2 / 0.32 + (yn - 0.46) ** 2 / 0.36
bg *= np.clip(1.0 - 0.40 * np.clip(r2, 0, 1.5) ** 1.4, 0, 1)[..., None]

# ---------------------------------------------------------------- 输出
out = Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8)).resize((W, H), Image.LANCZOS)
out.save("dolphin_vector.png")
print("saved dolphin_vector.png", out.size, flush=True)

if "--masks" in sys.argv:
    body_m.resize((W, H), Image.LANCZOS).save("debug_body_mask.png")
    sil = Image.fromarray((np.clip(all_a, 0, 1) * 255).astype(np.uint8))
    cols, rows = 120, 34
    small = np.asarray(sil.resize((cols, rows), Image.BILINEAR)) > 100
    print("\n海豚轮廓:")
    for y in range(rows):
        print("".join("#" if small[y, x] else "." for x in range(cols)))
    # 采样躯体上的实际颜色，便于核对明暗层次
    out_px = np.asarray(out)
    mask_s = np.asarray(body_m.resize((W, H), Image.LANCZOS)) > 128
    print("\n躯体像素统计: 均值RGB=%s  亮度范围 %.0f~%.0f"
          % (np.round(out_px[mask_s].mean(axis=0), 1),
             out_px[mask_s].mean(axis=1).min(), out_px[mask_s].mean(axis=1).max()))
    cols_band = np.asarray(Image.fromarray(mask_s).resize((8, 8), Image.BILINEAR)) > 120
    print("8x8 采样点 RGB:")
    for j in range(8):
        row = []
        for i in range(8):
            if mask_s[100 + j * 75, 160 + i * 140]:
                row.append("%02x%02x%02x" % tuple(out_px[100 + j * 75, 160 + i * 140]))
            else:
                row.append("   ---  ")
        print("  " + " ".join(row))
