"""串行生成若干张 AI 候选图（pollinations 免费接口并发会被限流）。"""
import time
import urllib.parse
import urllib.request

JOBS = [
    ("cand_side", "a single large bottlenose dolphin swimming underwater, full body "
                  "side view, blue ocean, sun rays from surface, sharp focus, "
                  "wildlife photography", 301),
    ("cand_giant", "an enormous bottlenose dolphin gliding through deep blue water, "
                   "dramatic light rays, bubbles, cinematic, highly detailed, "
                   "professional underwater photography", 302),
]

BASE = ("https://image.pollinations.ai/prompt/{}"
        "?width=1216&height=832&nologo=true&model=flux&seed={}")

for name, prompt, seed in JOBS:
    url = BASE.format(urllib.parse.quote(prompt), seed)
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(req, timeout=300).read()
        with open(name + ".jpg", "wb") as f:
            f.write(data)
        print("%s OK %d bytes %.1fs" % (name, len(data), time.time() - t0), flush=True)
    except Exception as e:  # noqa: BLE001
        print("%s FAILED %s %s" % (name, type(e).__name__, e), flush=True)
    time.sleep(12)
