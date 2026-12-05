"""Local, timestamped frame recognition and speech transcription."""
import colorsys
from collections import Counter
from functools import lru_cache
import os
import re
from pathlib import Path

import av
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from search import words
from semantics import available, embed_frame, embed_text
from retrieval import rank_signals

ROOT = Path(__file__).resolve().parent
MODELS = Path(os.environ.get("TAKEFINDER_MODELS", ROOT / ".models"))


@lru_cache(maxsize=1)
def ocr():
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


@lru_cache(maxsize=1)
def classifier():
    weights = MODELS / "mobile.pth"
    if not weights.is_file():
        return None
    import torch
    from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small
    torch.set_num_threads(3)
    spec = MobileNet_V3_Small_Weights.DEFAULT
    model = mobilenet_v3_small()
    model.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True))
    return model.eval(), spec.transforms(), spec.meta["categories"]


@lru_cache(maxsize=1)
def speech_model():
    from faster_whisper import WhisperModel
    return WhisperModel(str(MODELS / "speech"), device="cpu", compute_type="int8", cpu_threads=4)


def color_names(image):
    counts = Counter()
    for r, g, b in np.asarray(image.resize((24, 24))).reshape(-1, 3) / 255:
        hue, sat, value = colorsys.rgb_to_hsv(r, g, b)
        if value < .14:
            name = "black"
        elif sat < .17:
            name = "white" if value > .83 else "gray"
        else:
            name = ("red","orange","yellow","green","green","green",
                    "cyan","blue","blue","purple","pink","red")[int(hue*12) % 12]
        counts[name] += 1
    return [name for name, count in counts.most_common(3) if count >= 50]


def describe(image):
    labels = color_names(image)
    result, _ = ocr()(np.asarray(image)[:, :, ::-1].copy())
    labels.extend(text for _, text, confidence in (result or []) if confidence >= .55)
    network = classifier()
    if network:
        import torch
        model, transform, categories = network
        with torch.inference_mode():
            probs = model(transform(image).unsqueeze(0)).softmax(dim=1)[0]
            for idx in probs.topk(4).indices.tolist():
                if probs[idx].item() >= .04:
                    labels.append(categories[idx])
    return " · ".join(labels)


def index_photo(path):
    from PIL import Image, ImageOps
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    image.thumbnail((960, 960))
    description = describe(image)
    return [dict(kind="photo", start=0, end=0, visual=description, speech="",
                 frame_vector=embed_frame(image), speech_vector=[],
                 label_vector=embed_text(description, "sentence"))]


def index_video(path, progress=None):
    rows = []
    with av.open(str(path)) as media:
        if not media.streams.video:
            raise ValueError("Choose a file with a video track.")
        has_audio = bool(media.streams.audio)
        stream = media.streams.video[0]
        offset = float((stream.start_time or 0) * stream.time_base)
        duration = (media.duration or 0)/1000000
        next_second = 0
        for frame in media.decode(stream):
            if frame.time is None:
                continue
            second = max(0., frame.time - offset)
            if second + .001 < next_second:
                continue
            if progress:
                progress("Reading frames", second, duration)
            image = frame.to_image()
            image.thumbnail((960, 960))
            rows.append(dict(start=round(second,3), end=round(second+1,3),
                             visual=describe(image), speech="", frame_vector=embed_frame(image)))
            next_second = int(second + .001) + 1
    if not rows:
        raise ValueError("This video contains no decodable frames.")
    if has_audio and speech_available():
        from bisect import bisect_right
        times = [r["start"] for r in rows]
        if progress:
            progress("Transcribing audio", 0, duration)
        segments, _ = speech_model().transcribe(str(path), language="en", word_timestamps=True,
                                                beam_size=1, condition_on_previous_text=False)
        for segment in segments:
            if progress:
                progress("Transcribing audio", segment.end, duration)
            for word in segment.words or []:
                index = max(0, bisect_right(times, word.start) - 1)
                rows[index]["speech"] += word.word
    for i, row in enumerate(rows):
        if progress:
            progress("Building search index", row["start"], duration)
        speech = " ".join(r["speech"].strip() for r in rows[i:i+3]).strip()
        row["speech_vector"] = embed_text(speech, "sentence")
        row["label_vector"] = embed_text(row["visual"], "sentence")
    return rows


def speech_available():
    path = MODELS / "speech/model.bin"
    return path.exists() and path.stat().st_size == 75537502


def index_version():
    return f"semantic-v1-{int((MODELS / 'mobile.pth').exists())}-{int(speech_available())}-{int(available('sentence'))}-{int(available('clip'))}"


CLOTHING = re.compile(
    r"\b(black|white|gr[ae]y|red|orange|yellow|green|blue|purple|pink|brown)"
    r"\s+(jacket|coat|shirt|t-shirt|sweater|hoodie|dress|blouse|pants|skirt)\b", re.I)


def clothing_prompts(color, garment):
    target = f"a person wearing a {color} {garment}"
    alternatives = [f"a person wearing a {other} {garment}"
                    for other in ("white","black","gray","red","blue","green","brown")
                    if other != color]
    alternatives += [f"a person wearing a {color} {item}" for item in ("shirt","dress","jacket")
                     if item != garment]
    alternatives += [f"a person in front of a {color} background",
                     f"a {garment} hanging on a rack"]
    return embed_text(target,"clip"), np.array([embed_text(p,"clip") for p in alternatives])


def find_moments(query, entries):
    query = re.sub(r"^\s*(?:(?:please\s+)?(?:find|fine|show|locate)\s+(?:me\s+)?)", "", query.strip(), flags=re.I)
    explicit_speech = bool(re.search(r"\b(says?|said|saying|hear|heard|spoken|mentions?)\b", query, re.I))
    fillers = words("find show me the a an where when does it he she they is in on of and with says said clip video moment wearing holding")
    terms = words(query) - fillers
    if not terms:
        return []
    sentence = embed_text(query, "sentence")
    subject = re.sub(r"^(?:an?|the)\s+", "", query, flags=re.I)
    object_query = len(subject.split()) == 1 and not explicit_speech
    scene = embed_text("a photo of " + subject if not explicit_speech else query, "clip")
    outfit = CLOTHING.search(query) if not explicit_speech else None
    if outfit:
        if not available("clip"):
            return []
        color, garment = outfit.groups()
        scene, alternatives = clothing_prompts(color.lower().replace("grey","gray"), garment.lower())
    signals = []
    windows = []
    def cosine(a,b):
        return float(np.dot(a,b)) if a and b else 0.

    for key, rows in entries:
        anchor = None
        for i, row in enumerate(rows):
            if explicit_speech and row.get("kind") == "photo":
                continue
            following = rows[i+1:i+3]
            speech = " ".join(r["speech"].strip() for r in [row, *following]).strip()
            # Seek to the first sample of a visually static, silent shot.
            if (anchor is None or speech or anchor["speech"] or row["visual"] != anchor["visual"]
                    or cosine(row.get("frame_vector"), anchor.get("frame_vector")) < .98):
                anchor = row
            lexical = len(terms & words(row["visual"]+" "+speech)) / len(terms)
            semantic = max(cosine(sentence,row.get("speech_vector")), cosine(sentence,row.get("label_vector")))
            visual = cosine(scene,row.get("frame_vector"))
            label_terms = words(row["visual"])
            if outfit:
                frame = row.get("frame_vector")
                if not frame:
                    continue
                margin = visual - float(np.max(alternatives @ frame))
                if visual < .245 or margin < .006:
                    continue
                signals.append((0., margin, visual))
                windows.append(dict(clip=key, start=row["start"], end=row["end"],
                                    visual=row["visual"], speech="", at_start=""))
                continue
            if object_query:
                # A spoken mention alone cannot establish that an object is visible.
                if visual < .255 and not terms.issubset(label_terms):
                    continue
            elif not (lexical >= .66 or visual >= .26 or semantic >= .42
                      or (semantic >= .25 and visual >= .16)):
                continue
            signals.append((lexical + .12*len(terms & words(row["speech"]))/len(terms), semantic, visual))
            windows.append(dict(clip=key, start=anchor["start"], end=row["end"], visual=row["visual"],
                                speech=speech, at_start=row["speech"]))
    ranked = [windows[i] for i in rank_signals(signals)]
    selected = []
    for hit in ranked:
        if all(hit["clip"] != old["clip"] or abs(hit["start"]-old["start"]) >= 3 for old in selected):
            selected.append(hit)
            if len(selected) == 8:
                break
    return selected
