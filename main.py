import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, HttpUrl

app = FastAPI(title="yt-dlp JSON API", version="1.4.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)
ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}


class LookupRequest(BaseModel):
    url: HttpUrl
    format: str = "mp4"
    # Complete Netscape cookies.txt contents. Never put this in a URL/query string.
    cookies: str | None = Field(default=None, max_length=1_000_000)


def validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise HTTPException(400, "Only standard YouTube URLs are accepted")


def lookup(url: str, file_format: str, cookie_text: str | None = None):
    if file_format != "mp4":
        raise HTTPException(400, "Only format=mp4 is supported for direct-link responses")
    validate_url(url)

    cmd = [
        "yt-dlp", "--no-warnings", "--no-playlist", "--skip-download",
        "--dump-single-json", "-f", "b[ext=mp4]/b",
    ]
    temp_cookie = None
    if cookie_text:
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="yt-cookies-", suffix=".txt", delete=False)
        try:
            tmp.write(cookie_text)
            tmp.close()
            os.chmod(tmp.name, 0o600)
            temp_cookie = tmp.name
            cmd += ["--cookies", temp_cookie]
        except Exception:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    cmd.append(url)

    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=90)
        info = json.loads(result.stdout)
        direct_url = info.get("url")
        if not direct_url:
            requested = info.get("requested_downloads") or []
            direct_url = requested[0].get("url") if requested else None
        if not direct_url:
            raise RuntimeError("yt-dlp did not return a direct media URL")
        return {
            "title": info.get("title"),
            "id": info.get("id"),
            "webpage_url": info.get("webpage_url"),
            "thumbnail": info.get("thumbnail"),
            "duration_seconds": info.get("duration"),
            "format_id": info.get("format_id"),
            "ext": info.get("ext"),
            "direct_url": direct_url,
            "note": "The direct media URL is temporary and may expire. This API returns JSON, not the media file.",
        }
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Metadata lookup timed out")
    except subprocess.CalledProcessError as exc:
        # Do not echo cookie contents or command arguments to the caller.
        detail = (exc.stderr or "yt-dlp lookup failed")[-1200:]
        raise HTTPException(502, detail)
    except (json.JSONDecodeError, RuntimeError) as exc:
        raise HTTPException(502, str(exc))
    finally:
        if temp_cookie:
            Path(temp_cookie).unlink(missing_ok=True)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/download")
def get_direct_url(url: HttpUrl, format: str = "mp4"):
    """Browser-friendly public-video lookup; no cookies can be sent via this URL."""
    return lookup(str(url), format)


@app.post("/download")
def post_direct_url(body: LookupRequest):
    """JSON API for a user's own cookies.txt contents; cookies are not persisted."""
    return lookup(str(body.url), body.format, body.cookies)
