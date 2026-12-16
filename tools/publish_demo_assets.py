"""Attach only generated, synthetic demo artifacts to the existing public release."""
import json
import os
import urllib.request
import urllib.parse
from pathlib import Path

repo = os.environ["GITHUB_REPOSITORY"]
token = os.environ["GH_TOKEN"]
headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
           "X-GitHub-Api-Version": "2022-11-28"}
def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=30) as r:
        return json.load(r)
release = get_json(f"https://api.github.com/repos/{repo}/releases/tags/v33.8")
assert not release["draft"]
existing = {a["name"]: a for a in release["assets"]}
upload = release["upload_url"].split("{")[0]
files = [
    ("walkthrough.mp4", "hissazone-offline-demo.mp4", "video/mp4"),
    ("frame-3.png", "hissazone-preview.png", "image/png"),
    ("evidence.json", "hissazone-demo-evidence.json", "application/json"),
    ("rendered-draft.html", "hissazone-rendered-draft.html", "text/html"),
]
for source,name,media in files:
    path=Path("demo-output")/source
    if not path.is_file() or path.stat().st_size==0:
        raise RuntimeError(f"Missing generated asset: {source}")
    if name in existing:
        print(f"Existing release asset retained: {name}")
        continue
    req=urllib.request.Request(upload+"?"+urllib.parse.urlencode({"name":name}),data=path.read_bytes(),headers={**headers,"Content-Type":media},method="POST")
    with urllib.request.urlopen(req,timeout=90) as r:
        assert r.status==201
        asset=json.load(r)
        assert asset["name"]==name and asset["size"]==path.stat().st_size
        print("Published:",asset["browser_download_url"])
