"""Read original video files from folders explicitly connected on this computer."""
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
from urllib.parse import urlsplit

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
EXTENSIONS = PHOTO_EXTENSIONS | {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mpg", ".mpeg"}
folders = {}
progress = {}
lock = threading.Lock()


def browse(path=None):
    home = Path.home()
    current = Path(path or home).expanduser().resolve(strict=True)
    if not current.is_dir():
        raise ValueError("This folder is no longer available.")
    children = sorted((p.name for p in current.iterdir()
                       if not p.name.startswith(".") and p.is_dir()), key=str.casefold)
    shortcuts = [home] + [home / name for name in ("Downloads", "Movies", "Pictures", "Documents", "Desktop")]
    if Path("/Volumes").is_dir():
        shortcuts.append(Path("/Volumes"))
    return dict(path=str(current), parent=str(current.parent), children=children,
                shortcuts=[str(p) for p in shortcuts if p.is_dir()])


def choose_folder():
    if sys.platform == "darwin":
        result = subprocess.run(["osascript", "-e",
            'POSIX path of (choose folder with prompt "Choose a TakeFinder video folder")'],
            capture_output=True, text=True, timeout=180)
        if result.returncode:
            raise ValueError("Folder selection closed. You can also enter a local folder path.")
        return result.stdout.strip()
    raise ValueError("Enter the path of a video folder on this computer.")


def connect(path):
    root = Path(path or choose_folder()).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Select a directory.")
    token = secrets.token_urlsafe(24)
    files = {}
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (Path(directory)/d).is_symlink())
        for name in sorted(names):
            item = Path(directory) / name
            if name.startswith(".") or item.suffix.lower() not in EXTENSIONS or item.is_symlink() or not item.is_file():
                continue
            files[secrets.token_hex(12)] = str(item.relative_to(root))
    def duration(item):
        if Path(item[1]).suffix.lower() in PHOTO_EXTENSIONS:
            return 0
        try:
            import av
            with av.open(str(root / item[1])) as media:
                return media.duration if media.duration is not None else float("inf")
        except (ImportError, OSError, ValueError):
            return float("inf")
    files = dict(sorted(files.items(), key=duration))
    with lock:
        folders[token] = (root, files)
    return listing(token)


def listing(token):
    with lock:
        if token not in folders:
            raise ValueError("Connect the folder again to reopen this library.")
        root, files = folders[token]
    return {"folder":token,"name":root.name or str(root),"files":[{"id":k,"name":v,"kind":"photo" if Path(v).suffix.lower() in PHOTO_EXTENSIONS else "video"} for k,v in files.items()]}


def disconnect(token):
    with lock:
        folders.pop(token, None)
        progress.pop(token, None)
    return {"disconnected":True}


def source(token, file_id):
    with lock:
        root, files = folders[token]
        path = root / files[file_id]
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("File changed. Reconnect the folder.")
    return path


def index(request, library, model_lock):
    from indexing import index_video, index_version
    path = source(request["folder"],request["id"])
    stat = path.stat()
    key = hashlib.sha256(json.dumps([str(path), stat.st_size, stat.st_mtime_ns, index_version()]).encode()).hexdigest()
    library.mkdir(exist_ok=True)
    target = library / key
    with model_lock:
        if not target.exists():
            def report(stage, second, total):
                with lock:
                    if request["folder"] not in folders:
                        raise ValueError("Folder disconnected.")
                    progress[request["folder"]] = dict(id=request["id"],stage=stage,second=int(second),total=int(total))
            if path.suffix.lower() in PHOTO_EXTENSIONS:
                from indexing import index_photo
                report("Reading photo", 0, 0)
                rows = index_photo(path)
            else:
                rows = index_video(path, progress=report)
            if path.stat().st_mtime_ns != stat.st_mtime_ns:
                raise ValueError("Video changed during indexing. Reconnect the folder.")
            temp = target.with_suffix(".new")
            temp.write_text(json.dumps(rows))
            temp.replace(target)
    return {"key":key}


def stream(handler):
    parts = urlsplit(handler.path).path.split("/")
    try:
        if len(parts) != 4:
            raise KeyError()
        path = source(parts[2],parts[3])
        file = path.open("rb")
    except (KeyError, ValueError, OSError):
        handler.send_error(404)
        return
    with file:
        size = os.fstat(file.fileno()).st_size
        start, end = 0, size-1
        requested = handler.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)",requested)
            if match and any(match.groups()):
                a,b = match.groups()
                if a:
                    start = int(a)
                    end = min(end,int(b)) if b else end
                else:
                    start = max(0,size-int(b))
            else:
                start = size
            if start > end:
                handler.send_response(416)
                handler.send_header("Content-Range",f"bytes */{size}")
                handler.end_headers()
                return
        handler.send_response(206 if requested else 200)
        handler.send_header("Content-Type",mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        handler.send_header("Content-Length",str(end-start+1))
        handler.send_header("Accept-Ranges","bytes")
        handler.send_header("Cache-Control","no-store")
        if requested:
            handler.send_header("Content-Range",f"bytes {start}-{end}/{size}")
        handler.end_headers()
        file.seek(start)
        remaining = end-start+1
        try:
            while remaining:
                data = file.read(min(remaining,256*1024))
                if not data:
                    break
                handler.wfile.write(data)
                remaining -= len(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
