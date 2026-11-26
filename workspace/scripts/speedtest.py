import json
import time
import urllib.request

CANDIDATES = [
    "https://www.modelscope.cn/api/v1/models/openai-mirror/clip-vit-base-patch32/repo"
    "?Revision=master&FilePath=pytorch_model.bin",
    "https://www.modelscope.cn/api/v1/models/AI-ModelScope/clip-vit-base-patch32/repo"
    "?Revision=master&FilePath=pytorch_model.bin",
]

for url in CANDIDATES:
    req = urllib.request.Request(url, headers={"Range": "bytes=0-1000000",
                                              "User-Agent": "Mozilla/5.0"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        dt = time.time() - t0
        print("%s\n   -> %d bytes %.1fs %.0f KB/s status=%s ct=%s"
              % (url, len(data), dt, len(data) / 1024 / max(dt, 1e-6), r.status,
                 r.headers.get("Content-Type")), flush=True)
    except Exception as e:  # noqa: BLE001
        print(url, "\n   ERR", type(e).__name__, e, flush=True)
