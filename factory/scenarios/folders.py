"""Verify folder discovery, actual offline inference, cache reuse and original media."""
from pathlib import Path
import json
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, urlopen

sys.path.insert(0,str(Path.cwd()))
import app

with TemporaryDirectory() as temp:
    folder = Path(temp)/"Example videos"
    nested = folder/"Day one"
    nested.mkdir(parents=True)
    original = nested/"sample.mp4"
    shutil.copyfile("factory/scenarios/scene.mp4", original)
    (nested/"notes.txt").write_text("ignore me")
    (folder/"alias.mp4").symlink_to(original)
    app.LIBRARY = Path(temp)/"index"
    with app.ThreadingHTTPServer(("127.0.0.1",0),app.Handler) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        base=f"http://127.0.0.1:{server.server_port}"
        def post(route, body):
            request=Request(base+route,json.dumps(body).encode(),headers={"X-TakeFinder":"local"})
            with urlopen(request,timeout=120) as res:return json.load(res)
        try:
            library=post("/folders",{"path":str(folder)})
            video,=library["files"]
            assert video["name"]=="Day one/sample.mp4"
            ref={"folder":library["folder"],"id":video["id"]}
            key=post("/folder-index",ref)["key"]
            modified=(app.LIBRARY/key).stat().st_mtime_ns
            assert post("/folder-index",ref)["key"]==key
            assert (app.LIBRARY/key).stat().st_mtime_ns==modified
            hits=post("/search",dict(query="red notebook",clips=[key]))
            assert hits[0]["clip"]==key and hits[0]["start"]==4,hits[:1]
            with urlopen(Request(base+"/media/"+ref["folder"]+"/"+ref["id"],headers={"Range":"bytes=2-21"})) as res:
                assert res.status==206 and res.read()==original.read_bytes()[2:22]
            print("PASS selected directory, nested video, skip symlink/text, cached inference, search at 4s and byte-range playback")
        finally:
            server.shutdown()
