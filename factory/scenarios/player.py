"""Real folder/media HTTP routes, with deterministic inference for browser QA."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
from types import SimpleNamespace

sys.path.insert(0, str(Path.cwd()))
import app

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)/"Video library"
    (root/"Takes").mkdir(parents=True)
    fixture = Path("factory/scenarios/scene.mp4")
    for path in [root/"first.mp4", root/"Takes/second.mp4"]:
        shutil.copyfile(fixture, path)
    (root/"notes.txt").write_text("skip")
    app.LIBRARY = Path(temp)/"index"
    sys.modules["indexing"] = SimpleNamespace(
        index_version=lambda:"browser-fixture",
        index_video=lambda path, progress=None:[{"visual":path.stem,"start":4,"speech":""}],
        find_moments=lambda query, entries:[dict(row,clip=k) for k,rows in entries for row in rows if query in row["visual"]])
    with app.ThreadingHTTPServer(("127.0.0.1",0), app.Handler) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            subprocess.run(["node","factory/scenarios/player.cjs",f"http://127.0.0.1:{server.server_port}",str(root)],check=True,timeout=75)
        finally:
            server.shutdown()
