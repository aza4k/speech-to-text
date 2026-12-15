"""Ovoz izi (speaker embedding): tanish ovozlarni eslab qolish va keyingi majlislarda tanish.

Diarizatsiya bilan bir xil ERes2Net modeli ishlatiladi. Izlar L2-normallangan, o'xshashlik — kosinus.
"""
from __future__ import annotations

import threading

import numpy as np

SR = 16000
MAX_SECONDS = 90          # bitta ovoz uchun ko'pi bilan shuncha nutq olinadi
MIN_SECONDS = 4           # bundan kam nutq bo'lsa, iz ishonchsiz
MATCH_THRESHOLD = 0.62    # demo va test yozuvlarida kalibrlangan (README'ga qarang)

_lock = threading.Lock()
_extractor = None


def get_extractor(model_path: str, threads: int = 2):
    global _extractor
    with _lock:
        if _extractor is None:
            import sherpa_onnx

            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=model_path, num_threads=threads)
            if not cfg.validate():
                raise RuntimeError("Ovoz modeli topilmadi")
            _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        return _extractor


def collect(audio: np.ndarray, spans: list[tuple[float, float]], max_seconds: float = MAX_SECONDS,
            min_seg: float = 0.8) -> np.ndarray:
    """Berilgan vaqt oraliqlaridagi audioni birlashtiradi (eng uzun bo'laklardan boshlab)."""
    parts, total = [], 0.0
    for s, e in sorted(spans, key=lambda x: x[0] - x[1]):  # uzunidan qisqasiga
        if e - s < min_seg:
            continue
        a, b = int(s * SR), int(e * SR)
        parts.append(audio[a:b])
        total += e - s
        if total >= max_seconds:
            break
    return np.concatenate(parts) if parts else np.zeros(0, np.float32)


def embed(model_path: str, samples: np.ndarray, min_seconds: float = MIN_SECONDS) -> list[float] | None:
    if samples.size < min_seconds * SR:
        return None
    ext = get_extractor(model_path)
    stream = ext.create_stream()
    stream.accept_waveform(SR, samples.astype(np.float32))
    stream.input_finished()
    v = np.array(ext.compute(stream), dtype=np.float32)
    n = np.linalg.norm(v)
    return (v / n).round(6).tolist() if n else None


def similarity(a, b) -> float:
    return float(np.dot(np.asarray(a, np.float32), np.asarray(b, np.float32)))


def best_match(emb, profiles) -> tuple[object | None, float]:
    """profiles: [(obj, embedding)] — eng o'xshash profil va o'xshashlik."""
    best, score = None, -1.0
    for obj, pe in profiles:
        s = similarity(emb, pe)
        if s > score:
            best, score = obj, s
    return best, score
