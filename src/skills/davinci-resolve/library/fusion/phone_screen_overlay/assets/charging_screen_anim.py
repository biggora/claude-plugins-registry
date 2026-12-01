"""Animated "phone is charging" screen as a ProRes 4444 clip with alpha.

Draws every frame with pycairo (anti-aliased) and pipes raw BGRA to ffmpeg. The picture is
drawn on a W x H canvas whose aspect should match the tracked display quad as seen by the
camera (not the physical phone), then stretched to the output size so the Fusion
CornerPositioner can map the full frame onto the quad.

Run with a Python that has pycairo (e.g. C:\\Program Files\\Inkscape\\bin\\python.exe, flag -I):

    python -I charging_screen_anim.py --out F:\\work\\charging_anim.mov --frames 500 --fps 25 \
        --width 1208 --height 2340 --out-size 3840x2160 --start-pct 78 --end-pct 80.4

--layer base draws ONLY what does not depend on the charge level (background, clock, empty battery outline, ring track, bolt, "Charging",
dots, footer). The level-dependent parts (battery fill, progress arc, shimmer, percent number, time to full) are live Fusion nodes built by
tools/charge_layer.py, so the percent is a setting of the composition (edit the Text+ node), not baked into 300 MB of PNGs.

Animation (--layer full): progress ring grows, a shimmer travels along the arc, the bolt pulses with a glow,
the percent number and the remaining time tick over, the dots and the footer breathe.
"""
import argparse
import math
import subprocess

import cairo

FFMPEG = r"C:\Portable\ffmpeg\bin\ffmpeg.exe"
GREEN = (0.169, 0.890, 0.561)
TRACK = (0.106, 0.176, 0.267)


def rounded_rect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def text(ctx, s, cx, y, size, color, bold=False, alpha=1.0, align="center"):
    ctx.select_font_face("Segoe UI", cairo.FONT_SLANT_NORMAL,
                         cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    ext = ctx.text_extents(s)
    x = cx - ext.width / 2 - ext.x_bearing if align == "center" else cx
    ctx.set_source_rgba(color[0], color[1], color[2], alpha)
    ctx.move_to(x, y)
    ctx.show_text(s)


def smooth(t):
    return t * t * (3 - 2 * t)


def draw_frame(ctx, W, H, i, n, start_pct, end_pct, layer="full"):
    full = layer == "full"
    t = i / max(n - 1, 1)
    pct = start_pct + (end_pct - start_pct) * t
    cx, cy, R = W / 2, 980.0, 310.0
    # background and breathing glow behind the ring
    bg = cairo.LinearGradient(0, 0, 0, H)
    bg.add_color_stop_rgb(0, 0.051, 0.102, 0.169)
    bg.add_color_stop_rgb(1, 0.008, 0.020, 0.039)
    ctx.set_source(bg)
    ctx.paint()
    breath = 0.5 + 0.5 * math.sin(2 * math.pi * i / 75.0)
    glow = cairo.RadialGradient(cx, cy, 40, cx, cy, 620)
    glow.add_color_stop_rgba(0, GREEN[0], GREEN[1], GREEN[2], 0.10 + 0.08 * breath)
    glow.add_color_stop_rgba(1, GREEN[0], GREEN[1], GREEN[2], 0.0)
    ctx.set_source(glow)
    ctx.arc(cx, cy, 620, 0, 2 * math.pi)
    ctx.fill()
    # status bar
    text(ctx, "9:41", 64, 120, 62, (1, 1, 1), bold=True, align="left")
    bx, by = W - 180, 76
    ctx.set_source_rgb(1, 1, 1)
    ctx.set_line_width(5)
    rounded_rect(ctx, bx, by, 72, 40, 8)
    ctx.stroke()
    ctx.rectangle(bx + 74, by + 12, 6, 16)
    ctx.fill()
    if full:
        ctx.set_source_rgb(*GREEN)
        rounded_rect(ctx, bx + 5, by + 5, 62 * min(pct / 100.0, 1.0), 30, 5)
        ctx.fill()
    # ring: track, progress, travelling shimmer
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_width(34)
    ctx.set_source_rgb(*TRACK)
    ctx.arc(cx, cy, R, 0, 2 * math.pi)
    ctx.stroke()
    if full:
        a0 = -math.pi / 2
        a1 = a0 + 2 * math.pi * pct / 100.0
        ctx.set_source_rgb(*GREEN)
        ctx.arc(cx, cy, R, a0, a1)
        ctx.stroke()
        # shimmer: bright segment sweeps from the start to the end of the arc every 60 frames
        ph = (i % 60) / 60.0
        seg = 0.16
        s0 = a0 + (a1 - a0) * smooth(ph)
        fade = math.sin(math.pi * ph)
        for k, (wd, al) in enumerate(((44, 0.10), (36, 0.30), (30, 0.60))):
            ctx.set_line_width(wd)
            ctx.set_source_rgba(0.85, 1.0, 0.93, al * fade)
            ctx.arc(cx, cy, R, max(a0, s0 - seg * (a1 - a0) / 2), min(a1, s0 + seg * (a1 - a0) / 2))
            ctx.stroke()
    # bolt with pulsing glow
    pulse = 0.5 + 0.5 * math.sin(2 * math.pi * i / 30.0)
    bolt = [(629, 790), (534, 980), (602, 980), (578, 1170), (676, 972), (609, 972)]
    bolt = [(x - 604 + cx, y) for x, y in bolt]
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for wd, al in ((46, 0.05), (32, 0.09), (20, 0.14), (10, 0.20)):
        ctx.set_source_rgba(GREEN[0], GREEN[1], GREEN[2], al * (0.5 + pulse))
        ctx.set_line_width(wd)
        ctx.move_to(*bolt[0])
        for p in bolt[1:]:
            ctx.line_to(*p)
        ctx.close_path()
        ctx.stroke()
    ctx.set_source_rgb(*GREEN)
    ctx.move_to(*bolt[0])
    for p in bolt[1:]:
        ctx.line_to(*p)
    ctx.close_path()
    ctx.fill()
    if full:
        # percent number with cross-fade when the integer changes
        whole = int(pct)
        frac = pct - whole
        shown, alpha_new = whole, 1.0
        if frac < 0.03 and whole > int(start_pct):
            k = frac / 0.03
            text(ctx, f"{whole - 1}%", cx, 1560, 200, (1, 1, 1), bold=True, alpha=1 - smooth(k))
            alpha_new = smooth(k)
        text(ctx, f"{shown}%", cx, 1560, 200, (1, 1, 1), bold=True, alpha=alpha_new)
    # "Charging" + three breathing dots
    text(ctx, "Charging", cx, 1735, 74, (0.725, 0.784, 0.855))
    for d in range(3):
        a = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(2 * math.pi * (i / 30.0 - d / 3.0)))
        ctx.set_source_rgba(0.725, 0.784, 0.855, a)
        ctx.arc(cx - 36 + d * 36, 1790, 7, 0, 2 * math.pi)
        ctx.fill()
    if full:
        total = 72 - int(round(3 * t))
        text(ctx, f"{total // 60} h {total % 60:02d} min until full", cx, 1880, 52, (0.435, 0.514, 0.600))
    # footer
    text(ctx, "Solar charging active", cx, H - 110, 46, (0.435, 0.514, 0.600), alpha=0.7 + 0.3 * breath)
    # front camera punch hole
    ctx.set_source_rgb(0, 0, 0)
    ctx.arc(cx, 64, 22, 0, 2 * math.pi)
    ctx.fill()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--frames", type=int, default=500)
    ap.add_argument("--fps", type=int, default=25)
    ap.add_argument("--width", type=int, default=1208)
    ap.add_argument("--height", type=int, default=2340)
    ap.add_argument("--out-size", default="3840x2160", help="stretched output size WxH")
    ap.add_argument("--start-pct", type=float, default=78.0)
    ap.add_argument("--end-pct", type=float, default=80.4)
    ap.add_argument("--layer", choices=["full", "base"], default="full", help="base = without the charge-level parts (they are live Fusion nodes)")
    ap.add_argument("--corner", type=float, default=90.0, help="corner radius of the screen")
    ap.add_argument("--png-frame", type=int, default=-1, help="only write this frame as PNG next to --out")
    a = ap.parse_args()
    W, H = a.width, a.height
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    ctx = cairo.Context(surf)
    if a.png_frame >= 0:
        ctx.save()
        rounded_rect(ctx, 0, 0, W, H, a.corner)
        ctx.clip()
        draw_frame(ctx, W, H, a.png_frame, a.frames, a.start_pct, a.end_pct, a.layer)
        ctx.restore()
        surf.write_to_png(a.out + ".png")
        return
    ow, oh = a.out_size.split("x")
    if a.out.lower().endswith(".png"):
        # PNG sequence (use a printf pattern such as anim_%04d.png). This is the format the Fusion
        # Loader reads reliably; the ProRes 4444 variant below rendered black in a Loader (21.2).
        codec = ["-vf", f"scale={ow}:{oh}:flags=lanczos,format=rgba", "-c:v", "png"]
    else:
        codec = ["-vf", f"scale={ow}:{oh}:flags=lanczos,format=yuva444p10le",
                 "-c:v", "prores_ks", "-profile:v", "4444", "-alpha_bits", "16", "-vendor", "apl0"]
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra",
           "-s", f"{W}x{H}", "-r", str(a.fps), "-i", "-"] + codec + [a.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(a.frames):
        ctx.save()
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)
        rounded_rect(ctx, 0, 0, W, H, a.corner)
        ctx.clip()
        draw_frame(ctx, W, H, i, a.frames, a.start_pct, a.end_pct, a.layer)
        ctx.restore()
        surf.flush()
        proc.stdin.write(bytes(surf.get_data()))
        if i % 100 == 0:
            print("frame", i, flush=True)
    proc.stdin.close()
    proc.wait()
    print("done", a.out)


if __name__ == "__main__":
    main()
