# FIX.md: Upload Capture Reliability & X1 Error UX

> **Status:** Implemented & Verified  
> **Scope:** `src/autoclipper/static/app.js`, `src/autoclipper/static/app.css`, `src/autoclipper/webapp.py`, `tests/security/test_web_auth_xss.py`, `tests/security/test_ui_backend_contract.py`

---

## 1. Root Cause Analysis

1. **Silent Dropzone File Loss & Stale URL Fallback (`src/autoclipper/static/app.js`):**
   * The `upload-zone` `drop` handler relied exclusively on assigning `document.getElementById('file-input').files = e.dataTransfer.files`. In browsers or environments where `HTMLInputElement.files` is read-only or rejects assignment, the assignment failed or left `fileInput.files` empty, causing `startPipeline()` to silently fall back to any stale value in `#source-url` without attaching `file`.
   * Even when a file was selected, `#source-url` was not cleared and `source` was still appended to `FormData`.
2. **Stuck Cancel Button & Unclear X1 403 UX (`src/autoclipper/static/app.js`, `src/autoclipper/webapp.py`):**
   * When `POST /api/run` returned a `4xx`/`5xx` response (such as `403` from the `X1` `sources.yaml` gate), `startPipeline()` re-enabled `#btn-start` but left `#btn-cancel` visible.
   * The `X1` `403` `HTTPException` detail in `webapp.py` (`"Source channel is not approved in sources.yaml"`) did not guide the user to either check the Rights Attestation box or upload a local video file.

---

## 2. Changes Implemented

* **`src/autoclipper/static/app.js`:**
  * Added top-level `let selectedUploadFile = null;` state and shared `_captureUploadFile(file)` / `_formatFileSize(bytes)` helpers used by both `drop` and `change` handlers.
  * Guarded `fileInputEl.files = e.dataTransfer.files` in `try/catch` so read-only `.files` never blocks upload capture.
  * Displayed `<filename> (<formatted size>)` via `textContent` on `#upload-title` and cleared `#source-url` on file capture.
  * Updated `startPipeline()` to resolve `selectedUploadFile || fileEl?.files?.[0] || null`, append `form.append('file', uploadFile, uploadFile.name)` and omit `source` when a file is present, and reset `selectedUploadFile = null` on successful `/api/run` submission (and in `clearWorkspace()`).
  * Added `_setCancelVisible(visible)` using `hidden`, `.is-hidden`, and `.is-visible` (zero inline `style=`) and invoked `_setCancelVisible(false)` on `!res.ok` in `startPipeline()`.
* **`src/autoclipper/static/app.css`:**
  * Added `#btn-cancel.is-visible` and `.is-hidden, [hidden]` rules so `#btn-cancel` visibility is controlled purely via CSS classes and the `hidden` attribute.
* **`src/autoclipper/webapp.py`:**
  * Updated the `X1` `403` `HTTPException` detail to:
    `"Source channel is not approved in sources.yaml — check the Rights Attestation box or upload a local video file."`
* **`tests/security/test_web_auth_xss.py` & `tests/security/test_ui_backend_contract.py`:**
  * Extended the ES-module runtime test to cover drag-and-drop with read-only/empty `fileInput.files`, stale `#source-url`, `rights_attested=false`, and `403` error UX (`#btn-cancel` hidden without inline `style=`, `#btn-start` re-enabled).
  * Asserted the exact actionable `403` detail in `test_ui_backend_contract.py`.

---

## 3. Verification Status

* Pre-fix regression tests failed on both `test_web_auth_xss.py` (read-only `files` assignment crash on drop) and `test_ui_backend_contract.py` (old `X1` 403 detail).
* All 11 verification gates (ruff, semgrep, bandit, pytest `tests/security/` + `tests/unit/`, `--dry-run-startup`, version check, HTML CSP check, `app.js` hygiene check, CSP header check, AST import graph check, `git status -s`) pass after the final edit.
