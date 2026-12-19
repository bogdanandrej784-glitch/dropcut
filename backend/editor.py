"""Сборка эдитов на чистом FFmpeg: кроп, цветокоррекция, эффекты, текст, субтитры."""
from __future__ import annotations

import functools
import json
import math
import os
import random
import subprocess
from pathlib import Path

FPS = 30
FFMPEG = os.getenv("FFMPEG_BIN", "ffmpeg")
FFPROBE = os.getenv("FFPROBE_BIN", "ffprobe")
THREADS = os.getenv("FFMPEG_THREADS", "2")
X264_PRESET = os.getenv("X264_PRESET", "veryfast")
STYLES_DIR = Path(__file__).parent / "styles"
FORMATS = {"1:1": (1080, 1080), "9:16": (1080, 1920)}
POSITIONS = ("tl", "tr", "bl", "br", "c")
BASE = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]

FONTS_THIN = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-ExtraLight.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]
FONTS_REG = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


class ProcessingError(Exception):
    """Ошибка, текст которой безопасно показать пользователю."""


# ───────────────────────── FFmpeg-утилиты ─────────────────────────
def _run(cmd: list[str], what: str) -> None:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise ProcessingError("На сервере не установлен FFmpeg.") from exc
    if p.returncode != 0:
        tail = " | ".join(p.stderr.strip().splitlines()[-5:])
        raise ProcessingError(f"{what}: FFmpeg не смог обработать файл. {tail}")


def probe(path: str | Path) -> dict:
    try:
        p = subprocess.run(
            [FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
            capture_output=True, text=True,
        )
    except FileNotFoundError as exc:
        raise ProcessingError("На сервере не установлен FFmpeg.") from exc
    info = {"ok": False, "has_video": False, "has_audio": False, "duration": 0.0}
    if p.returncode != 0:
        return info
    data = json.loads(p.stdout or "{}")
    streams = data.get("streams", [])
    info["has_video"] = any(
        s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic") for s in streams
    )
    info["has_audio"] = any(s.get("codec_type") == "audio" for s in streams)
    try:
        info["duration"] = float(data.get("format", {}).get("duration") or 0)
    except ValueError:
        pass
    info["ok"] = True
    return info


@functools.lru_cache(maxsize=None)
def has_filter(name: str) -> bool:
    try:
        out = subprocess.run([FFMPEG, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return False
    return any(len(ln.split()) > 1 and ln.split()[1] == name for ln in out.splitlines())


def extract_analysis_wav(track: str, out: str) -> None:
    _run(BASE + ["-i", track, "-vn", "-ac", "1", "-ar", "22050", "-t", "480", out], "Извлечение звука")


def make_thumb(video: str, t: float, out: str) -> None:
    _run(BASE + ["-ss", f"{max(t, 0):.2f}", "-i", video, "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "4", out],
         "Превью")


def _font(thin: bool) -> str:
    for c in FONTS_THIN if thin else FONTS_REG:
        if os.path.exists(c):
            return f"fontfile={c}"
    return "font=Sans"


# ───────────────────────── Пресеты и настройки ─────────────────────────
def load_styles() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(STYLES_DIR.glob("*.json"))}


def normalize_settings(raw: dict) -> tuple[dict, dict]:
    styles = load_styles()
    sid = raw.get("style") if raw.get("style") in styles else "mono_drop"
    style = styles[sid]
    d = style["defaults"]

    def flag(key: str) -> bool:
        return bool(raw.get(key, d.get(key, False)))

    try:
        variants = int(raw.get("variants", 1))
    except (TypeError, ValueError):
        variants = 1
    it, wm = raw.get("intro_text") or {}, raw.get("watermark") or {}
    try:
        opacity = min(1.0, max(0.1, float(wm.get("opacity", 0.6))))
    except (TypeError, ValueError):
        opacity = 0.6
    clean = lambda s, n: " ".join(str(s or "").split())[:n]  # noqa: E731
    st = {
        "style": sid,
        "format": raw.get("format") if raw.get("format") in FORMATS else "9:16",
        "variants": variants if variants in (1, 3, 5) else 1,
        "bw": flag("bw"), "vignette_grain": flag("vignette_grain"), "flash": flag("flash"),
        "zoom_shake": flag("zoom_shake"), "flip_intro": flag("flip_intro"),
        "outro_black": flag("outro_black"), "random": bool(raw.get("random", True)),
        "subtitles": bool(raw.get("subtitles", False)),
        "intro_text": {"enabled": bool(it.get("enabled", False)), "text": clean(it.get("text"), 28)},
        "watermark": {
            "enabled": bool(wm.get("enabled", False)), "text": clean(wm.get("text"), 32), "opacity": opacity,
            "position": wm.get("position") if wm.get("position") in POSITIONS else "tl",
        },
    }
    return st, style


# ───────────────────────── Планирование ─────────────────────────
def plan_window(an: dict, style: dict) -> dict:
    """Какой кусок трека берём: интро перед дропом + тело после."""
    drop, dur = an["drop"], an["duration"]
    a_start = max(0.0, drop - style["intro"]["target_seconds"])
    drop_rel = drop - a_start
    has_intro = drop_rel >= 1.2
    if not has_intro:  # трек начинается прямо с дропа
        a_start, drop_rel = drop, 0.0
    total = min(drop_rel + style["body"]["max_seconds"], dur - a_start)
    total = math.floor(total * FPS) / FPS
    if total < 4:
        raise ProcessingError("После найденного дропа слишком мало музыки. Возьмите трек подлиннее.")
    return {"a_start": a_start, "drop_rel": drop_rel, "total": total, "has_intro": has_intro}


def plan_cuts(beats_rel: list[float], start: float, total: float, bpm: float, style: dict, rng: random.Random) -> list[float]:
    body = style["body"]
    pattern, min_cut = body["cut_pattern"], body["min_cut"]
    grid = [b for b in beats_rel if b > start + 0.12]
    if len(grid) < 4:
        spb = 60.0 / min(max(bpm, 80.0), 180.0)
        grid = [start + spb * k for k in range(1, int((total - start) / spb) + 1)]
    cuts, last, j = [], start, -1
    pi = rng.randrange(len(pattern))
    while True:
        j += pattern[pi % len(pattern)]
        pi += 1
        if j >= len(grid):
            break
        t = grid[j]
        while t - last < min_cut and j + 1 < len(grid):
            j += 1
            t = grid[j]
        if t > total - 0.4:
            break
        cuts.append(t)
        last = t
    return cuts


def plan_shots(win: dict, an: dict, style: dict, st: dict, rng: random.Random) -> list[dict]:
    total_f, drop_f = round(win["total"] * FPS), round(win["drop_rel"] * FPS)
    intro, body = style["intro"], style["body"]
    accent_kind = body["accent"] if st["zoom_shake"] else None
    shots: list[dict] = []
    body_start = 0
    if win["has_intro"]:
        n_clips = 1 if win["drop_rel"] < 4.2 else intro["max_clips"]
        edges = [0] + ([round(drop_f * 0.55)] if n_clips == 2 else []) + [drop_f]
        for i in range(n_clips):
            shots.append({"f0": edges[i], "f1": edges[i + 1], "kind": "intro", "accent": None,
                          "flip_f": 0, "fade_in": i == 0, "fade_out": i < n_clips - 1})
        if st["flip_intro"] and win["drop_rel"] >= 2.5:
            shots[0]["flip_f"] = round(intro["flip_seconds"] * FPS)
        body_start = drop_f
    beats_rel = [b - win["a_start"] for b in an["beats"] if 0 <= b - win["a_start"] < win["total"]]
    cuts = plan_cuts(beats_rel, body_start / FPS, win["total"], an["bpm"], style, rng)
    edges_f = [body_start]
    for t in cuts:
        f = round(t * FPS)
        if f - edges_f[-1] >= 5 and total_f - f >= 8:
            edges_f.append(f)
    edges_f.append(total_f)
    for k in range(len(edges_f) - 1):
        accent = None
        if accent_kind and ((k == 0 and body["accent_first"]) or rng.random() < body["accent_prob"]):
            accent = accent_kind
        shots.append({"f0": edges_f[k], "f1": edges_f[k + 1], "kind": "body", "accent": accent,
                      "flip_f": 0, "fade_in": False, "fade_out": False})
    return shots


class ClipPicker:
    def __init__(self, clips: list[dict], rng: random.Random, shuffle: bool):
        self.clips, self.rng, self.shuffle = clips, rng, shuffle
        self.queue: list[dict] = []
        self.last: dict | None = None

    def next(self) -> dict:
        if not self.queue:
            q = list(self.clips)
            if self.shuffle:
                self.rng.shuffle(q)
            if self.last is not None and len(q) > 1 and q[0] is self.last:
                q.append(q.pop(0))
            self.queue = q
        self.last = self.queue.pop(0)
        return self.last


# ───────────────────────── Фильтры сегмента ─────────────────────────
def _scale_zoom(W: int, H: int, zexpr: str) -> str:
    return (f"scale=w='trunc({W}*{zexpr}/2)*2':h='trunc({H}*{zexpr}/2)*2':eval=frame,crop={W}:{H}")


def _segment_vf(W: int, H: int, frames: int, *, flip: bool, accent: str | None, drift: float,
                slow_zoom: float, fade_in: bool, fade_out: bool, fade_d: float) -> str:
    f = [f"fps={FPS}", "setpts=PTS-STARTPTS", "tpad=stop_mode=clone:stop_duration=2",
         f"scale={W}:{H}:force_original_aspect_ratio=increase", f"crop={W}:{H}", "setsar=1"]
    if flip:
        f.append("hflip,vflip")
    if accent == "glitch_zoom":
        f.append(_scale_zoom(W, H, "(1.02+0.14*exp(-n/5))"))
        if has_filter("rgbashift"):
            f.append("rgbashift=rh=-14:bh=14:gv=6:enable='lt(n,5)'")
        f.append("eq=brightness=0.08:contrast=1.35:enable='lt(n,3)'")
    elif accent == "shake_zoom":
        f.append(f"scale=w='trunc({W}*(1.06+0.10*exp(-n/6))/2)*2':h='trunc({H}*(1.06+0.10*exp(-n/6))/2)*2':eval=frame")
        f.append(f"crop={W}:{H}:x='(in_w-out_w)/2+22*exp(-n/6)*sin(n*2.3)':y='(in_h-out_h)/2+16*exp(-n/5)*cos(n*2.9)'")
    elif slow_zoom > 0:
        f.append(_scale_zoom(W, H, f"(1+{slow_zoom}*n/{max(frames, 1)})"))
    elif drift > 0:
        f.append(_scale_zoom(W, H, f"(1+{drift}*n/{max(frames, 1)})"))
    if fade_in:
        f.append(f"fade=t=in:st=0:d={fade_d}")
    if fade_out:
        f.append(f"fade=t=out:st={max(frames / FPS - fade_d, 0):.3f}:d={fade_d}")
    f.append("format=yuv420p")
    return ",".join(f)


def _encode_piece(out: Path, clip: dict, start: float, loop: bool, frames: int, vf: str) -> None:
    cmd = BASE + (["-stream_loop", "-1"] if loop else []) + [
        "-ss", f"{start:.3f}", "-i", clip["path"], "-an", "-vf", vf, "-frames:v", str(frames), "-r", str(FPS),
        "-c:v", "libx264", "-preset", X264_PRESET, "-crf", "20", "-pix_fmt", "yuv420p", "-threads", THREADS, str(out),
    ]
    _run(cmd, "Нарезка клипа")


def _render_shot(i: int, shot: dict, picker: ClipPicker, W: int, H: int, style: dict, st: dict,
                 rng: random.Random, workdir: Path) -> list[Path]:
    n = shot["f1"] - shot["f0"]
    clip = picker.next()
    need = n / FPS + 0.15
    loop = clip["duration"] < need
    start = 0.0 if loop else rng.uniform(0, max(0.0, clip["duration"] - need))
    intro, body = style["intro"], style["body"]
    is_intro = shot["kind"] == "intro"
    common = dict(
        slow_zoom=intro["slow_zoom"] if is_intro else 0.0,
        drift=body.get("drift_zoom", 0.0) if (not is_intro and st["zoom_shake"]) else 0.0,
        fade_d=intro["fade"],
    )
    pieces = []
    k = shot["flip_f"]
    if k and n - k >= 8:
        pieces.append(dict(frames=k, start=start, flip=True, accent=None, fade_in=shot["fade_in"], fade_out=False))
        pieces.append(dict(frames=n - k, start=start + k / FPS, flip=False,
                           accent=body["accent"] if st["zoom_shake"] else None,
                           fade_in=False, fade_out=shot["fade_out"]))
    else:
        pieces.append(dict(frames=n, start=start, flip=False, accent=shot["accent"],
                           fade_in=shot["fade_in"], fade_out=shot["fade_out"]))
    outs = []
    for j, p in enumerate(pieces):
        out = workdir / f"seg_{i:03d}_{j}.mp4"
        vf = _segment_vf(W, H, p["frames"], flip=p["flip"], accent=p["accent"],
                         fade_in=p["fade_in"], fade_out=p["fade_out"], **common)
        _encode_piece(out, clip, p["start"], loop, p["frames"], vf)
        outs.append(out)
    return outs


# ───────────────────────── Финальный проход ─────────────────────────
def _spaced(text: str) -> str:
    return "   ".join(" ".join(w) for w in text.upper().split())


def _wm_xy(pos: str) -> str:
    return {
        "tl": "x=w*0.04:y=h*0.05", "tr": "x=w-text_w-w*0.04:y=h*0.05",
        "bl": "x=w*0.04:y=h-text_h-h*0.06", "br": "x=w-text_w-w*0.04:y=h-text_h-h*0.06",
        "c": "x=(w-text_w)/2:y=(h-text_h)/2",
    }[pos]


def _final_vf(W: int, H: int, win: dict, style: dict, st: dict, ass: str | None, workdir: Path) -> str:
    f = [style["grade_bw"] if st["bw"] else style["grade_color"]]
    if st["vignette_grain"]:
        f += [style["vignette"], style["grain"]]
    f.append("format=yuv420p")
    D, total = win["drop_rel"], win["total"]
    if st["flash"] and D >= 0.5:
        for a, b, al in ((0, 0.07, 0.95), (0.07, 0.14, 0.6), (0.14, 0.26, 0.3)):
            f.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=white@{al}:t=fill:enable='between(t,{D + a:.3f},{D + b:.3f})'")
    it = st["intro_text"]
    if it["enabled"] and it["text"] and win["has_intro"]:
        t0, t1 = style["intro"]["text_in"], D - style["intro"]["text_gap"]
        if t1 - t0 >= 1.0:
            txt = _spaced(it["text"])
            tf = workdir / "intro.txt"
            tf.write_text(txt, encoding="utf-8")
            fs = int(min(W * style["text"]["size_ratio"], W * 0.88 / (len(txt) * 0.58)))
            fs = max(fs, 24)
            alpha = (f"if(lt(t,{t0}),0,if(lt(t,{t0 + 0.6}),(t-{t0})/0.6,"
                     f"if(lt(t,{t1 - 0.5}),1,max(0,({t1}-t)/0.5))))")
            f.append(f"drawtext={_font(style['text']['thin'])}:textfile={tf}:fontcolor=white:fontsize={fs}:"
                     f"x=(w-text_w)/2:y=(h-text_h)/2:shadowcolor=black@0.45:shadowx=2:shadowy=2:alpha='{alpha}'")
    if ass:
        f.append(f"ass={ass}")
    wm = st["watermark"]
    if wm["enabled"] and wm["text"]:
        wf = workdir / "wm.txt"
        wf.write_text(wm["text"], encoding="utf-8")
        op = wm["opacity"]
        f.append(f"drawtext={_font(False)}:textfile={wf}:fontcolor=white@{op:.2f}:fontsize={int(W * 0.036)}:"
                 f"{_wm_xy(wm['position'])}:shadowcolor=black@{op * 0.5:.2f}:shadowx=1:shadowy=1")
    if st["outro_black"]:
        d = style["outro"]["seconds"]
        f.append(f"fade=t=out:st={total - d:.3f}:d={d}:color=black")
    return ",".join(f)


def build_variant(idx: int, clips: list[dict], track: str, an: dict, win: dict, style: dict, st: dict,
                  ass: str | None, workdir: Path, out_path: Path, rng: random.Random, progress) -> dict:
    """Собирает один готовый MP4. progress(frac) вызывается по ходу работы."""
    W, H = FORMATS[st["format"]]
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    shots = plan_shots(win, an, style, st, rng)
    picker = ClipPicker(clips, rng, shuffle=st["random"] or idx > 0)
    segs: list[Path] = []
    for i, shot in enumerate(shots):
        segs += _render_shot(i, shot, picker, W, H, style, st, rng, workdir)
        progress((i + 1) / (len(shots) + 1))
    lst = workdir / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in segs), encoding="utf-8")
    joined = workdir / "joined.mp4"
    _run(BASE + ["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)], "Склейка")

    total, a_start = win["total"], win["a_start"]
    af = ["loudnorm=I=-14:TP=-1.5:LRA=11", "aresample=44100", "afade=t=in:st=0:d=0.25"]
    if st["outro_black"]:
        d = style["outro"]["seconds"]
        af.append(f"afade=t=out:st={total - d:.3f}:d={d}")
    cmd = BASE + [
        "-i", str(joined), "-ss", f"{a_start:.3f}", "-t", f"{total:.3f}", "-i", track,
        "-map", "0:v:0", "-map", "1:a:0", "-vf", _final_vf(W, H, win, style, st, ass, workdir), "-af", ",".join(af),
        "-c:v", "libx264", "-preset", X264_PRESET, "-crf", "24", "-maxrate", "8M", "-bufsize", "16M", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", "-threads", THREADS,
        str(out_path),
    ]
    _run(cmd, "Финальный рендер")
    progress(1.0)
    return {"duration": total, "size": out_path.stat().st_size}


# ───────────────────────── Субтитры (faster-whisper) ─────────────────────────
_whisper = None


def whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def _ass_time(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def transcribe_to_ass(track: str, win: dict, st: dict, workdir: Path) -> tuple[str | None, str | None]:
    """Возвращает (путь к .ass или None, предупреждение или None)."""
    global _whisper
    if not whisper_available():
        return None, "Авто-субтитры пропущены: на сервере не установлен faster-whisper."
    from faster_whisper import WhisperModel

    wav = workdir / "sub.wav"
    _run(BASE + ["-ss", f"{win['a_start']:.3f}", "-t", f"{win['total']:.3f}", "-i", track, "-vn", "-ac", "1",
                 "-ar", "16000", str(wav)], "Подготовка речи")
    if _whisper is None:
        _whisper = WhisperModel(os.getenv("WHISPER_MODEL", "tiny"), device="cpu", compute_type="int8")
    segments, _ = _whisper.transcribe(str(wav), word_timestamps=True, vad_filter=True)
    words = [(w.start, w.end, w.word.strip()) for s in segments for w in (s.words or []) if w.word.strip()]
    if not words:
        return None, "Речь в треке не найдена — субтитры не добавлены."

    chunks, i = [], 0
    while i < len(words):
        a = words[i]
        if i + 1 < len(words) and len(a[2]) + len(words[i + 1][2]) <= 12 and words[i + 1][0] - a[1] < 0.3:
            b = words[i + 1]
            chunks.append((a[0], b[1], f"{a[2]} {b[2]}"))
            i += 2
        else:
            chunks.append((a[0], a[1], a[2]))
            i += 1
    W, H = FORMATS[st["format"]]
    fs, margin_v = int(W * 0.058), int(H * (0.14 if H > W else 0.09))
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Default,DejaVu Sans,{fs},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,"
        f"{int(fs * 0.28)},0,2,60,60,{margin_v},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for s, e, text in chunks:
        text = text.upper().replace("{", "").replace("}", "").replace("\\", "")
        lines.append(f"Dialogue: 0,{_ass_time(s)},{_ass_time(max(e, s + 0.25))},Default,,0,0,0,,{text}")
    out = workdir / "subs.ass"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(out), None


# ───────────────────────── Описание и хэштеги ─────────────────────────
def make_caption(style: dict, idx: int, rng: random.Random) -> dict:
    base = ["#anime", "#animeedit", "#amv", "#fyp", "#foryou", "#viral"]
    tags = base + style["hashtags"]
    rng.shuffle(tags)
    chosen = list(dict.fromkeys(["#animeedit", "#fyp"] + tags))[:8]
    caps = style["captions"]
    return {"caption": caps[idx % len(caps)], "hashtags": chosen}
