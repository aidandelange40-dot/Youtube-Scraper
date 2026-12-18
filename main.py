import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, HttpUrl

# Only one API path is exposed: /download (GET without cookies, POST with optional caller cookies).
app = FastAPI(title="yt-dlp JSON API", version="1.6.0", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)
ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}


class LookupRequest(BaseModel):
    url: HttpUrl
    cookies: str | None = Field(default=None, max_length=1_000_000)


def validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise HTTPException(400, "Only standard YouTube URLs are accepted")


def extract_info(url: str, cookie_text: str | None = None) -> dict:
    validate_url(url)
    cmd = ["yt-dlp", "--no-warnings", "--no-playlist", "--skip-download", "--dump-single-json", url]
    temp_cookie = None
    if cookie_text:
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="yt-cookies-", suffix=".txt", delete=False)
        try:
            tmp.write(cookie_text)
            tmp.close()
            os.chmod(tmp.name, 0o600)
            temp_cookie = tmp.name
            cmd[-1:-1] = ["--cookies", temp_cookie]
        except Exception:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=90)
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Format lookup timed out")
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "yt-dlp lookup failed")[-1200:]
        raise HTTPException(502, detail)
    except json.JSONDecodeError as exc:
        raise HTTPException(502, "yt-dlp returned invalid JSON") from exc
    finally:
        if temp_cookie:
            Path(temp_cookie).unlink(missing_ok=True)


def format_row(f: dict) -> dict:
    width, height = f.get("width"), f.get("height")
    resolution = f.get("resolution") or (f"{width}x{height}" if width and height else None)
    return {
        "format_id": f.get("format_id"),
        "ext": f.get("ext"),
        "resolution": resolution,
        "height": height,
        "fps": f.get("fps"),
        "vcodec": f.get("vcodec"),
        "acodec": f.get("acodec"),
        "filesize": f.get("filesize") or f.get("filesize_approx"),
        "tbr_kbps": f.get("tbr"),
        "abr_kbps": f.get("abr"),
        "url": f.get("url"),
    }


def build_response(info: dict) -> dict:
    formats = [f for f in (info.get("formats") or []) if f.get("url")]
    video_formats = [f for f in formats if f.get("vcodec") not in (None, "none")]
    audio_formats = [f for f in formats if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")]
    video_formats.sort(key=lambda f: (f.get("height") or 0, f.get("fps") or 0, f.get("tbr") or 0), reverse=True)
    audio_formats.sort(key=lambda f: (f.get("abr") or f.get("tbr") or 0), reverse=True)
    return {
        "title": info.get("title"),
        "id": info.get("id"),
        "webpage_url": info.get("webpage_url"),
        "thumbnail": info.get("thumbnail"),
        "duration_seconds": info.get("duration"),
        "video_formats": [format_row(f) for f in video_formats],
        "audio_formats": [format_row(f) for f in audio_formats],
        "note": "Direct stream URLs are temporary and may expire. Separate video-only formats do not include audio; choose a combined format if available.",
    }


@app.get("/download")
def download_get(url: HttpUrl):
    return build_response(extract_info(str(url)))


@app.post("/download")
def download_post(body: LookupRequest):
    return build_response(extract_info(str(body.url), body.cookies))
