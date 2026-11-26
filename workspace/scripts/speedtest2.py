"""测多线程 Range 下载的聚合速度，判断是否值得下载 CLIP 权重。"""
import time
import urllib.request
import concurrent.futures as cf

URL = ("https://www.modelscope.cn/api/v1/models/openai-mirror/clip-vit-base-patch32/repo"
       "?Revision=master&FilePath=pytorch_model.bin")
CHUNK = 512 * 1024
N = 8


def grab(i):
    start = i * CHUNK
    end = start + CHUNK - 1
    req = urllib.request.Request(
        URL, headers={"Range": "bytes=%d-%d" % (start, end), "User-Agent": "Mozilla/5.0"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=90) as r:
        data = r.read()
    return len(data), time.time() - t0


t0 = time.time()
with cf.ThreadPoolExecutor(max_workers=N) as ex:
    res = list(ex.map(grab, range(N)))
dt = time.time() - t0
total = sum(r[0] for r in res)
print("parallel: %d bytes in %.1fs -> %.0f KB/s (aggregate)"
      % (total, dt, total / 1024 / dt), flush=True)
print("per-request KB/s:", [round(r[0] / 1024 / r[1]) for r in res], flush=True)
