"""Exercise actual upload and search endpoints with a short unlabelled MP4."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path.cwd()))
import app

subprocess.run([sys.executable, "evaluate.py"], check=True)
clip = Path("factory/scenarios/scene.mp4").read_bytes()
with tempfile.TemporaryDirectory() as library:
    app.LIBRARY = Path(library)
    with app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        def post(path, data):
            req = Request(base + path, data=data, headers={"X-TakeFinder":"local"})
            with urlopen(req, timeout=120) as res:
                return json.load(res)
        try:
            key = post("/index", clip)["key"]
            assert post("/index", clip)["key"] == key, "Repeat import changed clip identity"
            from semantics import available
            checks = [("opening title",0), ("red notebook",4)]
            if available("sentence"):
                checks.extend([("introductory credits",0), ("a scarlet journal",4)])
            for query, expected in checks:
                hits = post("/search", json.dumps(dict(query=query, clips=[key])).encode())
                assert hits and hits[0]["clip"] == key and abs(hits[0]["start"]-expected)<=1, (query,hits[:1])
                print("PASS",query,"at",hits[0]["start"],"seconds")
        finally:
            server.shutdown()
