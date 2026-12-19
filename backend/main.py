"""FastAPI-бэкенд: приём клипов и трека, фоновая сборка эдитов, прогресс и выдача MP4."""
from __future__ import annotations

import json
import logging
import os
import random
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import List

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

import audio_analyzer
import editor
from editor import ProcessingError

log = logging.getLogger("anime-edit")
logging.basicConfig(level=logging.INFO)

DATA_DIR = Path(os.getenv("DATA_DIR", "/tmp/anime_edit_jobs"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
JOB_TTL = int(os.getenv("JOB_TTL_MINUTES", "180")) * 60
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_MB", "700")) * 1024 * 1024
MIN_CLIP_SEC = 0.6
ALLOWED_VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".3gp", ".avi"}
ALLOWED_TRACK_EXT = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac", ".mp4", ".mov", ".m4v", ".webm", ".mkv"}

JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
SLOT = threading.Semaphore(int(os.getenv("MAX_PARALLEL_JOBS", "1")))

app = FastAPI(title="Anime Edit MVP")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ───────────────────────── Вспомогательное ─────────────────────────
def _update(job_id: str, **kw) -> None:
    with LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(kw)


def _public(job: dict) -> dict:
    keys = ("id", "status", "progress", "message", "error", "warnings", "results")
    return {k: job[k] for k in keys}


def _get_job(job_id: str) -> dict:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Задача не найдена. Возможно, сервер перезапускался или файлы уже удалены.")
    return job


def _save_upload(up: UploadFile, dest: Path, counter: list[int]) -> None:
    with dest.open("wb") as f:
        while chunk := up.file.read(1024 * 1024):
            counter[0] += len(chunk)
            if counter[0] > MAX_UPLOAD:
                raise HTTPException(413, f"Слишком большой объём файлов (максимум {MAX_UPLOAD // 1024 // 1024} МБ).")
            f.write(chunk)


def _ext(name: str | None, allowed: set[str], default: str) -> str:
    ext = Path(name or "").suffix.lower()
    return ext if ext in allowed else default


def _sweeper() -> None:
    while True:
        time.sleep(600)
        now = time.time()
        with LOCK:
            old = [j for j, v in JOBS.items() if v["status"] in ("done", "error") and now - v["created"] > JOB_TTL]
        for j in old:
            shutil.rmtree(DATA_DIR / j, ignore_errors=True)
            with LOCK:
                JOBS.pop(j, None)
        for d in DATA_DIR.iterdir():  # «осиротевшие» папки после перезапуска
            if d.is_dir() and d.name not in JOBS and now - d.stat().st_mtime > JOB_TTL:
                shutil.rmtree(d, ignore_errors=True)


threading.Thread(target=_sweeper, daemon=True).start()


# ───────────────────────── Обработка ─────────────────────────
def _run_job(job_id: str) -> None:
    job = JOBS[job_id]
    jdir = DATA_DIR / job_id
    work, out_dir = jdir / "work", jdir / "out"
    work.mkdir(exist_ok=True)
    out_dir.mkdir(exist_ok=True)
    st, style = job["_st"], job["_style"]
    names = job["_names"]

    def step(p: int, msg: str) -> None:
        _update(job_id, status="running", progress=p, message=msg)

    step(2, "Проверка файлов…")
    clips = []
    for path, name in zip(job["_clip_paths"], names):
        info = editor.probe(path)
        if not info["has_video"]:
            raise ProcessingError(f"Файл «{name}» не похож на видео. Выберите видео из галереи.")
        if info["duration"] < MIN_CLIP_SEC:
            raise ProcessingError(f"Клип «{name}» слишком короткий (меньше {MIN_CLIP_SEC} с).")
        clips.append({"path": str(path), "duration": info["duration"], "name": name})

    track = str(job["_track_path"])
    tinfo = editor.probe(track)
    if not tinfo["ok"]:
        raise ProcessingError("Не удалось прочитать трек. Выберите MP3 или MP4 со звуком.")
    if not tinfo["has_audio"]:
        raise ProcessingError("В выбранном файле нет звука. Выберите MP3 или MP4 со звуковой дорожкой.")

    step(6, "Извлечение звука…")
    wav = work / "analysis.wav"
    editor.extract_analysis_wav(track, str(wav))

    step(12, "Поиск дропа и битов…")
    an = audio_analyzer.analyze(str(wav))
    win = editor.plan_window(an, style)
    warnings = []
    if not an["drop_confident"]:
        warnings.append("Чёткий дроп не найден — выбрано ближайшее подходящее место по биту.")

    ass = None
    if st["subtitles"]:
        step(22, "Распознавание речи для субтитров…")
        ass, warn = editor.transcribe_to_ass(track, win, st, work)
        if warn:
            warnings.append(warn)

    n = st["variants"]
    results = []
    base_seed = random.SystemRandom().randrange(1 << 30)
    for i in range(n):
        lo = 28 + 68 * i / n
        span = 68 / n
        label = f"Сборка вариантов… ({i + 1} из {n})"
        step(int(lo), label)
        rng = random.Random(base_seed + i * 7919 if st["random"] else 13 + i * 7919)
        out = out_dir / f"v{i + 1}.mp4"
        info = editor.build_variant(
            i, clips, track, an, win, style, st, ass, work / f"v{i + 1}", out, rng,
            lambda frac, lo=lo, span=span, label=label: step(int(lo + span * frac), label),
        )
        editor.make_thumb(str(out), min(win["total"] - 0.3, win["drop_rel"] + 0.4), str(out_dir / f"v{i + 1}.jpg"))
        cap = editor.make_caption(style, i, rng)
        results.append({
            "n": i + 1, "title": f"Вариант {i + 1}", "duration": round(info["duration"], 1),
            "size_mb": round(info["size"] / 1024 / 1024, 1),
            "video": f"/api/jobs/{job_id}/video/{i + 1}", "download": f"/api/jobs/{job_id}/download/{i + 1}",
            "thumb": f"/api/jobs/{job_id}/thumb/{i + 1}", **cap,
        })
    _update(job_id, status="done", progress=100, message="Готово", results=results, warnings=warnings,
            bpm=an["bpm"], drop=an["drop"])


def _worker(job_id: str) -> None:
    jdir = DATA_DIR / job_id
    try:
        _update(job_id, message="В очереди…")
        with SLOT:
            _run_job(job_id)
    except ProcessingError as exc:
        _update(job_id, status="error", error=str(exc), message="Ошибка")
        shutil.rmtree(jdir / "out", ignore_errors=True)
    except Exception as exc:  # noqa: BLE001
        log.exception("job %s failed", job_id)
        _update(job_id, status="error", error=f"Внутренняя ошибка сервера: {exc}", message="Ошибка")
        shutil.rmtree(jdir / "out", ignore_errors=True)
    finally:  # временные файлы убираем всегда; готовые MP4 остаются в out/
        shutil.rmtree(jdir / "work", ignore_errors=True)
        shutil.rmtree(jdir / "in", ignore_errors=True)


# ───────────────────────── API ─────────────────────────
@app.get("/")
def root():
    return {"service": "anime-edit-mvp", "docs": "/docs"}


@app.get("/api/health")
def health():
    return {"ok": True, "ffmpeg": bool(shutil.which(editor.FFMPEG)), "whisper": editor.whisper_available()}


@app.get("/api/styles")
def styles():
    return [{"id": k, "name": v["name"], "defaults": v["defaults"]} for k, v in editor.load_styles().items()]


@app.post("/api/jobs")
def create_job(clips: List[UploadFile] = File(...), track: UploadFile = File(...), settings: str = Form("{}")):
    if not 2 <= len(clips) <= 12:
        raise HTTPException(400, f"Нужно от 2 до 12 клипов, а выбрано {len(clips)}.")
    try:
        raw = json.loads(settings or "{}")
        if not isinstance(raw, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Некорректные настройки монтажа.")
    st, style = editor.normalize_settings(raw)

    job_id = uuid.uuid4().hex[:12]
    jdir = DATA_DIR / job_id
    (jdir / "in").mkdir(parents=True)
    counter, clip_paths = [0], []
    try:
        for i, up in enumerate(clips):
            p = jdir / "in" / f"clip_{i:02d}{_ext(up.filename, ALLOWED_VIDEO_EXT, '.mp4')}"
            _save_upload(up, p, counter)
            clip_paths.append(p)
        track_path = jdir / "in" / f"track{_ext(track.filename, ALLOWED_TRACK_EXT, '.mp3')}"
        _save_upload(track, track_path, counter)
    except Exception:
        shutil.rmtree(jdir, ignore_errors=True)
        raise

    job = {
        "id": job_id, "status": "queued", "progress": 0, "message": "В очереди…", "error": None,
        "warnings": [], "results": [], "created": time.time(),
        "_st": st, "_style": style, "_clip_paths": clip_paths, "_track_path": track_path,
        "_names": [(c.filename or f"клип {i + 1}") for i, c in enumerate(clips)],
    }
    with LOCK:
        JOBS[job_id] = job
    threading.Thread(target=_worker, args=(job_id,), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    return _public(_get_job(job_id))


def _result_file(job_id: str, n: int, ext: str) -> Path:
    _get_job(job_id)
    p = DATA_DIR / job_id / "out" / f"v{n}.{ext}"
    if not p.exists():
        raise HTTPException(404, "Файл не найден.")
    return p


@app.get("/api/jobs/{job_id}/video/{n}")
def video(job_id: str, n: int):
    return FileResponse(_result_file(job_id, n, "mp4"), media_type="video/mp4")


@app.get("/api/jobs/{job_id}/download/{n}")
def download(job_id: str, n: int):
    return FileResponse(_result_file(job_id, n, "mp4"), media_type="video/mp4", filename=f"anime_edit_{n}.mp4")


@app.get("/api/jobs/{job_id}/thumb/{n}")
def thumb(job_id: str, n: int):
    return FileResponse(_result_file(job_id, n, "jpg"), media_type="image/jpeg")


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    with LOCK:
        JOBS.pop(job_id, None)
    shutil.rmtree(DATA_DIR / job_id, ignore_errors=True)
    return {"ok": True}
