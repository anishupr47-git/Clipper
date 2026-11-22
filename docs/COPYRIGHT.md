# AutoClipper Copyright, Fair Use & Licensing Guide (`docs/COPYRIGHT.md`)

> **Responsible Media Creation, Platform Terms, and Open-Source Compliance.**  
> Governed by `V3_PLAN.md` §9 (Licensing Checklist) and Task 6.4.

---

## 1. Overview & Tool Philosophy

AutoClipper (also known as *OpenClipper* / `clipper`) is a local-first software utility that assists creators in curating, transcribing, framing, and captioning video content for vertical formats (TikTok, YouTube Shorts, Instagram Reels).

Like a word processor, video editor, or browser, AutoClipper is a neutral technological tool. How you use it and what media you ingest, transform, and publish is your responsibility as a creator.

---

## 2. Fair Use, Transformative Creation & Attribution

### Understanding Fair Use
Under United States copyright law (17 U.S. Code § 107) and analogous fair dealing / quotation exceptions in international jurisdictions, using copyrighted material without explicit permission can be legally permissible when used for:
- **Transformative Commentary and Criticism:** Providing reaction, analysis, critique, or breakdown of gameplay, speeches, or news events.
- **News Reporting & Educational Analysis:** Quoting relevant segments to report on current events or illustrate educational principles.
- **Parody and Satire:** Substantially altering the context, meaning, or message of the original work.

### Best Practices for Responsible Clipping
1. **Add Value & Commentary:** Transformative content goes beyond raw rebroadcasting. Use the Streamer Dual-Stack layout or audio polish to add personal reactions, educational insights, or commentary.
2. **Attribute Original Creators:** Always credit original content creators. AutoClipper automatically generates a recommended pinned comment and description in `upload_metadata.json` citing the source video and channel. Include links to the original VOD whenever publishing.
3. **Respect Take-Down Requests:** If an original creator or rights holder requests the removal of a clip featuring their likeness or work, respect their wishes promptly.

---

## 3. Platform Terms of Service & Ingest Policies

- **User-Directed Operation:** AutoClipper ingests media only when explicitly instructed by the user via a URL or local file path.
- **No DRM Circumvention:** AutoClipper does **not** bypass, crack, or circumvent Digital Rights Management (DRM) mechanisms such as Google Widevine, Apple FairPlay, or Microsoft PlayReady. It cannot and will not download protected streaming services (e.g. Netflix, Disney+, Amazon Prime Video).
- **Platform Terms:** Ingesting content from platforms such as YouTube, Twitch, Kick, or X via `yt-dlp` must comply with platform terms. We encourage using AutoClipper for your own streams, Creative Commons media, public domain works, or content for which you possess explicit authorization.

---

## 4. Open Source & Bundled Licenses

AutoClipper is proud to stand on the shoulders of the open-source community. The core project and its dependencies are licensed as follows:

| Component | Role | License | Link |
|---|---|---|---|
| **AutoClipper Core** | Main application & CLI | MIT License | `LICENSE` |
| **FFmpeg** | Video encoding & audio processing | LGPL v2.1+ / GPL v3+ | [ffmpeg.org](https://ffmpeg.org/) |
| **faster-whisper** | GPU/CPU audio transcription | MIT License | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) |
| **CTranslate2** | Fast inference engine for Whisper | MIT License | [CTranslate2](https://github.com/OpenNMT/CTranslate2) |
| **OpenCV (YuNet)** | Real-time face tracking model | Apache 2.0 | [OpenCV Zoo](https://github.com/opencv/opencv_zoo) |
| **Montserrat Font** | Dynamic karaoke subtitles | SIL Open Font License (OFL) 1.1 | `assets/fonts/OFL.txt` |
| **Qwen 2.5 (Ollama)** | Local highlight reasoning & ranking | Apache 2.0 | [Qwen LM](https://github.com/QwenLM/Qwen2.5) |
| **yt-dlp** | Video audio stream extractor | Unlicense | [yt-dlp](https://github.com/yt-dlp/yt-dlp) |

*Full dependency license audits are cataloged in `docs/DEPENDENCIES.md`.*
