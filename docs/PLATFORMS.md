# Multi-Platform Ingestion Guide (`docs/PLATFORMS.md`)

> **Governed by `V3_PLAN.md` §7 (Task 7.2).**  
> Comprehensive compatibility matrix, platform quirks, and compliance policies for AutoClipper.

---

## 1. Supported Platform Matrix

| Platform | URL Pattern Examples | Content Types | Status | Authentication / Cookies |
|---|---|---|---|---|
| **YouTube** | `youtube.com/watch?v=...`, `youtu.be/...`, `youtube.com/shorts/...` | Full VODs, Shorts, Livestreams | **Production Ready (Tested)** | Optional `cookies.txt` for age-gated |
| **Twitch** | `twitch.tv/videos/<id>`, `clips.twitch.tv/<id>` | VODs, Highlights, Clips | **Tested & Supported** | `cookies.txt` required for sub-only VODs |
| **Kick** | `kick.com/video/<id>`, `kick.com/<channel>/videos/<id>` | Full Stream VODs, Clips | **Tested & Supported** | None required for public streams |
| **Rumble** | `rumble.com/v...`, `rumble.com/...html` | Standalone Videos | **Tested & Supported** | None |
| **X (Twitter)** | `x.com/<user>/status/<id>`, `twitter.com/<user>/status/<id>` | Video Tweets, Clips | **Tested & Supported** | None for public tweets |
| **Local Files** | `C:\path\to\stream.mp4`, `./videos/*.mkv` | `.mp4`, `.mkv`, `.mov`, `.webm`, `.avi` | **Production Ready (Tested)** | N/A (Local filesystem) |

---

## 2. Platform Quirks & Handling

### 1. Twitch VODs & Clips
- **Format:** Twitch streams broadcast via adaptive HLS (HTTP Live Streaming). AutoClipper configures `hls_prefer_native=True` and selects `bestvideo[height<=1080]+bestaudio`.
- **Subscriber-Only VODs:** Many affiliate/partner streamers lock past broadcasts to channel subscribers. Attempting to ingest a locked VOD will trigger:
  > `Subscriber-Only Content: This Twitch VOD is restricted to channel subscribers. Please provide cookies.txt with a valid subscriber session.`
- **Chat Spike Analysis:** When Twitch IRC chat logs or replay `.json` files are provided, AutoClipper automatically analyzes message velocity and viral token density (`"LUL"`, `"KEKW"`, `"W"`, `"CLIP THAT"`, `"POG"`) to boost highlight detection accuracy.

---

### 2. Kick Broadcasts
- **Format:** Kick streams utilize direct m3u8 manifests with AAC stereo audio. AutoClipper prioritizes `best[ext=mp4]` streams to avoid unnecessary intermediate remuxing steps.
- **Deletions & Expirations:** Kick VODs are automatically expunged after 30 to 60 days. Expired streams return a clear error:
  > `Broadcast Unavailable: The requested Kick video was deleted, expired, or made private by the broadcaster.`

---

### 3. Rumble
- **Format:** Rumble hosts standard progressive MP4 files across 480p, 720p, and 1080p resolutions. AutoClipper clamps maximum source resolution to 1080p to optimize Whisper transcription and face tracking performance.

---

### 4. X (Twitter)
- **Format:** Ingests native video attachments from status URLs. AutoClipper sanitizes canonical URLs to `https://x.com/i/status/<id>` before fetching metadata.

---

## 3. Compliance & Anti-Circumvention Policy

AutoClipper is an open-source, local-first video editorial studio. It operates strictly in compliance with applicable law and international copyright standards:
1. **Zero DRM Circumvention:** AutoClipper does **not** bypass, decrypt, or circumvent Digital Rights Management technologies (including Google Widevine, Apple FairPlay, or Microsoft PlayReady).
2. **User-Directed Ingest:** The tool processes content strictly at the user's manual direction. Users are responsible for ensuring they possess rights, creator authorization, or a valid Fair Use defense for all ingested media.
3. **No Private Account Scraping:** AutoClipper never scrapes or extracts unauthorized private content.
