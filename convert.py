"""Telegram 贴图格式转换工具。

三种贴图格式的转换路径：
- 静态 webp  -> png  (ImageMagick)
- 动画 tgs   -> gif  (rlottie-python + gifsicle)
- 视频 webm   -> gif  (ffmpeg + gifsicle)
"""
import shutil
import subprocess
from pathlib import Path


def _run(cmd, check=False):
    """执行外部命令，返回 CompletedProcess。"""
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def _magick_bin():
    """检测 ImageMagick 命令：IM7 用 magick，IM6 用 convert。"""
    if shutil.which("magick"):
        return "magick"
    return "convert"


def webp_to_png(src, dst):
    """静态贴图 webp -> png（取第一帧）。"""
    _run([_magick_bin(), f"{src}[0]", str(dst)], check=True)
    return dst


def webm_to_gif(src, dst):
    """视频贴图 webm -> gif（ffmpeg 双 pass 调色板）。"""
    _run([
        "ffmpeg", "-c:v", "libvpx-vp9", "-i", str(src), "-hide_banner",
        "-lavfi", "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=atkinson",
        "-gifflags", "-transdiff", "-gifflags", "-offsetting",
        "-loglevel", "error", "-y", str(dst),
    ], check=True)
    _optimize_gif(dst)
    return dst


def tgs_to_gif(src, dst):
    """动画贴图 tgs -> gif（rlottie 渲染）。"""
    from rlottie_python import LottieAnimation
    anim = LottieAnimation.from_tgs(str(src))
    anim.save_animation(str(dst))
    _optimize_gif(dst)
    return dst


def video_to_gif(src, dst):
    """通用视频（MP4 等）→ gif（ffmpeg 双 pass 调色板，自动检测编解码）。"""
    _run([
        "ffmpeg", "-i", str(src), "-hide_banner",
        "-lavfi", "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=atkinson",
        "-gifflags", "-transdiff", "-gifflags", "-offsetting",
        "-loglevel", "error", "-y", str(dst),
    ], check=True)
    _optimize_gif(dst)
    return dst


def _optimize_gif(path):
    """gifsicle 压缩优化（尽力而为，失败不影响主流程）。"""
    try:
        _run(["gifsicle", "--batch", "-O2", "--lossy=60", str(path)])
    except Exception:
        pass


def convert_sticker(src, kind):
    """按贴图类型转换，返回转换后的文件路径。

    kind: "webp" | "tgs" | "webm"
    """
    src = Path(src)
    if kind == "webp":
        dst = src.with_suffix(".png")
        webp_to_png(src, dst)
    elif kind == "tgs":
        dst = src.with_suffix(".gif")
        tgs_to_gif(src, dst)
    elif kind == "webm":
        dst = src.with_suffix(".gif")
        webm_to_gif(src, dst)
    else:
        raise ValueError(f"unknown sticker kind: {kind}")
    return dst
