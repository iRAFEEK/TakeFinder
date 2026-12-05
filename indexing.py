"""Offline frame embeddings and timestamped English speech."""
import os
from functools import lru_cache
from pathlib import Path
import re

os.environ.setdefault("HF_HUB_OFFLINE", "1")
import av
import numpy as np
import open_clip
import torch
from faster_whisper import WhisperModel

from search import search, words

ROOT = Path(__file__).resolve().parent
torch.set_num_threads(4)


@lru_cache(maxsize=1)
def vision():
    model, _, preprocess = open_clip.create_model_and_transforms(
        "ViT-B-32-quickgelu", pretrained=str(ROOT / ".models/clip.bin"))
    return model.eval(), preprocess, open_clip.get_tokenizer("ViT-B-32")


@lru_cache(maxsize=1)
def speech_model():
    return WhisperModel(str(ROOT / ".models/speech"), device="cpu",
                        compute_type="int8", cpu_threads=4)


@torch.inference_mode()
def index_video(path):
    model, preprocess, _ = vision()
    rows, batch = [], []

    def encode_batch():
        features = model.encode_image(torch.stack(batch), normalize=True)
        for row, vector in zip(rows[-len(batch):], features):
            row["embedding"] = vector.tolist()
        batch.clear()

    with av.open(str(path)) as media:
        if not media.streams.video:
            raise ValueError("This file has no video track.")
        has_audio = bool(media.streams.audio)
        next_second = 0
        stream = media.streams.video[0]
        offset = float((stream.start_time or 0) * stream.time_base)
        for frame in media.decode(stream):
            if frame.time is None:
                continue
            second = max(0, frame.time - offset)
            if second + 0.001 < next_second:
                continue
            rows.append(dict(start=round(second, 3), end=round(second + 1, 3),
                             visual="", speech=""))
            batch.append(preprocess(frame.to_image()))
            next_second = int(second + 0.001) + 1
            if len(batch) == 8:
                encode_batch()
        if batch:
            encode_batch()
    if not rows:
        raise ValueError("No decodable frames found.")
    if has_audio:
        segments, _ = speech_model().transcribe(str(path), language="en",
                                                word_timestamps=True, beam_size=1)
        for segment in segments:
            for word in segment.words or []:
                i = min(len(rows) - 1, max(0, int(word.start)))
                rows[i]["speech"] += word.word
    return rows


@torch.inference_mode()
def find_moments(query, entries):
    model, _, tokenize = vision()
    vector = model.encode_text(tokenize([query]), normalize=True)[0].numpy()
    candidates = []
    fillers = words("the a an is where when does he she it they find me show says said saying someone person clip moment video in and with of at to")
    terms = words(query) - fillers
    for key, rows in entries:
        windows = []
        for i, row in enumerate(rows):
            phrase = " ".join(r["speech"].strip() for r in rows[i:i+3]).strip()
            windows.append(dict(clip=key, start=row["start"], end=row["end"],
                                visual="", speech=phrase))
        # Reuse the factory's lexical ranker on transcript windows.
        matches = search(" ".join(sorted(terms)), windows)
        ranks = {w["start"]: n for n, w in enumerate(matches)}
        similarities = np.asarray([r["embedding"] for r in rows], dtype="float32") @ vector
        for i, (score, window) in enumerate(zip(similarities, windows)):
            overlap = len(terms & words(window["speech"])) / max(1, len(terms))
            starts_here = bool(terms & words(rows[i]["speech"]))
            lexical = (0.23 * overlap + 0.035 * starts_here +
                       0.006 / (1 + ranks.get(window["start"], 999)))
            candidates.append((float(score) + lexical, window))
    selected = []
    for _, item in sorted(candidates, key=lambda pair: pair[0], reverse=True):
        if all(old["clip"] != item["clip"] or abs(old["start"] - item["start"]) >= 3
               for old in selected):
            selected.append(item)
            if len(selected) == 8:
                break
    return selected
