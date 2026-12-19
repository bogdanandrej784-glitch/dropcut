"""Анализ трека: BPM, биты и точка главного дропа (librosa)."""
from __future__ import annotations

import numpy as np
import librosa

from editor import ProcessingError

SR = 22050
HOP = 512
MAX_ANALYZE_SEC = 480  # длиннее 8 минут не анализируем


def _norm(x: np.ndarray) -> np.ndarray:
    x = x - np.percentile(x, 5)
    scale = np.percentile(x, 95)
    return np.clip(x / (scale + 1e-9), 0, 1.5)


def _regularize_beats(beats: np.ndarray, duration: float) -> np.ndarray:
    """Приводит сетку к рабочему темпу 0.3–0.75 с между ударами."""
    if len(beats) < 4:
        return np.arange(0.0, duration, 0.5)
    interval = float(np.median(np.diff(beats)))
    if interval > 0.75:  # слишком редко — добавляем середины
        mids = (beats[:-1] + beats[1:]) / 2
        beats = np.sort(np.concatenate([beats, mids]))
    elif interval < 0.3:  # слишком часто — оставляем каждый второй
        beats = beats[::2]
    return beats


def analyze(wav_path: str) -> dict:
    """Возвращает {bpm, beats, drop, drop_confident, duration}."""
    try:
        y, sr = librosa.load(wav_path, sr=SR, mono=True, duration=MAX_ANALYZE_SEC)
    except Exception as exc:  # noqa: BLE001
        raise ProcessingError(f"Не удалось прочитать звук трека: {exc}") from exc

    duration = len(y) / sr
    if duration < 8:
        raise ProcessingError("Трек слишком короткий: нужно минимум 8 секунд.")
    if float(np.max(np.abs(y))) < 0.005:
        raise ProcessingError("В треке только тишина — не удалось найти звук.")

    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    tempo, beat_frames = librosa.beat.beat_track(onset_envelope=onset, sr=sr, hop_length=HOP, units="frames")
    bpm = float(np.atleast_1d(tempo)[0]) or 120.0
    beats = librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP)
    beats = _regularize_beats(np.asarray(beats, dtype=float), duration)
    if len(beats) >= 2:
        bpm = 60.0 / float(np.median(np.diff(beats)))

    # Огибающая «энергии»: громкость + резкость атак + бас
    rms = librosa.feature.rms(y=y, hop_length=HOP)[0]
    stft = np.abs(librosa.stft(y, n_fft=1024, hop_length=HOP))
    bass = stft[librosa.fft_frequencies(sr=sr, n_fft=1024) < 150].mean(axis=0)
    n = min(len(rms), len(onset), len(bass))
    feat = 0.4 * _norm(rms[:n]) + 0.3 * _norm(onset[:n]) + 0.3 * _norm(bass[:n])
    fps = sr / HOP
    k = max(1, int(fps * 0.25))
    smooth = np.convolve(feat, np.ones(k) / k, mode="same")

    def mean(a: int, b: int) -> float:
        a, b = max(0, a), min(n, b)
        return float(smooth[a:b].mean()) if b > a else 0.0

    best_t, best_score = None, -1.0
    for t in beats:
        if t < 2.5 or t > duration - 4.0:
            continue
        i = int(t * fps)
        long_jump = mean(i, i + int(4 * fps)) - mean(i - int(5 * fps), i)
        short_jump = mean(i, i + int(fps)) - mean(i - int(fps), i)
        score = 0.6 * long_jump + 0.4 * short_jump
        if score > best_score:
            best_t, best_score = float(t), score

    confident = best_t is not None and best_score > 0.12
    if not confident:
        target = min(max(duration * 0.25, 4.0), duration - 5.0)
        pool = [float(b) for b in beats if 2.0 <= b <= duration - 4.0] or [target]
        best_t = min(pool, key=lambda b: abs(b - target))

    return {
        "bpm": round(bpm, 1),
        "beats": [round(float(b), 4) for b in beats],
        "drop": round(float(best_t), 4),
        "drop_confident": bool(confident),
        "duration": float(duration),
    }
