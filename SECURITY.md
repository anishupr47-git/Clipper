# SECURITY.md (v1.0)

Clipper runs locally (127.0.0.1) and handles untrusted media, titles, transcripts, files and API tokens. This file has four parts: A how to report a problem, B the production gate (must all pass before a release), C coding rules every contributor and LLM agent follows, D repo and release hardening.

> **Priority:** Lock this specification in as **v1.0**. Prioritize **SB1** (sandboxing `ffmpeg`/`ffprobe`) and **SC1/SC3** (SLSA provenance + dependency cooldown), and put remaining effort into writing the negative tests so every box is provably green.

---

## A. Reporting a vulnerability

- Use GitHub Private Vulnerability Reporting (Security tab). Do not open a public issue.
- Include version/commit, OS, steps to reproduce, impact. We acknowledge within 72 hours and aim to fix critical issues within 14 days.
- Supported versions: the latest release and `main`.
- If you think your tokens leaked: Link Accounts -> Disconnect (revokes and deletes), then revoke the app in the platform's security settings, rotate your cookies file, and delete `data/` if unsure.

---

## B. Production gate (every box must pass; each has a test)

### B1. Threat model (short)

| Asset | Threats | Trust boundary |
| :--- | :--- | :--- |
| API tokens, cookies file | XSS theft, log leaks, repo leaks, malware | browser UI, logs, `data/` |
| User machine | RCE via media/model/archive parsing, command/filter injection | ffmpeg, yt-dlp, model loaders |
| Local web API | CSRF, DNS rebinding, other local users/ports | any website you visit, other processes |
| Disk/RAM/GPU | resource bombs, path traversal | uploaded files, remote media |
| Supply chain | poisoned dependency/action/model, hijacked maintainer | PyPI, GitHub Actions, model registries |

Untrusted inputs (always): stream/video titles, descriptions, chat text, transcripts, filenames, media files, LLM output, remote JSON, API responses. LLM output is untrusted too.

### B2. Controls and how they are verified

#### Network

| ID | Control | Verify |
| :--- | :--- | :--- |
| N1 | Bind 127.0.0.1 only (never 0.0.0.0); Docker publishes 127.0.0.1:8000:8000 | test + docker compose config grep |
| N2 | Per-launch session auth on every state-changing request and on sensitive GET endpoints (connected accounts, job metadata, transcripts, thumbnails) so another local process or misconfigured request can't quietly read user data; canonical bootstrap flow: launcher opens one-time bootstrap URL -> exchange once for an `HttpOnly; SameSite=Strict` session cookie + separate CSRF header token held in the JS module closure -> scrub URL with `history.replaceState`; enforce `Sec-Fetch-Site` in `("same-origin", "none")` (reject `cross-site` and `same-site` with 403), Host and Origin allowlist, no CORS headers, and never send `Access-Control-Allow-Private-Network` | negative tests: wrong Host/Origin/`Sec-Fetch-Site`/token -> 403 |
| N3 | Reject non-`application/json` bodies on all endpoints except the explicit upload endpoint(s), which accept `multipart/form-data` / `application/octet-stream` ONLY with the session cookie + CSRF token header + strict size cap; max JSON body size; max JSON depth | tests |
| N4 | Disable `/docs`, `/redoc`, `/openapi.json`, debug and reload in production | test: 404 |
| N5 | WebSockets/SSE: WebSockets validate `Origin` before accept + token in the first message or `Sec-WebSocket-Protocol`, never the URL, with a 2 s auth timeout; SSE (`EventSource`) validates `Origin` + `Sec-Fetch-Site` + the `HttpOnly; SameSite=Strict` session cookie from N2 | tests |
| N6 | Optional: ephemeral port (port=0) handed to the launcher over stdout; default fixed port is OK with the Host allowlist | manual |
| N7 | Outbound only through one HTTP wrapper: host allowlist, `follow_redirects=False` or re-check each hop, resolve DNS once, require `ipaddress.ip_address(ip).is_global` (explicit exception: local Ollama, locked strictly to `http://127.0.0.1:<port>` or `localhost` unless the user explicitly opts into a remote HTTPS endpoint), connect to the verified IP, timeouts, response size cap. (yt-dlp makes its own requests: validate the URL and host before calling it; document that it cannot be IP-pinned.) | SSRF/rebinding tests with a fake resolver |

#### Browser UI

| ID | Control | Verify |
| :--- | :--- | :--- |
| U1 | CSP on every HTML response: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`, plus `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`. No inline scripts or `on*=` handlers: move JS to files | header test; grep test for inline handlers |
| U2 | No `innerHTML`/`dangerouslySetInnerHTML`/`eval`; use `textContent`; Jinja autoescape on | lint rule + test with `<img src=x onerror=...>` titles |
| U3 | CSRF header token lives only in a JS module closure (never `localStorage`/`sessionStorage`/`window`); session auth uses the `HttpOnly; SameSite=Strict` cookie exchanged once at bootstrap. Strict CSP is the real defense; the closure is secondary | grep test |

#### Input and files

| ID | Control | Verify |
| :--- | :--- | :--- |
| F1 | Every IDs/paths/filenames go through validators: `video_id` regex, UUID job names, `safe_join(root, ...)` using `Path.is_relative_to` on resolved paths (not string prefix) | tests incl. `..`, equal-to-root, mixed case |
| F2 | Reject symlinks/junctions, UNC (`\\server\share`) and device paths (`\\?\`, `\\.\`), `:` (alternate data streams), reserved names (CON, PRN, AUX, NUL, COM1-9, LPT1-9), trailing dots/spaces | tests |
| F3 | Imports: check container magic bytes in Python before handing unknown files to ffprobe, and if `.zip`/`.tar` imports are ever accepted, enforce Zip Slip path checks (`safe_join` on every member) and a max uncompressed ratio/byte limit; size cap, extension and ffprobe validation (container, codec allowlist: `h264`/`hevc`/`vp9`/`av1` video and `aac`/`opus`/`mp3` audio, stream count, resolution <= 8K, duration <= configured max, no attachments); quarantine CDR: re-encode/disarm untrusted media (`-map 0:v:0 -map 0:a:0? -map_metadata -1 -sn -dn`) to a UUID filename in a job directory before Whisper, OpenCV, or the browser decodes it, never execute | tests with crafted files |
| F4 | Re-validate the path after opening (`fstat`) to narrow the check/use race; app directories are user-only | test |

#### Processes

| ID | Control | Verify |
| :--- | :--- | :--- |
| P1 | `subprocess` with list args, never `shell=True`; ffmpeg always `-nostdin`; local inputs use `-protocol_whitelist file,pipe`; timeouts and process-tree kill | grep test + semgrep |
| P2 | Never put untrusted strings in filtergraphs. Filter strings are built from numbers and fixed filenames only; text goes into PNGs or sanitized `.ass` (`ass_escape`: strip `{` `}` `\` newlines/control chars) | fuzz test of `ass_escape` and graph builders |
| P3 | Resource limits: wall-clock timeout, memory watchdog (kill if RSS > limit), `-max_alloc`, CPU/IO priority low; on Windows prefer a Job Object with a memory limit | bomb fixture (huge-resolution header) is rejected or killed |
| P4 | yt-dlp: `--ignore-config` (blocks a malicious `yt-dlp.conf` sitting in the working directory), `--no-playlist`, `--restrict-filenames`, `--downloader dash,m3u8:native` (avoids external downloader argument-injection bugs), no `--exec`, no plugins, validated URL (https, allowed hosts), output names ignored (use our own UUID names), updated only from official releases | test |
| P5 | Run as a normal user, never elevated; the launcher never needs admin | manual |

#### Models and parsing

| ID | Control | Verify |
| :--- | :--- | :--- |
| M1 | Only non-executable formats: `.safetensors`, `.onnx`, `.gguf`, CTranslate2. Ban `pickle`, `torch.load`, `joblib`, `dill`. If a PyTorch checkpoint is unavoidable: current PyTorch, `weights_only=True`, fail closed (no fallback), hardcoded SHA-256 checked before opening. (A reported PyTorch `weights_only` bypass exists in older versions: verify the exact CVE and fixed version yourself before citing it.) | semgrep rule; test |
| M2 | `np.load(..., allow_pickle=False)` everywhere; `yaml.safe_load` only (or ruamel `typ="safe"`); JSON for caches | semgrep rule |
| M3 | Models/fonts/weights downloaded only from official sources; SHA-256 (or Ollama digest) verified and recorded; no `curl \| sh`, no `iex` in launchers | test of the verifier with a tampered file |

#### Secrets

| ID | Control | Verify |
| :--- | :--- | :--- |
| S1 | Tokens/secrets only in the OS keychain (`keyring`) or an encrypted fallback; never in repo, `.env`, URLs, logs, error messages, or process arguments; browser never receives them | log-grep test after a full publish run |
| S2 | Central log scrubber (tokens, `Authorization`, `client_secret`, cookies, signed URLs); security events logged (denied Host/Origin/token, path-jail hits) without secrets | test |
| S3 | OAuth: PKCE, state, loopback redirect, minimal scopes, refresh handled, Disconnect revokes + deletes | tests |
| S4 | Cookies file lifecycle: never store plaintext browser cookies persistently in `data/`; if a user supplies a cookies file for yt-dlp, copy it to a user-only (0600/Windows ACL) temp file for the single job and securely delete it in a `finally` block right after the process exits | test |

#### Data

| ID | Control | Verify |
| :--- | :--- | :--- |
| D1 | SQLite (scheduler): parameterized queries only, no string-built SQL | semgrep rule |
| D2 | Atomic writes (temp + `os.replace`), schema versions, no partially written caches | tests |
| D3 | No telemetry; the only outbound traffic is user-initiated downloads, model pulls, and optional publishing | network-mock test |

#### Prompts / LLM

| ID | Control | Verify |
| :--- | :--- | :--- |
| L1 | LLM has no tools (explicitly disable tool-calling with `tools=[]` in the Ollama request payload, and lock Ollama base URL to `http://127.0.0.1:<port>` or `localhost` unless remote HTTPS is explicitly opted in). Transcripts/queries are fenced data; `</query>`, `</passages>` and fence tokens are stripped from untrusted text; output is JSON-schema constrained, validated, length-capped, with deterministic fallbacks | injection tests |

#### Abuse and DoS

| ID | Control | Verify |
| :--- | :--- | :--- |
| R1 | Tiered token-bucket rate limits keyed by session token (never IP): separate buckets for (a) read/poll endpoints (e.g., 60 req/min), (b) state-changing/job-create endpoints (e.g., 10 req/min), and (c) outbound API/publish calls (sliding window + hard daily cap per platform). Return 429 with `Retry-After`. | burst test per tier |
| R2 | Auth failure backoff: after 5 invalid session tokens or bad Origin/Host hits within 60 seconds, apply exponential backoff and drop connections; log a single rate-limited security event (prevents local log-flooding DoS). | brute-force negative test |
| R3 | Compute concurrency & queue caps: max 1 active heavy media/AI worker (configurable up to 2), hard cap on queued jobs (e.g., 20), reject new jobs with 503 when full. Cap GPU VRAM/threads so inference never freezes the host display driver. | queue-overflow test |
| R4 | Host disk-floor guard: before any download, import, or transcode, check free space on the target volume. Abort and refuse new jobs if free space would drop below a safety floor (e.g., 5 GB or 10% of drive) so Clipper can never brick the user's OS. | mocked low-disk test |
| R5 | Per-job byte & time ceilings: enforce hard caps on stream download bytes (active socket byte counter, not just `Content-Length`), decompressed archive size (Zip Bomb guard if zips are ever accepted), and wall-clock job runtime. | oversized-stream test |

#### End-User Device & Launcher Hardening

| ID | Control | Verify |
| :--- | :--- | :--- |
| E1 | No PATH / CWD binary or DLL hijacking: never invoke `ffmpeg`, `ffprobe`, or `yt-dlp` by bare name when running from an untrusted directory (like `Downloads/`). Resolve bundled binaries by absolute path inside the app's install directory, verify their SHA-256 on startup, and pass a minimal allowlisted `env=` dict to `subprocess`. | test with decoy `ffmpeg.exe` in CWD |
| E2 | Crash-safe child cleanup (no zombie processes): bind all spawned subprocesses (`ffmpeg`, `yt-dlp`, workers) to a Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) or Linux `PR_SET_PDEATHSIG` so if the server crashes or is force-closed, child processes die immediately instead of eating CPU/disk in the background. Sweep stale temp/quarantine folders on startup. | kill-parent orphan test |
| E3 | Safe OS openers only: never pass untrusted URLs or file paths to `os.startfile()`, `xdg-open`, `open`, or `webbrowser.open()` (can execute `.bat`/`.lnk`/`.exe` or `file://` handlers). Only open the hardcoded loopback URL `http://127.0.0.1:<port>` or reveal files in the OS file manager using verified paths inside `output/`. | grep test for `startfile` / `webbrowser` |
| E4 | No secrets in process argv: never pass the session token, OAuth token, or cookies via command-line flags (readable by any local user/process via Task Manager or `ps`). Pass launch secrets over stdin pipe or a 0600/user-ACL file deleted immediately after read. | process-args inspection test |
| E5 | Hardened updater (if added): never auto-update by piping remote scripts or pulling unsigned binaries. Any update check (for Clipper, `yt-dlp`, or models) must use `http_client`, verify a signed manifest/SHA-256 before swapping via atomic replace, and never run elevated. | tampered-update negative test |

#### Publishing

| ID | Control | Verify |
| :--- | :--- | :--- |
| X1 | Explicit confirm per clip, rights gate, daily caps, duplicate guard, circuit breaker | tests |

#### Links and URL input

| ID | Control | Verify |
| :--- | :--- | :--- |
| V1 | One function `validate_media_url()` is the only way a URL enters the app. It accepts https only (no http, file, data, javascript, ftp), port 443 only, max length 2048, and no userinfo (`https://youtube.com@evil.com`). | table-driven tests |
| V2 | Match the parsed hostname exactly against the allowlist (or on a dot boundary: `host == d or host.endswith("." + d)`). Never use substring or plain `endswith` (`evil-youtube.com`, `youtube.com.evil.io`). | tests with lookalike hosts |
| V3 | Reject IP literals (including decimal, hex and octal forms), localhost, `.local`, `.internal`, and mixed-script or IDN hosts. Show the punycode form if an IDN is ever allowed. | homograph and IP-encoding fixtures |
| V4 | Extract the video ID, then rebuild a canonical URL ourselves. The user's original string is never passed to yt-dlp, ffmpeg or the browser. Playlist expansion is off. | test: the argv contains only the canonical URL |
| V5 | Short links and redirectors (`youtu.be`, `bit.ly`) are resolved only through `http_client` with a per-hop re-check of V1/V2 and a hop cap of 3. Unknown shorteners are rejected. | redirect-chain tests |
| V6 | yt-dlp runs with generic and unknown extractors disabled, so only extractors for allowlisted sites can run (the generic extractor follows arbitrary URLs, which is an SSRF vector). Verify the exact flag with `yt-dlp --help` and paste the output. | test: a non-allowlisted URL fails before any network call |
| V7 | "Is this the right video?" confirm step. Show the fetched title, channel, duration and thumbnail (as `textContent`/`<img>` from our own cache) before any download. This catches typos and wrong links. | UI test |
| V8 | Tracking params are stripped. Titles and descriptions fetched from a link are untrusted (already covered by U2/L1). | existing tests |
| V9 | `tests/security/data/bad_urls.txt` is a growing corpus of malicious links. Every real-world report adds a line, and CI runs the whole file. | CI |

#### Account isolation / "post went to the wrong account"

| ID | Control | Verify |
| :--- | :--- | :--- |
| A1 | Every clip job is bound to one `account_id` at creation, stored in the job record. There is no "current/default account" lookup at publish time, and a missing or mismatched binding fails closed. | test |
| A2 | Immediately before publishing, call the platform's "who am I" endpoint with that account's token. If the returned channel/user ID differs from the stored `expected_platform_id`, abort and log a security event. | test with a fake platform returning another ID |
| A3 | The confirm dialog shows the account name and avatar, title, description and clip. The confirmation is a one-time HMAC token bound to `(job_id, account_id, content_hash, expires_at)`. If any field changes (title edit, account switch), confirmation is required again. | tamper tests |
| A4 | Keyring entries are namespaced per account (`clipper:{platform}:{account_id}`). Token lookups never fall back to another entry. | test with 2 accounts |
| A5 | Disconnect cancels all queued and scheduled posts for that account, then revokes and deletes the tokens (extends S3). | test |
| A6 | Idempotency key per publish (`job_id + account_id`), so retries and double-clicks cannot double-post or re-route. | test |
| A7 | Job directories, temp names and caches are keyed by job UUID, with no shared mutable filenames between accounts. | concurrent 2-account race test |
| A8 | The first publish to a newly connected account always requires manual confirm, even if auto-publish is enabled elsewhere. | test |

#### Privacy and data

| ID | Control | Verify |
| :--- | :--- | :--- |
| PV1 | Data minimization: store only what a feature needs. Chat text and usernames are not persisted beyond the clip window. Transcripts live in the job directory, not in a global DB. | review checklist |
| PV2 | Retention TTL for `data/` (default 30 days), plus a "Delete all my data" button that wipes jobs, caches, DB rows and tokens. | test |
| PV3 | Exported clips have metadata stripped (`-map_metadata -1`, and no GPS/device tags from imports). | ffprobe test on output |
| PV4 | Logs and errors never contain titles, transcripts, usernames or tokens. Use IDs only (extends S2). | log-grep test |
| PV5 | No data about a third party (chat users, streamers) leaves the machine except through an explicit, confirmed publish. LLM runs locally (L1, D3). | network-mock test |
| PV6 | `data/` and `work/` are user-only (0700 / Windows ACL), with optional encryption at rest. | permission test |

#### OS-Level Containment

| ID | Control | Verify |
| :--- | :--- | :--- |
| SB1 | Sandbox `ffmpeg` and `ffprobe` at the OS level (zero network, single-folder RW): on Windows, launch decoders under AppContainer or a Write-Restricted Token; on Linux, use Landlock + seccomp-bpf (syscall allowlist) or bubblewrap (`--unshare-net`); on macOS, use Seatbelt (`sandbox-exec`) with `(deny network*)`. | test: sandboxed process fails to read `~/` or open a socket |
| SB2 | OS-authenticated IPC for internal workers: if the launcher or worker processes talk to the backend locally, prefer Unix Domain Sockets (`0600`) on Linux/macOS or Windows Named Pipes with user-only DACLs over extra TCP ports, so the OS kernel blocks other local accounts before a byte is parsed. | local multi-user permission test |
| SB3 | Drop unnecessary privileges & capabilities: in Docker, run with `--cap-drop=ALL`, `--security-opt=no-new-privileges`, a custom seccomp profile, and a read-only root filesystem (`--read-only`) with `tmpfs` for `/tmp`. | `docker inspect` CI check |

#### Memory, Crash & Database Hardening

| ID | Control | Verify |
| :--- | :--- | :--- |
| DB1 | SQLite defensive pragmas: set `PRAGMA trusted_schema = OFF;` (blocks malicious views/triggers if a DB file is ever tampered with) and `PRAGMA secure_delete = ON;` (zeroes out deleted rows on disk so wiped metadata/jobs don't linger in free pages). | DB init test |
| DB2 | No crash dumps & constant-time auth checks: disable OS core dumps (`RLIMIT_CORE = 0` on Unix; suppress local minidumps on Windows) so a crash never writes in-memory OAuth/session tokens to disk. Use `hmac.compare_digest()` for every session token and publish-HMAC check to eliminate timing side-channels. | semgrep rule banning `==` on tokens |
| DB3 | Hash-chained local audit log: write security and publish events (account ID, job ID, content hash, timestamp) to an append-only log where each line includes the SHA-256 of the previous line. If anything tampers with local history, the chain breaks visibly. | tamper-detection unit test |

#### Supply-Chain & End-User Trust

| ID | Control | Verify |
| :--- | :--- | :--- |
| SC1 | SLSA Level 3 build provenance: generate signed Sigstore / GitHub Artifact Attestations on every release so users (and automated verifiers) have cryptographic proof that the exact binary/wheel was built from your commit on an isolated CI runner—not tampered with on a dev laptop. | `gh attestation verify` in release CI |
| SC2 | OS Code Signing (Windows/macOS): sign release binaries (e.g., via SignPath Foundation for free open-source Windows Authenticode signing, plus Apple Notarization for macOS). Never train users to click "More Info -> Run Anyway" past Windows SmartScreen—that habit is how attackers trick users into running fake trojanized forks. | signature verification in release CI |
| SC3 | Dependency cooldown window: set a 7-day minimum release age in Renovate/Dependabot before auto-opening PRs for new PyPI packages or GitHub Actions. Most supply-chain malware gets detected and yanked from registries within 24–72 hours. | Renovate/Dependabot config check |

#### Runtime Self-Audit & Emergency Brake

| ID | Control | Verify |
| :--- | :--- | :--- |
| OP1 | Startup security self-check (fail closed): on launch, before opening the UI, run a 50ms self-audit: verify bind address is `127.0.0.1`, debug is `False`, `data/` permissions are user-only, and bundled `ffmpeg`/`yt-dlp` SHA-256 hashes match. Refuse to start with a clear error if any invariant fails. | startup negative tests |
| OP2 | One-click "Panic / Lockdown" button: a visible emergency brake in the UI that immediately kills all active `ffmpeg`/`yt-dlp` subprocesses, pauses the publish queue, rotates/invalidates the active session token, and offers a one-click OAuth revoke. | UI + backend kill-switch test |

### B3. Release gate (all green, otherwise no release)

- B2 tests pass (security tests live in `tests/security/`; write the negative test first).
- `pip-audit` (or `osv-scanner`) clean or accepted with a written reason.
- `bandit` + `semgrep` (rules in section C) clean; `gitleaks` clean.
- Lockfile with hashes; fresh-venv install from the lock works.
- `docker compose config` shows loopback-only ports; image runs as non-root.
- Manual smoke on a clean Windows VM: launcher, first-run wizard, one clip, one assisted upload; explicitly test running the launcher from a folder with spaces and special characters in its path (e.g., `C:\Users\Test User\Downloads\Clipper (1)\`) to catch quoting bugs in `launch.bat`.
- Release assets have SHA-256 checksums, signed tag, SBOM; PyPI via Trusted Publishing.
- All `V*`, `A*` and `PV*` tests pass, including `bad_urls.txt`.
- `SB1` sandbox containment test passes on target OS(es).
- `SC1` (`gh attestation verify`) and `SC2` (code-signature verification) pass on release artifacts.
- `R*`, `E*`, `DB*`, and `OP1–OP2` tests pass.
- ZAP baseline and Schemathesis show no new high or medium findings.
- Fuzz jobs ran without crashes.
- Trivy shows no unaccepted critical or high findings.
- Two-account publish test passes (A1–A8).

### B4. Continuous scanning (how we "scan everything")

| Layer | Tool | When |
| :--- | :--- | :--- |
| Static code | CodeQL, Semgrep (section C rules), bandit, ruff | every PR + weekly |
| Secrets | gitleaks (pre-commit + CI), GitHub push protection | every commit |
| Dependencies | pip-audit or osv-scanner against the lockfile, Dependabot/Renovate | every PR + weekly |
| Workflows | zizmor and actionlint on `.github/` | every PR |
| Supply chain posture | OpenSSF Scorecard | weekly |
| Dynamic API | OWASP ZAP baseline against the local server; Schemathesis against the API schema, run with `/docs` enabled in a test build only | every PR / nightly |
| Fuzzing | Hypothesis property tests on `validate_media_url`, `safe_join`, `ass_escape`; Atheris (or Hypothesis) on parsers | every PR (short), weekly (long) |
| Containers | Trivy or Grype on the image, hadolint on the Dockerfile | every release |
| Upstream watch | GitHub advisory subscriptions for yt-dlp, ffmpeg, Ollama, FastAPI/Starlette, the HTTP client and keyring libs | continuous |
| Human review | Re-read the threat model (B1), run a red-team agent session ("try to break V1, A2, F1") and a clean-VM smoke test | every release; full review quarterly |

Triage: every finding becomes an issue with a severity. Critical findings follow the 14-day target from section A. Accepted risks need a written reason in `security/accepted.md`.

---

## C. How all code is written (rules for humans and LLM agents)

- **Validate at the boundary, trust inside.** Pydantic with `extra="forbid"` and strict types at every API/LLM/file boundary; pass typed objects after that.
- **Untrusted text never becomes code.** No untrusted string in shell, ffmpeg filters, SQL, HTML, paths, or prompts' instruction part. IDs/UUIDs/numbers only; text goes to PNGs, `textContent`, parameters, or fenced data.
- **Safe by default APIs only:** list-arg `subprocess`, `yaml.safe_load`, `np.load(allow_pickle=False)`, parameterized SQL, Jinja autoescape, `Path.is_relative_to`. **Banned:** `shell=True`, `eval`/`exec`, `pickle`, `torch.load` without the M1 rule, `os.system`, `verify=False`, `requests` without timeout.
- **One wrapper per risky capability:** `safe_join`, `run()` (`subprocess`), `http_client` (network), `secrets_store`, `ass_escape`. Never call the underlying function directly elsewhere.
- **Fail closed, say little.** Deny by default; typed exceptions; no bare `except`; the user sees a generic message + request id, the scrubbed log has details.
- **Everything has a limit:** size, count, depth, time, memory, retries, queue length.
- **Least privilege and least data:** minimal OAuth scopes, user-only file permissions, no secrets in memory longer than needed.
- **Pure core, thin shell:** pure functions for logic; I/O in small adapters; units in names (`timeout_s`, `size_bytes`).
- **Negative tests first:** every control has a test that tries to break it (traversal, injection, wrong Origin, oversized input, tampered model).
- **Small diffs, pinned deps,** no new dependency without a written reason and an audit run.
- **Never invent an API or a CVE.** Verify with real output (`--help`, a real call, the official advisory) and paste it.
- **Comments say why, not what;** security-relevant decisions get a one-line comment naming the threat.
- **Links are untrusted code paths.** Only `validate_media_url()` may handle a user URL, and only the rebuilt canonical URL goes downstream.
- **Accounts are never inferred.** Publishing code receives `account_id` explicitly and re-verifies it, and there are no defaults.

**Semgrep/ruff rules to enable (minimum):** ban `subprocess(..., shell=True)`, direct calls to `os.startfile`, `webbrowser.open`, `urllib.request`, `requests.*`, `httpx.*`, and `subprocess.*` outside their single approved wrappers (`http_client`, `run`), `sqlite3.connect` outside the DB module (so DB1 pragmas `trusted_schema=OFF` and `secure_delete=ON` can never be skipped), `pickle.load(s)`, `torch.load` without `weights_only=True`, `yaml.load(`, `np.load(` without `allow_pickle=False`, `eval(`, `exec(`, `os.system(`, `requests.*` without `timeout`, `verify=False`, `innerHTML`, `dangerouslySetInnerHTML`, f-strings inside SQL `execute(`, and `==` on tokens (use `hmac.compare_digest()`).

### Paste at the top of every agent session

```text
You are working on Clipper. Follow SECURITY.md section C exactly.
Validate at boundaries, never put untrusted text in shell/filters/SQL/HTML/paths,
use only the project wrappers (safe_join, run, http_client, secrets_store, ass_escape),
fail closed, add limits, write the negative security test FIRST, never invent APIs,
and paste real test output. Any URL goes through validate_media_url(); any publish
goes through the account-bound confirm token (A1–A3); add the negative test and a
bad_urls.txt line first. Implement only the task I name, then stop.
```

---

## D. Repository and release hardening

- **Maintainers:** phishing-resistant 2FA (passkeys/hardware keys) on GitHub and PyPI; signed commits; no shared accounts.
- **Branch rules (Rulesets):** no direct pushes to `main`, PRs required, required status checks, signed commits, CODEOWNERS review for `.github/`, `pyproject.toml`, lockfiles, `launch.bat`, `SECURITY.md`, and model-download code.
- **GitHub Actions:** `permissions: contents: read` by default (raise per job only); pin every action to a full 40-character commit SHA; `persist-credentials: false` on checkout; never `pull_request_target` with fork code; Dependabot/Renovate for actions and Python deps with a 7-day minimum release age cooldown.
- **Secrets in CI:** none long-lived. Publish with PyPI Trusted Publishing (OIDC) + attestations; secret scanning + push protection on; Gitleaks pre-commit.
- **Automated audits (PR + weekly):** CodeQL, Semgrep, `pip-audit`/`osv-scanner`, OpenSSF Scorecard.
- **Untrusted PRs:** any PR touching dependencies, workflows, the launcher, or download URLs gets a manual line-by-line review.
- **Docker:** non-root user, read-only root filesystem where possible, no `--privileged`, no host mounts except `work/` and `output/`, ports bound to 127.0.0.1.
- **Incident response:** revoke tokens, publish an advisory (GitHub Security Advisories), ship a fix release, note the affected versions, rotate any exposed credentials.
