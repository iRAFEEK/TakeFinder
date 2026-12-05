#!/bin/sh
set -eu
cd "$(dirname "$0")"
"${PYTHON:-python3.12}" -m venv .venv
.venv/bin/pip install -r requirements.txt
mkdir -p .models/speech
fetch() {
  if [ ! -s "$2" ] || { [ "$2" = ".models/speech/model.bin" ] && [ "$(wc -c < "$2")" -ne 75537502 ]; }; then
    curl -fLsS --retry 2 "$1" -o "$2.part"
    mv "$2.part" "$2"
  fi
}
fetch https://download.pytorch.org/models/mobilenet_v3_small-047dcff4.pth .models/mobile.pth
for f in config.json model.bin tokenizer.json vocabulary.txt; do
  fetch "https://huggingface.co/Systran/faster-whisper-tiny.en/resolve/main/$f" ".models/speech/$f"
done
mkdir -p .models/semantic
for pair in "all-MiniLM-L6-v2 onnx/model_quantized.onnx sentence.onnx" "all-MiniLM-L6-v2 tokenizer.json sentence.json" "clip-vit-base-patch32 onnx/vision_model_quantized.onnx image.onnx" "clip-vit-base-patch32 onnx/text_model_quantized.onnx clip.onnx" "clip-vit-base-patch32 tokenizer.json clip.json"; do
  set -- $pair
  fetch "https://huggingface.co/Xenova/$1/resolve/main/$2" ".models/semantic/$3"
done
