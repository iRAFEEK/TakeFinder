"""Offline sentence and frame embeddings, loaded only when model files are present."""
from functools import lru_cache
import os
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import ImageOps, Image
from tokenizers import Tokenizer

MODELS = Path(os.environ.get("TAKEFINDER_MODELS", Path(__file__).resolve().parent / ".models")) / "semantic"


def available(kind):
    names = ("sentence.onnx", "sentence.json") if kind == "sentence" else ("image.onnx","clip.onnx","clip.json")
    return all((MODELS / name).is_file() for name in names)


@lru_cache(maxsize=3)
def engine(name):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    opts.inter_op_num_threads = 1
    return ort.InferenceSession(str(MODELS / (name + ".onnx")), sess_options=opts, providers=["CPUExecutionProvider"])


def unit(values):
    vector = np.asarray(values, dtype=np.float32).reshape(-1)
    return (vector / max(np.linalg.norm(vector),1e-10)).round(5).tolist()


@lru_cache(maxsize=2)
def tokenizer(kind):
    tok = Tokenizer.from_file(str(MODELS / (kind + ".json")))
    tok.no_padding()
    tok.enable_truncation(max_length=77 if kind=="clip" else 128)
    return tok


@lru_cache(maxsize=512)
def embed_text(text, kind):
    if not text.strip() or not available(kind):
        return []
    ids = tokenizer(kind).encode(text).ids
    encoded = np.array([ids], dtype=np.int64)
    values = {"input_ids":encoded, "attention_mask":np.ones_like(encoded), "token_type_ids":np.zeros_like(encoded)}
    session = engine(kind)
    feeds = {i.name:values[i.name] for i in session.get_inputs()}
    if kind == "sentence":
        hidden = session.run(None, feeds)[0]
        return unit(hidden[0].mean(axis=0))
    return unit(session.run(["text_embeds"], feeds)[0])


def embed_frame(image):
    if not available("clip"):
        return []
    crop = ImageOps.fit(image.convert("RGB"), (224,224), method=Image.Resampling.BICUBIC)
    pixels = np.asarray(crop,dtype=np.float32)/255.
    pixels = (pixels - [0.48145466,0.4578275,0.40821073]) / [0.26862954,0.26130258,0.27577711]
    feeds = {"pixel_values":pixels.transpose(2,0,1)[None].astype(np.float32)}
    return unit(engine("image").run(["image_embeds"], feeds)[0])
