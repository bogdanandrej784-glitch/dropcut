"""Локальная проверка без сервера: python smoke_test.py  (нужны ffmpeg и зависимости из requirements.txt)."""
import random
import subprocess
import sys
from pathlib import Path

import audio_analyzer
import editor

out = Path("smoke_out")
out.mkdir(exist_ok=True)


def sh(*a):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *a], check=True)


# Тестовые «аниме-клипы» и трек: тихое интро (синус) + бас-бит 128 BPM после 7 секунд
srcs = ["testsrc2", "smptebars", "mandelbrot", "life"]
for i, s in enumerate(srcs):
    sh("-f", "lavfi", "-i", f"{s}=size=640x360:rate=24", "-t", "8", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out / f"c{i}.mp4"))
sh("-f", "lavfi", "-i", "sine=f=330:d=7,volume=0.05", "-f", "lavfi",
   "-i", "aevalsrc='0.9*sin(2*PI*55*t)*exp(-12*mod(t,0.46875))+0.5*sin(2*PI*3000*t)*exp(-60*mod(t+0.234,0.46875))':d=25:s=22050",
   "-filter_complex", "[0][1]concat=n=2:v=0:a=1", "-ac", "2", str(out / "track.mp3"))

wav = out / "a.wav"
editor.extract_analysis_wav(str(out / "track.mp3"), str(wav))
an = audio_analyzer.analyze(str(wav))
print("BPM", an["bpm"], "drop", an["drop"], "confident", an["drop_confident"], "beats", len(an["beats"]))

clips = [{"path": str(out / f"c{i}.mp4"), "duration": 8.0, "name": f"c{i}"} for i in range(4)]
for style_id, fmt in (("mono_drop", "9:16"), ("voice_drop_shake", "1:1")):
    st, style = editor.normalize_settings({
        "style": style_id, "format": fmt, "variants": 1,
        "intro_text": {"enabled": True, "text": "NO MORE DREAMING"},
        "watermark": {"enabled": True, "text": "@anime.edits", "opacity": 0.6, "position": "tl"},
    })
    st["flip_intro"] = True
    win = editor.plan_window(an, style)
    dst = out / f"{style_id}.mp4"
    info = editor.build_variant(0, clips, str(out / "track.mp3"), an, win, style, st, None,
                                out / f"w_{style_id}", dst, random.Random(1), lambda f: None)
    print(style_id, fmt, info, "OK")
    print(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,r_frame_rate,duration",
                          "-of", "csv=p=0", str(dst)], capture_output=True, text=True).stdout)
