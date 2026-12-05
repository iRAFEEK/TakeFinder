"""Browser contract for the generated TakeFinder player; run with Playwright installed."""
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
sys.path.insert(0, str(Path.cwd()))
import app

with app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server:
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        subprocess.run(["node", "factory/scenarios/player.cjs", f"http://127.0.0.1:{server.server_port}"],
                       check=True, timeout=75)
    finally:
        server.shutdown()
