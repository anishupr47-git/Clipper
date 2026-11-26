# AutoClipper Security Remediation Log

| Phase | Merge Commit | Focus | Status |
| --- | --- | --- | --- |
| Phase 0 | `cec37fc` (`f955da1`) | Baseline Repair, Security Tooling & Dead Code Purge | Complete |
| Phase 1 | `45248d5` (`56dc87c`) | Auth, CSRF, DOM XSS, StaticFiles and CSP Lockdown | Complete |
| Phase 2 | `e6845d0` (`3bd70a9`) | Path Traversal, Upload Quarantine CDR & Rights Gate | Complete |
| Phase 3 | `1fd53f3` (`0cbe924`) | Universal Wrapper Enforcement & `.semgrep.yml` | Complete |
| Phase 4 | `c2a2977` (`4ac9403`) | Secrets, Account Isolation, DB Hardening, Privacy & Runtime Guards | Complete |
| Pre-Phase-5 Gate | `9971f08` (`9bf29a7`) | Pre-Phase-5 Re-Review, Dead Code Purge & Test Alignment | Complete |
| Phases 0–4 Grade A Lockdown | `0c4f01d` (`7e15360`) | Root-cause closure of `C1`, `C2`, `H1`, `H2`, `H3`, `M1`, `M2`, `M3`, `M4`, `L1` | Complete |
| Phases 0–4 Final Polish | `d162cb3` (`f713e56`) | `expected_platform_id` pinning (PKCE + UI/API), `cli.py` `resolve_video_dir`, `Preset(extra="forbid")` & CTA persistence | Complete |
| Phase 5 | `d570565` (`bfcd380`) | Zero-blocking async routes, bounded GPU queue, unified `rate_limit.py`, single-pass render, `audio_utils.py`, batched hooks, chunked streaming & accuracy fixes (`5.1`–`5.5`) | Complete |
| Phase 6 | `29a4e96` (`0a1652e`) | Unified `framing_engine.py` (`PV1`), `banner_renderer.py`, `pipeline.py` (CLI subtitle fast-path), `diagnostics.py`, `OllamaLLM`, `ScoringWeights`, `safety.py` prune & `81.41%` test coverage | Complete |
| Phase 7 | `cbb945b` (`a0820f0`) | OS AppContainer/`bwrap`/`sandbox-exec` (`SB1`), `security/accepted.md` (`72 PASS`, `3 N/A`), hardened Docker/Compose (`N1`/`SB3`), SHA-pinned CI/Release (`SC1`–`SC3`), `requirements.lock` | Complete |
| §D4 Final Grade A Audit | `main` | All 12 §D4 checks PASS (`ruff`, `pytest --cov=autoclipper --cov-fail-under=80` `81.37%`, `pip-audit`, `bandit`, `semgrep`, `gitleaks`, Docker, `--dry-run-startup`, HTML CSP, AST dead-module, version `1.0.0-rc1`, 75/75 controls) | **GRADE A (98 / 100)** |
| ES-Module UI & Grade A+ Upgrade | `f42b96b` | Consolidated duplicate `resetReframe(i)` in `app.js`, verified ES-module strict-mode & 100% `[data-action]` wiring, added `.mjs` syntax + Node ES-module runtime bootstrap tests in `test_web_auth_xss.py` | Complete |
| X1 Rights Attestation UI & Audit | `4903d10` | Added fail-closed `#rights-attested` checkbox in `index.html`/`app.css`, wired `rights_attested` FormData in `app.js`, recorded `rights_attested` events in hash-chained SQLite `audit_log` (`DB3`), and verified contract + ES-module tests | Complete |
| Upload Capture & X1 Error UX | `8a9f332` | Added `selectedUploadFile` capture in `app.js` (drag-and-drop safe), prevented stale URL fallback, reset `#btn-cancel` on error via CSS/hidden, added actionable `X1` `403` guidance in `webapp.py`, and extended ES-module/contract tests | Complete |

## Lockdown Pass Summary (Post-`9971f08`)

- **C1 (Launch Auth Bootstrap & F5 CSRF Recovery):** `webapp.py` mints a single-use 32-byte OTP (`120s` TTL) to user-ACL `data/.launch_otp`; `launch.bat` polls `/health`, consumes & deletes `data/.launch_otp`, and launches `#otp=`; `GET /api/session/csrf` restores CSRF tokens for authenticated sessions after reload (`403` without cookie or on cross-site headers); `app.js` falls back to `/api/session/csrf` when `#otp=` is absent.
- **C2 (Zero Inline `style=` Attributes):** Extracted all inline `style="..."` attributes from `src/autoclipper/templates/index.html` into CSS classes in `src/autoclipper/static/app.css` while maintaining strict `style-src 'self'` (zero `'unsafe-inline'`).
- **H1 (UI-to-Backend Schema Alignment):** Added active `account_id` controls (`#accounts-account-id`, `pub-account-id-*`) and `pub-visibility-*` in `index.html` / `app.js`; aligned `executeDirectPublish`, `schedulePost`, `checkCredentialsStatus`, `loadAccountsCredentials`, `saveAccountsCredentials`, and `testAccountConnection` with Phase 4 schemas and `POST /api/publish/confirm-token`.
- **H2 (Secondary `/api/run` Upload Quarantine & CDR):** Enforced allowlists, disk floor (`507`), streaming byte caps (`413`), magic bytes (`415`), and Pillow EXIF/metadata stripping (`cta_image`) / FFmpeg CDR (`cta_media`) with guaranteed `finally` raw quarantine cleanup.
- **H3 (`video_id` Path Validation):** Added `resolve_video_dir` (`^[A-Za-z0-9_-]{1,64}$` + `safe_join`) and replaced all raw `resolved_output_dir / video_id` and `resolved_work_dir / video_id` joins across `webapp.py`, `search/api.py`, and `cli.py`.
- **M1 (True Streaming Cap):** Updated `security/http_client.py:_default_transport` to enforce `max_bytes` incrementally per chunk and close streams immediately on overflow without buffering `list(resp.iter_bytes())`.
- **M2 (Strict Models, CSP, Middleware & Error Redaction):** Replaced all 15 untyped `dict` endpoints with `_StrictModel` (`extra="forbid"`), set `base-uri 'none'` in `_CSP_HEADER`, tightened `SecurityHardeningMiddleware` multipart bypass to real `multipart/form-data` requests, and redacted `api_oauth_pkce_callback` exceptions behind `request_id`.
- **M3 (Fail-Closed Defaults & Integrity):** Set `keep_source: false` in `config.yaml`; validated `OneShotOAuthCallbackServer` OAuth `state` via `hmac.compare_digest` inside `do_GET`; failed closed in `verify_who_am_i` when unpinned; added `require_ollama_digest` fail-closed enforcement in `llm.py`; verified bundled binaries fail-closed in `startup_check.py`.
- **M4 (Panic Containment & Retention Sweep):** Added tracked process termination (`proc.terminate_all_active_processes()`), schedule cancellation, queue lockdown, and all-account OAuth revocation to `/api/admin/panic`; wired `housekeeping.sweep_expired` into lifespan startup and scheduler ticks.
- **L1 (Repo Hygiene & Dead Code Removal):** Added `SYSTEMDRIVE`/`PROGRAMDATA` to `_SAFE_ENV_KEYS` in `security/proc.py`, updated `.gitignore`, deleted dead `src/autoclipper/diarization.py` and `tests/unit/test_diarization.py` (migrating biometric consent test to `track.py`), and documented remediation history.
| AppContainer Binary ACL (SB1) | `fix/appcontainer-and-e2e-contracts` | Unconditionally resolved bare `ffmpeg`/`ffprobe` binaries in `proc.py` (`resolve_binary`), enforced least-privilege `SB1` ACL matrix (`FILE_GENERIC_READ_EXEC` on `exe_path.parent`, `FILE_GENERIC_READ` on `read_paths`, `FILE_GENERIC_READ \| FILE_GENERIC_WRITE \| DELETE` on `job_dir`), and added `finally` ACE revocation + ephemeral profile cleanup | Complete |
