"""从 ModelScope 镜像多线程下载 CLIP ViT-B/32 权重到 models/clip-vit-base-patch32/。"""
import concurrent.futures as cf
import json
import os
import sys
import time
import urllib.request

REPO = "openai-mirror/clip-vit-base-patch32"
API = "https://www.modelscope.cn/api/v1/models/%s" % REPO
FILE_API = ("https://www.modelscope.cn/api/v1/models/%s/repo"
            "?Revision=master&FilePath=%s")
OUT = os.path.join("models", "clip-vit-base-patch32")
NEED = ["config.json", "preprocessor_config.json", "tokenizer.json",
        "tokenizer_config.json", "special_tokens_map.json", "vocab.json",
        "merges.txt", "pytorch_model.bin"]


def total_size(name):
    req = urllib.request.Request(
        FILE_API % (REPO, name), headers={"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        cr = r.headers.get("Content-Range", "")
        if "/" in cr:
            return int(cr.split("/")[-1])
    return None


def fetch_range(name, start, end):
    req = urllib.request.Request(
        FILE_API % (REPO, name),
        headers={"Range": "bytes=%d-%d" % (start, end), "User-Agent": "Mozilla/5.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def download(name, chunk=1024 * 1024, workers=8):
    path = os.path.join(OUT, name)
    size = total_size(name)
    if size is None:                     # 不支持 Range 的小文件直接下
        data = urllib.request.urlopen(
            urllib.request.Request(FILE_API % (REPO, name),
                                   headers={"User-Agent": "Mozilla/5.0"}), timeout=120).read()
        open(path, "wb").write(data)
        print("  %-28s %8d bytes (single)" % (name, len(data)), flush=True)
        return
    if os.path.exists(path) and os.path.getsize(path) == size:
        print("  %-28s already complete" % name, flush=True)
        return
    ranges = [(i, min(i + chunk, size) - 1) for i in range(0, size, chunk)]
    t0 = time.time()
    with open(path, "wb") as f, cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(fetch_range, name, s, e) for s, e in ranges]
        done_bytes = 0
        for fut in futs:
            blob = fut.result()
            f.write(blob)
            done_bytes += len(blob)
            if done_bytes % (16 * chunk) < chunk:
                el = time.time() - t0
                print("    %s %5.1f%%  %.0f KB/s"
                      % (name, done_bytes / size * 100, done_bytes / 1024 / max(el, 1e-6)),
                      flush=True)
    got = os.path.getsize(path)
    print("  %-28s %8d / %d bytes  %.0fs" % (name, got, size, time.time() - t0), flush=True)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    print("target:", os.path.abspath(OUT), flush=True)
    for n in NEED:
        try:
            print("downloading", n, flush=True)
            download(n)
        except Exception as e:  # noqa: BLE001
            print("  FAILED", n, type(e).__name__, e, flush=True)
            sys.exit(1)
    print("ALL DONE", flush=True)
