# Privacy Policy

**Effective Date:** November 2026  
**Project:** Clipper (Open-Source Local AI Video Studio)

## 1. Local-First Privacy Guarantee

Clipper is designed from the ground up as a **100% local, offline-first** desktop application. All video ingestion, speech transcription, facial detection, timeline editing, and video rendering happen exclusively on your own computer hardware.

The maintainers of Clipper do not operate cloud processing servers, do not collect usage telemetry, and have zero access to your files, videos, transcripts, or accounts.

---

## 2. Information Processed on Your Device

When you use Clipper, the following data is created and stored **strictly on your local hard drive**:

* **Source Media & Generated Clips:** Imported `.mp4` files, downloaded streams, temporary working segments, and exported vertical clips stored in your local `output/` directory.
* **Transcripts & Project Metadata:** Local speech-to-text alignments, framing coordinates, render logs, and scheduled post queues stored in local project files and SQLite databases.
* **Channel Allowlists & Preferences:** Custom brand presets, safe-zone overlay configurations, and creator allowlists you configure inside the studio.

None of this information is ever uploaded to Clipper's developers or any external analytics service.

---

## 3. Platform Credentials & API Tokens

If you choose to connect optional publishing or discovery accounts (YouTube, TikTok, Instagram, X, or Twitch):

* **OS Keychain Storage:** All API tokens and secrets are stored locally inside your operating system's native credential vault (Windows Credential Manager, macOS Keychain, or Linux Secret Service). Plaintext secrets are never written to public configuration files or browser storage.
* **Direct Device-to-Platform Communication:** When you publish a clip or query public stream velocity, your computer communicates directly with the official platform APIs (Google/YouTube, TikTok, Meta/Instagram, X, or Twitch) using your own credentials.
* **No Intermediary Servers:** Clipper never routes your tokens, OAuth handshakes, or media uploads through any third-party relay server.

---

## 4. Third-Party Services & Models

* **Local AI Models:** Transcription (Faster-Whisper) and language/embedding models (via local Ollama) execute offline on your machine once downloaded.
* **External Platforms:** If you use Clipper to download public streams or publish clips to social platforms, your interactions with those services are governed by their respective Privacy Policies and Terms of Service:
  * [YouTube / Google Privacy Policy](https://policies.google.com/privacy)
  * [TikTok Privacy Policy](https://www.tiktok.com/legal/privacy-policy)
  * [Instagram / Meta Privacy Policy](https://privacycenter.instagram.com/policy)
  * [X Privacy Policy](https://x.com/en/privacy)
  * [Twitch Privacy Policy](https://www.twitch.tv/p/en/legal/privacy-notice/)

---

## 5. Data Retention & Deletion

Because all data lives on your own machine, you maintain complete control over retention and deletion:

* **Delete Media & Projects:** Delete the contents of your local `output/` and `data/` folders at any time to permanently erase all generated clips, transcripts, and local schedules.
* **Revoke Account Access:** Remove stored platform tokens directly inside the Clipper **Link Accounts** panel, through your OS Credential Manager / Keychain, or from your connected app settings on each social platform.

---

## 6. Changes to This Policy

Updates to this Privacy Policy will be published in this repository alongside new releases. For questions or privacy-related inquiries, open an issue in the official GitHub repository.

