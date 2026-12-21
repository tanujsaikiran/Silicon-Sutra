from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from config import BASE, YT_PRIVACY

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
SECRET = BASE / "client_secret.json"
TOKEN = BASE / "token.json"


def get_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    credentials = None
    if TOKEN.exists():
        credentials = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not credentials or not credentials.valid:
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            if not SECRET.exists():
                raise FileNotFoundError(
                    f"{SECRET} not found. Configure YouTube OAuth credentials first."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(SECRET), SCOPES)
            credentials = flow.run_local_server(port=0)
        TOKEN.write_text(credentials.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=credentials)


def upload(video: dict[str, Any], output_dir: Path) -> str | None:
    from googleapiclient.http import MediaFileUpload

    log_path = output_dir / "upload_log.json"
    if log_path.exists():
        try:
            log = json.loads(log_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not read upload log {log_path}: {exc}") from exc
    else:
        log = {}

    video_id = video["id"]
    if video_id in log:
        print(f"  = {video_id} already uploaded: {log[video_id]}")
        return log[video_id]
    path = output_dir / f"{video_id}.mp4"
    if not path.exists():
        raise FileNotFoundError(f"{path.name} is missing; render the video first")

    youtube = get_service()
    description = str(video.get("description", ""))
    if video.get("kind") == "short":
        description += "\n\n#Shorts #Tech #TechNews"
    body = {
        "snippet": {
            "title": str(video.get("title", ""))[:95],
            "description": description[:4900],
            "tags": video.get("tags", [])[:15],
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": YT_PRIVACY,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(path), chunksize=-1, resumable=True)
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )
    response = None
    while response is None:
        _, response = request.next_chunk()

    uploaded_id = response["id"]
    url = f"https://youtu.be/{uploaded_id}"
    print(f"  Uploaded: {url} ({YT_PRIVACY})")
    thumbnail = output_dir / f"{video_id}_thumb.jpg"
    if thumbnail.exists():
        try:
            youtube.thumbnails().set(
                videoId=uploaded_id,
                media_body=MediaFileUpload(str(thumbnail)),
            ).execute()
        except Exception as exc:
            print(f"  | thumbnail not set (channel may need phone verification): {exc}")
    log[video_id] = url
    log_path.write_text(json.dumps(log, indent=2), encoding="utf-8")
    return url
