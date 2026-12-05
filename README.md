# TakeFinder

Connect a local video folder and search for a moment using on-screen text, visual labels, colors or spoken English. Click a result to play from its timestamp. Indexing and search run locally after setup.

## Run the product

Use Python 3.12. Setup downloads dependencies and model weights.

```sh
./setup.sh
.venv/bin/python app.py
```

Open http://127.0.0.1:8765 and choose a folder, or enter its local path. TakeFinder finds videos in nested folders and indexes the original files in place. Frames are sampled about once per second. The semantic index compares a description with transcript and label embeddings. When the CLIP model files are installed, it also compares the description directly with sampled images. OCR and image classification supply searchable labels; Whisper supplies timestamped English words. The first scan builds a local index. Playback streams the selected original over loopback. The folder connection survives reloading the tab during the server session. Use Disconnect folder to revoke it.

## Run the factory

[Factory instructions](factory/README.md) · [Workflow](.github/workflows/factory.yml) · [Run evidence](factory/evidence/)

Our Python orchestration turns a goal into an isolated candidate, runs its acceptance gate, feeds failures back to the builder, and exports a verified patch. The GitHub workflow runs a coding model on its own runner. For new small Python tools, the prototype target generates a contract and independent QA examples from one prompt.
