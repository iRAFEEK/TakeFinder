"""Local HTTP interface. The browser supplies files and retains playback access."""
import folders
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock

ROOT = Path(__file__).resolve().parent
LIBRARY = ROOT / ".library"
MODEL_LOCK = Lock()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, mime="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            self.reply(200, (ROOT / "player.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/folder.css":
            self.reply(200,(ROOT / "folder.css").read_bytes(),"text/css")
        elif self.path.startswith("/media/"):
            folders.stream(self)
        else:
            self.send_error(404)

    def do_POST(self):
        host = self.headers.get("Host")
        if host != f"127.0.0.1:{self.server.server_port}" or self.headers.get("X-TakeFinder") != "local":
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= (1024**3 if self.path == "/index" else 65536):
                self.reply(413, {"error": "Choose a nonempty file under 1 GB."})
                return
            if self.path == "/index":
                result = self.index_upload(length)
            elif self.path == "/browse":
                result = folders.browse(json.loads(self.rfile.read(length)).get("path"))
            elif self.path == "/folders":
                result = folders.connect(json.loads(self.rfile.read(length)).get("path"))
            elif self.path == "/folders/reopen":
                result = folders.listing(json.loads(self.rfile.read(length))["folder"])
            elif self.path == "/folders/disconnect":
                result = folders.disconnect(json.loads(self.rfile.read(length))["folder"])
            elif self.path == "/folder-progress":
                token = json.loads(self.rfile.read(length))["folder"]
                with folders.lock:
                    result = folders.progress.get(token, {})
            elif self.path == "/folder-index":
                result = folders.index(json.loads(self.rfile.read(length)), LIBRARY, MODEL_LOCK)
            elif self.path == "/search":
                from indexing import find_moments
                request = json.loads(self.rfile.read(length))
                keys = request["clips"]
                if not keys or not all(re.fullmatch("[0-9a-f]{64}", k) for k in keys):
                    raise ValueError("Choose a video first.")
                entries = [(key, json.loads((LIBRARY / key).read_text())) for key in keys]
                result = find_moments(request["query"], entries)
            else:
                self.send_error(404)
                return
            self.reply(200, result)
        except Exception as error:
            self.log_error("%s", error)
            self.reply(400, {"error": str(error) or "Could not process this video."})

    def index_upload(self, remaining):
        from indexing import index_video, index_version, speech_available
        LIBRARY.mkdir(exist_ok=True)
        digest = hashlib.sha256(index_version().encode())
        with NamedTemporaryFile(dir=LIBRARY) as upload:
            while remaining:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("Incomplete upload.")
                upload.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
            upload.flush()
            key = digest.hexdigest()
            dest = LIBRARY / key
            with MODEL_LOCK:
                if not dest.exists():
                    rows = index_video(upload.name)
                    temp = dest.with_suffix(".new")
                    temp.write_text(json.dumps(rows))
                    temp.replace(dest)
        return {"key": key, "speech": speech_available()}


if __name__ == "__main__":
    print("TakeFinder at http://127.0.0.1:8765", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
