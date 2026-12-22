"""Fetch public ModelScope files with resumable ranges and verify the published hashes."""
import concurrent.futures as futures
import hashlib
import os
from pathlib import Path
import sys
import time
import requests


def fetch(repo, folder):
    url = "https://www.modelscope.cn"
    folder.mkdir(exist_ok=True, parents=True)
    info = requests.get(f"{url}/api/v1/models/{repo}/repo/files?Recursive=true", timeout=30)
    info.raise_for_status()
    files = info.json()["Data"]["Files"]
    for item in sorted(files, key=lambda f: f["Size"]):
        name, size = item["Path"], item["Size"]
        if Path(name).name != name or not name.endswith((".json", ".txt", ".jinja", ".safetensors")):
            continue
        dest = folder / name
        partial = folder / (name + ".partial")
        if not dest.exists():
            chunk = 64 << 20
            fd = os.open(partial, os.O_WRONLY | os.O_CREAT, 0o600)
            os.ftruncate(fd, size)
            def part(lo):
                mark = folder / f".{name}.{lo}"
                end = min(lo + chunk, size)
                if mark.exists():
                    return end - lo
                start = lo
                for attempt in range(8):
                    pos = lo
                    try:
                        with requests.get(f"{url}/models/{repo}/resolve/master/{name}",
                                          headers={"Range": f"bytes={lo}-{end-1}"},
                                          stream=True, timeout=(15, 65)) as r:
                            if r.status_code == 206:
                                if r.headers["Content-Range"] != f"bytes {lo}-{end-1}/{size}":
                                    raise ValueError("range")
                            elif not (r.status_code == 200 and lo == 0 and end == size):
                                raise ValueError(r.status_code)
                            for buf in r.iter_content(1<<20):
                                if pos + len(buf) > end or os.pwrite(fd, buf, pos) != len(buf):
                                    raise IOError("write")
                                pos += len(buf)
                            if pos == end:
                                mark.touch()
                                return end - start
                    except (OSError, ValueError, requests.RequestException) as exc:
                        print(name, lo, type(exc).__name__, str(exc)[:10], flush=True)
                        time.sleep(min(10, attempt+1))
                raise RuntimeError((name, lo))
            done = 0
            print("starting", name, size, flush=True)
            with futures.ThreadPoolExecutor(int(os.getenv("THREADS", "6")) if size>10000000000 else 10) as pool:
                for f in futures.as_completed([pool.submit(part,i) for i in range(0,size,chunk)]):
                    done += f.result()
                    if done == size or done//(8*chunk) != (done-f.result())//(8*chunk):
                        print(name, done, size, flush=True)
            os.close(fd)
        file = dest if dest.exists() else partial
        with file.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != item["Sha256"].lower():
                raise ValueError("SHA256 mismatch " + name)
        if file != dest:
            partial.rename(dest)
            for mark in folder.glob(f".{name}.[0-9]*"):
                mark.unlink()
        print(name, "verified", flush=True)


if __name__ == "__main__":
    fetch(sys.argv[1], Path(sys.argv[2]))
