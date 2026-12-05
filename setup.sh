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
