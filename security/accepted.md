# Accepted Risks, `N/A` Determinations & 75-Control Compliance Ledger (`SECURITY.md` v1.0)

**Review Date:** 2026-11-26  
**Next Scheduled Review:** 2027-02-26  
**Scope:** All 75 controls in `SECURITY.md` v1.0 (`N1–N7`, `U1–U3`, `F1–F4`, `P1–P5`, `M1–M3`, `S1–S4`, `D1–D3`, `L1`, `R1–R5`, `E1–E5`, `X1`, `V1–V9`, `A1–A8`, `PV1–PV6`, `SB1–SB3`, `DB1–DB3`, `SC1–SC3`, `OP1–OP2`).

---

## 1. Formal `N/A` Control Determinations

| Control | Status | Rationale | Compensating Controls | Review Date |
| :--- | :---: | :--- | :--- | :---: |
| **SB2** (OS-authenticated IPC for internal workers) | `N/A` | Clipper runs as a **single-process** FastAPI/Uvicorn application with browser-only loopback HTTP/SSE (`127.0.0.1:8000`). There is zero internal multi-process IPC daemon or worker-to-backend RPC socket. | All browser/API requests require `N2` per-launch `HttpOnly; SameSite=Strict` session cookie + `X-CSRF-Token` + `Sec-Fetch-Site` + `Host`/`Origin` allowlist; external media tools (`ffmpeg`/`ffprobe`) are isolated in `SB1` zero-network OS sandboxes. | 2027-02-26 |
| **N6** (Optional ephemeral port over stdout) | `N/A` | `SECURITY.md` marks `N6` explicitly optional ("default fixed port is OK with the Host allowlist"). Clipper binds fixed `127.0.0.1:8000`. | `Host`/`Origin` allowlist, `Sec-Fetch-Site` check, and per-launch OTP-exchanged `HttpOnly; SameSite=Strict` session cookie + CSRF closure token (`N2`). | 2027-02-26 |
| **E5** (Hardened auto-updater) | `N/A` | Clipper does not ship an in-app self-updater (`SECURITY.md`: "Hardened updater (if added)"). Users install signed/attested releases from GitHub Releases or PyPI. | `SC1` SLSA/Sigstore build provenance attestations, `dist/SHA256SUMS` verification, and `SC2` Authenticode/Notarization signing hooks in `scripts/release.py`. | 2027-02-26 |

---

## 2. Full 75-Control Production Gate Ledger

Every control in `SECURITY.md` v1.0 is accounted for below (`72 PASS`, `3 N/A`, `0 FAIL`, `0 MISSING`).

| Group | Control IDs | Status | Evidence / Verification |
| :--- | :--- | :---: | :--- |
| **Network (7)** | `N1, N2, N3, N4, N5, N7` | `PASS` | Loopback bind guard (`startup_check.py`), `CLIPPER_CONTAINER_MODE=1` Docker guard, OTP->cookie+CSRF (`test_web_auth_xss.py`), JSON/upload caps, `/docs`/`/openapi.json` disabled, `http_client` DNS pinning (`test_http_client.py`). |
| **Network (opt)** | `N6` | `N/A` | Fixed port `127.0.0.1:8000` with Host allowlist and `N2` session auth (see §1). |
| **Browser UI (3)** | `U1, U2, U3` | `PASS` | Strict CSP (`default-src 'self'`), `nosniff`, `DENY`, `no-referrer`, zero `.innerHTML`/inline `on*=`/inline `<script>`, closure-only CSRF token (`test_web_auth_xss.py`). |
| **Input & Files (4)** | `F1, F2, F3, F4` | `PASS` | `safe_join` + `Path.is_relative_to`, UNC/ADS/symlink/reserved-name rejection (`test_files_and_paths.py`), magic-byte + ffprobe + FFmpeg CDR quarantine (`test_media_quarantine.py`), `fstat` re-check. |
| **Processes (5)** | `P1, P2, P3, P4, P5` | `PASS` | `security/proc.py` list-arg `run()`/`launch_sandboxed()`, `-nostdin -protocol_whitelist file,pipe`, `ass_escape` (`test_ass_escape.py`), Job Object limits, hardened `yt-dlp` opts (`test_urls.py`), non-elevated execution. |
| **Models & Parsing (3)** | `M1, M2, M3` | `PASS` | Non-pickle model formats, `np.load(..., allow_pickle=False)` enforced by AST + runtime test, mandatory SHA-256 asset verification (`test_wrapper_enforcement.py`). |
| **Secrets (4)** | `S1, S2, S3, S4` | `PASS` | `SecretsStore` OS keyring (`test_secrets_store.py`), `SecretScrubFilter`, OAuth PKCE/state/disconnect, ephemeral `0600` cookies cleanup. |
| **Data (3)** | `D1, D2, D3` | `PASS` | Parameterized SQLite queries, atomic `os.replace` writes, zero telemetry (`test_wrapper_enforcement.py`). |
| **Prompts / LLM (1)** | `L1` | `PASS` | `tools=[]` in Ollama payload, loopback-locked `validate_ollama_url`, XML-fenced transcript/query sanitization (`test_wrapper_enforcement.py`). |
| **Abuse & DoS (5)** | `R1, R2, R3, R4, R5` | `PASS` | Tiered `SessionRateLimiter` (`429 Retry-After`), auth-failure backoff (`test_rate_limit.py`), bounded worker queue, disk-floor `507` guard, byte/time caps (`test_media_quarantine.py`). |
| **Device & Launcher (4)** | `E1, E2, E3, E4` | `PASS` | `resolve_binary` CWD-hijack block, `build_safe_env`, Job Object `KILL_ON_JOB_CLOSE`, safe OS openers, zero secrets in argv (`test_subprocess_runner.py`). |
| **Device & Launcher (opt)** | `E5` | `N/A` | No in-app auto-updater implemented (see §1). |
| **Publishing (1)** | `X1` | `PASS` | Explicit per-clip confirm, rights attestation gate, daily caps, duplicate guard (`test_account_isolation.py`). |
| **Links & URLs (9)** | `V1, V2, V3, V4, V5, V6, V7, V8, V9` | `PASS` | `validate_media_url`, dot-boundary allowlist, IP/IDN rejection, canonical URL rebuild, 3-hop redirect cap, `yt-dlp` `-generic`, `bad_urls.txt` (`test_urls.py`). |
| **Account Isolation (8)** | `A1, A2, A3, A4, A5, A6, A7, A8` | `PASS` | Per-job `account_id` binding, live `who_am_i` verification, HMAC confirm token, namespaced keyring, disconnect cancels posts, idempotency key, UUID job dirs, first-publish confirm (`test_account_isolation.py`). |
| **Privacy & Data (6)** | `PV1, PV2, PV3, PV4, PV5, PV6` | `PASS` | Minimal job-scoped storage, 30-day TTL + wipe, `-map_metadata -1`, scrubbed logs/errors, zero external fonts/telemetry, user-only `data/`/`work/`. |
| **OS Containment (2)** | `SB1, SB3` | `PASS` | `launch_sandboxed` Win32 AppContainer / Linux `bwrap` / macOS `sandbox-exec` (`test_sandbox.py`); non-root `USER clipper`, `cap_drop: ALL`, `no-new-privileges`, `read_only`, `tmpfs` (`test_supply_chain_docker.py`). |
| **OS Containment (IPC)** | `SB2` | `N/A` | Single-process architecture with zero internal multi-process IPC daemon (see §1). |
| **Memory & DB (3)** | `DB1, DB2, DB3` | `PASS` | `PRAGMA trusted_schema=OFF` & `secure_delete=ON`, core dump suppression + `hmac.compare_digest`, hash-chained `audit_log`. |
| **Supply Chain (3)** | `SC1, SC2, SC3` | `PASS` | SHA-pinned CI/Release workflows, SLSA `attest-build-provenance`, PyPI OIDC, `SHA256SUMS` + Authenticode/Notarization hooks, Dependabot 7-day cooldown, `CODEOWNERS`, hash-pinned `requirements.lock` (`test_supply_chain_docker.py`). |
| **Runtime Audit & Brake (2)** | `OP1, OP2` | `PASS` | `startup_check.py` fail-closed self-audit + `--dry-run-startup`; `/api/admin/panic` terminates `_ACTIVE_PROCS` and invalidates sessions (`test_account_isolation.py`, `test_sandbox.py`). |
