#!/bin/sh
set -eu
cd "$(dirname "$0")"
"${PYTHON:-python3.12}" -m venv .venv
.venv/bin/pip install -r requirements.txt
mkdir -p .models/speech
fetch() {
  if [ ! -s "$2" ]; then
    curl -fLsS --retry 2 "$1" -o "$2.part"
    mv "$2.part" "$2"
  fi
}
fetch https://huggingface.co/timm/vit_base_patch32_clip_224.openai/resolve/main/open_clip_pytorch_model.bin .models/clip.bin
for f in config.json model.bin tokenizer.json vocabulary.txt; do
  fetch "https://huggingface.co/Systran/faster-whisper-tiny.en/resolve/main/$f" ".models/speech/$f"
done
