#!/usr/bin/env python3
"""Щоденний генератор Reels для «Антихолод».

Бере фото і відео з --src (рекурсивно), збирає --n вертикальних роликів 9:16
з шаблоном (хук зверху, бейджі, картка з назвою і закликом), пише queue.json
для Make.

  python3 gen/make_reels.py --src sources --out out --n 10 --date 2026-12-14 \
      --base-url https://raw.githubusercontent.com/OWNER/REPO/media
"""
import argparse, colorsys, json, math, os, random, subprocess, tempfile
from pathlib import Path

import cv2
import numpy as np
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


def hsv(h, s, v):
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, s, v)
    return (int(r * 255), int(g * 255), int(b * 255))


# Запасні відтінки, коли кадр майже без кольору (біло-чорний намет)
FALLBACK_HUES = [210, 175, 22, 265, 145, 340, 195, 35]


def palette_for(img_path, rng):
    """Палітра під конкретне відео: тон беремо з кольорових пікселів кадру."""
    hue = None
    img = cv2.imread(str(img_path)) if img_path else None
    if img is not None:
        small = cv2.resize(img, (72, 128), interpolation=cv2.INTER_AREA)
        hsvimg = cv2.cvtColor(small, cv2.COLOR_BGR2HSV).reshape(-1, 3)
        mask = (hsvimg[:, 1] > 55) & (hsvimg[:, 2] > 50)
        if mask.mean() > 0.06:
            ang = hsvimg[mask, 0].astype("float32") * 2 * math.pi / 180
            w = hsvimg[mask, 1].astype("float32")
            hue = math.degrees(math.atan2((np.sin(ang) * w).sum(), (np.cos(ang) * w).sum())) % 360
    if hue is None:
        hue = rng.choice(FALLBACK_HUES)
    return {
        "hook_bg": hsv(hue, 0.28, 0.96),      # спокійна пастель замість яскраво-жовтого
        "hook_fg": hsv(hue, 0.55, 0.18),
        "ribbon_bg": hsv(hue, 0.85, 0.62),    # насичена смуга «Безкоштовна доставка»
        "ribbon_fg": (255, 255, 255),
        "card_bg": hsv(hue, 0.40, 0.13) + (215,),
        "accent": hsv(hue, 0.30, 1.0),
    }


def draw_truck(d, x, y, col, k=1.0):
    """Проста іконка вантажівки (x, y — лівий верхній кут, висота ~44*k)."""
    d.rounded_rectangle((x, y, x + 44 * k, y + 30 * k), 4 * k, fill=col)
    d.polygon([(x + 46 * k, y + 8 * k), (x + 62 * k, y + 8 * k), (x + 70 * k, y + 18 * k),
               (x + 70 * k, y + 30 * k), (x + 46 * k, y + 30 * k)], fill=col)
    for cx in (x + 14 * k, x + 56 * k):
        d.ellipse((cx - 8 * k, y + 28 * k, cx + 8 * k, y + 44 * k), fill=col)


TOP_Y, TOP_H = 110, 192          # верхня плашка з текстом, що змінюється


def make_top(c, text, path, pal):
    """Одна верхня плашка. "TITLE" — назва товару з виділенням кольором."""
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle((40, TOP_Y, W - 40, TOP_Y + TOP_H), 36, fill=pal["hook_bg"] + (255,))
    if text == "TITLE":
        f1 = font(62, "ExtraBold")
        a_, b_ = c["title_main"].upper(), " " + c["title_rest"].upper()
        wa, wb = d.textlength(a_, font=f1), d.textlength(b_, font=f1)
        x = (W - wa - wb) / 2
        d.text((x, TOP_Y + 62), a_, font=f1, fill=pal["ribbon_bg"], anchor="lm")
        d.text((x + wa, TOP_Y + 62), b_, font=f1, fill=pal["hook_fg"], anchor="lm")
        d.text((W / 2, TOP_Y + 138), c["title_sub"], font=font(42, "Bold"), fill=pal["hook_fg"], anchor="mm")
    else:
        f = font(56, "ExtraBold")
        lines = wrap(d, text.upper(), f, W - 150)[:2]
        lh = 66
        y = TOP_Y + (TOP_H - lh * len(lines)) / 2
        for ln in lines:
            d.text((W / 2, y + lh / 2), ln, font=f, fill=pal["hook_fg"], anchor="mm"); y += lh
    ov.save(path)


def make_overlay(c, texts, tmp, pal):
    """Статичний шаблон + список верхніх плашок, що змінюються. Повертає [base, top1, top2...]."""
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    # велика смуга «БЕЗКОШТОВНА ДОСТАВКА»
    ry = TOP_Y + TOP_H + 24
    d.rounded_rectangle((40, ry, W - 40, ry + 110), 30, fill=pal["ribbon_bg"] + (255,),
                        outline=(255, 255, 255, 255), width=5)
    fr = font(52, "ExtraBold")
    txt = c["delivery"].upper()
    tw = d.textlength(txt, font=fr)
    x0 = (W - (tw + 100)) / 2
    draw_truck(d, x0, ry + 32, pal["ribbon_fg"])
    d.text((x0 + 100, ry + 55), txt, font=fr, fill=pal["ribbon_fg"], anchor="lm")
    # бейджі
    fb = font(34, "SemiBold")
    x, y = 40, ry + 130
    for b in c["badges"][:2]:
        tw = d.textlength(b, font=fb) + 44
        if x + tw + 40 > W - 40:
            x, y = 40, y + 72
        d.rounded_rectangle((x, y, x + tw + 40, y + 60), 30, fill=(0, 0, 0, 170))
        cx, cy = x + 34, y + 30
        d.line([(cx - 11, cy), (cx - 3, cy + 9), (cx + 12, cy - 9)], fill=pal["accent"], width=6, joint="curve")
        d.text((x + 60, y + 30), b, font=fb, fill=WHITE, anchor="lm")
        x += tw + 56
    # картка знизу: назва + телефон (без дубля «оплата при отриманні»)
    d.rounded_rectangle((40, 1560, W - 40, 1830), 40, fill=pal["card_bg"])
    ft = font(48, "Bold")
    y = 1600
    for ln in wrap(d, c["product"], ft, W - 160)[:2]:
        d.text((80, y), ln, font=ft, fill=WHITE); y += 60
    d.text((80, y + 14), c["cta_video"], font=font(54, "ExtraBold"), fill=pal["accent"])
    base = tmp / "base.png"
    ov.save(base)
    tops = []
    for k, t in enumerate(texts):
        tp = tmp / f"top{k}.png"
        make_top(c, t, tp, pal)
        tops.append(tp)
    return [base] + tops


def probe_duration(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(p)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


LABELS = {
    "H": ("ЛІКАРНЯ", "HOSPITAL", (0, 86, 160), "cross"),
    "S": ("УКРИТТЯ", "SHELTER", (0, 122, 61), "arrow"),
    "P": ("ПРИХИСТОК", "SHELTER FOR DISPLACED", (0, 110, 130), "arrow"),
}

# Журнал показів фото між запусками: {ключ фото: [дата останнього показу, кількість показів]}
USED = {}
SEQ = [0]


def photo_key(p):
    return Path(p).stem.split("__")[0]


def pick_photos(rng, photos, n, date):
    """Бере фото, які найдовше не показувались (нові — першими), і одразу позначає їх."""
    pool = photos[:]
    rng.shuffle(pool)
    pool.sort(key=lambda p: (USED.get(photo_key(p), ["", 0])[0], USED.get(photo_key(p), ["", 0])[1]))
    chosen = pool[:min(n, len(pool))]
    for p in chosen:
        k = photo_key(p)
        SEQ[0] += 1
        USED[k] = [f"{date}#{SEQ[0]:05d}", USED.get(k, ["", 0])[1] + 1]
    return chosen


def draw_label(path, code):
    """Табличка-пам'ятка українською та англійською на фото (лікарня / укриття)."""
    if code not in LABELS:
        return
    ua, en, col, icon = LABELS[code]
    im = Image.open(path).convert("RGB")
    d = ImageDraw.Draw(im)
    f1, f2 = font(50, "ExtraBold"), font(34, "SemiBold")
    tw = max(d.textlength(ua, font=f1), d.textlength(en, font=f2))
    bw, bh = int(tw + 170), 140
    x0, y0 = (W - bw) // 2, 1335
    d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), 18, fill=col, outline=(255, 255, 255), width=5)
    ix, iy = x0 + 28, y0 + 28
    d.rounded_rectangle((ix, iy, ix + 84, iy + 84), 10, fill=(255, 255, 255))
    if icon == "cross":
        d.rectangle((ix + 32, iy + 12, ix + 52, iy + 72), fill=(214, 30, 40))
        d.rectangle((ix + 12, iy + 32, ix + 72, iy + 52), fill=(214, 30, 40))
    else:
        d.polygon([(ix + 14, iy + 34), (ix + 48, iy + 34), (ix + 48, iy + 18), (ix + 74, iy + 42),
                   (ix + 48, iy + 66), (ix + 48, iy + 50), (ix + 14, iy + 50)], fill=col)
    d.text((ix + 112, y0 + 22), ua, font=f1, fill=(255, 255, 255))
    d.text((ix + 112, y0 + 82), en, font=f2, fill=(255, 255, 255))
    im.save(path, quality=92)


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
    stem = Path(src).stem
    if "__" in stem:
        draw_label(out, stem.split("__")[-1])
    return True


ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "4500k",
       "-bufsize", "9000k", "-pix_fmt", "yuv420p", "-r", str(FPS)]


MUSIC = []


def finish(video_in, overlays, out, dur, rng=None):
    """Накладає шаблон, додає фонову музику (або тишу), AAC 48 кГц, faststart."""
    if MUSIC and rng is not None:
        track = rng.choice(MUSIC)
        tlen = probe_duration(track)
        off = rng.uniform(0, max(0.0, tlen - dur - 1)) if tlen > dur + 2 else 0
        audio_in = ["-ss", f"{off:.2f}", "-i", str(track)]
    else:
        audio_in = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    ai = len(overlays) + 1
    af = (f"[{ai}:a]volume=0.8,afade=t=in:d=0.5,afade=t=out:st={max(0, dur - 1.2):.2f}:d=1.2[a]"
          if MUSIC and rng is not None else f"[{ai}:a]anull[a]")
    ins = []
    for o in overlays:
        ins += ["-loop", "1", "-i", str(o)]
    tops = len(overlays) - 1
    seg = dur / max(1, tops)
    fl = ["[0:v][1:v]overlay=0:0:shortest=1[b0]"]
    last = "b0"
    for k in range(tops):
        en = f"between(t,{k*seg:.2f},{(k+1)*seg if k < tops-1 else dur+1:.2f})"
        fl.append(f"[{last}][{k+2}:v]overlay=0:0:enable='{en}'[b{k+1}]")
        last = f"b{k+1}"
    fl.append(f"[{last}]format=yuv420p[v]")
    run(["ffmpeg", "-y", "-i", str(video_in), *ins, *audio_in,
         "-filter_complex", ";".join(fl) + f";{af}",
         "-map", "[v]", "-map", "[a]", "-t", f"{dur:.2f}", *ENC,
         "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", str(out)])


def reel_from_videos(rng, videos, tmp, make_ovl, out, segs=4, seg_len=2.6):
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
    frame = tmp / "frame.jpg"
    run(["ffmpeg", "-y", "-ss", f"{segs * seg_len / 2:.2f}", "-i", str(joined), "-frames:v", "1", str(frame)])
    finish(joined, make_ovl(frame), out, segs * seg_len, rng)


def reel_from_photos(rng, photos, tmp, make_ovl, out, n=4, slide=3.0, fade=0.5, date=""):
    stills = []
    for i, p in enumerate(pick_photos(rng, photos, n, date)):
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
    finish(raw, make_ovl(stills[0]), out, total, rng)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--date", required=True)
    ap.add_argument("--base-url", default="")
    ap.add_argument("--photo-share", type=float, default=0.3)
    ap.add_argument("--music", default="")
    ap.add_argument("--used", default="", help="used.json з попереднього запуску (ротація фото без повторів)")
    a = ap.parse_args()
    if a.used and Path(a.used).is_file():
        try:
            USED.update(json.loads(Path(a.used).read_text(encoding="utf-8")))
        except Exception as e:
            print("used.json не прочитано:", e, flush=True)
    print("photos already shown:", len(USED), flush=True)

    c = json.loads((ROOT / "content.json").read_text(encoding="utf-8"))
    # Перевірка на гуманність: жодного образливого слова в текстах роликів і підписів
    banned = [w.lower() for w in c.get("banned_words", [])]
    blob = json.dumps({k: v for k, v in c.items() if k != "banned_words"}, ensure_ascii=False).lower()
    bad = [w for w in banned if w in blob]
    if bad:
        raise SystemExit(f"Заборонені слова в content.json: {bad}")
    src, out = Path(a.src), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    files = [p for p in src.rglob("*") if p.is_file()]
    allphotos = sorted(p for p in files if p.suffix.lower() in PHOTO_EXT)
    gen_photos = [p for p in allphotos if "generated" in p.parts]
    photos = [p for p in allphotos if "generated" not in p.parts]
    videos = sorted(p for p in files if p.suffix.lower() in VIDEO_EXT)
    if a.music and Path(a.music).is_dir():
        MUSIC.extend(sorted(p for p in Path(a.music).iterdir() if p.suffix.lower() in {".mp3", ".wav", ".m4a"}))
    print("music tracks:", len(MUSIC), flush=True)
    if not allphotos and not videos:
        raise SystemExit("Немає фото/відео в --src: перевір доступ до папок Google Диска")
    rng = random.Random(a.date)
    hooks = c["hooks"][:]
    rng.shuffle(hooks)

    items = []
    # Тільки згенеровані схвалені фото, згруповані за сценою (мітка в імені файлу)
    by = {}
    for gp in gen_photos:
        lab = gp.stem.split("__")[-1] if "__" in gp.stem else "N"
        by.setdefault(lab, []).append(gp)
    scenes = [l for l in c["scene_order"] if len(by.get(l, [])) >= 3]
    if not scenes:
        raise SystemExit("Замало згенерованих фото для роликів")
    rng.shuffle(scenes)
    for i in range(a.n):
        lab = scenes[i % len(scenes)]
        group = by[lab]
        b2b = lab != "D"
        rot = c["rotations"].get(lab, c["rotations"]["D"])[:]
        rng.shuffle(rot)
        texts = ["TITLE"] + rot[:2]
        hook = rot[0]
        kind = lab
        rid = f"{a.date}-{i+1:02d}"
        name = f"{rid}.mp4"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cc = dict(c)
            if b2b:
                cc["product"] = c.get("product_b2b", c["product"])
                cc["cta_video"] = c.get("cta_video_b2b", c["cta_video"])

            def make_ovl(frame, texts=texts, tmp=tmp, cc=cc):
                return make_overlay(cc, texts, tmp, palette_for(frame, rng))
            reel_from_photos(rng, group, tmp, make_ovl, out / name, date=a.date)
        body = rng.choice(c["bodies_by_scene"].get(lab) or (c["bodies_b2b"] if b2b else c["bodies"]))
        tags = c["hashtags_by_scene"].get(lab, c["hashtags"])
        b2b_txt = c.get("b2b_line", "")
        caption = f"{hook}\n\n{body}\n\n{c['cta_caption']}\n\n{b2b_txt}\n📞 {c['phone']}\n\n{tags}"
        title = f"{hook} | Утеплений намет для сну".replace("<", "").replace(">", "")[:100]
        desc = (f"{hook}\n\n{body}\n\n{b2b_txt}\nБезкоштовна доставка, оплата при отриманні.\n"
                f"Консультація та замовлення: {c['phone_full']}\n\n{tags}").replace("<", "").replace(">", "")
        items.append({"id": rid, "file": name, "url": f"{a.base_url.rstrip('/')}/{name}" if a.base_url else name,
                      "kind": kind, "hook": hook, "caption": caption, "yt_title": title,
                      "yt_description": desc[:5000], "instagram": i % 2 == 0})
        print("made", name, kind, hook, flush=True)
    (out / "queue.json").write_text(json.dumps({"date": a.date, "items": items}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    (out / "used.json").write_text(json.dumps(USED, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    main()
