import urllib.request

for u in ["https://hf-mirror.com",
          "https://huggingface.co",
          "https://pypi.tuna.tsinghua.edu.cn/simple/torch/"]:
    try:
        print(u, urllib.request.urlopen(u, timeout=15).status, flush=True)
    except Exception as e:  # noqa: BLE001
        print(u, "ERR", type(e).__name__, e, flush=True)
