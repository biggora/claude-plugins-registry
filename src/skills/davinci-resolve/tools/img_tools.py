"""Small verification helpers (ImageMagick + ffmpeg): grid crops, quads, montages, comparison, probes.

    python -I img_tools.py grid     --src frame.png --x 230 --y 830 --w 200 --h 200 --out grid.png [--zoom 4 --step 20]
    python -I img_tools.py quad     --src frame.png --points "x,y x,y x,y x,y" --out q.png [--crop WxH+X+Y]
    python -I img_tools.py montage  --out sheet.jpg --tile 4x3 --geometry 480x270+3+3 a.png b.png ...
    python -I img_tools.py rmse     a.png b.png
    python -I img_tools.py frames   --video clip.mov --first 530 --count 5 --step 100 --scale 1920:-1 --outdir out/
    python -I img_tools.py probe    clip.mov

Any Python works (only the standard library is used).
"""
import argparse
import json
import subprocess
import sys

MAGICK = r"C:\Portable\imageMagick\magick.exe"
FFMPEG = r"C:\Portable\ffmpeg\bin\ffmpeg.exe"
FFPROBE = r"C:\Portable\ffmpeg\bin\ffprobe.exe"


def grid(src, x, y, w, h, out, zoom=4, step=20):
    """Crop a region, magnify it and draw a labelled grid (read corner coordinates from it)."""
    args = [MAGICK, src, "-crop", f"{w}x{h}+{x}+{y}", "+repage", "-scale", f"{zoom * 100}%",
            "-stroke", "#ff00ff", "-strokewidth", "1", "-fill", "none"]
    for gx in range(0, w + 1, step):
        args += ["-draw", f"line {gx * zoom},0 {gx * zoom},{h * zoom}"]
    for gy in range(0, h + 1, step):
        args += ["-draw", f"line 0,{gy * zoom} {w * zoom},{gy * zoom}"]
    args += ["-stroke", "none", "-fill", "yellow", "-pointsize", "16"]
    for gx in range(0, w, 2 * step):
        args += ["-annotate", f"+{gx * zoom + 2}+14", str(x + gx)]
    for gy in range(0, h, 2 * step):
        args += ["-annotate", f"+2+{gy * zoom + 14}", str(y + gy)]
    subprocess.run(args + [out], check=True)


def quad(src, points, out, crop=None, color="red"):
    """Draw a polygon (list of (x, y)) on an image; optional crop 'WxH+X+Y' applied afterwards."""
    poly = " ".join("%.1f,%.1f" % p for p in points)
    args = [MAGICK, src, "-fill", "none", "-stroke", color, "-strokewidth", "1", "-draw", "polygon " + poly]
    if crop:
        args += ["-crop", crop, "+repage"]
    subprocess.run(args + [out], check=True)


def montage(files, out, tile="4x3", geometry="480x270+3+3", label=True):
    args = [MAGICK, "montage"] + (["-label", "%t", "-pointsize", "14"] if label else []) + list(files) + \
           ["-tile", tile, "-geometry", geometry, "-background", "#222", out]
    subprocess.run(args, check=True)


def rmse(a, b):
    """Normalized RMSE between two images of the same size (0 = identical)."""
    p = subprocess.run([MAGICK, "compare", "-metric", "RMSE", a, b, "null:"], capture_output=True, text=True)
    text = (p.stderr or p.stdout).strip()
    return float(text.split("(")[1].rstrip(")")) if "(" in text else float("nan")


def extract_frames(video, first, count, step, scale, outdir):
    """Decode frames first, first+step, ... (source frame numbers) to PNG files."""
    picks = "+".join("eq(n,%d)" % (first + i * step) for i in range(count))
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", video, "-vf",
                    f"select='{picks}',scale={scale}", "-vsync", "0", outdir.rstrip("/\\") + "/frame_%03d.png"], check=True)


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                          "format=duration,size,bit_rate:stream=codec_type,codec_name,profile,width,height,r_frame_rate,pix_fmt",
                          "-of", "json", path], capture_output=True, text=True).stdout
    return json.loads(out)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grid"); g.add_argument("--src", required=True)
    for n in ("x", "y", "w", "h"):
        g.add_argument("--" + n, type=int, required=True)
    g.add_argument("--out", required=True); g.add_argument("--zoom", type=int, default=4); g.add_argument("--step", type=int, default=20)
    q = sub.add_parser("quad"); q.add_argument("--src", required=True); q.add_argument("--points", required=True)
    q.add_argument("--out", required=True); q.add_argument("--crop")
    m = sub.add_parser("montage"); m.add_argument("--out", required=True); m.add_argument("--tile", default="4x3")
    m.add_argument("--geometry", default="480x270+3+3"); m.add_argument("files", nargs="+")
    r = sub.add_parser("rmse"); r.add_argument("a"); r.add_argument("b")
    f = sub.add_parser("frames"); f.add_argument("--video", required=True); f.add_argument("--first", type=int, default=0)
    f.add_argument("--count", type=int, default=4); f.add_argument("--step", type=int, default=100)
    f.add_argument("--scale", default="1920:-1"); f.add_argument("--outdir", required=True)
    p = sub.add_parser("probe"); p.add_argument("path")
    a = ap.parse_args()
    if a.cmd == "grid":
        grid(a.src, a.x, a.y, a.w, a.h, a.out, a.zoom, a.step)
    elif a.cmd == "quad":
        quad(a.src, [tuple(map(float, s.split(","))) for s in a.points.split()], a.out, a.crop)
    elif a.cmd == "montage":
        montage(a.files, a.out, a.tile, a.geometry)
    elif a.cmd == "rmse":
        print(rmse(a.a, a.b))
    elif a.cmd == "frames":
        extract_frames(a.video, a.first, a.count, a.step, a.scale, a.outdir)
    elif a.cmd == "probe":
        print(json.dumps(probe(a.path), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
