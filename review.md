# Clipper Production Readiness Audit (`review.md`)

**Scope:** Adversarial security, `SECURITY.md` v1.0 compliance, architecture/code quality, and performance/accuracy audit of the full `AutoClipper` (`clipper`) repository (`pyproject.toml` `1.0.0-rc1` / `src/autoclipper/__init__.py` `0.1.0`).
**Severity Policy:** Only **`Very High`**, **`High`**, and **`Medium`** findings are reported. All citations correspond to verified source lines and tool outputs.

---

## Executive Summary

| Audit Stage | Grade | Production Gate |
| --- | :---: | --- |
| **Stage 1: Security & `SECURITY.md` v1.0 Compliance** | **D** | **Hard Release Block** |
| **Stage 2: Code Quality, Redundancy & Bloat** | **C** | **Not Ready** |
| **Stage 3: Performance, Latency & Accuracy** | **C** | **Not Ready** |
| **Overall Verdict** | **D** | **NOT READY FOR PRODUCTION** |

**Core Diagnosis:** `src/autoclipper/security/` contains well-engineered core primitives (`safe_join`, `verify_opened_file`, `run`, `http_client`, `SecretsStore`, `validate_media_url`, `build_hardened_ytdlp_opts`), and `tests/security/` unit-tests them cleanly in isolation. However, **almost every production caller bypasses these wrappers**, while the FastAPI web layer ships with a trivial authentication bypass (`webapp.py:81-84`), direct DOM XSS (`templates/index.html:4126, 4260-4274`), arbitrary upload path traversal (`webapp.py:659`), unverified media/pickle loading, disabled rights gating (`ingest.py:186-194`), ~2,989 LOC of orphaned/broken modules, blocking sync execution on the async event loop, and unqueued multi-thread GPU contention.

---

## Stage 1: Security & `SECURITY.md` v1.0 Compliance Audit — `[Grade: D]`

**Justification:** Grade **D** (Hard Release Block). Although hardened security wrappers exist in `src/autoclipper/security/`, critical trust boundaries fail open or are bypassed across the running application:
1. Omitting `x-session-token` completely bypasses POST/PUT/DELETE session authentication (`webapp.py:81-84`), and all sensitive `GET` routes lack auth altogether.
2. DOM XSS affects `templates/index.html` via 34 `.innerHTML` sinks coupled with zero CSP and `window.SESSION_TOKEN` exposed in DOM (`webapp.py:622`).
3. Arbitrary file overwrite via unsanitized `upload_dir / file.filename` (`webapp.py:659`) and `dest_dir / f"{preset.name}.json"` (`webapp.py:1634`), with zero `F3` media CDR.
4. Network, subprocess, `yt-dlp`, pickle (`np.load` without `allow_pickle=False`), `CredentialsManager` plaintext JSON secrets, and `sources.yaml` rights controls are systematically bypassed.
5. Zero OS sandboxing (`SB1`), insecure Docker container defaults (`--host 0.0.0.0` as `root`), empty model/font SHA-256 verification, and zero CI SAST/secret/SBOM controls (`SC1–SC3`).

### 1.1 `SECURITY.md` v1.0 Control Compliance Table (All 75 Controls)

| Control ID | Status | `file:line` | Gap |
| --- | :---: | --- | --- |
| **N1** | `PARTIAL` | `launch.bat:1-139`, `docker-compose.yml:1-56`, `docker/Dockerfile.cpu:1-45`, `docker/Dockerfile.nvidia:1-46` | `launch.bat` & Compose bind `127.0.0.1:8000`, but Dockerfiles `ENTRYPOINT` forces `--host 0.0.0.0`; no mTLS/proxy guard. |
| **N2** | `FAIL` | `src/autoclipper/webapp.py:59, 80-84, 622`, `launch.bat:1-139` | Missing `x-session-token` header bypasses `if tok and tok != SESSION_TOKEN`; non-constant-time `!=`; `GET` endpoints unauthenticated; no `HttpOnly; SameSite=Strict` cookie or bootstrap token exchange; `SESSION_TOKEN` embedded in DOM. |
| **N3** | `PARTIAL` | `src/autoclipper/webapp.py:629-693, 874-1666`, `src/autoclipper/config.py:25` | `config.py` uses `extra="ignore"`; most request models omit `extra="forbid"`; no JSON depth limit or strict `Content-Type: application/json` enforcement. |
| **N4** | `PARTIAL` | `src/autoclipper/webapp.py:56, 924, 1500, 1638, 1663, 1810`, `src/autoclipper/search/api.py:109, 128, 162, 196` | `docs_url=None, redoc_url=None` set, but `/openapi.json` remains enabled and raw exceptions/filesystem paths leak in HTTP responses. |
| **N5** | `MISSING` | `src/autoclipper/webapp.py:80-84`, `src/autoclipper/templates/index.html:1-4336` | No WebSocket/SSE endpoints implemented; zero `Sec-Fetch-Site` validation on any route. |
| **N6** | `FAIL` | `src/autoclipper/webapp.py:80-84` | No `Origin`/`Referer`/`Sec-Fetch-Site` check; omitting `x-session-token` allows cross-origin CSRF form/fetch `POST` attacks from any browser tab. |
| **N7** | `PARTIAL` | `tests/security/test_http_client.py:14-79`, `src/autoclipper/subtitles.py:138, 157`, `src/autoclipper/api_publishers.py:259, 379, 482, 599`, `src/autoclipper/llm.py:57, 97, 117` | `security/http_client.py` exists, but bypassed by `subtitles.py`, `api_publishers.py`, `llm.py`, `doctor.py:114`, `setup/executor.py:132, 141`, `setup/verify.py:316, 324`, `setup/wizard.py:202`, `scout/twitch.py:118, 140`, `scout/youtube.py:69`, `search/embed.py:143`, `plugins/builtins.py:30`. |
| **U1** | `FAIL` | `src/autoclipper/templates/index.html:3050, 3197-3206, 3367, 4126, 4260-4274` | 34 `.innerHTML` sinks interpolate unescaped `h.snippet`, `it.channel_name`, `it.stream_title`, `it.ai_category`, `it.why_trending`, `item.id/title`, and `err.message`. |
| **U2** | `FAIL` | `src/autoclipper/webapp.py:56`, `src/autoclipper/templates/index.html:11, 626, 1161` | Zero CSP response header; inline `<style>` (`L11`), inline `<script>` (`L1161`), and 115 inline `on*=` attributes (`L626, 631, 635, 639, 689, 782, 805, 831`, etc.). |
| **U3** | `FAIL` | `src/autoclipper/webapp.py:622`, `src/autoclipper/templates/index.html:2052` | `SESSION_TOKEN` exposed in `<meta>` and `window.SESSION_TOKEN`; zero `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, or `Referrer-Policy` headers. |
| **F1** | `PARTIAL` | `tests/security/test_files_and_paths.py:12-30`, `src/autoclipper/webapp.py:659, 1634` | `safe_join` implemented and tested, but bypassed by `upload_dir / file.filename`, `dest_dir / f"{preset.name}.json"`, `trim/api.py:275`, and `housekeeping.py:166`. |
| **F2** | `PARTIAL` | `tests/security/test_files_and_paths.py:33-88`, `src/autoclipper/ingest.py:317` | `safe_join` blocks symlinks/junctions/ADS/UNC, but `ingest.py:317` creates `os.symlink`, and raw joins in `webapp.py:659, 1634` skip `safe_join`. |
| **F3** | `FAIL` | `src/autoclipper/webapp.py:629-693`, `src/autoclipper/ingest.py:1-339` | Zero magic-byte check, container/codec/pixel-dimension allowlist, or FFmpeg quarantine CDR re-encode on uploaded/downloaded media. |
| **F4** | `PARTIAL` | `tests/security/test_files_and_paths.py:90-100`, `src/autoclipper/scheduler.py:94`, `src/autoclipper/editor.py:162, 458` | `ensure_user_only_dir`/`verify_opened_file` tested, but bypassed in non-atomic writes (`scheduler.py:94`, `package.py:281, 286`, `editor.py:162, 458`, `review.py:45`, `api_publishers.py:133`). |
| **P1** | `PARTIAL` | `tests/security/test_subprocess_runner.py:13-65`, `src/autoclipper/webapp.py:2108-2112`, `src/autoclipper/cli.py:964` | `security/proc.py` exists, but >25 raw `subprocess.run`/`Popen` calls bypass it across `webapp.py`, `cli.py`, `diarization.py:201`, `doctor.py:47, 133`, `encoders.py:45`, `features.py:139`, `fidelity.py:103, 135, 167`, `housekeeping.py:25`, `live.py:231`, `signals.py:51`, `setup/wizard.py:243`, `plugins/builtins.py:51`, `check_system.py:128+`. |
| **P2** | `PARTIAL` | `src/autoclipper/safety.py:1-236` | `ass_escape` helper exists in `safety.py`, but lacks dedicated negative security tests verifying filtergraph/subtitle breakout resistance in `tests/security/`. |
| **P3** | `PARTIAL` | `src/autoclipper/setup/executor.py:160`, `src/autoclipper/doctor.py:26-29` | Downloaded font SHA-256 checksums are missing/empty, skipping integrity verification before rendering with libass. |
| **P4** | `FAIL` | `tests/security/test_urls.py:87-100`, `src/autoclipper/ingest.py:159-172, 224-233, 258-269`, `src/autoclipper/cut.py:103-117`, `src/autoclipper/batch.py:45-53` | `build_hardened_ytdlp_opts` passes tests, but `ingest.py`, `cut.py`, and `batch.py` invoke raw `yt_dlp.YoutubeDL` without `--ignore-config`, `--no-exec`, `--no-plugin-dirs`, or `-generic`. |
| **P5** | `FAIL` | `src/autoclipper/webapp.py:2107-2112`, `launch.bat:50, 64, 71` | `webapp.py` launches `explorer.exe`/`open`/`xdg-open` via raw `subprocess.Popen`; `launch.bat` contains unquoted/unescaped `%PATH%` expansion inside parenthesized `if`/`else` blocks. |
| **M1** | `FAIL` | `src/autoclipper/setup/executor.py:132, 141, 160`, `src/autoclipper/doctor.py:26-29` | Model/font manifests omit SHA-256 digests (`None`/`""`), causing `executor.py` to skip hash verification; fetches use raw `urllib.request.urlopen`. |
| **M2** | `FAIL` | `src/autoclipper/search/index.py:187, 197` | Calls `np.load(vectors_path)` and `np.load(energy_path)` without `allow_pickle=False`; zero negative `M2` tests. |
| **M3** | `FAIL` | `config.yaml:1-20`, `src/autoclipper/plugins/loader.py:119` | Ollama models referenced by mutable tag (`qwen2.5:14b`) without digest pin; `plugins/loader.py` executes unverified `.py` plugins. |
| **S1** | `FAIL` | `src/autoclipper/api_publishers.py:68, 124-135`, `.gitignore:27-35` | `CredentialsManager` bypasses `SecretsStore` and unconditionally writes plaintext `data/credentials.json` without `0600` ACLs (though `.gitignore` excludes `*credentials*.json`). |
| **S2** | `PARTIAL` | `tests/security/test_secrets_store.py:38-58`, `src/autoclipper/api_publishers.py:477, 525` | `SecretScrubFilter` exists, but Instagram requests pass `access_token` in URL query parameters (`L477, 525`), and HTTP responses expose raw exception traces. |
| **S3** | `MISSING` | `src/autoclipper/api_publishers.py:1-705`, `src/autoclipper/webapp.py:1-2360` | No OAuth 2.0 Authorization Code + PKCE or loopback callback handler implemented. |
| **S4** | `PARTIAL` | `tests/security/test_secrets_store.py:60-75`, `src/autoclipper/ingest.py:159-172` | `ephemeral_cookies_file` implemented and tested, but `ingest.py` raw `yt_dlp` calls fail to wire `build_hardened_ytdlp_opts` / ephemeral cookie cleanup consistently. |
| **D1** | `PARTIAL` | `src/autoclipper/llm.py:57` | Core transcription and LLM inference run locally, but `llm.py` skips `validate_ollama_url`, allowing unvalidated non-loopback endpoints. |
| **D2** | `MISSING` | `src/autoclipper/webapp.py:924, 1500, 1638, 1663, 1810` | No PII/filesystem-path scrubber on diagnostics or error responses; full Windows paths leak to clients. |
| **D3** | `FAIL` | `src/autoclipper/templates/index.html:8-12` | External Google Fonts CDN (`<link>` + `@import`) loaded automatically on every Studio UI view. |
| **L1** | `PARTIAL` | `src/autoclipper/llm.py:43-57`, `src/autoclipper/candidates.py:39-42`, `src/autoclipper/commands/parser.py:161` | `validate_ollama_url` not called in `llm.py`; `"tools": []` omitted from payload (`L43-51`); `candidates.py` only strips `<<<TRANSCRIPT`/`TRANSCRIPT>>>` (allows `</query>`/`</passages>` injection); `parser.py` injects unescaped `user_prompt`. |
| **R1** | `FAIL` | `src/autoclipper/webapp.py:1-2360` | `SessionRateLimiter` exists only in `search/api.py`, `trim/api.py`, `scout/api.py`; core endpoints (`/api/run`, `/api/manual_clip`, `/api/setup/*`, `/api/publish/*`) lack rate limits and `429 Retry-After` headers. |
| **R2** | `MISSING` | `src/autoclipper/webapp.py:80-84` | Zero failed-auth tracking or exponential backoff on invalid `x-session-token` attempts. |
| **R3** | `FAIL` | `src/autoclipper/webapp.py:695` | Spawns unbounded daemon `threading.Thread` workers (`JobQueue` is only passive ledger), permitting concurrent GPU OOM DoS. |
| **R4** | `PARTIAL` | `config.yaml:1-20`, `src/autoclipper/webapp.py:629-693` | `config.yaml` defines `min_free_gb: 15.0`, but `/api/run` uploads and CLI downloads omit pre-write disk-floor enforcement and upload size caps. |
| **R5** | `PARTIAL` | `tests/security/test_http_client.py:63-79`, `src/autoclipper/subtitles.py:138, 157`, `src/autoclipper/webapp.py:629-693` | `http_client` enforces byte caps, but raw `httpx`/`urllib` callers and multipart upload handler (`webapp.py`) have no response/body caps. |
| **E1** | `PARTIAL` | `tests/security/test_subprocess_runner.py:19-48`, `src/autoclipper/__init__.py:1-31`, `src/autoclipper/setup/executor.py:274` | `build_safe_env`/`resolve_binary` exist, but `doctor.py`, `setup/executor.py`, and `setup/wizard.py:238` call `shutil.which`; `__init__.py` mutates `os.environ["PATH"]` on import. |
| **E2** | `PARTIAL` | `tests/security/test_subprocess_runner.py:50-55`, `src/autoclipper/webapp.py:2108-2112` | `security/proc.py` binds Job Objects, but >25 raw `subprocess` calls bypass tree cleanup and timeouts. |
| **E3** | `FAIL` | `src/autoclipper/plugins/loader.py:119` | Executes arbitrary unverified `.py` files dynamically via plugin loading without allowlist hashes or signatures. |
| **E4** | `PARTIAL` | `tests/security/test_subprocess_runner.py:34-43`, `src/autoclipper/cli.py:964` | Raw `subprocess` callers bypass `build_safe_env()`, potentially inheriting host environment secrets. |
| **E5** | `PARTIAL` | `launch.bat:50, 64, 71` | Scripts lack Authenticode signatures; `launch.bat` expands unquoted `%PATH%` in parenthesized blocks and invokes bare `.venv\Scripts\pip`. |
| **X1** | `FAIL` | `src/autoclipper/ingest.py:186-194, 302-309` | `sources.yaml` rights/allowlist verification and ownership gate are commented out / disabled. |
| **V1** | `PASS` | `tests/security/test_urls.py:39-47` | Length `<=2048` and control/whitespace rejection enforced in `validate_media_url`. |
| **V2** | `PASS` | `tests/security/test_urls.py:29-37` | `file://`, `javascript:`, `data:`, `rtmp://`, userinfo rejected in `validate_media_url`. |
| **V3** | `PASS` | `tests/security/test_urls.py:29-37` | Host/path platform allowlist enforced in `validate_media_url` & `detect_platform`. |
| **V4** | `PASS` | `tests/security/test_urls.py:49-61` | Tracking parameters stripped and canonical URL rebuilt cleanly in `validate_media_url`. |
| **V5** | `PARTIAL` | `tests/security/test_urls.py:63-85`, `src/autoclipper/ingest.py:159-172` | `resolve_short_link` enforces 3-hop cap & re-validation in unit tests, but direct `yt_dlp` paths in `ingest.py`/`cut.py`/`batch.py` bypass `V1–V5` checks. |
| **V6** | `FAIL` | `tests/security/test_urls.py:87-100`, `src/autoclipper/ingest.py:159-172, 224-233, 258-269`, `src/autoclipper/cut.py:103-117`, `src/autoclipper/batch.py:45-53` | Hardened `yt-dlp` flags are not applied by `ingest.py`, `cut.py`, or `batch.py`. |
| **V7** | `PARTIAL` | `tests/security/test_urls.py:29-37`, `src/autoclipper/cut.py:103-117` | `validate_media_url` fails closed, but `cut.py` / `batch.py` / raw `ingest.py` paths can run without strict fail-closed validation. |
| **V8** | `PARTIAL` | `tests/security/test_urls.py:49-61`, `src/autoclipper/ingest.py:159-172` | Canonical URL rebuilt inside `validate_media_url`, yet bypassed when raw URLs reach unhardened `yt_dlp` calls. |
| **V9** | `PASS` | `tests/security/data/bad_urls.txt:1-54`, `tests/security/test_urls.py:29-37` | Negative corpus present and all entries rejected by `validate_media_url` & `detect_platform`. |
| **A1** | `FAIL` | `src/autoclipper/api_publishers.py:59-188` | Global platform credentials without per-job `account_id` binding or explicit isolation. |
| **A2** | `MISSING` | `src/autoclipper/api_publishers.py:1-705`, `src/autoclipper/publisher.py:1-264` | Zero live pre-publish identity ("who am I") check against platform API before upload. |
| **A3** | `FAIL` | `src/autoclipper/webapp.py:2266` | Trusts client-supplied boolean `payload.get("confirmed", False)` instead of server-minted HMAC confirm token. |
| **A4** | `FAIL` | `src/autoclipper/api_publishers.py:68, 124-135`, `tests/security/test_secrets_store.py:19-28` | `SecretsStore` supports `clipper:{platform}:{account_id}`, but live `CredentialsManager` bypasses it with `SERVICE_NAME="AutoClipper"` flat keys. |
| **A5** | `MISSING` | `src/autoclipper/scheduler.py:1-246`, `src/autoclipper/api_publishers.py:1-705` | Disconnecting credentials does not cancel queued/scheduled posts for that account. |
| **A6** | `MISSING` | `src/autoclipper/api_publishers.py:1-705`, `src/autoclipper/publisher.py:1-264` | No idempotency key generated or tracked across publish retries / UI double-clicks. |
| **A7** | `MISSING` | `src/autoclipper/api_publishers.py:1-705`, `src/autoclipper/publisher.py:1-264` | No mandatory private/draft safe default before explicit user confirmation. |
| **A8** | `MISSING` | `src/autoclipper/webapp.py:2266` | No dedicated first-publish confirmation workflow bound to account identity. |
| **PV1** | `PARTIAL` | `src/autoclipper/track.py:1-339`, `src/autoclipper/diarization.py:1-425` | Biometric face/voice processing runs locally, but lacks user consent disclosure and cache wipe controls. |
| **PV2** | `MISSING` | `src/autoclipper/housekeeping.py:226` | No 30-day retention TTL enforcement and no "Delete all my data" workflow. |
| **PV3** | `FAIL` | `src/autoclipper/render.py:670-782` | Export FFmpeg command omits `-map_metadata -1`, leaking source/encoder metadata tags. |
| **PV4** | `FAIL` | `src/autoclipper/webapp.py:924, 1500, 1638, 1663, 1810` | Diagnostics and API errors expose raw Python exceptions and local filesystem paths. |
| **PV5** | `FAIL` | `src/autoclipper/templates/index.html:8-12` | Loads Google Fonts externally on UI startup. |
| **PV6** | `PARTIAL` | `config.yaml:1-20`, `src/autoclipper/webapp.py:659` | `keep_source: true` retains all uploaded/ingested media indefinitely without automatic expiry. |
| **SB1** | `MISSING` | `src/autoclipper/security/proc.py:1-301` | No AppContainer / Restricted Token (Windows) or Landlock / seccomp (Linux) around `ffmpeg`/`ffprobe`/`yt-dlp`. |
| **SB2** | `MISSING` | `src/autoclipper/webapp.py:1-2360` | Server operates strictly over TCP loopback; zero UDS or ACL-restricted Named Pipes IPC. |
| **SB3** | `FAIL` | `docker/Dockerfile.cpu:1-45`, `docker/Dockerfile.nvidia:1-46`, `docker-compose.yml:1-56` | Containers run as `root` with `--host 0.0.0.0`, lacking `--cap-drop=ALL`, `no-new-privileges`, seccomp, and `--read-only`. |
| **DB1** | `FAIL` | `src/autoclipper/job_queue.py:39-44, 155-159`, `src/autoclipper/watch.py:74-78`, `src/autoclipper/scheduler.py:94` | SQLite connections omit `PRAGMA trusted_schema = OFF` and `PRAGMA secure_delete = ON`; scheduler uses non-atomic plain JSON instead of SQLite. |
| **DB2** | `PARTIAL` | `tests/security/test_secrets_store.py:31-36`, `src/autoclipper/webapp.py:83` | `verify_token_constant_time` exists, but `webapp.py:83` uses `!=`; zero `RLIMIT_CORE = 0` / crash minidump suppression. |
| **DB3** | `FAIL` | `src/autoclipper/publisher.py:1-264`, `.gitignore:24` | `posts.csv` is an unsigned plain CSV log with zero cryptographic hash-chaining or credential/delete audit trail. |
| **SC1** | `FAIL` | `.github/workflows/ci.yml:1-58` | Actions use mutable tags (`@v4`, `@v5`) instead of 40-char SHAs; lacks `permissions`, `persist-credentials: false`, SAST (`bandit`/`semgrep`), secret scan (`gitleaks`), `pip-audit`, and SLSA provenance. |
| **SC2** | `MISSING` | `.github/workflows/ci.yml:1-58`, `scripts/release.py:1-211` | Zero release signing, detached checksums, or Windows Authenticode signing. |
| **SC3** | `FAIL` | `pyproject.toml:1-75`, `.github/` | No `dependabot.yml` (7-day cooldown), no `CODEOWNERS`, no hash-pinned `requirements.lock` (`pyproject.toml` uses unpinned `>=` ranges). |
| **OP1** | `MISSING` | `src/autoclipper/webapp.py:1-2360`, `src/autoclipper/doctor.py:1-224` | No startup security self-check verifying loopback bind, auth invariants, directory ACLs, or wrapper enforcement. |
| **OP2** | `MISSING` | `src/autoclipper/webapp.py:1-2360`, `src/autoclipper/templates/index.html:1-4336` | No Panic / Lockdown endpoint to wipe tokens/secrets/cookies and halt all active jobs/scheduled posts. |

*(Coverage summary: **6 PASS**, **22 PARTIAL**, **33 FAIL**, **14 MISSING** across 75 `SECURITY.md` controls; only 25/75 controls have security tests in `tests/`.)*

---

### 1.2 Stage 1 Findings (`Very High` / `High` / `Medium`)

1. **[Very High] Complete Authentication & CSRF Bypass Across Web API (`N2`, `N6`, `DB2`)**
   - **Location:** `src/autoclipper/webapp.py:81-84, 622, 726-746`
   - **Exploit / Impact:** The middleware only validates `x-session-token` `if tok and tok != SESSION_TOKEN:`. Any attacker (or malicious webpage via cross-origin `fetch`/`<form>` POST) simply **omits** the `x-session-token` header to gain unauthenticated write access to `/api/run`, `/api/manual_clip`, `/api/publish/*`, `/api/setup/*`, `/api/commands/parse`, and file-revealing endpoints. Meanwhile, `GET` routes (`/api/publish/credentials`, `/api/jobs`, `/api/meta/{video_id}`, `/api/search`, `/api/schedules`, `/api/cta_image`, `/api/cta_video`, `/api/clip/{job}/{file}`) enforce zero auth, `launch.bat` performs no bootstrap token exchange, `SESSION_TOKEN` is exposed via DOM (`L622`), and `!=` leaks timing side channels.
   - **Optimal Fix:** Implement the canonical `N2`/`N5`/`N6` bootstrap exchange (launch OTP -> `HttpOnly; SameSite=Strict` cookie + `X-CSRF-Token` header verified via `hmac.compare_digest` + `Sec-Fetch-Site: same-origin` on **every** `/api/*` route, failing closed when either header or cookie is absent, and delete `SESSION_TOKEN` from HTML/JS).

2. **[Very High] Arbitrary Path Traversal File Overwrite & Unscreened Media Upload (`F1`, `F2`, `F3`, `R5`)**
   - **Location:** `src/autoclipper/webapp.py:629-693` (`L659`), `src/autoclipper/webapp.py:1634`, `src/autoclipper/trim/api.py:275`, `src/autoclipper/housekeeping.py:166`, `src/autoclipper/ingest.py:317`
   - **Exploit / Impact:** `dest = upload_dir / file.filename` (`webapp.py:659`) and `dest_dir / f"{preset.name}.json"` (`webapp.py:1634`) perform raw `Path` concatenation with attacker/client strings, allowing `../` or absolute-path overwrite (e.g., overwriting Python modules, scripts, or user files outside `work/`). Furthermore, uploaded videos bypass `F3` completely (no size cap, no magic bytes check, no container/codec/dimension limits, no FFmpeg quarantine re-encode), and `ingest.py:317` creates banned OS symlinks.
   - **Optimal Fix:** Route every path construction through `security.paths.safe_join` + `Path(file.filename).name` (and regex-pinned `[A-Za-z0-9_-]+` IDs), stream-cap multipart uploads to disk under a `15 GB`/configured quota, quarantine-remux/probe all uploaded/downloaded media via sandboxed `ffprobe`/`ffmpeg` before workspace admission, and replace `ingest.py:317` symlink with hardlink/canonical file reference.

3. **[Very High] Direct DOM XSS & Missing CSP/Security Headers (`U1`, `U2`, `U3`, `D3`, `PV5`)**
   - **Location:** `src/autoclipper/templates/index.html:8-12, 626, 1161, 2052, 3050, 3197-3206, 3367, 4126, 4260-4274`, `src/autoclipper/webapp.py:56, 622`
   - **Exploit / Impact:** Remote YouTube/Twitch stream titles, channel names, search snippets, AI categories, and error messages are concatenated straight into `.innerHTML` (34 sinks). Because `webapp.py` sends zero CSP, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, or `Referrer-Policy` headers, a single crafted Twitch stream title in Trend Scout or YouTube caption executes arbitrary JavaScript in the Studio origin and can read `window.SESSION_TOKEN` (`webapp.py:622`). External Google Fonts (`L8-12`) also violate `D3`/`PV5`.
   - **Optimal Fix:** Replace all `.innerHTML` templates with `textContent`/DOM node builders, extract the 4,336-line monolith's inline `<script>` (`L1161`), `<style>` (`L11`), and 115 `on*=` attributes into bundled static assets under `/static/` with bundled fonts, and attach strict response headers (`Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; ...`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`).

4. **[Very High] Systematic Wrapper Bypass for Outbound HTTP & Unhardened `yt-dlp` Execution (`N7`, `P4`, `V6`, `S4`, `R5`)**
   - **Location:** `src/autoclipper/subtitles.py:138, 157`; `src/autoclipper/api_publishers.py:259, 379, 482, 599`; `src/autoclipper/ingest.py:159-172, 224-233, 258-269`; `src/autoclipper/cut.py:103-117`; `src/autoclipper/batch.py:45-53`; `src/autoclipper/llm.py:57, 97, 117`; `src/autoclipper/setup/executor.py:132, 141`; `src/autoclipper/setup/verify.py:316, 324`; `src/autoclipper/setup/wizard.py:202`; `src/autoclipper/doctor.py:114`; `src/autoclipper/scout/twitch.py:118, 140`; `src/autoclipper/scout/youtube.py:69`; `src/autoclipper/search/embed.py:143`; `src/autoclipper/plugins/builtins.py:30`
   - **Exploit / Impact:** `subtitles.py:138, 157` calls raw `httpx.get(url, follow_redirects=True)` on attacker-controlled subtitle URLs extracted from media metadata (classic SSRF + open-redirect + memory exhaustion bypass). `api_publishers.py` follows unvalidated upload `Location`/`upload_url`/`uri` URLs via raw `httpx.Client`. Meanwhile, `ingest.py`, `cut.py`, and `batch.py` invoke raw `yt_dlp.YoutubeDL` instead of `build_hardened_ytdlp_opts`, re-enabling dangerous extractors (`-generic` missing), host yt-dlp configs, plugins, and playlists.
   - **Optimal Fix:** Remove every raw `httpx` and `urllib.request` call site in favor of `security.http_client` (with DNS pinning, `allow_redirects=False`, and domain allowlist including CDN/subtitle hosts and upload targets) and execute all `yt-dlp` operations strictly through `build_hardened_ytdlp_opts` + `ephemeral_cookies_file` in an isolated subprocess via `security.proc.run`.

5. **[Very High] Plaintext Credential Dump, Account Isolation Failure & Forged Publish Confirmation (`S1`, `S2`, `S3`, `A1–A8`)**
   - **Location:** `src/autoclipper/api_publishers.py:59-188` (`L68, 124-135, 477, 525`), `src/autoclipper/webapp.py:2266`, `src/autoclipper/scheduler.py:1-246`
   - **Exploit / Impact:** `CredentialsManager` ignores `security.secrets_store.SecretsStore`, stores un-namespaced platform tokens under legacy `SERVICE_NAME="AutoClipper"`, and unconditionally persists plaintext OAuth tokens to `data/credentials.json` without `0600` ACLs (`L133-134`). Instagram calls append `access_token` in URL query strings (`L477, 525`), risking log/proxy leakage. Publishing lacks `account_id` scoping (`A1`), pre-publish live identity verification (`A2`), OAuth PKCE (`S3`), idempotency keys (`A6`), disconnect-cancels-posts (`A5`), and server-minted HMAC confirm tokens — relying instead on spoofable client `confirmed=true` (`webapp.py:2266`).
   - **Optimal Fix:** Delete `CredentialsManager`, migrate exclusively to `SecretsStore` (`clipper:{platform}:{account_id}`) with OS keyring mandatory, move Instagram `access_token` out of URLs (`Authorization: Bearer` header / form POST), implement server-minted short-lived HMAC confirm tokens bound to `{clip_hash, platform, account_id, action}` plus live `who_am_i` verification and idempotency keys before upload.

6. **[High] Subprocess Wrapper Bypass & Unvalidated OS Launcher Calls (`P1`, `P5`, `E1`, `E2`, `E4`)**
   - **Location:** `src/autoclipper/webapp.py:2107-2112`; `src/autoclipper/cli.py:964`; `src/autoclipper/diarization.py:201`; `src/autoclipper/doctor.py:47, 133`; `src/autoclipper/encoders.py:45`; `src/autoclipper/features.py:139`; `src/autoclipper/fidelity.py:103, 135, 167`; `src/autoclipper/housekeeping.py:25`; `src/autoclipper/live.py:231`; `src/autoclipper/signals.py:51`; `src/autoclipper/setup/wizard.py:243`; `src/autoclipper/setup/executor.py:274`; `src/autoclipper/plugins/builtins.py:51`; `check_system.py:128, 131, 193, 217, 242, 274, 313, 319, 327, 350`
   - **Exploit / Impact:** Over 25 raw `subprocess.run`/`Popen` calls and `shutil.which` lookups bypass `security.proc.run`, skipping Job Object tree termination, `build_safe_env()` secret scrubbing, `-nostdin -protocol_whitelist file,pipe`, and CWD binary hijacking defenses (`resolve_binary`). `webapp.py:2107-2112` spawns `explorer.exe`/`open`/`xdg-open` outside the approved wrapper.
   - **Optimal Fix:** Replace every `subprocess.*` and `shutil.which` call with `security.proc.run` and `security.proc.resolve_binary`, and enforce `Section C` Semgrep rules in CI to block re-introduction.

7. **[High] Unsafe Pickle Loading (`M2`), Unverified Model/Font Downloads (`M1`, `M3`), and Unsigned Plugin Execution (`E3`)**
   - **Location:** `src/autoclipper/search/index.py:187, 197`; `src/autoclipper/doctor.py:26-29`; `src/autoclipper/setup/executor.py:160`; `src/autoclipper/plugins/loader.py:119`; `config.yaml:1-20`
   - **Exploit / Impact:** `np.load(vectors_path)` and `np.load(energy_path)` (`search/index.py:187, 197`) default cleanly only when `.npy` headers contain non-object dtypes — poisoned `.npy`/`.npz` files containing pickled objects could be deserialized (`allow_pickle=False` missing). Setup manifests leave font/model SHA-256 checksums empty so `executor.py:160` skips verification entirely, Ollama tags (`qwen2.5:14b`) lack digest pins, and `plugins/loader.py:119` executes arbitrary local `.py` code without hash/signature verification.
   - **Optimal Fix:** Pass `allow_pickle=False` to all `np.load` calls, populate mandatory immutable SHA-256 hashes in setup/doctor manifests (failing closed if missing), pin Ollama model digests, and remove or signature-lock `plugins/loader.py`.

8. **[High] LLM Prompt Injection Vectors & Missing Host/Tool Lockdown (`L1`)**
   - **Location:** `src/autoclipper/llm.py:43-57`; `src/autoclipper/candidates.py:39-42`; `src/autoclipper/commands/parser.py:161`
   - **Exploit / Impact:** `OllamaLLM.generate` (`llm.py:43-57`) omits `"tools": []` from the request payload and never calls `validate_ollama_url` (allowing SSRF/exfiltration if `ollama_host` config is tampered). `candidates.py:39-42` only strips `<<<TRANSCRIPT` / `TRANSCRIPT>>>`, failing to neutralize XML/delimiter breakouts (`</query>`, `</passages>`), while `commands/parser.py:161` injects raw `user_prompt` directly into the LLM prompt template without fencing or escaping.
   - **Optimal Fix:** Enforce `validate_ollama_url` + `"tools": []` in `llm.py`, wrap all untrusted transcripts/prompts in strict XML tags escaping `<`/`>`, and validate outputs strictly via Pydantic `extra="forbid"`.

9. **[High] Unbounded Job Threads (`R3`), Missing Rate-Limit/Lockout (`R1`, `R2`), and SQLite/Audit Gaps (`DB1`, `DB3`)**
   - **Location:** `src/autoclipper/webapp.py:695`; `src/autoclipper/job_queue.py:39-44, 155-159`; `src/autoclipper/watch.py:74-78`; `src/autoclipper/scheduler.py:94`; `src/autoclipper/publisher.py:1-264`
   - **Exploit / Impact:** `webapp.py:695` starts an unbounded number of parallel daemon threads without queueing (`JobQueue` only records status), enabling rapid GPU VRAM exhaustion or CPU/disk DoS. No global HTTP rate limiter, `429 Retry-After`, or token failure backoff exists (`R1`, `R2`). SQLite connections in `job_queue.py` and `watch.py` omit `PRAGMA trusted_schema = OFF` and `PRAGMA secure_delete = ON`, `scheduler.py` writes non-atomic JSON, and `posts.csv` lacks hash-chaining (`DB3`).
   - **Optimal Fix:** Enforce a strict single-worker GPU job semaphore/queue (`max_concurrent_heavy_jobs = 1`), apply global rate limiting + token-failure lockout in middleware, enable `PRAGMA trusted_schema = OFF` + `PRAGMA secure_delete = ON` at connection open, move scheduler state into SQLite, and hash-chain publish/credential audit records.

10. **[High] Missing Rights Gate (`X1`), Metadata Leakage (`PV3`), Zero Sandboxing (`SB1–SB3`), and Absent CI/Supply-Chain Controls (`SC1–SC3`, `OP1–OP2`)**
    - **Location:** `src/autoclipper/ingest.py:186-194, 302-309`; `src/autoclipper/render.py:670-782`; `docker/Dockerfile.cpu:1-45`; `docker/Dockerfile.nvidia:1-46`; `.github/workflows/ci.yml:1-58`; `pyproject.toml:1-75`
    - **Exploit / Impact:** `ingest.py` comments out `sources.yaml` rights checking (`X1`), `render.py` omits `-map_metadata -1` (`PV3`), Docker containers execute as `root` bound to `0.0.0.0` without `--cap-drop=ALL`/`no-new-privileges`/`--read-only` (`SB3`), no OS sandbox wraps `ffmpeg`/`yt-dlp` (`SB1`), CI uses mutable Action tags without `permissions`, SAST, `pip-audit`, `gitleaks`, Dependabot, `CODEOWNERS`, or signed releases (`SC1–SC3`), and neither startup security self-checks (`OP1`) nor Panic Lockdown (`OP2`) exist.
    - **Optimal Fix:** Re-enable `sources.yaml`/rights attestation, add `-map_metadata -1` to all render FFmpeg commands, harden Dockerfiles to non-root UID + `127.0.0.1` + dropped caps, SHA-pin CI actions with SAST/secret/SCA gates, and implement `OP1`/`OP2`.

11. **[Medium] Remaining Security Hygiene & Test Coverage Gaps (`N4`, `PV4`, `N3`, `V9`)**
    - **Location:** `src/autoclipper/webapp.py:56, 924, 1500, 1638, 1663, 1810`, `src/autoclipper/search/api.py:109, 128, 162, 196`, `tests/unit/test_security_hardening.py:1-47`
    - **Exploit / Impact:** `/openapi.json` remains exposed (`webapp.py:56`), raw exception details and Windows paths leak to clients, most Pydantic models omit `extra="forbid"`, and `tests/` only exercises ~33% (25/75) of `SECURITY.md` controls — notably missing negative checks for absent `x-session-token`, DOM XSS payloads, path-traversal uploads, and `np.load` pickle abuse.
    - **Optimal Fix:** Disable `openapi_url=None`, map internal errors to opaque error IDs (scrubbing filesystem paths), add `model_config = ConfigDict(extra="forbid")` globally, and add fail-closed negative tests covering every `N*`/`U*`/`F*`/`M2`/`A*` control.

---

## Stage 2: Code Quality, Redundancy & Bloat Audit — `[Grade: C]`

**Justification:** Grade **C**. While `src/autoclipper/security/` and core modules (`captions.py`, `models.py`) are reasonably clean, the repository suffers from substantial dead code (~2,989 LOC of orphaned/broken modules), severe duplication across 4–5 parallel framing/filtergraph engines, duplicate banners/rate-limiters/search engines/Ollama clients, broken runtime plugins, a broken full-suite `pytest` collection collision, and 288 `ruff` lint/syntax errors across `src` + `tests`.

### 2.1 Delete & Consolidate Table

| Target | Action | Est. LOC Removed | `file:line` & Rationale |
| --- | --- | :---: | --- |
| Orphaned creative/analysis modules (`analytics.py`, `broll.py`, `layout.py`, `multispeaker.py`, `music.py`, `sfx.py`, `temporal.py`, `transitions.py`, `translation.py`, `feedback.py`, `scoring.py`) | **Delete** | ~2,548 | Verified 0 production imports across `src/autoclipper/` (`feedback.py` & `scoring.py` only imported by orphaned `analytics.py`); contain dead math/type bugs (`sfx.py:255`, `translation.py:89`). |
| `src/autoclipper/plugins/builtins.py` & `plugins/loader.py` | **Delete** | ~280 | Unimported in runtime; actively broken (`builtins.py:37-38` calls nonexistent `OllamaLLM(host=..., json_schema=...)`; `L106` imports nonexistent `generate_karaoke_ass`), violates `E3`. |
| `src/autoclipper/review.py` (+ optional `gradio` dep) | **Delete** | ~161 | Redundant standalone Gradio UI superseded by `webapp.py` Studio; uses non-atomic write (`review.py:45`). |
| Framing / filtergraph sprawl (`framing.py`, `streamer_framing.py`, `panel_model.py`, `track.py`, inline `render.py`) | **Merge** | ~450 | Consolidate 4 overlapping layout/crop pipelines + duplicate mode hysteresis (`track.py:1` vs `framing.py:1`) + `render.py` inline filter builder into one unified engine. |
| Duplicate banner renderers (`banner.py` vs `banner_overlay.py`) | **Merge** | ~270 | Duplicate font resolution, PIL/ASS banner composition, and overlay logic; merge into one module. |
| Legacy search engine (`search/legacy.py`) | **Delete** | ~173 | Duplicated `tokenize()` / `BM25` alongside `search/engine.py` (285 LOC). |
| Triple `SessionRateLimiter` (`search/api.py`, `trim/api.py`, `scout/api.py`) | **Consolidate** | ~90 | Three identical rate-limiter classes; replace with one app-wide FastAPI middleware limiter. |
| Legacy `CredentialsManager` (`api_publishers.py:59-188`) & `safety.py` overlaps | **Merge / Delete** | ~200 | Replace `CredentialsManager` with `security.secrets_store` and prune redundant `safety.py` shims in favor of `security.*`. |
| Duplicated pipeline execution (`cli.py:1-970` vs `webapp.py:_run_pipeline` / `api_manual_clip`) | **Refactor** | ~350 | Extract a single pipeline runner service consumed cleanly by both CLI and Studio API. |
| Overlapping diagnostics (`check_system.py` + `doctor.py` + `hardware/profiler.py` + `setup/verify.py`) | **Consolidate** | ~400 | Four separate FFmpeg/GPU/Ollama/disk probe suites; fixes broken reverse import `hardware/profiler.py:12 -> check_system`. |
| 5 duplicate Ollama HTTP clients (`llm.py`, `doctor.py`, `setup/wizard.py`, `search/embed.py`, `plugins/builtins.py`) + 4 scoring weight definitions | **Consolidate** | ~150 | Route all Ollama requests through hardened `llm.py` (`security.http_client`); centralize scoring weights into `config.py`/`models.py`. |
| **Total Estimated Dead/Redundant Code** | — | **~5,072 LOC** | Massive architectural bloat reduction while removing broken/unmaintained attack surfaces. |

### 2.2 Stage 2 Findings (`Very High` / `High` / `Medium`)

1. **[High] Guaranteed Runtime Crashes (`TypeError`, `ImportError`, Broken Math) in Orphaned Modules**
   - **Location:** `src/autoclipper/plugins/builtins.py:37-38, 106`; `src/autoclipper/translation.py:89`; `src/autoclipper/sfx.py:255`
   - **Impact:** Calling built-in plugins raises `TypeError` (`OllamaLLM(host=..., json_schema=...)` mismatches `llm.OllamaLLM.__init__`) and `ImportError` (`from autoclipper.subtitles import generate_karaoke_ass`, which does not exist). `translation.py:89` similarly raises `TypeError` (`OllamaLLM(cfg=self.cfg)`). `sfx.py:255` computes linear division `20.0 * float(speech_amp / max(1e-4, combined_amp))` instead of `20.0 * math.log10(...)`, corrupting dBFS ducking levels.
   - **Optimal Fix:** Delete orphaned `plugins/*`, `translation.py`, and `sfx.py` completely (or fix constructors and `math.log10` if ever promoted to production).

2. **[High] Pytest Suite Collection Failure (`import file mismatch`) & Broken Installed-Package Boundary**
   - **Location:** `tests/unit/test_eval.py` vs `tests/golden/search/test_eval.py`; `src/autoclipper/hardware/profiler.py:12`; `src/autoclipper/__init__.py:1-31`
   - **Impact:** Running bare `pytest tests/` aborts with exit code `1` (`import file mismatch`) due to identically named `test_eval.py` modules without package namespaces. At runtime, `hardware/profiler.py:12` imports root-level `check_system.py`, breaking wheel/installed-package deployments outside repo root, while `__init__.py` reports mismatched version `"0.1.0"` (vs `pyproject.toml` `"1.0.0-rc1"`) and mutates `os.environ["PATH"]` on import.
   - **Optimal Fix:** Rename/namespace `test_eval.py`, fold required probes from `check_system.py` into `src/autoclipper/hardware/` cleanly, unify `__version__`, and remove import-time `PATH` side effects.

3. **[High] Aspect-Ratio Hardcoding, Caption Rerender Data Loss & Broken Resume Endpoint**
   - **Location:** `src/autoclipper/editor.py:308, 347, 412, 420, 426, 597`; `src/autoclipper/webapp.py:799`; `src/autoclipper/trim/api.py:275`
   - **Impact:** `editor.py` hardcodes `aspect_ratio="9:16"` across edit/reframe/caption rerender calls, clobbering `1:1`/`4:5`/`16:9` user selections. `rerender_clip_captions` (`editor.py:420`) discards banners, outro CTAs, and reframe overrides. `api_job_resume` (`webapp.py:799`) loses submitted job configuration flags. `trim/api.py:275` looks for `Path("transcripts") / req.video_id / "words.json"` instead of `work_dir / "transcribe.json"`.
   - **Optimal Fix:** Persist canonical per-clip render manifests (`meta.json` w/ `aspect_ratio`, `banner`, `cta`, `reframe_overrides`) and read transcript paths strictly via `safe_join(work_dir, vid, "transcribe.json")`.

4. **[Medium] Severe Duplication Across Framing, Pipelines, Rate Limiters, and 288 Ruff Lint/Syntax Errors**
   - **Location:** `src/autoclipper/track.py:1`, `framing.py:1`, `streamer_framing.py:1`, `panel_model.py:1`, `banner.py:1`, `banner_overlay.py:1`, `cli.py:1-970`, `webapp.py:1-2360`, `tests/unit/test_cli.py:73-74`, `tests/unit/test_shortcut_generator.py:19`
   - **Impact:** Feature fixes (like hysteresis, caption styles, or YouTube subtitle reuse `webapp.py:288` vs `cli.py:135`) diverge silently between duplicate code paths. `ruff check src tests` reports **288 errors** (100 in `src/`, plus 5 Python 3.11 syntax errors in tests), while `.github/workflows/ci.yml` ignores `tests/` under Ruff.
   - **Optimal Fix:** Delete ~2,989 LOC of orphaned modules, merge duplicate subsystems, remove unused imports/syntax issues across `src/` & `tests/`, and run `ruff check src tests` + full `pytest` cleanly in CI.

5. **[Medium] Non-Atomic JSON/State Writes & Unsafe Background Cleanup (`housekeeping.py`)**
   - **Location:** `src/autoclipper/scheduler.py:94`; `src/autoclipper/package.py:281, 286`; `src/autoclipper/editor.py:162, 458`; `src/autoclipper/review.py:45`; `src/autoclipper/api_publishers.py:133`; `src/autoclipper/housekeeping.py:226`
   - **Impact:** Direct unguarded file overwrites corrupt state on crash/power loss; `housekeeping.sweep()` (`L226`) risks evicting `_uploads` or active concurrent job directories during disk cleanup.
   - **Optimal Fix:** Standardize atomic write (`NamedTemporaryFile` same-dir + `fsync` + `os.replace`) and exclude `_uploads` + active `JobQueue` work dirs with explicit lock markers during `sweep()`.

---

## Stage 3: Performance, Latency, Accuracy & Final Production Verdict — `[Grade: C]`

**Justification:** Grade **C**. Heavy FFmpeg, Whisper, OpenCV, PIL, and Ollama calls execute directly inside `async def` FastAPI routes (blocking the event loop), redundant subprocesses decode/re-encode media up to three times per clip, hook scoring runs up to 27 sequential LLM round-trips per batch, whole MP4s/PCM tracks load into RAM, and silent accuracy bugs break diarized/long-transcript/CTA/scheduler behavior.

### 3.1 Performance & Accuracy Table

| Area | Severity | `file:line` | Bottleneck / Accuracy Bug | Impact | Optimal Fix |
| --- | :---: | --- | --- | --- | --- |
| **Event Loop Blocking** | **Very High** | `src/autoclipper/webapp.py:1896, 1923, 1945, 1967` (`api_clip_trim`, `api_clip_reframe`, `api_manual_clip`, `api_setup_*`, etc.), `src/autoclipper/search/api.py:68`, `src/autoclipper/scout/api.py:106, 200` | Synchronous FFmpeg, Whisper, OpenCV, PIL, subprocesses (`profiler.profile()` WMI/nvidia-smi), and blocking HTTP calls run directly inside `async def` routes. | Freezes Uvicorn completely for all UI polling, downloads, and status requests while editing/calibrating/searching. | Convert pure blocking handlers to `def` (FastAPI threadpool) or dispatch CPU/GPU work via bounded worker queue (`anyio.to_thread`). |
| **Multi-Pass Transcoding & Post-Render Decode** | **High** | `src/autoclipper/cut.py:137-149`; `src/autoclipper/render.py:609, 670, 765, 782`; `src/autoclipper/editor.py:352, 429, 602`; `src/autoclipper/package.py:248` | `cut.py` re-encodes segment (`libx264 -crf 12`) -> `render.py` re-encodes clip -> `render.py:782` decodes output via `analyze_loudness` solely to log LUFS -> `_append_outro_cta` (`L609`) re-encodes again; `editor.py`/`package.py` copy full MP4s repeatedly. | ~2x–3x GPU/CPU render latency per clip, unnecessary generation quality loss, and wasted disk I/O. | Stream-copy or decode once in `render.py` via `-ss/-to` directly from source, remove post-render `L782` decode, concat normalized CTA cleanly, and render directly to target output (hardlink/rename). |
| **Duplicate Subprocess Extraction** | **High** | `src/autoclipper/features.py:197, 237`; `src/autoclipper/signals.py:51, 117` | Spawns `ffmpeg` twice per candidate on identical `[start, end]` timestamps (16 subprocesses for 8 candidates). | Adds seconds of redundant subprocess startup and audio decoding per job. | Extract audio PCM once per source/candidate window and share in-memory buffer between `features` and `signals`. |
| **Sequential 27x LLM Fact-Check Loop** | **High** | `src/autoclipper/hooks.py:169-175` | Evaluates up to 8 hook candidates one-by-one sequentially against Ollama per clip (up to 3 x 9 = 27 LLM HTTP requests). | Adds tens of seconds of serial LLM latency on every job. | Batch hook verification into one structured JSON Ollama prompt per clip (`num_hooks=3–8`). |
| **Full-File RAM Buffering** | **High** | `src/autoclipper/api_publishers.py:278-279, 401-402, 506-507, 618-619`; `src/autoclipper/diarization.py:201`; `src/autoclipper/fidelity.py:214` | Calls `video_f.read()` loading whole rendered MP4s into memory before upload; loads full VOD 16-bit PCM byte streams via `stdout=PIPE`. | High memory spikes / OOM risk on multi-hour VODs or large 4K clips. | Use chunked streaming uploads (`httpx` iterator / generator) and chunked PCM/WAV file streaming. |
| **Ignored Sliding Window (`num_ctx` Truncation)** | **High** | `src/autoclipper/candidates.py:191-208` | Ignores `cfg.window_s` / `cfg.overlap_s` during transcript prompting. | Long streams silently overflow 8192 `num_ctx`, dropping mid/late transcript candidates accurately. | Re-enable overlapping `window_s`/`overlap_s` sliding chunk extraction with candidate deduplication. |
| **Fake Candidate Debias Shuffle** | **High** | `src/autoclipper/rerank.py:72-73` | `_ = seed` leaves `candidates` unshuffled while claiming position-bias debiasing. | Deterministic first-position LLM bias remains unmitigated across reranks. | Actually shuffle with `random.Random(seed).shuffle(items)` and restore index mapping cleanly. |
| **No-Op Whisper `ranges` Offset Bug** | **High** | `src/autoclipper/transcribe.py:72-189` | `ranges` parameter ignored in `_transcribe_worker`, yet shifts timestamp offsets if non-empty. | Corrupts aligned word timestamps whenever `ranges` filtering is passed. | Either extract/slice `ranges` properly before ASR or reject unused `ranges` parameter cleanly. |
| **CLI Subtitle Re-Work** | **Medium** | `src/autoclipper/cli.py:135` vs `src/autoclipper/webapp.py:288` | `cli.py` ignores downloaded `ingested.subtitles` and re-runs full Whisper transcription. | Wastes minutes of GPU Whisper time on CLI runs that already fetched YouTube timed tokens. | Share `webapp.py:288` subtitle fast-path inside unified pipeline runner. |
| **Stale CTA Cache Key** | **Medium** | `src/autoclipper/render.py:193-195` | Caches CTA as `normalized_cta_{tw}x{th}.mp4` keyed solely on dimensions, ignoring input CTA video hash. | Replacing CTA media silently plays the old cached CTA video across renders. | Include SHA-256 prefix of CTA source bytes in normalized cache filename (`normalized_cta_{sha[:12]}_{tw}x{th}.mp4`). |
| **Search Index / Embed Rebuilds & Scheduler Timezones** | **Medium** | `src/autoclipper/search/api.py:68`, `src/autoclipper/search/embed.py:143`, `src/autoclipper/scheduler.py:189`, `src/autoclipper/config.py:113` | `search/api.py` reloads `vectors.npy` and rebuilds BM25 per request; `embed.py` opens new `urllib` connections per batch; `scheduler.py:189` compares timestamps lexicographically (`scheduled_time <= now_iso`) with no daemon loop; `config.py:113` allows `max_dur` beyond `frame_plan`. | Repeated search disk/CPU overhead; timezone-mismatched schedules never trigger correctly (and no scheduler worker runs them anyway). | Cache search index handles in memory invalidated by mtime/version, reuse `http_client` session pool, parse aware UTC datetimes (`datetime.fromisoformat`), and clamp `max_dur`. |

---

### 3.2 Automated Check Output

Recorded verbatim from read-only tool executions in `c:\Users\user\Documents\CLIPPER`:

- **`pytest` (full suite: `.venv\Scripts\python.exe -m pytest tests/`) — FAILED (exit code 1):**
  - `collected 764 items / 1 error`
  - Error: `import file mismatch` — `pytest` failed attempting to import `tests/golden/search/test_eval.py` when collecting `tests/unit/test_eval.py`.
- **`pytest` (filtered, excluding `test_eval.py` collision and `tests/golden`: `.venv\Scripts\python.exe -m pytest tests/ --ignore=tests/unit/test_eval.py --ignore=tests/golden -q --tb=line`) — PASSED (with exclusions, exit code 0):**
  - `760 passed, 3 skipped in 136.17s (0:02:16)`
- **`ruff` (`src/` only: `.venv\Scripts\ruff.exe check src --statistics`) — FAILED (100 errors):**
  - `48 F401` (`unused-import`), `29 I001` (`unsorted-imports`), `16 W293` (`blank-line-with-whitespace`), `3 F541` (`f-string-missing-placeholders`), `3 E402` (`module-import-not-at-top-of-file`), `1 F841` (`unused-variable`).
- **`ruff` (`src/` + `tests/`: `.venv\Scripts\ruff.exe check src tests --statistics`) — FAILED (288 errors):**
  - `161 F401`, `85 I001`, `16 W293`, `10 F841`, `7 F541`, `5 invalid-syntax` (Python 3.11 nested f-string quotes at `tests/unit/test_cli.py:73-74` and `tests/unit/test_shortcut_generator.py:19`), `3 E402`, `1 W291`.
- **`pip-audit` (`.venv\Scripts\pip-audit.exe`) — PASSED (third-party dependencies):**
  - Output: `No known vulnerabilities found` (note: local package `autoclipper (0.1.0)` is skipped because it is not hosted on PyPI).
- **`bandit`:** `NOT RUN` (not installed in `.venv\Scripts\` or `PATH`).
- **`semgrep`:** `NOT RUN` (not installed in `.venv\Scripts\` or `PATH`).
- **`gitleaks`:** `NOT RUN` (not installed in `.venv\Scripts\` or `PATH`).

---

### 3.3 Final Production Readiness Verdict

**Overall Grade: `D` — `NOT READY FOR PRODUCTION`**

#### Final Scorecard
| Dimension | Grade | Gate Status | Summary |
| --- | :---: | :---: | --- |
| **Security & `SECURITY.md` v1.0** | **D** | **BLOCKED** | Auth bypass on omitted header (`webapp.py:81-84`), DOM XSS + missing CSP (`index.html`), traversal upload overwrite (`webapp.py:659`), bypassed `http_client`/`proc`/`yt-dlp`/`SecretsStore` wrappers, `np.load` pickle risk, disabled rights check, and zero CI SAST/signing. |
| **Architecture, Code Quality & Bloat** | **C** | **NOT READY** | ~5,072 LOC deletable/consolidatable (~2,989 LOC dead/broken modules), 4 framing engines, duplicate banners/rate limiters/pipelines, broken `pytest` collection, and 288 `ruff` errors. |
| **Performance, Latency & Accuracy** | **C** | **NOT READY** | Sync blocking inside `async def` routes, unqueued GPU threads, 27 sequential LLM hook calls, 2x–3x video transcode + decode, ignored `window_s`/`ranges`, broken `rerank` shuffle & CTA cache key. |
| **OVERALL VERDICT** | **D** | **NOT READY FOR PRODUCTION** | **Hard Release Block** until all `Very High` and `High` security, correctness, and blocking concurrency issues are resolved and verified. |

#### Prioritized Fix Order (`Very High` -> `High` -> `Medium`)

1. **`Very High` — Close Auth/CSRF Bypass & Lockdown Routes (`webapp.py:80-84, 622, 726-746`):** Implement canonical `N2`/`N5`/`N6` bootstrap cookie (`HttpOnly; SameSite=Strict`) + CSRF header via `hmac.compare_digest` + `Sec-Fetch-Site: same-origin` failing closed when missing, authenticate every `/api/*` endpoint (`GET` included), and stop exposing `SESSION_TOKEN` in HTML/JS.
2. **`Very High` — Eliminate Path Traversal & Enforce Upload `F3` CDR (`webapp.py:659, 1634`, `ingest.py:317`):** Wrap all file joins with `security.paths.safe_join`, remove symlink creation, enforce upload byte caps + magic bytes + codec allowlist + quarantine FFmpeg re-encode (`F3`).
3. **`Very High` — Fix DOM XSS, Add CSP/Security Headers & Bundle UI Assets (`index.html`, `webapp.py`):** Remove all 34 `.innerHTML` sinks, inline `<script>`/`<style>`, 115 `on*=` attributes, and external Google Fonts CDN; add strict `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy`.
4. **`Very High` — Enforce Security Wrappers Everywhere (`subtitles.py`, `ingest.py`, `cut.py`, `batch.py`, `api_publishers.py`, `llm.py`, `setup/*`, `scout/*`):** Route all HTTP via `security.http_client` (with DNS pinning + allowlist + byte cap) and all `yt-dlp` via `build_hardened_ytdlp_opts` + `ephemeral_cookies_file`.
5. **`Very High` — Replace `CredentialsManager` & Harden Publishing Auth (`api_publishers.py:59-188`, `webapp.py:2266`):** Delete plaintext `data/credentials.json` writer, mandate `SecretsStore` (`clipper:{platform}:{account_id}`), implement OAuth PKCE, move IG token out of query params, enforce `who_am_i` + idempotency keys + HMAC server confirm tokens + `account_id` scoping (`A1–A8`).
6. **`Very High` — Unblock Async Event Loop (`webapp.py`, `search/api.py`, `scout/api.py`):** Move synchronous FFmpeg/Whisper/OpenCV/HTTP work off `async def` handlers into bounded worker queues.
7. **`High` — Enforce Subprocess Wrapper, `M1–M3`, `L1`, `X1`, `PV3`, `DB1–DB3`, `SB3`, `SC1–SC3`:** Replace >25 raw `subprocess`/`shutil.which` calls with `security.proc.run`/`resolve_binary`; add `allow_pickle=False` to `np.load` (`search/index.py:187, 197`); add SHA-256 hashes for models/fonts and lock Ollama digests; delete unverified plugin loader; enforce `validate_ollama_url` + `"tools": []` + XML tag escaping (`L1`); re-enable `sources.yaml` gate (`X1`); add `-map_metadata -1` (`render.py`); enforce single-GPU job queue (`R3`), global rate limiting/backoff (`R1–R2`), SQLite `PRAGMA trusted_schema = OFF`/`secure_delete = ON` (`DB1`), hash-chained publish log (`DB3`), non-root/loopback Docker hardening (`SB3`), and SHA-pinned CI w/ `bandit`/`semgrep`/`pip-audit`/`gitleaks` (`SC1–SC3`).
8. **`High` — Fix Render/Accuracy/Concurrency Bugs & Prune Bloat:** Delete ~2,989 LOC dead/broken modules; consolidate 4 framing engines, banners, pipelines, and diagnostic probes; fix single-pass transcoding (`cut.py`/`render.py`), single audio extraction (`features.py`+`signals.py`), batched hook LLM check (`hooks.py`), chunked upload streaming (`api_publishers.py`), sliding transcript window (`candidates.py`), `rerank.py` shuffle, `transcribe.py` `ranges`, `editor.py` aspect ratio & caption manifest, `trim/api.py` transcript path, and `pytest` module collision.
9. **`Medium` — Polish Remaining Hardening, Hygiene & Tests:** Set `openapi_url=None`, redact filesystem paths/exceptions from HTTP/diag replies (`PV4`, `D2`), add `extra="forbid"` to all Pydantic models (`N3`), switch CTA cache key to content SHA-256 (`render.py:193`), parse timezone-aware timestamps in `scheduler.py:189`, make all JSON writes atomic, resolve all 288 `ruff` errors, and close the 67% `SECURITY.md` test coverage gap (including `OP1` startup check & `OP2` Panic Lockdown).
