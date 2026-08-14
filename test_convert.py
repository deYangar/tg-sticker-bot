import os
import subprocess
from PIL import Image

import convert

# 1) 静态 webp -> png
Image.new("RGBA", (100, 100), (255, 0, 0, 255)).save("/tmp/t.webp", "WEBP")
out = convert.webp_to_png("/tmp/t.webp", "/tmp/t.png")
print("webp->png:", "OK" if os.path.exists(out) else "FAIL", out)

# 2) 视频 webm -> gif
subprocess.run(
    ["ffmpeg", "-f", "lavfi", "-i", "color=c=red:s=100x100:d=1",
     "-c:v", "libvpx-vp9", "-y", "/tmp/t.webm"],
    check=True, capture_output=True,
)
out2 = convert.webm_to_gif("/tmp/t.webm", "/tmp/t.gif")
print("webm->gif:", "OK" if os.path.exists(out2) else "FAIL", out2)

# 3) 动画 tgs -> gif（构造一个极简 tgs：gzip 压缩的 Lottie JSON）
import gzip
import json
lottie = {
    "v": "5.5.7", "fr": 30, "ip": 0, "op": 30, "w": 100, "h": 100,
    "nm": "test", "ddd": 0, "assets": [],
    "layers": [{
        "ddd": 0, "ind": 1, "ty": 4, "nm": "shape", "sr": 1,
        "ks": {"o": {"a": 0, "k": 100}, "r": {"a": 0, "k": 0},
               "p": {"a": 0, "k": [50, 50, 0]}, "a": {"a": 0, "k": [0, 0, 0]},
               "s": {"a": 0, "k": [100, 100, 100]}},
        "ao": 0, "shapes": [{
            "ty": "rc", "d": 1, "s": {"a": 0, "k": [80, 80]},
            "p": {"a": 0, "k": [0, 0]}, "r": {"a": 0, "k": 0},
            "nm": "rect", "mn": "ADBE Vector Shape - Rect",
        }], "ip": 0, "op": 30, "st": 0, "bm": 0,
    }],
}
with gzip.open("/tmp/t.tgs", "wt", encoding="utf-8") as f:
    json.dump(lottie, f)
try:
    out3 = convert.tgs_to_gif("/tmp/t.tgs", "/tmp/t.gif")
    print("tgs->gif:", "OK" if os.path.exists(out3) else "FAIL", out3)
except Exception as e:
    print("tgs->gif: FAIL", repr(e))
