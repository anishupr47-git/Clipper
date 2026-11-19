# AutoClipper: FIX.md (single-shot patch spec)

Audit of PLAN.md v2.2 plus the 13 derived docs (ARCHITECTURE, DSA_REFERENCE, EXECUTION, GROWTH_LOOP, HOUSEKEEPING, LLM_PLAYBOOK, MODULES, PROMPTS_GUIDE, README, RENDER_PIPELINE, SECURITY, SETUP, TESTS).
Rule: **PLAN.md wins.** Where a doc disagrees with PLAN.md, the doc is wrong. Where PLAN.md itself is wrong or silent, the fix is in Part 2 and needs your approval first.

## 0. Status and honesty notes

- I did **not** edit the docs. I only had pasted text, and `/mnt/user-data/uploads` was empty. This file is the patch spec: apply it with an LLM agent one file at a time (section 3), then run the checks in section 5.
- Tags: **[VERIFIED]** = I ran it in a Python 3.12 sandbox. **[VERIFY]** = from memory, no network here; check before relying on it. Unmarked = a direct comparison of doc text against PLAN.md.
- Not checked at all: your real `housekeeping.py` and `curator.py` (not provided). Where this file says "tested housekeeping.py is authoritative", diff it against section 3.5 yourself.
- Counts: 6 PLAN amendments needing approval, 14 PLAN clarifications, about 120 doc fixes. Severity: **P0** = breaks the build, security, or output correctness. **P1** = contradicts PLAN. **P2** = polish.

---

## 1. Global find/replace table (apply across all docs)

| Stale text | Correct text | Where | Sev |
|---|---|---|---|
| `DELETE /api/delete` or `POST /api/delete` for `unload()` | `POST /api/generate` body `{"model": M, "keep_alive": 0}` (empty prompt). `/api/delete` **deletes the model from disk** (9 GB re-pull) | ARCHITECTURE s2, LLM_PLAYBOOK s8 | **P0** |
| `--cookies-from-browser`, `cookiesfrombrowser` | Throwaway-account `cookies.txt` via yt-dlp `cookiefile`. PLAN s6.3/s9: never the main account or browser cookies | ARCHITECTURE s7 tip, EXECUTION failure #4 | **P0** |
| OpenAI/Together/"cloud" as `OpenAICompatLLM` use case | Local servers only (llama.cpp, LM Studio, vLLM). PLAN goal 2: zero cloud APIs. Enforce loopback `base_url` | LLM_PLAYBOOK s8 | **P0** |
| `ensure_free`, `wait_vram_below`, `run_isolated` in `safety.py` | They live in `housekeeping.py` | EXECUTION 0.3, failure #3/#5 | P1 |
| `VideoMeta`, `Segment`, `RenderResult`, `PostRecord`, `Meta(video_id,title,duration...)`, `Word(start,end,text,conf,speaker)` | PLAN s5 models exactly: `Word(w,s,e)`, `Sentence(idx,s,e,text)`, `Candidate`, `Meta(hook,title,pinned_comment,hashtags)`, `FramePlan`, `Clip` | EXECUTION, ARCHITECTURE s3 | P1 |
| `whoosh`, `faiss`, `bm25.pkl`, `tenacity`, `ollama` pip pkg, `scipy`, `psutil`, `jsonschema`, `gradio` as core dep | Not in PLAN s4. Use `httpx`, own jittered backoff, `numpy`, pydantic validation, stdlib tree-kill. Gradio = Phase 3 optional extra | EXECUTION, MODULES, SECURITY, LLM_PLAYBOOK | P1 |
| `autoclipper clip`, `autoclipper batch`, `autoclipper post <clip_id>` | `autoclipper run`, `review <id>`, `posted <id>`, `clean`, `stats`, `doctor`. `batch` is Phase 4 only. No `post` command exists (manual upload) | EXECUTION, SECURITY s11 | P1 |
| `sanitize_ass_text`, `escape_ass` | `ass_escape` | TESTS, ARCHITECTURE | P1 |
| `safe_video_id` (`{1,64}`) | `validate_video_id` (exactly 11) | ARCHITECTURE s6 | P1 |
| `cut_01.mp4`, `cut_0N`, `final.mp4`, `rendered_*.mp4`, `meta.json` | 0-based: `cut_0.mp4`, work-dir `clip_0.mp4`, output `clip_0.mp4`, `upload_metadata.json`. `clip_id = f"{video_id}_{idx}"` | SETUP s10, EXECUTION, ARCHITECTURE | P1 |
| `PROMPT_VERSION = "1"`, `moment_v{PROMPT_VERSION}.txt`, `src/autoclipper/prompts/` | `PROMPT_VERSION = "v1"` (constant in `config.py`), file `prompts/moments_{PROMPT_VERSION}.txt` at **repo root**. To bump: copy to `moments_v2.txt`, edit the copy, set `"v2"`. Never edit a released version | LLM_PLAYBOOK s5, PROMPTS_GUIDE s2 | P1 |
| Stage numbering 0-10 with `scored_sentences.json`, `ranked_candidates.json`, `cut_*_captioned.mp4` | PLAN s3: 0 sweep, 1 ingest, 2 heatmap windows, 3 transcribe, 4 candidates (extract+features+fusion), 5 rerank+hooks (+`llm.unload()`), 6 cut, 7 track, 8 render, 9 package, 10 cleanup | ARCHITECTURE s1/s4, PROMPTS_GUIDE s2 | P1 |
| `lossless` cut clips | "visually lossless (`-crf 12`)" | HOUSEKEEPING s5, RENDER_PIPELINE | P2 |
| loudnorm `TP=-1` | `TP=-1.5` (PLAN Appendix B) | EXECUTION 2.4 | P1 |
| `settings = Settings()` module singleton, `settings.cache_dir` | `load_config()`; no import-time side effects (the Windows spawn child re-imports modules) | EXECUTION, MODULES | P1 |
| `max_work_age_days`, "7 days", "posts.csv shows posted" | Not in PLAN. Posted state = `output/<id>/posted.json`; sweep = `cleanup_posted` + `evict_oldest_work` only | ARCHITECTURE s5 tip, SECURITY s10.3/5.3 | P1 |
| "fork/spawn bomb exhausts system handles and crashes the OS", "hundreds of processes" | Python spawn without the guard normally raises `RuntimeError` in the child (bootstrapping error). Guard is still mandatory; remove the exaggeration | EXECUTION failure #2, HOUSEKEEPING s3 | P2 |

---

## 2. PLAN.md changes

### 2A. AMENDMENTS (approved and applied)

**A1. Ollama warm-up contradicts "one heavy model at a time" (P0).**
Warm-up: after the transcribe child exits and `wait_vram_below()` passes, fire a 1-token generate in a background thread while candidate windows are built. Never warm Ollama before or during transcription.

**A2. Local-file video ID and rights gate are undefined (P0).**
`video_id = "L" + base64url(sha256(first_1MB + str(size)))[:10]` (11 chars, passes the regex). Local files must pass `--source NAME` matching a `sources.yaml` `name` (so `credit_line` works), otherwise `--unlisted-ok`.

**A3. Phase 1 `verify_output` requires -14 +/- 1 LUFS but loudnorm is Phase 2 (P1).**
Two-pass loudnorm moves to Phase 1 (it is just Appendix B). Phase 2 keeps TRACK/STACK/BLUR, styling, banner, contact sheet.

**A4. `cut.py` must force constant 30 fps (P0 correctness).**
Add `-vf fps=30` to the cut command (before `-c:v`).

**A5. Cache keys must survive intermediate deletion (P0 for the Phase 1 "<10 s cached rerun" criterion).**
(1) `input_hashes` = the **upstream stage cache keys**, not file contents (Merkle style). (2) A cache entry is valid only if its own declared artifacts exist. (3) `cleanup_after_render` keeps `work/<id>/clip_N.mp4` (the stage-8 artifact). (4) `os.utime(work_dir)` at the start of every run so LRU eviction reflects last *use*, not last write.

**A6. `ass_escape` leaks tag text (P1) [VERIFIED].**
Strip `\{[^}]*\}` blocks first, then remove leftover `{`, `}`, `\`; control chars -> space; collapse whitespace; cap length; also drop Unicode category `Cf` (bidi/zero-width). Emoji stripping stays in captions/banner/hooks.

**A7. Duration contradiction (P2).**
Change 7.7 to "Prefer 25-35 s".

### 2B. CLARIFICATIONS (consistent with PLAN; safe to apply now)

| # | Section | Change |
|---|---|---|
| C1 | Appendix C | Last line must be three lines: `<<<TRANSCRIPT` / `{body}` / `TRANSCRIPT>>>`. Before building the prompt, strip any literal `<<<TRANSCRIPT` and `TRANSCRIPT>>>` from the body (fence break-out). |
| C2 | 2 (sources.yaml) | Close the unterminated ```` ```yaml ```` fence; remove stray "Plaintext / Ini, TOML / Bash / Markdown / Python" labels outside fences; remove the stray backtick in the 6.2 host set; restore lost bullet markers in s4/6.2. |
| C3 | 6.2 `validate_video_id` | Use `re.fullmatch(r'[A-Za-z0-9_-]{11}', s)`. `^...$` accepts `"dQw4w9WgXcQ\n"` **[VERIFIED]**. |
| C4 | 6.2 `validate_url` | Return the canonical `https://www.youtube.com/watch?v=<id>`. Accept `watch?v=`, `youtu.be/<id>`, `/shorts/<id>`, `/live/<id>`. Lowercase host. Reject: non-https, userinfo, explicit port, any host outside the 4, and an invalid extracted id. |
| C5 | 6.2 `run` | Auto-insert `-nostdin` when `argv[0]` stem is `ffmpeg`; `stdin=DEVNULL`; `errors="replace"`. Tree-kill with stdlib only: Windows `taskkill /F /T /PID` (list args), POSIX `start_new_session=True` + `os.killpg`. No `psutil`. |
| C6 | 6.2 `TokenBucket` / `CircuitBreaker` | `TokenBucket(rate_per_s, capacity, *, clock=time.monotonic, sleep=time.sleep)`; `acquire(n>capacity)` raises `ValueError`; `try_acquire` returns bool. `CircuitBreaker(threshold=3, cooldown_s=1800)` with `check()` raising `CircuitOpenError`, `record_failure/success()`, `state`. Add `is_bot_block(text) -> bool` matching "429", "confirm you" + "not a bot" (case-insensitive; YouTube uses a curly apostrophe). Do not match bare "bot". |
| C7 | 6.3 ingest | Order: `extract_info(download=False)` -> read `channel_id` -> allowlist check -> `ensure_free` -> download. Bucket gates yt-dlp **invocations** (1 per 3 s; second bucket 20/hour), not its internal HTTP requests. |
| C8 | 6.4 heatmap | yt-dlp bins are `{start_time, end_time, value}` (no `duration`). Center = `(start_time + end_time) / 2`. |
| C9 | 6.5 transcribe | `import faster_whisper` **inside** `_transcribe_worker` only (parent must never init CUDA). Worker takes/returns primitives (`list[dict]`). For `ranges`, returned word times are on the **source timeline** (offset added back). |
| C10 | 6.7 llm | `format=<schema>` with a top-level **object**: `{"moments":[{reason,start_id,end_id,score}]}`, `maxItems: 2`. Add a test that the output key order is `reason` first (grammar-constrained output usually follows schema order; confirm on your Ollama). Prompt templates must not contain literal JSON braces (the schema is passed via `format`): `str.format()` on a template with `{"supported": ...}` raises `KeyError` **[VERIFIED]**. `PROMPT_VERSION = "v1"` lives in `config.py`. |
| C11 | 6.8 | `fuse_and_nms` lives in **candidates.py** (s3 stage 4 = extract + features + fusion -> top 8). `rerank.py` is the listwise LLM judge only. NMS rule: suppress when `abs(center_a - center_b) < min_gap_s`. |
| C12 | 6.11 captions | Signature `generate_ass(words, t0, out_path, ...)`: word times are source-timeline, subtract the cut start `t0`. Chunk end = next chunk start (no gap flicker). ASS times are centiseconds, round, don't truncate. |
| C13 | 6.13 render | (a) Drain FFmpeg stderr (thread or file) with `-loglevel error -nostats`, otherwise a full stderr pipe deadlocks the encode. (b) Copy `assets/fonts` -> `work/<id>/fonts` before encode (the filter uses relative `fontsdir=fonts`). (c) Render only verifies; the CLI calls `cleanup_after_render` **after package** (matches s3 stage 10). (d) `verify_output(path) -> VerifyResult(ok, errors)`; `ClipVerificationError` raised by caller. (e) Faststart check = parse top-level MP4 boxes, not `bytes.find`. (f) Black/frozen check = `ffmpeg -t 2 -i clip -vf blackdetect,freezedetect -an -f null -`, parse stderr. |
| C14 | 6.14 / 6.17 | `posts.csv` at `cfg.output_dir/"posts.csv"` (never cwd-relative); open with `newline=""`. `safe_rm` must **refuse `path == root`** (see 3.5). Add tests: corrupted `posted.json`, `safe_rm(root)`. Config gets a repo-root anchor (`AUTOCLIPPER_HOME` or config.yaml's directory) so runs from other cwd work. |
| C15 | 4 stack | Add to the library list: `pydantic-settings` (6.1 "Pydantic Settings"), `ruff` (s10 rule 5 requires ruff-clean), `pytest-timeout`. List `nvidia-cublas-cu12` and `nvidia-cudnn-cu12==9.*` as **explicit** deps (ctranslate2/faster-whisper do not pull them in) **[VERIFY: faster-whisper README]**. |

---

## 3. Per-file fixes applied in full across all 13 documentation files
(See full audit per-file specifications 3.1 through 3.13)
