"""从 hf-mirror 下载 CLIP ViT-B/32 并做零样本识别，核验图片主体是否为海豚。"""
import os
import sys

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "0")

import torch  # noqa: E402
from PIL import Image  # noqa: E402
from transformers import CLIPModel, CLIPProcessor  # noqa: E402

MODEL = "openai/clip-vit-base-patch32"

LABELS = [
    "a photo of a bottlenose dolphin underwater",
    "a photo of a shark",
    "a photo of a whale",
    "a photo of a fish",
    "a photo of empty ocean water",
    "a photo of a boat",
    "a drawing of a dolphin",
    "a drawing of a fish",
    "a cartoon animal",
]

print("loading model ...", flush=True)
model = CLIPModel.from_pretrained(MODEL, dtype=torch.float32)
proc = CLIPProcessor.from_pretrained(MODEL)
model.eval()
print("model ready", flush=True)


def run(paths):
    images = [Image.open(p).convert("RGB") for p in paths]
    inputs = proc(text=LABELS, images=images, return_tensors="pt", padding=True)
    with torch.no_grad():
        out = model(**inputs)
    probs = out.logits_per_image.softmax(dim=-1)
    for p, pr in zip(paths, probs):
        print("\n===", p, flush=True)
        for lab, v in sorted(zip(LABELS, pr.tolist()), key=lambda x: -x[1]):
            print("  %-45s %.3f" % (lab, v), flush=True)


if __name__ == "__main__":
    run(sys.argv[1:])
