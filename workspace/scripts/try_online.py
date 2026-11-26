"""尝试使用免费的在线文生图服务（pollinations.ai）生成海豚图片。"""
import sys
import time
import urllib.parse
import urllib.request

PROMPT = ("a huge bottlenose dolphin leaping out of the deep blue ocean, "
          "splash of water, golden sunlight, realistic wildlife photography, "
          "ultra detailed, 8k")

url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(PROMPT)
       + "?width=1280&height=832&nologo=true&model=flux&seed=7")
print("URL:", url)
t0 = time.time()
try:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    data = urllib.request.urlopen(req, timeout=180).read()
    out = sys.argv[1] if len(sys.argv) > 1 else "dolphin_online.jpg"
    with open(out, "wb") as f:
        f.write(data)
    print("OK", len(data), "bytes", round(time.time() - t0, 1), "s ->", out)
except Exception as e:  # noqa: BLE001
    print("FAIL", type(e).__name__, e)
