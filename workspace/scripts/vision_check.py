"""调用 pollinations 的 OpenAI 兼容文本接口，让视觉模型描述图片内容（用于核验）。"""
import base64
import json
import sys
import urllib.request

QUESTION = ("Describe this image in 3 short English sentences. "
            "Say explicitly what the main subject is, whether it is a dolphin, "
            "and whether the dolphin looks anatomically correct, plus the overall style.")

BASE = "https://text.pollinations.ai/openai"


def ask(path):
    b64 = base64.b64encode(open(path, "rb").read()).decode()
    mime = "image/png" if path.lower().endswith("png") else "image/jpeg"
    payload = {
        "model": "openai",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": QUESTION},
                {"type": "image_url",
                 "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}},
            ],
        }],
        "max_tokens": 300,
    }
    req = urllib.request.Request(
        BASE, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    try:
        resp = json.loads(urllib.request.urlopen(req, timeout=180).read().decode())
        print("=== " + path)
        print(resp["choices"][0]["message"]["content"].strip())
    except Exception as e:  # noqa: BLE001
        body = getattr(e, "read", lambda: b"")()
        print("=== " + path + "  FAILED", type(e).__name__, e, body[:300])


for p in sys.argv[1:]:
    ask(p)
