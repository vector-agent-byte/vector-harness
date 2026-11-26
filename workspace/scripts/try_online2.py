"""并发生成多张候选 AI 海豚图。"""
import concurrent.futures as cf
import os
import urllib.parse
import urllib.request

PROMPTS = {
    "cand_underwater": ("close up photograph of one huge bottlenose dolphin swimming "
                        "underwater, side view, clear blue water, sun rays, sharp focus"),
    "cand_leap": ("a giant dolphin leaping high above the ocean waves, dramatic splash, "
                  "blue sky, professional wildlife photo"),
}
BASE = "https://image.pollinations.ai/prompt/{}?width=1024&height=682&nologo=true&model=flux&seed={}"


def fetch(item):
    name, (prompt, seed) = item
    url = BASE.format(urllib.parse.quote(prompt), seed)
    out = name + ".jpg"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(req, timeout=240).read()
        with open(out, "wb") as f:
            f.write(data)
        return "%s -> %d bytes" % (out, len(data))
    except Exception as e:  # noqa: BLE001
        return "%s FAILED %s %s" % (out, type(e).__name__, e)


jobs = [(k, (v, 100 + i)) for i, (k, v) in enumerate(PROMPTS.items())]
with cf.ThreadPoolExecutor(max_workers=2) as ex:
    for r in ex.map(fetch, jobs):
        print(r)
print(sorted(f for f in os.listdir(".") if f.endswith(".jpg")))
