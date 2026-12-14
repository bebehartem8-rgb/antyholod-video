#!/usr/bin/env python3
"""Щоденний генератор Reels для «Антихолод».

Бере фото і відео з --src (рекурсивно), збирає --n вертикальних роликів 9:16
з шаблоном (хук зверху, бейджі, картка з назвою і закликом), пише queue.json
для Make.

  python3 gen/make_reels.py --src sources --out out --n 10 --date 2026-12-14 \
      --base-url https://raw.githubusercontent.com/OWNER/REPO/media
"""
import argparse, json, os, random, subprocess, tempfile
from pathlib import Path

import cv2
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
ROOT = Path(__file__).resolve().parent.parent
FONT = str(ROOT / "gen" / "Montserrat.ttf")
ACCENT = (255, 196, 0)
DARK = (17, 17, 17)
WHITE = (255, 255, 255)
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mov", ".mp4", ".m4v"}


def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def font(size, weight="Bold"):
    f = ImageFont.truetype(FONT, size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def wrap(d, text, f, max_w):
    out, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= max_w:
            cur = t
        else:
            out.append(cur); cur = w
    if cur:
        out.append(cur)
    return out


def make_overlay(c, hook, path):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    # хук зверху
    f = font(56, "ExtraBold")
    lines = wrap(d, hook.upper(), f, W - 150)[:3]
    lh = 66
    box_h = 60 + lh * len(lines)
    d.rounded_rectangle((40, 110, W - 40, 110 + box_h), 36, fill=ACCENT + (255,))
    y = 110 + 30
    for ln in lines:
        d.text((W / 2, y + lh / 2), ln, font=f, fill=DARK, anchor="mm"); y += lh
    # бейджі
    fb = font(34, "SemiBold")
    x, y = 40, 110 + box_h + 22
    for b in c["badges"][:2]:
        tw = d.textlength(b, font=fb) + 44
        if x + tw + 40 > W - 40:
            x, y = 40, y + 72
        d.rounded_rectangle((x, y, x + tw + 40, y + 60), 30, fill=(0, 0, 0, 170))
        cx, cy = x + 34, y + 30
        d.line([(cx - 11, cy), (cx - 3, cy + 9), (cx + 12, cy - 9)], fill=ACCENT, width=6, joint="curve")
        d.text((x + 60, y + 30), b, font=fb, fill=WHITE, anchor="lm")
        x += tw + 56
    # картка знизу
    d.rounded_rectangle((40, 1500, W - 40, 1830), 40, fill=(0, 0, 0, 200))
    ft = font(48, "Bold")
    y = 1540
    for ln in wrap(d, c["product"], ft, W - 160)[:2]:
        d.text((80, y), ln, font=ft, fill=WHITE); y += 60
    d.text((80, y + 14), c["cta_video"], font=font(54, "ExtraBold"), fill=ACCENT)
    d.text((80, y + 86), c["cta_video_sub"], font=font(36, "SemiBold"), fill=WHITE)
    ov.save(path)


def probe_duration(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(p)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def still_from_photo(src, out):
    img = cv2.imread(str(src))
    if img is None:
        return False
    h, w = img.shape[:2]
    s = max(W / w, H / h)
    bg = cv2.resize(img, (max(1, int(w * s) // 4), max(1, int(h * s) // 4)), interpolation=cv2.INTER_AREA)
    bg = cv2.GaussianBlur(bg, (0, 0), 12)
    bg = cv2.resize(bg, (int(w * s), int(h * s)))
    y0, x0 = (bg.shape[0] - H) // 2, (bg.shape[1] - W) // 2
    bg = cv2.convertScaleAbs(bg[y0:y0 + H, x0:x0 + W], alpha=0.6)
    s2 = min((W - 60) / w, 1100 / h)
    fg = cv2.resize(img, (int(w * s2), int(h * s2)), interpolation=cv2.INTER_AREA)
    fy, fx = 390 + (1100 - fg.shape[0]) // 2, (W - fg.shape[1]) // 2
    bg[fy:fy + fg.shape[0], fx:fx + fg.shape[1]] = fg
    cv2.imwrite(str(out), bg, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return True


ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "4500k",
       "-bufsize", "9000k", "-pix_fmt", "yuv420p", "-r", str(FPS)]


def finish(video_in, overlay, out, dur):
    """Накладає шаблон, додає тиху AAC-доріжку (вимога Instagram), faststart."""
    run(["ffmpeg", "-y", "-i", str(video_in), "-loop", "1", "-i", str(overlay),
         "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-filter_complex", "[0:v][1:v]overlay=0:0:shortest=1,format=yuv420p[v]",
         "-map", "[v]", "-map", "2:a", "-t", f"{dur:.2f}", *ENC,
         "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", str(out)])


def reel_from_videos(rng, videos, tmp, overlay, out, segs=4, seg_len=2.6):
    parts = []
    pool = videos[:]
    rng.shuffle(pool)
    for i, v in enumerate(pool[:segs] if len(pool) >= segs else [rng.choice(videos) for _ in range(segs)]):
        dur = probe_duration(v)
        start = rng.uniform(0.5, max(0.6, dur - seg_len - 0.5)) if dur > seg_len + 1 else 0
        p = tmp / f"seg{i}.mp4"
        run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{seg_len}", "-i", str(v),
             "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}",
             "-an", *ENC, str(p)])
        parts.append(p)
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    joined = tmp / "joined.mp4"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])
    finish(joined, overlay, out, segs * seg_len)


def reel_from_photos(rng, photos, tmp, overlay, out, n=4, slide=3.0, fade=0.5):
    stills = []
    for i, p in enumerate(rng.sample(photos, min(n, len(photos)))):
        s = tmp / f"s{i}.jpg"
        if still_from_photo(p, s):
            stills.append(s)
    frames = int(slide * FPS)
    cmd = ["ffmpeg", "-y"]
    for s in stills:
        cmd += ["-loop", "1", "-t", str(slide), "-i", str(s)]
    fl = []
    for i in range(len(stills)):
        z = "min(zoom+0.0009,1.08)" if i % 2 == 0 else "if(eq(on,0),1.08,max(zoom-0.0009,1.0))"
        fl.append(f"[{i}:v]scale={W*2}:{H*2},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                  f":d={frames}:s={W}x{H}:fps={FPS},setsar=1,format=yuv420p[v{i}]")
    last, off = "v0", slide - fade
    for i in range(1, len(stills)):
        fl.append(f"[{last}][v{i}]xfade=transition=fade:duration={fade}:offset={off:.2f}[x{i}]")
        last, off = f"x{i}", off + slide - fade
    total = slide * len(stills) - fade * (len(stills) - 1)
    raw = tmp / "slides.mp4"
    run(cmd + ["-filter_complex", ";".join(fl), "-map", f"[{last}]", "-t", f"{total:.2f}", *ENC, str(raw)])
    finish(raw, overlay, out, total)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--date", required=True)
    ap.add_argument("--base-url", default="")
    ap.add_argument("--photo-share", type=float, default=0.3)
    a = ap.parse_args()

    c = json.loads((ROOT / "content.json").read_text(encoding="utf-8"))
    src, out = Path(a.src), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    files = [p for p in src.rglob("*") if p.is_file()]
    photos = sorted(p for p in files if p.suffix.lower() in PHOTO_EXT)
    videos = sorted(p for p in files if p.suffix.lower() in VIDEO_EXT)
    if not photos and not videos:
        raise SystemExit("Немає фото/відео в --src: перевір доступ до папок Google Диска")
    rng = random.Random(a.date)
    hooks = c["hooks"][:]
    rng.shuffle(hooks)

    items = []
    n_photo = round(a.n * a.photo_share) if photos else 0
    if not videos:
        n_photo = a.n
    kinds = ["photo"] * n_photo + ["video"] * (a.n - n_photo)
    rng.shuffle(kinds)
    for i, kind in enumerate(kinds):
        hook = hooks[i % len(hooks)]
        rid = f"{a.date}-{i+1:02d}"
        name = f"{rid}.mp4"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ovl = tmp / "ovl.png"
            make_overlay(c, hook, ovl)
            if kind == "photo":
                reel_from_photos(rng, photos, tmp, ovl, out / name)
            else:
                reel_from_videos(rng, videos, tmp, ovl, out / name)
        body = rng.choice(c["bodies"])
        caption = f"{hook}\n\n{body}\n\n{c['cta_caption']}\n\n📞 {c['phone']}\n\n{c['hashtags']}"
        title = f"{hook} | Зимовий намет на ліжко".replace("<", "").replace(">", "")[:100]
        desc = (f"{hook}\n\n{body}\n\nЗамовити: {c['site']}\nТелефон: {c['phone']}\n"
                f"Безкоштовна доставка, оплата при отриманні.\n\n{c['hashtags']} #shorts").replace("<", "").replace(">", "")
        items.append({"id": rid, "file": name, "url": f"{a.base_url.rstrip('/')}/{name}" if a.base_url else name,
                      "kind": kind, "hook": hook, "caption": caption, "yt_title": title,
                      "yt_description": desc[:5000], "instagram": i % 2 == 0})
        print("made", name, kind, hook, flush=True)
    (out / "queue.json").write_text(json.dumps({"date": a.date, "items": items}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")


if __name__ == "__main__":
    main()
