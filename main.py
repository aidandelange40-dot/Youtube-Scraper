import os, subprocess, tempfile
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, HttpUrl
from starlette.background import BackgroundTask

app = FastAPI(title="Private yt-dlp API", version="1.0.0")
ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}

class DownloadRequest(BaseModel):
    url: HttpUrl
    format: str = "mp4"  # mp4 or mp3


def validate_url(url: str):
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise HTTPException(400, "Only standard YouTube URLs are accepted")

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/download")
def download_from_url(url: HttpUrl, format: str = "mp4"):
    # GET endpoint for easy testing by pasting a URL into the browser address bar.
    return download(DownloadRequest(url=url, format=format))

@app.post("/download")
def download(body: DownloadRequest):
    url = str(body.url)
    validate_url(url)
    if body.format not in {"mp4", "mp3"}:
        raise HTTPException(400, "format must be mp4 or mp3")

    tmp = tempfile.mkdtemp(prefix="ytdlp-")
    output = str(Path(tmp) / "%(title).100s-%(id)s.%(ext)s")
    cmd = ["yt-dlp", "--no-playlist", "--max-filesize", "500M", "--socket-timeout", "20", "-o", output]
    if body.format == "mp3":
        cmd += ["-x", "--audio-format", "mp3", "--audio-quality", "192K"]
    else:
        cmd += ["-f", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b", "--merge-output-format", "mp4"]
    cmd.append(url)
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300)
        matches = list(Path(tmp).glob("*"))
        if not matches:
            raise RuntimeError("No output file was created")
        file_path = matches[0]
        return FileResponse(file_path, filename=file_path.name, background=BackgroundTask(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True)))
    except subprocess.TimeoutExpired:
        __import__('shutil').rmtree(tmp, ignore_errors=True)
        raise HTTPException(504, "Download timed out (5 minute limit)")
    except subprocess.CalledProcessError as exc:
        __import__('shutil').rmtree(tmp, ignore_errors=True)
        detail = (exc.stderr or "yt-dlp failed")[-1200:]
        raise HTTPException(502, detail)
    except Exception as exc:
        __import__('shutil').rmtree(tmp, ignore_errors=True)
        raise HTTPException(502, str(exc))
