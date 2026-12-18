import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from pydantic import HttpUrl

app = FastAPI(title="yt-dlp JSON API", version="1.3.0")
ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}


def validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise HTTPException(400, "Only standard YouTube URLs are accepted")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/download")
def get_direct_url(url: HttpUrl, format: str = "mp4"):
    """Return JSON metadata and a temporary direct media URL; do not download media."""
    if format != "mp4":
        raise HTTPException(400, "Only format=mp4 is supported for direct-link responses")

    video_url = str(url)
    validate_url(video_url)
    cmd = [
        "yt-dlp", "--no-warnings", "--no-playlist", "--skip-download",
        "--dump-single-json", "-f", "b[ext=mp4]/b",
    ]
    cookie_path = os.environ.get("YOUTUBE_COOKIES_FILE", "")
    temp_cookie = None
    cookie_text = os.environ.get("YOUTUBE_COOKIES", "")
    if cookie_text:
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="yt-cookies-", suffix=".txt", delete=False)
        try:
            tmp.write(cookie_text)
            tmp.close()
            os.chmod(tmp.name, 0o600)
            temp_cookie = tmp.name
            cookie_path = temp_cookie
        except Exception:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    if cookie_path:
        if not Path(cookie_path).is_file():
            if temp_cookie:
                Path(temp_cookie).unlink(missing_ok=True)
            raise HTTPException(500, "Configured YouTube cookies file was not found")
        cmd += ["--cookies", cookie_path]
    cmd.append(video_url)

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
            "note": "The direct media URL is temporary and may expire. This endpoint returns JSON and does not download the media file.",
        }
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Metadata lookup timed out")
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "yt-dlp lookup failed")[-1200:]
        raise HTTPException(502, detail)
    except (json.JSONDecodeError, RuntimeError) as exc:
        raise HTTPException(502, str(exc))
    finally:
        if temp_cookie:
            Path(temp_cookie).unlink(missing_ok=True)
