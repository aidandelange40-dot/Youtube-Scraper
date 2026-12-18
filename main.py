import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, HttpUrl

# One API path: /download. The root URL is a small browser UI for the same endpoint.
app = FastAPI(title="yt-dlp JSON API", version="1.7.0", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Content-Type"])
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
    cmd = ["yt-dlp", "--no-warnings", "--no-playlist", "--skip-download", "--dump-single-json"]
    list_cmd = ["yt-dlp", "--no-warnings", "--no-playlist", "--list-formats"]
    temp_cookie = None
    if cookie_text:
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="yt-cookies-", suffix=".txt", delete=False)
        try:
            tmp.write(cookie_text)
            tmp.close()
            os.chmod(tmp.name, 0o600)
            temp_cookie = tmp.name
            cmd += ["--cookies", temp_cookie]
            list_cmd += ["--cookies", temp_cookie]
        except Exception:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    cmd.append(url)
    list_cmd.append(url)
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=90)
        info = json.loads(result.stdout)
        listed = subprocess.run(list_cmd, check=True, capture_output=True, text=True, timeout=90)
        info["yt_dlp_list_formats"] = listed.stdout
        return info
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
    return {
        "format_id": f.get("format_id"), "ext": f.get("ext"),
        "resolution": f.get("resolution") or (f"{width}x{height}" if width and height else None),
        "height": height, "fps": f.get("fps"), "vcodec": f.get("vcodec"),
        "acodec": f.get("acodec"), "filesize": f.get("filesize") or f.get("filesize_approx"),
        "tbr_kbps": f.get("tbr"), "abr_kbps": f.get("abr"), "url": f.get("url"),
    }


def build_response(info: dict) -> dict:
    formats = [f for f in (info.get("formats") or []) if f.get("url")]
    video = [f for f in formats if f.get("vcodec") not in (None, "none")]
    audio = [f for f in formats if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")]
    video.sort(key=lambda f: (f.get("height") or 0, f.get("fps") or 0, f.get("tbr") or 0), reverse=True)
    audio.sort(key=lambda f: (f.get("abr") or f.get("tbr") or 0), reverse=True)
    return {
        "title": info.get("title"), "id": info.get("id"), "webpage_url": info.get("webpage_url"),
        "thumbnail": info.get("thumbnail"), "duration_seconds": info.get("duration"),
        "video_formats": [format_row(f) for f in video], "audio_formats": [format_row(f) for f in audio],
        "yt_dlp_list_formats": info.get("yt_dlp_list_formats"),
        "note": "Direct stream URLs are temporary and may expire. Separate video-only streams do not include audio.",
    }


@app.get("/", response_class=HTMLResponse)
def home():
    return PAGE


@app.get("/download")
def download_get(url: HttpUrl):
    # Browser address-bar requests use the optional shared Render environment secret.
    return build_response(extract_info(str(url), os.environ.get("YOUTUBE_COOKIES")))


@app.post("/download")
def download_post(body: LookupRequest):
    # Browser UI can pass each user's own cookies; server secret is fallback.
    return build_response(extract_info(str(body.url), body.cookies or os.environ.get("YOUTUBE_COOKIES")))


PAGE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>yt-dlp format lookup</title><style>
*{box-sizing:border-box}body{margin:0;background:#0b1020;color:#f5f7ff;font:15px/1.5 system-ui,sans-serif}.wrap{max-width:1000px;margin:auto;padding:38px 18px}h1{font-size:clamp(30px,5vw,46px);margin:8px 0}.muted{color:#a8b3ca}.card{background:#121a2d;border:1px solid #293650;border-radius:16px;padding:20px;margin:18px 0}label{display:block;font-weight:700;margin:12px 0 6px}input,textarea{width:100%;padding:12px;border:1px solid #35435f;border-radius:9px;background:#0b1223;color:white;font:inherit}textarea{min-height:100px;font:12px ui-monospace,monospace}button{border:0;border-radius:9px;padding:12px 18px;background:#7c9cff;color:#081020;font-weight:800;cursor:pointer}button:disabled{opacity:.5}.warning{color:#efd5a4;background:#29231a;padding:10px;border-radius:7px;font-size:13px}.status{white-space:pre-wrap;color:#70dfd1;margin-top:12px}.meta{display:flex;gap:16px;align-items:center}.meta img{width:150px;border-radius:8px}.section{margin-top:26px}.scroll{overflow:auto;border:1px solid #293650;border-radius:10px}table{width:100%;min-width:680px;border-collapse:collapse}td,th{text-align:left;padding:9px 11px;border-bottom:1px solid #293650;font-size:13px}th{color:#a8b3ca}a{color:#b8c9ff;font-weight:700}.small{font-size:12px;color:#a8b3ca}[hidden]{display:none!important}</style></head><body><main class="wrap"><div class="muted">ONE API ENDPOINT: /download</div><h1>Video & audio formats</h1><p class="muted">Paste a YouTube URL below. Or use the /download URL directly to get JSON.</p><section class="card"><form id="form"><label for="video-url">YouTube URL</label><input id="video-url" type="url" placeholder="https://www.youtube.com/watch?v=..." required><label for="cookies">Optional cookies.txt for this lookup</label><textarea id="cookies" placeholder="# Netscape HTTP Cookie File&#10;Paste your own exported cookies file only if needed"></textarea><p class="warning">Cookies are sent to this API for processing. Only submit cookies to a service you trust. They are not saved by the app.</p><button id="go">Show qualities</button><div class="status" id="status"></div></form></section><section class="card" id="results" hidden><div class="meta"><img id="thumb" alt=""><div><h2 id="title"></h2><div class="small" id="duration"></div></div></div><h2 class="section">Video qualities</h2><div id="video-formats"></div><h2 class="section">Audio qualities</h2><div id="audio"></div><details><summary>Raw yt-dlp --list-formats output</summary><pre id="raw-formats"></pre></details><p class="small" id="note"></p></section></main><script>
const $=s=>document.querySelector(s), form=$('#form');function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}function human(n){if(!n)return '—';let x=n,u='B';for(const v of ['KB','MB','GB']){if(x<1024)break;x/=1024;u=v}return x.toFixed(1)+' '+u}function table(rows,audio){if(!rows?.length)return '<p class="small">No formats returned.</p>';let h='<div class="scroll"><table><thead><tr><th>Quality</th><th>Format</th><th>Codec</th><th>Approx. size</th><th>Stream</th></tr></thead><tbody>';for(const f of rows){const q=audio?(f.abr_kbps?Math.round(f.abr_kbps)+' kbps':'Audio'):(f.resolution||'Video')+(f.fps?' · '+f.fps+' fps':'');const codec=[audio?null:f.vcodec,f.acodec&&f.acodec!=='none'?f.acodec:null].filter(Boolean).join(' / ')||'—';h+='<tr><td>'+esc(q)+'</td><td>'+esc(f.ext||'—')+' · '+esc(f.format_id||'—')+'</td><td>'+esc(codec)+'</td><td>'+human(f.filesize)+'</td><td>'+(f.url?'<a href="'+esc(f.url)+'" target="_blank" rel="noopener">Open stream</a>':'—')+'</td></tr>'}return h+'</tbody></table></div>'}form.addEventListener('submit',async e=>{e.preventDefault();$('#go').disabled=true;$('#status').textContent='Looking up…';$('#results').hidden=true;try{const body={url:$('#video-url').value};if($('#cookies').value.trim())body.cookies=$('#cookies').value;const r=await fetch('/download',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(d.detail||'Lookup failed');$('#title').textContent=d.title||'Video';$('#duration').textContent=d.duration_seconds?'Duration: '+d.duration_seconds+' seconds':'';$('#thumb').src=d.thumbnail||'';$('#thumb').hidden=!d.thumbnail;$('#video-formats').innerHTML=table(d.video_formats,false);$('#audio').innerHTML=table(d.audio_formats,true);$('#raw-formats').textContent=d.yt_dlp_list_formats||'';$('#note').textContent=d.note||'';$('#results').hidden=false;$('#status').textContent='Done.'}catch(e){$('#status').textContent='Error: '+e.message}finally{$('#go').disabled=false}});
</script></body></html>'''
