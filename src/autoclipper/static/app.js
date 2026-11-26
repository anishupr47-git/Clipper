// ── Security: ES Module Closure for CSRF Token & OTP Bootstrap ───────────
let _csrfToken = null;
const _nativeFetch = window.fetch.bind(window);
async function fetch(input, init = {}) {
  const url = typeof input === 'string' ? input : (input && input.url) || '';
  const method = ((init && init.method) || 'GET').toUpperCase();
  const nextInit = { ...init, credentials: 'same-origin' };
  if (url.startsWith('/api/') && url !== '/api/session/bootstrap' && ['POST', 'PUT', 'DELETE', 'PATCH'].includes(method)) {
    const hdrs = new Headers(init.headers || {});
    if (_csrfToken && !hdrs.has('X-CSRF-Token')) {
      hdrs.set('X-CSRF-Token', _csrfToken);
    }
    nextInit.headers = hdrs;
  }
  return _nativeFetch(input, nextInit);
}

async function bootstrapSessionFromHash() {
  const hash = window.location.hash || '';
  const m = hash.match(/otp=([^&]+)/);
  if (m) {
    const otp = decodeURIComponent(m[1]);
    history.replaceState({}, '', '/');
    try {
      const res = await _nativeFetch('/api/session/bootstrap', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ otp }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data && data.csrf_token) _csrfToken = data.csrf_token;
      }
    } catch (e) {
      console.error('Session bootstrap failed', e);
    }
    return;
  }
  try {
    const res = await _nativeFetch('/api/session/csrf', {
      method: 'GET',
      credentials: 'same-origin',
    });
    if (res.ok) {
      const data = await res.json();
      if (data && data.csrf_token) _csrfToken = data.csrf_token;
    }
  } catch (e) {
    console.debug('CSRF session recovery skipped', e);
  }
}

function _setStatusSpan(el, text, color, bold = false) {
  if (!el) return;
  const span = document.createElement('span');
  span.style.color = color;
  if (bold) span.style.fontWeight = '700';
  span.textContent = text;
  el.replaceChildren(span);
}

// ── State ──────────────────────────────────────────────────────────────────
let currentJobId       = null;
let pollTimer          = null;
let clipsData          = [];
let videoId            = null;
let selectedUploadFile = null;

function _formatFileSize(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function _captureUploadFile(file) {
  if (!file) return;
  selectedUploadFile = file;
  const titleEl = document.getElementById('upload-title');
  if (titleEl) {
    titleEl.textContent = `${file.name} (${_formatFileSize(file.size)})`;
  }
  const sourceUrlEl = document.getElementById('source-url');
  if (sourceUrlEl) {
    sourceUrlEl.value = '';
  }
}

function _setCancelVisible(visible) {
  const btnCancel = document.getElementById('btn-cancel');
  if (!btnCancel) return;
  btnCancel.hidden = !visible;
  if (visible) {
    btnCancel.classList.remove('is-hidden');
    btnCancel.classList.add('is-visible');
  } else {
    btnCancel.classList.add('is-hidden');
    btnCancel.classList.remove('is-visible');
  }
  if (btnCancel.style && btnCancel.style.display) {
    btnCancel.style.display = '';
  }
}

// ── Upload zone drag styling ───────────────────────────────────────────────
const zone = document.getElementById('upload-zone');
zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('drag'); });
zone.addEventListener('dragleave', () => zone.classList.remove('drag'));
zone.addEventListener('drop', e => {
  e.preventDefault();
  zone.classList.remove('drag');
  const droppedFile = e.dataTransfer?.files?.[0] || null;
  if (!droppedFile) return;
  const fileInputEl = document.getElementById('file-input');
  if (fileInputEl && e.dataTransfer?.files) {
    try {
      fileInputEl.files = e.dataTransfer.files;
    } catch (_err) {
      // Ignore read-only HTMLInputElement.files assignment failures
    }
  }
  _captureUploadFile(droppedFile);
});
document.getElementById('file-input').addEventListener('change', e => {
  const pickedFile = e.target?.files?.[0] || null;
  if (pickedFile) _captureUploadFile(pickedFile);
});

// ── Helpers ────────────────────────────────────────────────────────────────
function setPill(text, cls) {
  const p = document.getElementById('status-pill');
  p.textContent = text;
  p.className = cls || '';
}

function showError(msg) {
  const b = document.getElementById('error-banner');
  b.textContent = msg;
  b.classList.add('visible');
}

function clearError() {
  document.getElementById('error-banner').classList.remove('visible');
}

function appendLog(msg) {
  const box = document.getElementById('log-box');
  box.classList.add('visible');
  box.textContent += msg + '\n';
  box.scrollTop = box.scrollHeight;
}

function fmtDur(secs) {
  const m = Math.floor(secs / 60), s = Math.round(secs % 60);
  return `${m}:${s.toString().padStart(2,'0')}`;
}

// ── Render a finished clip into its card ───────────────────────────────────
function renderClipCard(clip, vid) {
  const i   = clip.idx;
  const card = document.getElementById(`card-${i}`);
  if (!card) return;

  const thumb = card.querySelector('.clip-thumb');
  const video = thumb.querySelector('video');
  const inner = thumb.querySelector('.clip-thumb-inner');
  const dur   = thumb.querySelector('.clip-dur');
  const title = card.querySelector('.clip-title-text');
  const hook  = card.querySelector('.clip-hook');
  const dl    = document.getElementById(`dl-${i}`);

  const src = `/api/clip/${vid}/${i}`;
  video.src = src;
  thumb.classList.add('has-video');
  inner.style.display = 'none';
  dur.textContent = fmtDur(clip.duration);
  title.textContent = clip.title || `Clip ${i + 1}`;
  hook.textContent  = clip.hook  || '';
  if (dl) { dl.href = src; dl.style.display = 'inline-flex'; }
  const dlSrt = document.getElementById(`dl-srt-${i}`);
  const dlVtt = document.getElementById(`dl-vtt-${i}`);
  if (dlSrt) { dlSrt.href = `/api/clip/${vid}/${i}/subtitles?format=srt`; dlSrt.style.display = 'inline-flex'; }
  if (dlVtt) { dlVtt.href = `/api/clip/${vid}/${i}/subtitles?format=vtt`; dlVtt.style.display = 'inline-flex'; }

  // Score & reasoning display
  const scoreBox = document.getElementById(`score-box-${i}`);
  const scoreBadge = document.getElementById(`score-badge-${i}`);
  const scoreReason = document.getElementById(`score-reason-${i}`);
  if (scoreBox && (clip.score !== undefined || clip.confidence)) {
    scoreBox.style.display = 'flex';
    if (scoreBadge) scoreBadge.textContent = `Score: ${clip.confidence || Math.round((clip.score || 0) * 100) + '%'}`;
    if (scoreReason) scoreReason.textContent = clip.reason || '';
  }

  // Auto Caption & Meta display beneath title
  const capBox = document.getElementById(`caption-box-${i}`);
  const capTxt = document.getElementById(`caption-text-${i}`);
  if (capBox && capTxt) {
    if (clip.caption || clip.title) {
      capBox.style.display = 'flex';
      capTxt.textContent = clip.caption || clip.title;
    } else {
      capBox.style.display = 'none';
    }
  }

  // CTA & brand badge beneath the video
  const ctaBox = document.getElementById(`cta-box-${i}`);
  if (ctaBox) {
    if (clip.cta_text || clip.has_cta_image || clip.has_cta_video) {
      ctaBox.style.display = 'flex';
      const ctaTxtEl = document.getElementById(`cta-text-${i}`);
      const ctaImgEl = document.getElementById(`cta-img-${i}`);
      const ctaVidEl = document.getElementById(`cta-vid-${i}`);
      if (clip.has_cta_video) {
        const modeLabel = (clip.cta_video_mode === 'append') ? 'Outro Bumper (.MP4)' : 'Stacked Split-Screen (.MP4)';
        ctaTxtEl.textContent = clip.cta_text ? `CTA: ${clip.cta_text} | ${modeLabel}` : `${modeLabel} Attached`;
        if (ctaImgEl) ctaImgEl.style.display = 'none';
        if (ctaVidEl && clip.job_id) {
          ctaVidEl.src = `/api/cta-video/${clip.job_id}`;
          ctaVidEl.style.display = 'inline-block';
        }
      } else {
        if (ctaVidEl) ctaVidEl.style.display = 'none';
        if (ctaTxtEl) ctaTxtEl.textContent = clip.cta_text ? `CTA: ${clip.cta_text}` : 'Brand Badge Attached';
        if (ctaImgEl) {
          if (clip.has_cta_image && clip.job_id) {
            ctaImgEl.src = `/api/cta-image/${clip.job_id}`;
            ctaImgEl.style.display = 'inline-block';
          } else {
            ctaImgEl.style.display = 'none';
          }
        }
      }
    } else {
      ctaBox.style.display = 'none';
    }
  }

  card.classList.add('ready');
}

function updateClipsCount(ready, total) {
  document.getElementById('clips-count').textContent = `${ready} / ${total} Ready`;
}

// ── Dynamic Clip Card Generator ───────────────────────────────────────────
function createClipCards(count) {
  const grid = document.getElementById('clips-grid');
  grid.replaceChildren();
  const tpl = document.getElementById('clip-card-template');
  const clipActions = {
    copyCaption, copyCTA, undoTimeline, redoTimeline, applyTrim,
    acceptAllAutoTrim, splitCurrentPlayhead, deleteActiveSegment,
    setPlayheadIn, setPlayheadOut, runAutoTrim, resetCaptions, saveCaptions,
    resetCrop, applyCropFraming, setCropRatio, setCropBackdrop,
    toggleBannerEditor, applyBannerOverlay, setBannerStyle, resetReframe,
    applyReframe, setFacecamCorner, setQuickZoom, togglePublishDrawer,
    setPublishPlatform, generateQuickPostPack, executeDirectPublish,
    schedulePost, toggleCropEditor, toggleReframeEditor, toggleTrimEditor,
    toggleCaptionEditor, executeAssistedUpload, copyMeta,
  };
  const clipChanges = {
    toggleSafeZoneGuides,
    updateReframeCanvas,
    onBannerTextInput,
    setCropBackdropSolid: (idx) => setCropBackdrop(idx, 'solid'),
  };
  for (let i = 0; i < count; i++) {
    const card = document.createElement('div');
    card.className = 'clip-card';
    card.id = `card-${i}`;
    const frag = tpl.content.cloneNode(true);
    frag.querySelectorAll('[data-cid]').forEach(el => {
      el.id = `${el.dataset.cid}-${i}`;
      el.removeAttribute('data-cid');
    });
    const numEl = frag.querySelector('[data-clip-num]');
    if (numEl) numEl.textContent = String(i + 1).padStart(2, '0');
    const titleEl = frag.querySelector('[data-clip-title]');
    if (titleEl) titleEl.textContent = `Clip ${i + 1} — Pending`;
    frag.querySelectorAll('[data-clip-img="banner"]').forEach(img => {
      img.addEventListener('load', () => { img.style.display = 'block'; });
      img.addEventListener('error', () => { img.style.display = 'none'; });
    });
    frag.querySelectorAll('[data-clip-action-ev="handleWaveformClick"]').forEach(el => {
      el.addEventListener('click', (ev) => handleWaveformClick(ev, i));
    });
    frag.querySelectorAll('[data-clip-action]').forEach(el => {
      const fn = clipActions[el.dataset.clipAction];
      const arg = el.dataset.clipArg;
      if (fn) {
        el.addEventListener('click', () => {
          if (arg !== undefined) {
            const num = Number(arg);
            fn(i, Number.isNaN(num) || arg === '' ? arg : num);
          } else {
            fn(i);
          }
        });
      }
    });
    frag.querySelectorAll('[data-clip-change]').forEach(el => {
      const fn = clipChanges[el.dataset.clipChange];
      if (fn) el.addEventListener('change', () => fn(i));
    });
    frag.querySelectorAll('[data-clip-input]').forEach(el => {
      const kind = el.dataset.clipInput;
      el.addEventListener('input', () => {
        if (kind === 'onBannerTextInput') onBannerTextInput(i);
        else if (kind === 'onBannerSizeInput') onBannerSizeInput(i, el.value);
        else if (kind === 'onZoomInput') onZoomInput(i, el.value);
        else if (kind === 'reframeVal') document.getElementById(`reframe-val-${i}`).textContent = parseFloat(el.value).toFixed(2);
        else if (kind === 'reframePanyVal') document.getElementById(`reframe-pany-val-${i}`).textContent = parseFloat(el.value).toFixed(2);
        else if (kind === 'updatePublishCharCount') updatePublishCharCount(i);
      });
    });
    card.appendChild(frag);
    grid.appendChild(card);
  }
}

// ── Poll loop ──────────────────────────────────────────────────────────────
async function poll(jobId) {
  try {
    const res  = await fetch(`/api/status/${jobId}`);
    const data = await res.json();

    // Show new log lines
    const logBox = document.getElementById('log-box');
    const existing = logBox.textContent.split('\n').filter(Boolean).length;
    if (data.log && data.log.length > existing) {
      data.log.slice(existing).forEach(appendLog);
    }

    if (data.state === 'done') {
      clearInterval(pollTimer);
      pollTimer = null;
      setPill('Done', 'done');
      document.getElementById('btn-start').disabled = false;
      _setCancelVisible(false);
      clipsData = data.clips || [];
      videoId   = data.video_id;
      clipsData.forEach(c => renderClipCard(c, videoId));
      updateClipsCount(clipsData.length, clipsData.length);
    } else if (data.state === 'error') {
      clearInterval(pollTimer);
      pollTimer = null;
      setPill('Error', 'error');
      document.getElementById('btn-start').disabled = false;
      _setCancelVisible(false);
      showError(data.error || 'Pipeline error — check the log above.');
    }
  } catch(e) {
    console.warn('Poll error:', e);
  }
}

// ── Cancel pipeline ────────────────────────────────────────────────────────
function cancelPipeline() {
  if (currentJobId) {
    fetch(`/api/cancel/${currentJobId}`, { method: 'POST' });
  }
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  document.getElementById('btn-start').disabled = false;
  _setCancelVisible(false);
  setPill('Cancelled', 'error');
  appendLog('Pipeline cancelled by user.');
}

// ── Start pipeline ─────────────────────────────────────────────────────────
async function startPipeline() {
  clearError();
  const url        = document.getElementById('source-url').value.trim();
  const chanId     = document.getElementById('channel-id').value.trim();
  const topN       = parseInt(document.getElementById('top-n').value) || 3;
  const note       = document.getElementById('note').value.trim();
  const fileEl     = document.getElementById('file-input');
  const uploadFile = selectedUploadFile || fileEl?.files?.[0] || null;

  if (!url && !uploadFile) {
    showError('Provide a YouTube URL or upload a video file.');
    return;
  }

  if (!uploadFile && !url.startsWith('http://') && !url.startsWith('https://') && !url.startsWith('youtu')) {
    showError('Please enter a valid YouTube URL starting with https:// (e.g. https://www.youtube.com/watch?v=...)');
    return;
  }

  // Reset cards dynamically based on topN
  createClipCards(topN);
  document.getElementById('log-box').textContent = '';
  document.getElementById('log-box').classList.remove('visible');
  updateClipsCount(0, topN);

  document.getElementById('btn-start').disabled = true;
  _setCancelVisible(true);
  setPill('Running', 'running');

  const rightsAttested = Boolean(document.getElementById('rights-attested')?.checked);
  const form = new FormData();
  if (!uploadFile) {
    form.append('source', url);
  }
  form.append('channel_id', chanId);
  form.append('rights_attested', rightsAttested ? 'true' : 'false');
  form.append('top_n', topN);
  form.append('note', note);
  form.append('aspect_ratio', document.getElementById('aspect-ratio').value);
  form.append('min_dur', parseFloat(document.getElementById('min-dur').value) || 25.0);
  form.append('max_dur', parseFloat(document.getElementById('max-dur').value) || 40.0);
  form.append('caption_style', document.getElementById('caption-style').value);
  form.append('banner_style', document.getElementById('banner-style').value);
  form.append('banner_visibility', document.getElementById('banner-visibility').value);
  form.append('custom_banner_text', document.getElementById('custom-banner-text').value);
  form.append('cta_text', document.getElementById('cta-text').value);
  form.append('cta_visibility', document.getElementById('cta-visibility').value);
  form.append('cta_video_mode', document.getElementById('cta-video-mode').value);
  form.append('cta_audio_mode', document.getElementById('cta-audio-mode').value);
  const ctaMediaEl = document.getElementById('cta-media');
  if (ctaMediaEl && ctaMediaEl.files && ctaMediaEl.files[0]) {
    form.append('cta_media', ctaMediaEl.files[0]);
  }
  form.append('framing_pref', document.getElementById('framing-pref').value);
  if (uploadFile) {
    form.append('file', uploadFile, uploadFile.name);
  }

  const res  = await fetch('/api/run', { method: 'POST', body: form });
  const data = await res.json();

  if (!res.ok) {
    setPill('Error', 'error');
    _setCancelVisible(false);
    document.getElementById('btn-start').disabled = false;
    showError(data.detail || data.error || 'Failed to start pipeline.');
    return;
  }

  selectedUploadFile = null;
  currentJobId = data.job_id;
  appendLog('Starting session...');
  pollTimer = setInterval(() => poll(currentJobId), 2000);
}

// ── Copy Auto Caption & Tags ──────────────────────────────────────────────
async function copyCaption(idx) {
  const clip = clipsData[idx];
  if (!clip) return;
  const text = clip.caption || clip.title;
  try {
    await navigator.clipboard.writeText(text);
    const btn = document.getElementById(`copy-cap-btn-${idx}`);
    if (btn) { btn.textContent = 'Copied!'; setTimeout(() => btn.textContent = 'Copy', 1500); }
    const actionBtns = document.querySelectorAll(`#card-${idx} .clip-actions button`);
    if (actionBtns && actionBtns.length > 0) {
      actionBtns[0].textContent = 'Copied!';
      setTimeout(() => actionBtns[0].textContent = 'Copy Caption', 1500);
    }
  } catch(e) { console.warn('copyCaption error', e); }
}

// ── Copy CTA text ────────────────────────────────────────────────────────
async function copyCTA(idx) {
  const clip = clipsData[idx];
  if (!clip || !clip.cta_text) return;
  try {
    await navigator.clipboard.writeText(clip.cta_text);
    const btn = document.getElementById(`copy-cta-btn-${idx}`);
    if (btn) { btn.textContent = 'Copied!'; setTimeout(() => btn.textContent = 'Copy CTA', 1500); }
  } catch(e) { console.warn('copyCTA error', e); }
}

// ── Copy upload metadata for a clip ───────────────────────────────────────
async function copyMeta(idx) {
  if (!videoId) return;
  try {
    const res  = await fetch(`/api/meta/${videoId}`);
    const data = await res.json();
    const clip = data[idx];
    if (!clip) return;
    const text = `TITLE:\n${clip.title}\n\nSOCIAL CAPTION:\n${clip.caption || clip.description}\n\nHASHTAGS:\n${(clip.hashtags || []).join(' ')}\n\nPINNED COMMENT:\n${clip.pinned_comment}`;
    await navigator.clipboard.writeText(text);
    // Brief visual feedback
    const actionBtns = document.querySelectorAll(`#card-${idx} .clip-actions button`);
    if (actionBtns && actionBtns.length > 1) {
      actionBtns[1].textContent = 'Copied!';
      setTimeout(() => actionBtns[1].textContent = 'Copy All Meta', 1500);
    }
  } catch(e) { console.warn('copyMeta error', e); }
}

// ── Clear Workspace & Free VRAM ───────────────────────────────────────────
async function clearWorkspace() {
  const btn = document.getElementById('btn-clear');
  btn.disabled = true;
  btn.textContent = 'Clearing...';

  try {
    const res = await fetch('/api/clear', { method: 'POST' });
    const data = await res.json();

    // Reset card UI dynamically
    createClipCards(3);

    // Reset inputs
    document.getElementById('source-url').value = '';
    document.getElementById('file-input').value = '';
    selectedUploadFile = null;
    const ctaMedia = document.getElementById('cta-media');
    if (ctaMedia) ctaMedia.value = '';
    document.getElementById('upload-title').textContent = 'Drop MP4 or paste YouTube URL below';
    document.getElementById('log-box').textContent = '';
    document.getElementById('log-box').classList.remove('visible');
    clearError();
    updateClipsCount(0, 3);
    setPill('Idle', '');

    const statusEl = document.getElementById('clear-status');
    const vramInfo = data.vram_mb !== null && data.vram_mb !== undefined ? ` | GPU VRAM: ${data.vram_mb} MB` : '';
    _setStatusSpan(statusEl, `✓ Memory & Temp Cache Cleared (${data.freed_mb} MB freed${vramInfo})`, '#46d369', true);
    setTimeout(() => {
      statusEl.textContent = '100% Local · No Cloud · $0';
    }, 6000);

  } catch (e) {
    console.error('Clear error:', e);
    showError('Failed to clear resources: ' + e);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Clear & Free VRAM';
  }
}

// ── Setup Modal Logic ───────────────────────────────────────────────────────
let currentSetupMode = 'balanced';

async function openSetupModal() {
  document.getElementById('setup-modal').style.display = 'flex';
  await loadSetupReview();
}

function closeSetupModal() {
  document.getElementById('setup-modal').style.display = 'none';
}

async function loadSetupReview() {
  try {
    const res = await fetch(`/api/setup/review?mode=${currentSetupMode}`);
    const data = await res.json();
    if (!data.ok) return;

    // Scorecard
    const cardEl = document.getElementById('setup-scorecard');
    cardEl.replaceChildren();
    const verdicts = data.review.verdicts || {};
    for (const [comp, v] of Object.entries(verdicts)) {
      const sym = v.status === 'ready' ? '[OK]' : (v.status === 'limits' ? '[WARN]' : '[FAIL]');
      const symColor = v.status === 'ready' ? '#22c55e' : (v.status === 'limits' ? '#eab308' : '#FF3B00');
      const box = document.createElement('div');
      box.style.background = '#0A0A0A';
      box.style.border = '1px solid #222';
      box.style.padding = '10px';
      const topDiv = document.createElement('div');
      topDiv.style.cssText = 'font-weight:700;color:#fff;';
      const symSpan = document.createElement('span');
      symSpan.style.cssText = `font-family:var(--font-mono);font-size:10px;color:${symColor};margin-right:4px;`;
      symSpan.textContent = sym;
      topDiv.append(symSpan, document.createTextNode(String(v.name || '')));
      const headDiv = document.createElement('div');
      headDiv.style.cssText = 'color:#9E9B93;font-size:11px;margin-top:4px;';
      headDiv.textContent = String(v.headline || '');
      box.replaceChildren(topDiv, headDiv);
      cardEl.appendChild(box);
    }

    // Tier
    document.getElementById('tier-badge').textContent = `${data.recommendation.tier} (${data.recommendation.tier_name})`;
    const recProf = data.recommendation[currentSetupMode];
    if (recProf) {
      document.getElementById('mode-details').textContent = `Whisper: ${recProf.whisper_model} | LLM: ${recProf.ollama_model} | Encoder: ${recProf.encoder} | Est: ${recProf.est_time_per_10min}`;
    }

    // Checklist
    const listEl = document.getElementById('setup-checklist');
    listEl.replaceChildren();
    const items = data.plan.items || [];
    for (const item of items) {
      const sym = item.status === 'already_ok' ? '[OK]' : (item.status === 'pending' ? '[WAIT]' : '[STEP]');
      const symColor = item.status === 'already_ok' ? '#15803d' : (item.status === 'pending' ? '#b45309' : '#0A0A0A');
      const row = document.createElement('div');
      const titleSpan = document.createElement('span');
      titleSpan.style.fontWeight = '700';
      const symS = document.createElement('span');
      symS.style.cssText = `font-family:var(--font-mono);font-size:10px;color:${symColor};margin-right:4px;`;
      symS.textContent = sym;
      titleSpan.append(symS, document.createTextNode(String(item.title || '')));
      const whySpan = document.createElement('span');
      whySpan.style.color = 'var(--ink-secondary)';
      whySpan.textContent = ` (${item.why || ''})`;
      row.replaceChildren(titleSpan, whySpan);
      listEl.appendChild(row);
    }
  } catch (e) {
    console.error('loadSetupReview error', e);
  }
}

function selectMode(m) {
  currentSetupMode = m;
  ['fast', 'balanced', 'best'].forEach(k => {
    const b = document.getElementById(`mode-${k}`);
    if (b) {
      if (k === m) b.classList.add('red');
      else b.classList.remove('red');
    }
  });
  loadSetupReview();
}

async function runGuidedSetup() {
  const logEl = document.getElementById('setup-log');
  logEl.style.display = 'block';
  logEl.textContent = 'Executing automated setup...';
  try {
    const res = await fetch(`/api/setup/run?mode=${currentSetupMode}`, { method: 'POST' });
    const data = await res.json();
    logEl.textContent = JSON.stringify(data.results, null, 2);
    await loadSetupReview();
  } catch(e) {
    logEl.textContent = 'Setup error: ' + e;
  }
}

function formatSmokeReport(v) {
  if (!v || typeof v !== 'object') return 'Verification: No response';
  const cal = v.calibration || {};
  const encName = v.encoder_name || 'Video Encoder';
  const encResp = v.encoder_ok
    ? `PASS (${cal.encoder_fps ? cal.encoder_fps + ' fps' : 'OK'}${v.encoder_fallback_used ? ', CPU fallback' : ''})`
    : 'FAIL';
  const lines = [
    `Overall Status: ${v.overall_ok ? 'PASS (Ready)' : 'NEEDS ATTENTION'}`,
    `Video Encoder (${encName}): ${encResp}`,
    `Subtitles (libass): ${v.libass_ok ? 'PASS' : 'FAIL'}`,
    `Speech Engine: ${v.whisper_ok ? `PASS (${cal.asr_speedup ? cal.asr_speedup + 'x realtime' : 'OK'})` : 'FAIL'}`,
    `AI Reasoning: ${v.llm_ok ? `PASS (${cal.llm_tokens_per_sec ? cal.llm_tokens_per_sec + ' tok/s' : 'OK'})` : 'UNAVAILABLE (Start Ollama or pull model)'}`,
    `Face Tracking: ${v.face_ok ? `PASS (${cal.face_detect_fps ? cal.face_detect_fps + ' fps' : 'OK'})` : 'FAIL'}`,
  ];
  if (Array.isArray(v.warnings) && v.warnings.length > 0) {
    lines.push(`Warnings: ${v.warnings.join('; ')}`);
  }
  if (Array.isArray(v.errors) && v.errors.length > 0) {
    lines.push(`Errors: ${v.errors.join('; ')}`);
  }
  return lines.join('\n');
}

async function runSmokeVerification() {
  const logEl = document.getElementById('setup-log');
  logEl.style.display = 'block';
  logEl.style.whiteSpace = 'pre-wrap';
  logEl.textContent = 'Running smoke tests (≤ 30s)...';
  try {
    const res = await fetch(`/api/setup/verify?mode=${currentSetupMode}`, { method: 'POST' });
    const data = await res.json();
    logEl.textContent = formatSmokeReport(data.verification);
    await loadSetupReview();
  } catch(e) {
    logEl.textContent = 'Verification error: ' + e;
  }
}

async function exportDiagnosticReport() {
  try {
    const res = await fetch('/api/setup/diag');
    const data = await res.json();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `autoclipper_diag_${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (e) {
    alert('Failed to export diagnostic report: ' + e);
  }
}

// ── Interactive Clip Trim & Waveform ──────────────────────────────────────
const waveformsCache = {};

async function toggleTrimEditor(i) {
  const box = document.getElementById(`trim-box-${i}`);
  if (!box) return;
  const isOpening = box.style.display === 'none' || box.style.display === '';
  box.style.display = isOpening ? 'flex' : 'none';

  if (isOpening && clipsData && clipsData[i]) {
    const c = clipsData[i];
    const sInput = document.getElementById(`trim-start-${i}`);
    const eInput = document.getElementById(`trim-end-${i}`);
    if (sInput && eInput) {
      if (!sInput.value) sInput.value = (c.start !== undefined ? c.start : 0).toFixed(1);
      if (!eInput.value) eInput.value = (c.end !== undefined ? c.end : (c.duration || 30)).toFixed(1);
    }

    // Load waveform if not cached
    if (!waveformsCache[i] && videoId) {
      try {
        const res = await fetch(`/api/clip/${videoId}/${i}/waveform`);
        if (res.ok) {
          const data = await res.json();
          waveformsCache[i] = data.peaks || [];
          drawWaveform(i, waveformsCache[i]);
        }
      } catch (e) {
        console.error('Failed to load waveform', e);
      }
    } else if (waveformsCache[i]) {
      drawWaveform(i, waveformsCache[i]);
    }
    initTrimSession(i);
  }
}

// ── Multi-Segment Non-Destructive Timeline Deck ──────────────────────────
const activeTrimSessions = {};
const activeSelectedSegments = {};
let lastFocusedClipIdx = 0;

async function initTrimSession(i) {
  lastFocusedClipIdx = i;
  const sInput = document.getElementById(`trim-start-${i}`);
  const eInput = document.getElementById(`trim-end-${i}`);
  const start_s = sInput ? parseFloat(sInput.value) || 0 : 0;
  const end_s = eInput ? parseFloat(eInput.value) || 30 : 30;

  const vid = window.currentVideoId || videoId || 'vid';
  const headers = { 'Content-Type': 'application/json' };
  try {
    const res = await fetch('/api/trim/session', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ video_id: vid, clip_idx: i, source_duration_s: 3600.0, start_s: start_s, end_s: end_s }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      activeTrimSessions[i] = data.session;
      renderTimelineSegments(i, data.session);
    }
  } catch (err) {
    console.error('Failed to init trim session', err);
  }
}

function renderTimelineSegments(i, session) {
  if (!session) return;
  const track = document.getElementById(`segment-track-${i}`);
  const durLabel = document.getElementById(`timeline-dur-${i}`);
  const undoBtn = document.getElementById(`undo-trim-btn-${i}`);
  const redoBtn = document.getElementById(`redo-trim-btn-${i}`);

  if (durLabel) {
    durLabel.textContent = `${session.total_duration_s.toFixed(1)}s / 60.0s`;
    if (session.is_over_limit) {
      durLabel.style.background = '#FF3B00';
      durLabel.style.color = '#fff';
      durLabel.style.fontWeight = '900';
    } else {
      durLabel.style.background = '#333';
      durLabel.style.color = '#fff';
      durLabel.style.fontWeight = '800';
    }
  }

  if (undoBtn) undoBtn.disabled = !session.can_undo;
  if (redoBtn) redoBtn.disabled = !session.can_redo;

  if (track && session.segments) {
    track.replaceChildren();
    const totalDur = session.total_duration_s || 1.0;
    session.segments.forEach(seg => {
      const pct = (seg.duration_s / totalDur) * 100;
      const pill = document.createElement('div');
      const isSel = activeSelectedSegments[i] === seg.segment_id;
      pill.style.cssText = `flex:${seg.duration_s};min-width:12px;height:100%;background:${isSel ? '#e50914' : '#0284c7'};border-radius:2px;cursor:pointer;display:flex;align-items:center;justify-content:center;font-size:8px;font-weight:700;color:#fff;overflow:hidden;`;
      pill.title = `Segment ${seg.order_idx + 1}: ${seg.source_start_s.toFixed(1)}s – ${seg.source_end_s.toFixed(1)}s (${seg.duration_s.toFixed(1)}s)`;
      pill.textContent = `${seg.duration_s.toFixed(1)}s`;
      pill.onclick = (e) => {
        e.stopPropagation();
        activeSelectedSegments[i] = seg.segment_id;
        renderTimelineSegments(i, session);
      };
      track.appendChild(pill);
    });

    if (!activeSelectedSegments[i] && session.segments.length > 0) {
      activeSelectedSegments[i] = session.segments[0].segment_id;
    }
  }
}

function handleWaveformClick(e, i) {
  lastFocusedClipIdx = i;
  const canvas = document.getElementById(`waveform-canvas-${i}`);
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  const fraction = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));

  const card = document.getElementById(`card-${i}`);
  if (card) {
    const video = card.querySelector('video');
    if (video && video.duration) {
      video.currentTime = fraction * video.duration;
    }
  }
}

async function splitCurrentPlayhead(i) {
  lastFocusedClipIdx = i;
  const card = document.getElementById(`card-${i}`);
  let splitSec = 0;
  if (card) {
    const video = card.querySelector('video');
    if (video) {
      const sInput = document.getElementById(`trim-start-${i}`);
      const offset = sInput ? parseFloat(sInput.value) || 0 : 0;
      splitSec = offset + (video.currentTime || 0);
    }
  }
  if (!splitSec) return;

  const vid = window.currentVideoId || videoId || 'vid';
  const headers = { 'Content-Type': 'application/json' };
  try {
    const res = await fetch('/api/trim/split', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ video_id: vid, clip_idx: i, split_time_s: splitSec }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      activeTrimSessions[i] = data.session;
      renderTimelineSegments(i, data.session);
      showToast(`Split segment at ${splitSec.toFixed(1)}s`, true);
    }
  } catch (err) {
    console.error('Split error', err);
  }
}

async function deleteActiveSegment(i) {
  lastFocusedClipIdx = i;
  const segId = activeSelectedSegments[i];
  if (!segId) return;

  const vid = window.currentVideoId || videoId || 'vid';
  const headers = { 'Content-Type': 'application/json' };
  try {
    const res = await fetch('/api/trim/delete', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ video_id: vid, clip_idx: i, segment_id: segId }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      activeTrimSessions[i] = data.session;
      activeSelectedSegments[i] = (data.session.segments[0] || {}).segment_id;
      renderTimelineSegments(i, data.session);
      showToast('Deleted segment (ripple closed)', true);
    }
  } catch (err) {
    console.error('Delete segment error', err);
  }
}

async function setPlayheadIn(i) {
  lastFocusedClipIdx = i;
  const card = document.getElementById(`card-${i}`);
  let inSec = 0;
  if (card) {
    const video = card.querySelector('video');
    const sInput = document.getElementById(`trim-start-${i}`);
    const offset = sInput ? parseFloat(sInput.value) || 0 : 0;
    inSec = offset + (video ? video.currentTime || 0 : 0);
  }
  const vid = window.currentVideoId || videoId || 'vid';
  const headers = { 'Content-Type': 'application/json' };
  const res = await fetch('/api/trim/in_point', {
    method: 'POST',
    headers: headers,
    body: JSON.stringify({ video_id: vid, clip_idx: i, time_s: inSec }),
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    activeTrimSessions[i] = data.session;
    renderTimelineSegments(i, data.session);
  }
}

async function setPlayheadOut(i) {
  lastFocusedClipIdx = i;
  const card = document.getElementById(`card-${i}`);
  let outSec = 0;
  if (card) {
    const video = card.querySelector('video');
    const sInput = document.getElementById(`trim-start-${i}`);
    const offset = sInput ? parseFloat(sInput.value) || 0 : 0;
    outSec = offset + (video ? video.currentTime || 0 : 0);
  }
  const vid = window.currentVideoId || videoId || 'vid';
  const headers = { 'Content-Type': 'application/json' };
  const res = await fetch('/api/trim/out_point', {
    method: 'POST',
    headers: headers,
    body: JSON.stringify({ video_id: vid, clip_idx: i, time_s: outSec }),
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    activeTrimSessions[i] = data.session;
    renderTimelineSegments(i, data.session);
  }
}

async function undoTimeline(i) {
  const vid = window.currentVideoId || videoId || 'vid';
  const headers = { 'Content-Type': 'application/json' };
  const res = await fetch('/api/trim/undo', {
    method: 'POST',
    headers: headers,
    body: JSON.stringify({ video_id: vid, clip_idx: i }),
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    activeTrimSessions[i] = data.session;
    renderTimelineSegments(i, data.session);
  }
}

async function redoTimeline(i) {
  const vid = window.currentVideoId || videoId || 'vid';
  const headers = { 'Content-Type': 'application/json' };
  const res = await fetch('/api/trim/redo', {
    method: 'POST',
    headers: headers,
    body: JSON.stringify({ video_id: vid, clip_idx: i }),
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    activeTrimSessions[i] = data.session;
    renderTimelineSegments(i, data.session);
  }
}

async function runAutoTrim(i) {
  lastFocusedClipIdx = i;
  const vid = window.currentVideoId || videoId || 'vid';
  const bar = document.getElementById(`autotrim-bar-${i}`);
  const desc = document.getElementById(`autotrim-desc-${i}`);
  const headers = { 'Content-Type': 'application/json' };
  try {
    const res = await fetch('/api/trim/autotrim', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ video_id: vid, clip_idx: i, min_pause_s: 0.7 }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      if (bar && desc) {
        if (data.count > 0) {
          bar.style.display = 'flex';
          desc.textContent = `Found ${data.count} dead air & pause regions (${data.suggestions.map(s => s.reason).join(', ')})`;
        } else {
          showToast('No dead air detected; dialogue is tight!', true);
        }
      }
    }
  } catch (err) {
    console.error('AutoTrim error', err);
  }
}

async function acceptAllAutoTrim(i) {
  const vid = window.currentVideoId || videoId || 'vid';
  const bar = document.getElementById(`autotrim-bar-${i}`);
  const headers = { 'Content-Type': 'application/json' };
  try {
    const res = await fetch('/api/trim/autotrim/apply', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ video_id: vid, clip_idx: i }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      activeTrimSessions[i] = data.session;
      renderTimelineSegments(i, data.session);
      if (bar) bar.style.display = 'none';
      showToast('Accepted auto-trim recommendations!', true);
    }
  } catch (err) {
    console.error('Apply autotrim error', err);
  }
}

function drawWaveform(i, peaks) {
  const canvas = document.getElementById(`waveform-canvas-${i}`);
  if (!canvas || !peaks || !peaks.length) return;
  const ctx = canvas.getContext('2d');
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const barW = Math.max(1, w / peaks.length - 1);
  ctx.fillStyle = '#e50914';
  for (let idx = 0; idx < peaks.length; idx++) {
    const barH = Math.max(2, peaks[idx] * (h - 4));
    const x = idx * (barW + 1);
    const y = (h - barH) / 2;
    ctx.fillRect(x, y, barW, barH);
  }
}

async function applyTrim(i) {
  const sInput = document.getElementById(`trim-start-${i}`);
  const eInput = document.getElementById(`trim-end-${i}`);
  const btn = document.getElementById(`apply-trim-btn-${i}`);
  const statusEl = document.getElementById(`trim-status-${i}`);
  if (!sInput || !eInput || !btn) return;

  const startVal = parseFloat(sInput.value);
  const endVal = parseFloat(eInput.value);
  if (isNaN(startVal) || isNaN(endVal) || endVal <= startVal) {
    if (statusEl) statusEl.textContent = 'Invalid times';
    return;
  }

  btn.disabled = true;
  btn.textContent = 'Trimming...';
  if (statusEl) statusEl.textContent = 'Re-rendering clip...';

  try {
    const res = await fetch(`/api/clip/${videoId}/${i}/trim`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ start: startVal, end: endVal }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      if (statusEl) statusEl.textContent = 'Trim saved!';
      btn.textContent = 'Done!';
      // Reload clip video in player
      const card = document.getElementById(`card-${i}`);
      if (card) {
        const video = card.querySelector('video');
        if (video) {
          video.src = `/api/clip/${videoId}/${i}?t=${Date.now()}`;
          video.load();
        }
        const durEl = card.querySelector('.clip-dur');
        if (durEl) durEl.textContent = fmtDur(endVal - startVal);
      }
      setTimeout(() => {
        btn.disabled = false;
        btn.textContent = 'Re-render Clip';
        if (statusEl) statusEl.textContent = '';
      }, 2500);
    } else {
      throw new Error(data.detail || 'Trim re-render failed');
    }
  } catch (err) {
    console.error('Trim error', err);
    if (statusEl) statusEl.textContent = 'Error: ' + err.message;
    btn.disabled = false;
    btn.textContent = 'Retry';
  }
}

// ── Interactive Caption Editor ───────────────────────────────────────────
const clipWordsCache = {};

async function toggleCaptionEditor(i) {
  const box = document.getElementById(`caption-editor-box-${i}`);
  if (!box) return;
  const isOpening = box.style.display === 'none' || box.style.display === '';
  box.style.display = isOpening ? 'flex' : 'none';

  if (isOpening && videoId) {
    const area = document.getElementById(`caption-edit-area-${i}`);
    const statusEl = document.getElementById(`caption-edit-status-${i}`);
    if (area) area.value = 'Loading words...';
    try {
      const res = await fetch(`/api/clip/${videoId}/${i}/captions`);
      if (res.ok) {
        const data = await res.json();
        clipWordsCache[i] = data.words || [];
        if (area) {
          area.value = (data.words || []).map(w => w.w).join(' ');
        }
        if (statusEl) {
          statusEl.textContent = data.is_edited ? 'Active: custom edits applied.' : 'Original transcript loaded. Edit and save to re-render.';
        }
      }
    } catch (e) {
      console.error('Failed to load captions', e);
      if (area) area.value = 'Error loading words.';
    }
  }
}

async function saveCaptions(i) {
  const area = document.getElementById(`caption-edit-area-${i}`);
  const btn = document.getElementById(`save-captions-btn-${i}`);
  const statusEl = document.getElementById(`caption-edit-status-${i}`);
  if (!area || !btn) return;

  const text = area.value.trim();
  if (!text) {
    if (statusEl) statusEl.textContent = 'Cannot save empty captions.';
    return;
  }

  const origWords = clipWordsCache[i] || [];
  const tokens = text.split(/\s+/);
  let wordsPayload = [];

  if (origWords.length > 0 && tokens.length === origWords.length) {
    // Exact word replacement matching original timestamps
    wordsPayload = tokens.map((token, idx) => ({
      w: token,
      s: origWords[idx].s,
      e: origWords[idx].e,
    }));
  } else {
    // Proportional timing reconstruction across original bounds
    const start_t = origWords.length > 0 ? origWords[0].s : 0.0;
    const end_t = origWords.length > 0 ? origWords[origWords.length - 1].e : 30.0;
    const dur_per_token = Math.max(0.15, (end_t - start_t) / Math.max(1, tokens.length));
    wordsPayload = tokens.map((token, idx) => ({
      w: token,
      s: Number((start_t + idx * dur_per_token).toFixed(2)),
      e: Number((start_t + (idx + 1) * dur_per_token).toFixed(2)),
    }));
  }

  btn.disabled = true;
  btn.textContent = 'Saving...';
  if (statusEl) statusEl.textContent = 'Re-rendering clip with edited captions...';

  try {
    const res = await fetch(`/api/clip/${videoId}/${i}/captions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ words: wordsPayload }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      clipWordsCache[i] = wordsPayload;
      btn.textContent = 'Done!';
      if (statusEl) statusEl.textContent = 'Captions updated & burned into video!';
      const card = document.getElementById(`card-${i}`);
      if (card) {
        const video = card.querySelector('video');
        if (video) {
          video.src = `/api/clip/${videoId}/${i}?t=${Date.now()}`;
          video.load();
        }
      }
      setTimeout(() => {
        btn.disabled = false;
        btn.textContent = 'Save & Re-render';
      }, 2500);
    } else {
      throw new Error(data.detail || 'Failed to save captions');
    }
  } catch (err) {
    console.error('Save captions error', err);
    if (statusEl) statusEl.textContent = 'Error: ' + err.message;
    btn.disabled = false;
    btn.textContent = 'Retry';
  }
}

async function resetCaptions(i) {
  const btn = document.getElementById(`reset-captions-btn-${i}`);
  const area = document.getElementById(`caption-edit-area-${i}`);
  const statusEl = document.getElementById(`caption-edit-status-${i}`);
  if (!confirm('Reset captions to original Whisper transcript?')) return;

  if (btn) btn.disabled = true;
  if (statusEl) statusEl.textContent = 'Resetting to original transcript...';

  try {
    const res = await fetch(`/api/clip/${videoId}/${i}/captions/reset`, { method: 'POST' });
    const data = await res.json();
    if (res.ok && data.ok) {
      if (statusEl) statusEl.textContent = 'Reset complete! Re-rendering...';
      const card = document.getElementById(`card-${i}`);
      if (card) {
        const video = card.querySelector('video');
        if (video) {
          video.src = `/api/clip/${videoId}/${i}?t=${Date.now()}`;
          video.load();
        }
      }
      // Reload words
      delete clipWordsCache[i];
      await toggleCaptionEditor(i);
      await toggleCaptionEditor(i); // re-open with fresh words
    }
  } catch (e) {
    if (statusEl) statusEl.textContent = 'Reset error: ' + e.message;
  } finally {
    if (btn) btn.disabled = false;
  }
}

// ── Manual Clip Drawer & Subtitle Triggers ─────────────────────────────────
function toggleManualClipForm() {
  const form = document.getElementById('manual-clip-form');
  const icon = document.getElementById('manual-clip-toggle-icon');
  if (!form) return;
  const isHidden = form.style.display === 'none' || form.style.display === '';
  form.style.display = isHidden ? 'flex' : 'none';
  if (icon) icon.textContent = isHidden ? '▲' : '▼';
}

async function runManualClip() {
  const src = document.getElementById('source-url').value.trim();
  const startVal = parseFloat(document.getElementById('manual-start').value);
  const endVal = parseFloat(document.getElementById('manual-end').value);
  const titleVal = document.getElementById('manual-title').value.trim() || 'Manual Highlight';
  const statusEl = document.getElementById('manual-clip-status');
  const btn = document.getElementById('btn-manual-clip');

  if (!src) {
    alert('Please enter a YouTube URL or file path in the YouTube URL input above.');
    return;
  }
  if (isNaN(startVal) || isNaN(endVal) || endVal <= startVal) {
    alert('Please provide valid start and end timestamps (end > start).');
    return;
  }

  btn.disabled = true;
  btn.textContent = 'Clipping...';
  if (statusEl) statusEl.textContent = 'Rendering manual clip...';

  try {
    const styleVal = document.getElementById('caption-style') ? document.getElementById('caption-style').value : 'karaoke';
    const aspectVal = document.getElementById('aspect-ratio') ? document.getElementById('aspect-ratio').value : '9:16';
    const res = await fetch('/api/manual-clip', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        source: src,
        start: startVal,
        end: endVal,
        title: titleVal,
        style: styleVal,
        aspect_ratio: aspectVal,
      }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      if (statusEl) statusEl.textContent = 'Clip generated successfully!';
      btn.textContent = 'Done!';
      videoId = data.video_id;
      clipsData = [{
        title: data.title,
        hook: data.title,
        start: startVal,
        end: endVal,
        duration: endVal - startVal,
      }];
      renderClipCard(clipsData[0], data.video_id);
    } else {
      throw new Error(data.detail || 'Failed to generate manual clip');
    }
  } catch (err) {
    console.error('Manual clip error:', err);
    if (statusEl) statusEl.textContent = 'Error: ' + err.message;
    alert('Manual clip error: ' + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Generate Clip';
  }
}

// ── Streamer Precision Framing & Live Visualizer ────────────────────────
const clipFramingCorners = {};

function setFacecamCorner(i, corner) {
  clipFramingCorners[i] = corner;
  ['auto', 'tl', 'tr', 'bl', 'br'].forEach(c => {
    const btn = document.getElementById(`corner-${c}-${i}`);
    if (btn) {
      if (c === corner.toLowerCase()) {
        btn.style.background = '#e50914';
        btn.style.color = '#fff';
      } else {
        btn.style.background = '#222';
        btn.style.color = '#aaa';
      }
    }
  });
  updateReframeCanvas(i);
}

function setQuickZoom(i, val) {
  const zoomEl = document.getElementById(`reframe-zoom-${i}`);
  if (zoomEl) {
    zoomEl.value = val;
    onZoomInput(i, val);
  }
}

function onZoomInput(i, val) {
  const num = parseFloat(val);
  const tag = num <= 1.05 ? ' (Fit)' : (num >= 3.1 ? ' (Fill)' : '');
  const lbl = document.getElementById(`reframe-zoom-val-${i}`);
  if (lbl) lbl.textContent = num.toFixed(2) + 'x' + tag;
  updateReframeCanvas(i);
}

function updateReframeCanvas(i) {
  const canvas = document.getElementById(`reframe-canvas-${i}`);
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const layoutEl = document.getElementById(`reframe-layout-${i}`);
  const zoomEl = document.getElementById(`reframe-zoom-${i}`);
  const panEl = document.getElementById(`reframe-slider-${i}`);
  const panYEl = document.getElementById(`reframe-pany-${i}`);

  const layout = layoutEl ? layoutEl.value : 'full_fit';
  const zoom = zoomEl ? parseFloat(zoomEl.value) : 1.0;
  const panX = panEl ? parseFloat(panEl.value) : 0.5;
  const panY = panYEl ? parseFloat(panYEl.value) : 0.45;
  const corner = clipFramingCorners[i] || 'Auto';

  // 1. Draw 16:9 source background outline
  ctx.fillStyle = '#111';
  ctx.fillRect(2, 2, w - 4, h - 4);
  ctx.strokeStyle = '#333';
  ctx.strokeRect(2, 2, w - 4, h - 4);

  if (layout === 'full_fit') {
    // 100% full screen uncropped representation
    ctx.fillStyle = 'rgba(34, 197, 94, 0.25)';
    ctx.fillRect(4, 4, w - 8, h - 8);
    ctx.strokeStyle = '#22c55e';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(4, 4, w - 8, h - 8);
    ctx.fillStyle = '#22c55e';
    ctx.font = 'bold 9px monospace';
    ctx.fillText('100% FULL STREAM (0% CROPPED)', 12, h / 2 + 3);
  } else if (layout === 'dual_stack') {
    // Streamer webcam box (top 35%)
    const camH = (h - 8) * 0.38;
    ctx.fillStyle = 'rgba(0, 220, 255, 0.3)';
    ctx.fillRect(4, 4, w - 8, camH);
    ctx.strokeStyle = '#00dcff';
    ctx.lineWidth = 1;
    ctx.strokeRect(4, 4, w - 8, camH);

    ctx.fillStyle = 'rgba(34, 197, 94, 0.3)';
    ctx.fillRect(4, 4 + camH + 2, w - 8, h - 8 - camH - 2);
    ctx.strokeStyle = '#22c55e';
    ctx.strokeRect(4, 4 + camH + 2, w - 8, h - 8 - camH - 2);

    ctx.fillStyle = '#00dcff';
    ctx.font = 'bold 8px monospace';
    ctx.fillText(`WEBCAM [${corner}] (35%)`, 8, 14);
    ctx.fillStyle = '#22c55e';
    ctx.fillText('FULL STREAM 608px (0% CROP)', 8, h - 6);
  } else if (layout === 'fill') {
    const cw = (w - 8) / Math.max(1.0, zoom);
    const cx = Math.max(4, Math.min(w - 4 - cw, 4 + (w - 8) * panX - cw / 2));
    ctx.fillStyle = 'rgba(229, 9, 20, 0.35)';
    ctx.fillRect(cx, 4, cw, h - 8);
    ctx.strokeStyle = '#e50914';
    ctx.lineWidth = 1;
    ctx.strokeRect(cx, 4, cw, h - 8);
    ctx.fillStyle = '#fff';
    ctx.font = 'bold 9px monospace';
    ctx.fillText(`COVER CROP (${zoom.toFixed(2)}x)`, 10, h / 2 + 3);
  } else {
    ctx.fillStyle = 'rgba(229, 9, 20, 0.2)';
    ctx.fillRect(4, 4, w - 8, h - 8);
    ctx.fillStyle = 'rgba(0, 220, 255, 0.5)';
    ctx.fillRect(8, 8, 48, 22);
    ctx.strokeStyle = '#00dcff';
    ctx.strokeRect(8, 8, 48, 22);
    ctx.fillStyle = '#fff';
    ctx.font = '8px monospace';
    ctx.fillText('PiP REACTION', 14, 22);
  }
}

async function toggleReframeEditor(i) {
  const box = document.getElementById(`reframe-box-${i}`);
  if (!box) return;
  const isOpening = box.style.display === 'none' || box.style.display === '';
  box.style.display = isOpening ? 'flex' : 'none';

  if (isOpening) {
    if (videoId) {
      try {
        const res = await fetch(`/api/clip/${videoId}/${i}/reframe`);
        if (res.ok) {
          const data = await res.json();
          const slider = document.getElementById(`reframe-slider-${i}`);
          const valEl = document.getElementById(`reframe-val-${i}`);
          const panyEl = document.getElementById(`reframe-pany-${i}`);
          const panyValEl = document.getElementById(`reframe-pany-val-${i}`);
          const zoomEl = document.getElementById(`reframe-zoom-${i}`);
          const layoutEl = document.getElementById(`reframe-layout-${i}`);

          if (slider && data.cx !== undefined) {
            slider.value = data.cx;
            if (valEl) valEl.textContent = Math.round(data.cx * 100) + '%';
          }
          if (panyEl && data.cy !== undefined) {
            panyEl.value = data.cy;
            if (panyValEl) panyValEl.textContent = Math.round(data.cy * 100) + '%';
          }
          if (zoomEl && data.zoom !== undefined) {
            zoomEl.value = data.zoom;
            onZoomInput(i, data.zoom);
          }
          if (layoutEl && data.layout) {
            layoutEl.value = data.layout;
          }
        }
      } catch (e) {
        console.debug('Failed loading reframe status', e);
      }
    }
    updateReframeCanvas(i);
  }
}

async function applyReframe(i) {
  const slider = document.getElementById(`reframe-slider-${i}`);
  const panyEl = document.getElementById(`reframe-pany-${i}`);
  const zoomEl = document.getElementById(`reframe-zoom-${i}`);
  const layoutEl = document.getElementById(`reframe-layout-${i}`);
  const backdropEl = document.getElementById(`reframe-backdrop-${i}`);
  const applyAllEl = document.getElementById(`reframe-apply-all-${i}`);
  const btn = document.getElementById(`save-reframe-btn-${i}`);
  const statusEl = document.getElementById(`reframe-status-${i}`);
  if (!btn) return;

  const panXVal = slider ? parseFloat(slider.value) : 0.5;
  const panYVal = panyEl ? parseFloat(panyEl.value) : 0.45;
  const zoomVal = zoomEl ? parseFloat(zoomEl.value) : 1.0;
  const layoutVal = layoutEl ? layoutEl.value : 'full_fit';
  const backdropVal = backdropEl ? backdropEl.value : 'blur';
  const cornerVal = clipFramingCorners[i] || 'Auto';
  const applyAll = applyAllEl ? applyAllEl.checked : false;

  btn.disabled = true;
  btn.textContent = 'Reframing...';
  if (statusEl) statusEl.textContent = 'Re-rendering clip stages 8-9...';

  try {
    const res = await fetch('/api/reframe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        video_id: videoId,
        idx: i,
        mode: layoutVal.toUpperCase(),
        layout: layoutVal,
        zoom: zoomVal,
        pan_x: panXVal,
        pan_y: panYVal,
        backdrop: backdropVal,
        corner: cornerVal,
        apply_to_all: applyAll,
      }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      const renderSec = data.render_time_s || 3.5;
      btn.textContent = 'Done';
      if (statusEl) {
        const s1 = document.createElement('span');
        s1.style.cssText = 'color:#15803d;font-weight:700;';
        s1.textContent = `Reframed in ${renderSec}s`;
        const nodes = [s1];
        if (data.warning) {
          const s2 = document.createElement('span');
          s2.style.cssText = 'color:#b45309;font-weight:700;';
          s2.textContent = ` (${data.warning})`;
          nodes.push(s2);
        }
        statusEl.replaceChildren(...nodes);
      }
      const card = document.getElementById(`card-${i}`);
      if (card) {
        const video = card.querySelector('video');
        if (video) {
          video.src = `/api/clip/${videoId}/${i}?t=${Date.now()}`;
          video.load();
        }
      }
      setTimeout(() => {
        btn.disabled = false;
        btn.textContent = 'Re-Render';
      }, 3000);
    } else {
      throw new Error(data.detail || 'Failed to reframe clip');
    }
  } catch (err) {
    console.error('Reframe error:', err);
    if (statusEl) statusEl.textContent = 'Error: ' + err.message;
    btn.disabled = false;
    btn.textContent = 'Retry';
  }
}

async function resetReframe(i) {
  const btn = document.getElementById(`reset-reframe-btn-${i}`);
  const statusEl = document.getElementById(`reframe-status-${i}`);
  if (!confirm('Reset framing to automated face tracking?')) return;

  const layoutEl = document.getElementById(`reframe-layout-${i}`);
  if (layoutEl) layoutEl.value = 'full_fit';
  const backdropEl = document.getElementById(`reframe-backdrop-${i}`);
  if (backdropEl) backdropEl.value = 'blur';
  setQuickZoom(i, 1.0);
  const panXEl = document.getElementById(`reframe-slider-${i}`);
  if (panXEl) {
    panXEl.value = 0.5;
    const vEl = document.getElementById(`reframe-val-${i}`);
    if (vEl) vEl.textContent = '50%';
  }
  const panYEl = document.getElementById(`reframe-pany-${i}`);
  if (panYEl) {
    panYEl.value = 0.45;
    const vyEl = document.getElementById(`reframe-pany-val-${i}`);
    if (vyEl) vyEl.textContent = '45%';
  }
  setFacecamCorner(i, 'Auto');
  updateReframeCanvas(i);

  if (!videoId) {
    if (statusEl) statusEl.textContent = 'Reset to default framing.';
    return;
  }

  if (btn) btn.disabled = true;
  if (statusEl) statusEl.textContent = 'Resetting to auto face tracking...';

  try {
    const res = await fetch(`/api/clip/${videoId}/${i}/reframe/reset`, { method: 'POST' });
    const data = await res.json();
    if (res.ok && data.ok) {
      if (statusEl) statusEl.textContent = 'Reset complete! Re-rendered.';
      const card = document.getElementById(`card-${i}`);
      if (card) {
        const video = card.querySelector('video');
        if (video) {
          video.src = `/api/clip/${videoId}/${i}?t=${Date.now()}`;
          video.load();
        }
      }
    } else {
      if (statusEl) statusEl.textContent = 'Reset failed: ' + ((data && data.detail) || res.status);
    }
  } catch (e) {
    if (statusEl) statusEl.textContent = 'Reset error: ' + e.message;
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function onPresetChange() {
  const sel = document.getElementById('preset-select');
  if (!sel || sel.value === 'custom') return;

  try {
    const res = await fetch(`/api/preset/${sel.value}`);
    if (!res.ok) return;
    const p = await res.json();

    if (p.aspect_ratio) document.getElementById('aspect-ratio').value = p.aspect_ratio;
    if (p.caption_style) {
      const capSel = document.getElementById('caption-style');
      if (capSel) capSel.value = p.caption_style;
    }
    if (p.banner_style) document.getElementById('banner-style').value = p.banner_style;
    if (p.banner_visibility) document.getElementById('banner-visibility').value = p.banner_visibility;
    if (p.cta_text !== undefined) document.getElementById('cta-text').value = p.cta_text || '';
    if (p.cta_video_mode) document.getElementById('cta-video-mode').value = p.cta_video_mode;
    if (p.cta_audio_mode) document.getElementById('cta-audio-mode').value = p.cta_audio_mode;
    if (p.cta_visibility) document.getElementById('cta-visibility').value = p.cta_visibility;
    if (p.framing_pref) document.getElementById('framing-pref').value = p.framing_pref;
  } catch (e) {
    console.debug('Failed applying preset', e);
  }
}

// ── Multi-Platform Publishing & Scheduling ───────────────────────────────
const publishState = {};
let activeAccountId = 'default';

function _canonPlatform(platform) {
  const p = String(platform || '').trim().toLowerCase();
  if (p === 'youtube' || p === 'yt' || p === 'shorts') return 'youtube_shorts';
  if (p === 'instagram' || p === 'ig' || p === 'reels') return 'instagram_reels';
  if (p === 'tiktok' || p === 'tt') return 'tiktok';
  if (p === 'x' || p === 'twitter') return 'x';
  return p;
}

function getActiveAccountId(i) {
  if (i !== undefined && i !== null) {
    const clipEl = document.getElementById(`pub-account-id-${i}`);
    if (clipEl && clipEl.value.trim()) {
      return clipEl.value.trim();
    }
  }
  const acctEl = document.getElementById('accounts-account-id');
  if (acctEl && acctEl.value.trim()) {
    return acctEl.value.trim();
  }
  return activeAccountId || 'default';
}

function setActiveAccountId(acct) {
  const val = String(acct || 'default').trim() || 'default';
  activeAccountId = val;
  const acctEl = document.getElementById('accounts-account-id');
  if (acctEl && acctEl.value !== val) acctEl.value = val;
  document.querySelectorAll('[id^="pub-account-id-"]').forEach(el => {
    if (!el.value.trim() || el.value.trim() === 'default') el.value = val;
  });
}

function getActivePlatform(i) {
  return (publishState[i] && publishState[i].platform) || 'youtube_shorts';
}

function togglePublishDrawer(i) {
  const box = document.getElementById(`publish-box-${i}`);
  if (!box) return;
  const isOpening = box.style.display === 'none' || !box.style.display;
  box.style.display = isOpening ? 'flex' : 'none';

  if (isOpening) {
    if (!publishState[i]) {
      publishState[i] = { platform: 'youtube_shorts' };
    }
    const clip = clipsData[i] || {};
    const titleEl = document.getElementById(`pub-title-${i}`);
    const capEl = document.getElementById(`pub-caption-${i}`);
    const timeEl = document.getElementById(`pub-schedule-time-${i}`);

    if (titleEl && !titleEl.value) {
      titleEl.value = clip.title || `Clip #${i + 1}`;
    }
    if (capEl && !capEl.value) {
      const tags = (clip.hashtags && clip.hashtags.length) ? ' ' + clip.hashtags.join(' ') : ' #Shorts #viral';
      capEl.value = (clip.caption || clip.hook || clip.title || '') + tags;
    }
    if (timeEl && !timeEl.value) {
      // Default to tomorrow 6 PM
      const d = new Date();
      d.setDate(d.getDate() + 1);
      d.setHours(18, 0, 0, 0);
      timeEl.value = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    }
    setPublishPlatform(i, publishState[i].platform);
  }
}

function setPublishPlatform(i, platform) {
  if (!publishState[i]) publishState[i] = {};
  publishState[i].platform = platform;

  ['yt', 'tt', 'ig', 'x'].forEach(p => {
    const tab = document.getElementById(`pub-tab-${p}-${i}`);
    if (tab) tab.classList.remove('red');
  });

  const pKey = platform.includes('youtube') ? 'yt' : platform.includes('tiktok') ? 'tt' : platform.includes('reels') ? 'ig' : 'x';
  const activeTab = document.getElementById(`pub-tab-${pKey}-${i}`);
  if (activeTab) activeTab.classList.add('red');

  const safeZoneText = document.getElementById(`pub-safe-zone-text-${i}`);
  if (safeZoneText) {
    if (platform === 'tiktok') {
      safeZoneText.textContent = '✓ TikTok UI Safe Zone (avoiding right action buttons)';
    } else if (platform === 'youtube_shorts') {
      safeZoneText.textContent = '✓ Shorts Safe Zone (avoiding bottom title & sound pill)';
    } else if (platform === 'instagram_reels') {
      safeZoneText.textContent = '✓ Instagram Safe Zone (avoiding bottom reel pill)';
    } else {
      safeZoneText.textContent = '✓ X / Twitter 9:16 Video Safe Zone';
    }
  }

  updatePublishCharCount(i);
}

function updatePublishCharCount(i) {
  const platform = getActivePlatform(i);
  const titleVal = (document.getElementById(`pub-title-${i}`) || {}).value || '';
  const capVal = (document.getElementById(`pub-caption-${i}`) || {}).value || '';
  const charLimitText = document.getElementById(`pub-char-limit-text-${i}`);

  let limit = 2200;
  let current = capVal.length;
  let label = 'Caption';

  if (platform === 'youtube_shorts') {
    limit = 100;
    current = titleVal.length;
    label = 'Title';
  } else if (platform === 'x') {
    limit = 280;
    current = (titleVal + ' ' + capVal).trim().length;
    label = 'Tweet';
  }

  if (charLimitText) {
    charLimitText.textContent = `${label}: ${current}/${limit}`;
    if (current > limit) {
      charLimitText.style.color = '#ef4444';
      charLimitText.textContent += ' (Exceeded!)';
    } else {
      charLimitText.style.color = '#888';
    }
  }
}

async function generateQuickPostPack(i) {
  const statusEl = document.getElementById(`pub-status-${i}`);
  const platform = getActivePlatform(i);
  _setStatusSpan(statusEl, 'Generating Quick Post Pack...', '#aaa');

  try {
    const res = await fetch(`/api/publish/pack/${videoId}/${i}`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to generate post pack');

    const pack = data.pack;
    const platData = pack.platforms[platform] || {};
    const textToCopy = platData.formatted_text || document.getElementById(`pub-caption-${i}`).value;

    await navigator.clipboard.writeText(textToCopy);

    const intentUrl = platData.web_intent_url || 'https://studio.youtube.com';
    window.open(intentUrl, '_blank');

    if (statusEl) {
      _setStatusSpan(statusEl, `✓ Caption copied to clipboard! Opened ${platform} uploader.`, '#22c55e', true);
    }
  } catch (err) {
    _setStatusSpan(statusEl, `Error: ${err.message}`, '#ef4444');
  }
}

async function executeDirectPublish(i) {
  const statusEl = document.getElementById(`pub-status-${i}`);
  const btn = document.getElementById(`pub-direct-btn-${i}`);
  const platform = _canonPlatform(getActivePlatform(i));
  const accountId = getActiveAccountId(i);
  const dryRun = document.getElementById(`pub-dry-run-${i}`).checked;
  const confirmed = document.getElementById(`pub-confirm-${i}`).checked;
  const visibilityEl = document.getElementById(`pub-visibility-${i}`);
  const visibility = (visibilityEl && visibilityEl.value === 'public') ? 'public' : 'private';

  if (!accountId) {
    alert('Please specify an Account ID before publishing.');
    return;
  }
  if (!dryRun && !confirmed) {
    alert('Please check "Explicitly confirm upload to my connected account" before live publishing.');
    return;
  }

  if (btn) { btn.disabled = true; btn.textContent = 'Publishing...'; }
  _setStatusSpan(statusEl, 'Sending to platform official API...', '#aaa');

  try {
    let confirmToken = '';
    if (!dryRun) {
      const tokRes = await fetch('/api/publish/confirm-token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          video_id: videoId,
          idx: i,
          account_id: accountId,
        }),
      });
      const tokData = await tokRes.json();
      if (!tokRes.ok || !tokData.confirm_token) {
        throw new Error(tokData.detail || tokData.error || 'Failed to mint publish confirm token');
      }
      confirmToken = tokData.confirm_token;
    }

    const payload = {
      account_id: accountId,
      platform,
      dry_run: dryRun,
      confirm_token: confirmToken,
      first_publish_confirmed: confirmed,
      visibility,
    };
    const res = await fetch(`/api/publish/direct/${videoId}/${i}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok || !data.success) {
      throw new Error(data.error || data.detail || 'Publish failed');
    }

    if (statusEl) {
      const modeStr = dryRun ? '[Dry Run Verified]' : '[Live Published]';
      const okSpan = document.createElement('span');
      okSpan.style.cssText = 'color:#22c55e;font-weight:700;';
      okSpan.textContent = `✓ ${modeStr} Success! ID: ${data.remote_id}`;
      const pubNodes = [okSpan];
      if (data.url && /^https?:\/\//i.test(String(data.url))) {
        const a = document.createElement('a');
        a.href = data.url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.style.cssText = 'color:#e50914;text-decoration:underline;margin-left:4px;';
        a.textContent = 'View Post';
        pubNodes.push(a);
      }
      statusEl.replaceChildren(...pubNodes);
    }
  } catch (err) {
    _setStatusSpan(statusEl, `Publish error: ${err.message}`, '#ef4444');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = 'Upload Now via Official API'; }
  }
}

async function schedulePost(i) {
  const statusEl = document.getElementById(`pub-status-${i}`);
  const platform = _canonPlatform(getActivePlatform(i));
  const accountId = getActiveAccountId(i);
  const timeInput = document.getElementById(`pub-schedule-time-${i}`);
  const titleVal = (document.getElementById(`pub-title-${i}`) || {}).value || '';
  const capVal = (document.getElementById(`pub-caption-${i}`) || {}).value || '';

  if (!timeInput || !timeInput.value) {
    alert('Please select a scheduled date and time.');
    return;
  }

  const scheduledDate = new Date(timeInput.value);
  const scheduledIso = scheduledDate.toISOString();

  try {
    const payload = {
      video_id: videoId,
      account_id: accountId,
      clip_idx: i,
      platforms: [platform],
      scheduled_time: scheduledIso,
      title: titleVal,
      caption: capVal,
    };
    const res = await fetch('/api/schedules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Scheduling failed');

    if (statusEl) {
      _setStatusSpan(statusEl, `✓ Queued in persistent scheduler for ${scheduledDate.toLocaleString()}!`, '#22c55e', true);
    }
  } catch (err) {
    _setStatusSpan(statusEl, `Schedule error: ${err.message}`, '#ef4444');
  }
}

function openSchedulesModal() {
  const modal = document.getElementById('schedules-modal');
  if (modal) modal.style.display = 'flex';
  refreshSchedulesList();
  checkCredentialsStatus();
}

function closeSchedulesModal() {
  const modal = document.getElementById('schedules-modal');
  if (modal) modal.style.display = 'none';
}

async function checkCredentialsStatus() {
  try {
    const accountId = getActiveAccountId();
    const res = await fetch(`/api/publish/credentials?account_id=${encodeURIComponent(accountId)}`);
    if (!res.ok) return;
    const creds = await res.json();

    const setBadge = (id, connected) => {
      const el = document.getElementById(id);
      if (el) {
        el.textContent = connected ? 'Connected' : 'Free / Intent Ready';
        el.style.color = connected ? '#22c55e' : '#aaa';
      }
    };
    setBadge('cred-yt-badge', creds.youtube_shorts);
    setBadge('cred-tt-badge', creds.tiktok);
    setBadge('cred-ig-badge', creds.instagram_reels);
    setBadge('cred-x-badge', creds.x);
  } catch (e) {
    console.debug('Failed to check credentials status', e);
  }
}

async function refreshSchedulesList() {
  const emptyMsg = document.getElementById('schedules-empty-msg');
  const table = document.getElementById('schedules-table');
  const tbody = document.getElementById('schedules-tbody');
  if (!tbody) return;

  try {
    const res = await fetch('/api/schedules');
    const data = await res.json();
    const schedules = data.schedules || [];

    tbody.replaceChildren();
    if (schedules.length === 0) {
      if (emptyMsg) emptyMsg.style.display = 'block';
      if (table) table.style.display = 'none';
      return;
    }

    if (emptyMsg) emptyMsg.style.display = 'none';
    if (table) table.style.display = 'table';

    schedules.forEach(item => {
      const tr = document.createElement('tr');
      tr.style.borderBottom = '1px solid #1a1a1a';
      const statusColor = item.status === 'published' ? '#22c55e' : item.status === 'failed' ? '#ef4444' : item.status === 'cancelled' ? '#666' : '#eab308';
      const mkTd = (txt, css) => { const td = document.createElement('td'); td.style.cssText = css; td.textContent = txt; return td; };
      const actTd = document.createElement('td');
      actTd.style.cssText = 'padding:8px;text-align:right;';
      if (item.status === 'pending' || item.status === 'due') {
        const cBtn = document.createElement('button');
        cBtn.className = 'btn-sm';
        cBtn.style.cssText = 'padding:2px 6px;font-size:9px;';
        cBtn.textContent = 'Cancel';
        cBtn.addEventListener('click', () => cancelScheduleItem(item.id));
        actTd.appendChild(cBtn);
      }
      tr.replaceChildren(
        mkTd(String(item.id), 'padding:8px;font-family:monospace;color:#888;'),
        mkTd(String(item.title || item.video_id + ' #' + (item.clip_idx + 1)), 'padding:8px;color:#fff;'),
        mkTd((item.platforms || []).join(', '), 'padding:8px;color:#aaa;'),
        mkTd(new Date(item.scheduled_time).toLocaleString(), 'padding:8px;color:#aaa;'),
        mkTd(String(item.status || '').toUpperCase(), `padding:8px;color:${statusColor};font-weight:700;`),
        actTd,
      );
      tbody.appendChild(tr);
    });
  } catch (e) {
    console.error('Failed to load schedules', e);
  }
}

async function cancelScheduleItem(id) {
  if (!confirm(`Cancel scheduled item ${id}?`)) return;
  try {
    await fetch(`/api/schedules/${id}`, { method: 'DELETE' });
    refreshSchedulesList();
  } catch (e) {
    alert('Failed to cancel schedule: ' + e.message);
  }
}

async function clearCompletedSchedules() {
  refreshSchedulesList();
}

// ===========================================================================
// Fix Gear Spec v2: Manual Crop, Movable Banner & Connected Accounts Logic
// ===========================================================================

// ── Toast Notification ─────────────────────────────────────────────────────
function showToast(msg, isSuccess = true) {
  const t = document.getElementById('toast-pill');
  const txt = document.getElementById('toast-text');
  if (!t || !txt) return;
  txt.textContent = msg;
  t.style.borderColor = isSuccess ? '#22c55e' : '#ef4444';
  t.style.display = 'flex';
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => { t.style.display = 'none'; }, 3800);
}

// ── Token Setup Guide Accordion & Tabs ────────────────────────────────────
function toggleTokenGuide() {
  const content = document.getElementById('token-guide-content');
  const arrow = document.getElementById('token-guide-arrow');
  if (!content) return;
  const isOpening = content.style.display === 'none' || content.style.display === '';
  content.style.display = isOpening ? 'flex' : 'none';
  if (arrow) arrow.textContent = isOpening ? '▲' : '▼';
}

function selectGuideTab(tab) {
  ['yt', 'tt', 'ig', 'x', 'zero'].forEach(k => {
    const pane = document.getElementById(`guide-pane-${k}`);
    const btn = document.getElementById(`guide-tab-${k}`);
    if (pane) pane.style.display = (k === tab) ? 'flex' : 'none';
    if (btn) {
      if (k === tab) {
        btn.classList.add('red');
      } else {
        btn.classList.remove('red');
      }
    }
  });
}

// ── Connected Accounts Modal ───────────────────────────────────────────────
function openAccountsModal() {
  const modal = document.getElementById('accounts-modal');
  if (modal) modal.style.display = 'flex';
  loadAccountsCredentials();
}

function closeAccountsModal() {
  const modal = document.getElementById('accounts-modal');
  if (modal) modal.style.display = 'none';
}

async function loadAccountsCredentials() {
  try {
    const accountId = getActiveAccountId();
    const res = await fetch(`/api/publish/credentials?account_id=${encodeURIComponent(accountId)}`);
    if (!res.ok) return;
    const data = await res.json();

    const updateBadge = (id, connected) => {
      const el = document.getElementById(id);
      if (!el) return;
      if (connected) {
        el.textContent = `Connected (${accountId})`;
        el.style.background = '#dcfce7';
        el.style.color = '#15803d';
      } else {
        el.textContent = 'Not Connected';
        el.style.background = 'var(--surface-putty)';
        el.style.color = 'var(--ink-secondary)';
      }
    };

    updateBadge('acc-status-yt', Boolean(data.youtube_shorts));
    updateBadge('acc-status-tt', Boolean(data.tiktok));
    updateBadge('acc-status-ig', Boolean(data.instagram_reels));
    updateBadge('acc-status-x', Boolean(data.x));
  } catch (e) {
    console.debug('Failed loading accounts credentials:', e);
  }
}

async function saveAccountsCredentials() {
  const fb = document.getElementById('accounts-feedback');
  const accountId = getActiveAccountId();
  const entries = [];
  const yt = document.getElementById('input-yt-token').value.trim();
  const ytExpected = (document.getElementById('input-yt-expected-id')?.value || '').trim();
  const tt = document.getElementById('input-tt-token').value.trim();
  const ttExpected = (document.getElementById('input-tt-expected-id')?.value || '').trim();
  const ig = document.getElementById('input-ig-token').value.trim();
  const igAcc = document.getElementById('input-ig-account').value.trim();
  const igExpected = (document.getElementById('input-ig-expected-id')?.value || '').trim();
  const x = document.getElementById('input-x-token').value.trim();
  const xExpected = (document.getElementById('input-x-expected-id')?.value || '').trim();

  if (yt) {
    const ytEntry = { platform: 'youtube_shorts', account_id: accountId, access_token: yt };
    if (ytExpected) ytEntry.expected_platform_id = ytExpected;
    entries.push(ytEntry);
  }
  if (tt) {
    const ttEntry = { platform: 'tiktok', account_id: accountId, access_token: tt };
    if (ttExpected) ttEntry.expected_platform_id = ttExpected;
    entries.push(ttEntry);
  }
  if (ig) {
    const igEntry = { platform: 'instagram_reels', account_id: accountId, access_token: ig };
    if (igAcc) igEntry.platform_account_id = igAcc;
    if (igExpected) igEntry.expected_platform_id = igExpected;
    entries.push(igEntry);
  }
  if (x) {
    const xEntry = { platform: 'x', account_id: accountId, access_token: x };
    if (xExpected) xEntry.expected_platform_id = xExpected;
    entries.push(xEntry);
  }

  if (!entries.length) {
    _setStatusSpan(fb, 'Enter at least one platform token to save.', '#ef4444');
    return;
  }

  try {
    const headers = { 'Content-Type': 'application/json' };
    for (const entry of entries) {
      const res = await fetch('/api/publish/credentials', {
        method: 'POST',
        headers: headers,
        body: JSON.stringify(entry)
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || errData.error || 'Failed to save credentials.');
      }
    }
    _setStatusSpan(fb, `✓ Credentials saved to SecretsStore for ${accountId}!`, '#22c55e', true);
    showToast('Saved to OS Keychain (Windows Credential Manager)!', true);
    loadAccountsCredentials();
    checkCredentialsStatus();
    document.getElementById('input-yt-token').value = '';
    if (document.getElementById('input-yt-expected-id')) document.getElementById('input-yt-expected-id').value = '';
    document.getElementById('input-tt-token').value = '';
    if (document.getElementById('input-tt-expected-id')) document.getElementById('input-tt-expected-id').value = '';
    document.getElementById('input-ig-token').value = '';
    document.getElementById('input-ig-account').value = '';
    if (document.getElementById('input-ig-expected-id')) document.getElementById('input-ig-expected-id').value = '';
    document.getElementById('input-x-token').value = '';
    if (document.getElementById('input-x-expected-id')) document.getElementById('input-x-expected-id').value = '';
  } catch (e) {
    _setStatusSpan(fb, `Error: ${e.message}`, '#ef4444');
  }
}

async function testAccountConnection(platform) {
  const fb = document.getElementById('accounts-feedback');
  const canonPlatform = _canonPlatform(platform);
  const accountId = getActiveAccountId();
  if (fb) fb.textContent = `Testing ${canonPlatform} credential for ${accountId}...`;
  try {
    const headers = { 'Content-Type': 'application/json' };
    const res = await fetch('/api/publish/credentials/test', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ platform: canonPlatform, account_id: accountId })
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      _setStatusSpan(fb, `✓ ${data.message}`, '#22c55e', true);
      showToast(data.message, true);
    } else {
      _setStatusSpan(fb, data.error || 'Connection failed', '#ef4444');
      showToast(data.error || 'Connection failed', false);
    }
  } catch (e) {
    _setStatusSpan(fb, `Error: ${e.message}`, '#ef4444');
  }
}

// ── Assisted Manual Upload (Tier 0) ────────────────────────────────────────
async function executeAssistedUpload(i) {
  if (!videoId) {
    alert('Please run or select a video first.');
    return;
  }
  try {
    showToast('Launching Assisted Upload...', true);
    const headers = { 'Content-Type': 'application/json' };
    // 1. Fetch assist package
    const assistRes = await fetch(`/api/publish/${videoId}/${i}/assist`, {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ platform: 'youtube' })
    });
    if (!assistRes.ok) throw new Error('Assisted upload fetch failed');
    const assistData = await assistRes.json();

    // 2. Copy metadata bundle to clipboard
    if (navigator.clipboard && assistData.metadata && assistData.metadata.bundle_text) {
      await navigator.clipboard.writeText(assistData.metadata.bundle_text);
    }

    // 3. Open local folder and select MP4 in Windows Explorer
    fetch(`/api/publish/${videoId}/${i}/reveal`, { method: 'POST', headers: headers });

    // 4. Mark clip as posted
    fetch(`/api/clips/${videoId}/${i}/mark-posted`, {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({ platform: 'youtube' })
    });

    // 5. Open studio upload url
    if (assistData.upload_url) {
      window.open(assistData.upload_url, '_blank');
    }

    showToast('Opened MP4 in Explorer & Copied tags. Ready to drag & drop into Studio.', true);
  } catch (err) {
    alert('Assisted upload error: ' + err.message);
  }
}

// ── Interactive Manual Crop State & Logic ──────────────────────────────────
window.clipCropState = {};

async function toggleCropEditor(i) {
  const box = document.getElementById(`crop-box-${i}`);
  const overlay = document.getElementById(`crop-overlay-wrap-${i}`);
  if (!box || !overlay) return;

  const isOpening = box.style.display === 'none' || box.style.display === '';
  box.style.display = isOpening ? 'flex' : 'none';
  overlay.style.display = isOpening ? 'block' : 'none';

  if (isOpening) {
    const reframeBox = document.getElementById(`reframe-box-${i}`);
    if (reframeBox) reframeBox.style.display = 'none';
    const bannerBox = document.getElementById(`banner-box-${i}`);
    if (bannerBox) bannerBox.style.display = 'none';

    if (!window.clipCropState[i]) {
      window.clipCropState[i] = {
        x: 0.15,
        y: 0.0,
        w: 0.5625,
        h: 1.0,
        ratio: '9:16_cover',
        fit: 'cover',
        backdrop: { type: 'blur', brightness: -0.06 }
      };
      if (videoId) {
        try {
          const res = await fetch(`/api/clips/${videoId}/${i}/framing`);
          if (res.ok) {
            const fData = await res.json();
            const panel = (fData.framing && fData.framing.panels && fData.framing.panels[0]);
            if (panel && panel.src) {
              window.clipCropState[i].x = panel.src[0];
              window.clipCropState[i].y = panel.src[1];
              window.clipCropState[i].w = panel.src[2];
              window.clipCropState[i].h = panel.src[3];
              window.clipCropState[i].fit = panel.fit || 'cover';
              window.clipCropState[i].backdrop = fData.framing.backdrop || { type: 'blur', brightness: -0.06 };
            }
          }
        } catch (e) {
          console.debug('Failed loading stored framing:', e);
        }
      }
    }
    updateCropBoxDOM(i);
    setupCropDragging(i);
  }
}

function toggleSafeZoneGuides(i) {
  const chk = document.getElementById(`crop-safe-zone-toggle-${i}`);
  const guide = document.getElementById(`safe-zones-guide-${i}`);
  if (guide) guide.style.display = chk && chk.checked ? 'block' : 'none';
}

function setCropRatio(i, mode) {
  const state = window.clipCropState[i] || {};
  state.ratio = mode;
  ['cover', 'contain', '11', '45', 'custom'].forEach(r => {
    const b = document.getElementById(`crop-ratio-${r}-${i}`);
    if (b) b.classList.remove('red');
  });

  if (mode === '9:16_cover') {
    state.fit = 'cover';
    state.w = 0.5625;
    state.h = 1.0;
    state.x = (1.0 - state.w) / 2.0;
    state.y = 0.0;
    const b = document.getElementById(`crop-ratio-cover-${i}`);
    if (b) b.classList.add('red');
  } else if (mode === 'contain') {
    state.fit = 'contain';
    state.w = 1.0;
    state.h = 1.0;
    state.x = 0.0;
    state.y = 0.0;
    const b = document.getElementById(`crop-ratio-contain-${i}`);
    if (b) b.classList.add('red');
  } else if (mode === '1:1') {
    state.fit = 'contain';
    state.w = 0.5625;
    state.h = 0.5625;
    state.x = (1.0 - state.w) / 2.0;
    state.y = (1.0 - state.h) / 2.0;
    const b = document.getElementById(`crop-ratio-11-${i}`);
    if (b) b.classList.add('red');
  } else if (mode === '4:5') {
    state.fit = 'contain';
    state.w = 0.6;
    state.h = 0.75;
    state.x = (1.0 - state.w) / 2.0;
    state.y = (1.0 - state.h) / 2.0;
    const b = document.getElementById(`crop-ratio-45-${i}`);
    if (b) b.classList.add('red');
  } else {
    state.fit = 'cover';
    const b = document.getElementById(`crop-ratio-custom-${i}`);
    if (b) b.classList.add('red');
  }

  window.clipCropState[i] = state;
  updateCropBoxDOM(i);
}

function setCropBackdrop(i, type) {
  const state = window.clipCropState[i] || {};
  ['blur', 'black', 'solid'].forEach(k => {
    const b = document.getElementById(`crop-bg-${k}-${i}`);
    if (b) b.classList.remove('red');
  });

  const colInput = document.getElementById(`crop-bg-color-${i}`);
  if (type === 'blur') {
    state.backdrop = { type: 'blur', brightness: -0.06 };
    document.getElementById(`crop-bg-blur-${i}`)?.classList.add('red');
    if (colInput) colInput.style.display = 'none';
  } else if (type === 'black') {
    state.backdrop = { type: 'solid', color: '#000000' };
    document.getElementById(`crop-bg-black-${i}`)?.classList.add('red');
    if (colInput) colInput.style.display = 'none';
  } else {
    const colVal = colInput ? colInput.value : '#101010';
    state.backdrop = { type: 'solid', color: colVal };
    document.getElementById(`crop-bg-solid-${i}`)?.classList.add('red');
    if (colInput) colInput.style.display = 'inline-block';
  }
  window.clipCropState[i] = state;
}

function updateCropBoxDOM(i) {
  const state = window.clipCropState[i];
  if (!state) return;
  const el = document.getElementById(`crop-box-element-${i}`);
  if (!el) return;

  state.x = Math.max(0.0, Math.min(1.0 - state.w, state.x));
  state.y = Math.max(0.0, Math.min(1.0 - state.h, state.y));
  state.w = Math.max(0.05, Math.min(1.0, state.w));
  state.h = Math.max(0.05, Math.min(1.0, state.h));

  el.style.left = `${(state.x * 100).toFixed(1)}%`;
  el.style.top = `${(state.y * 100).toFixed(1)}%`;
  el.style.width = `${(state.w * 100).toFixed(1)}%`;
  el.style.height = `${(state.h * 100).toFixed(1)}%`;

  const srcW = Math.round(state.w * 1920);
  const srcH = Math.round(state.h * 1080);
  const srcX = Math.round(state.x * 1920);
  const srcY = Math.round(state.y * 1080);
  const upscale = (1080.0 / Math.max(1, srcW)).toFixed(2);

  const readout = document.getElementById(`crop-readout-text-${i}`);
  if (readout) {
    readout.textContent = `Crop: ${srcW}x${srcH} at (${srcX}, ${srcY}) | Scale: ${upscale}x`;
  }

  const badge = document.getElementById(`crop-upscale-badge-${i}`);
  const warningEl = document.getElementById(`crop-warning-text-${i}`);
  if (badge) {
    const scaleVal = parseFloat(upscale);
    if (scaleVal > 2.5) {
      badge.textContent = `${upscale}x (Soft Crop)`;
      badge.style.color = '#ef4444';
      if (warningEl) {
        warningEl.style.display = 'block';
        warningEl.style.color = '#ef4444';
        warningEl.textContent = 'Upscale > 2.5x: Video may appear blurry. Consider a wider crop.';
      }
    } else if (scaleVal > 1.5) {
      badge.textContent = `${upscale}x (Slightly Soft)`;
      badge.style.color = '#eab308';
      if (warningEl) {
        warningEl.style.display = 'block';
        warningEl.style.color = '#eab308';
        warningEl.textContent = 'WARN: Upscale > 1.5x: Slight softness on vertical screens.';
      }
    } else {
      badge.textContent = `${upscale}x (Crisp)`;
      badge.style.color = '#22c55e';
      if (warningEl) warningEl.style.display = 'none';
    }
  }
}

function setupCropDragging(i) {
  const el = document.getElementById(`crop-box-element-${i}`);
  const wrap = document.getElementById(`crop-overlay-wrap-${i}`);
  if (!el || !wrap || el._dragInitialized) return;
  el._dragInitialized = true;

  let isDragging = false;
  let isResizing = false;
  let activeHandle = null;
  let startX = 0, startY = 0;
  let startLeft = 0, startTop = 0, startWidth = 0, startHeight = 0;

  el.addEventListener('mousedown', (e) => {
    if (e.target.classList.contains('crop-handle')) {
      isResizing = true;
      activeHandle = e.target;
    } else {
      isDragging = true;
    }
    startX = e.clientX;
    startY = e.clientY;
    const rect = el.getBoundingClientRect();
    const wrapRect = wrap.getBoundingClientRect();
    startLeft = (rect.left - wrapRect.left) / wrapRect.width;
    startTop = (rect.top - wrapRect.top) / wrapRect.height;
    startWidth = rect.width / wrapRect.width;
    startHeight = rect.height / wrapRect.height;
    e.preventDefault();
  });

  window.addEventListener('mousemove', (e) => {
    if (!isDragging && !isResizing) return;
    const wrapRect = wrap.getBoundingClientRect();
    const dx = (e.clientX - startX) / wrapRect.width;
    const dy = (e.clientY - startY) / wrapRect.height;
    const state = window.clipCropState[i];
    if (!state) return;

    if (isDragging) {
      let nx = startLeft + dx;
      let ny = startTop + dy;
      const centerX = nx + state.w / 2.0;
      if (Math.abs(centerX - 0.5) < 0.03) nx = 0.5 - state.w / 2.0;
      const centerY = ny + state.h / 2.0;
      if (Math.abs(centerY - 0.5) < 0.03) ny = 0.5 - state.h / 2.0;

      state.x = Math.max(0.0, Math.min(1.0 - state.w, nx));
      state.y = Math.max(0.0, Math.min(1.0 - state.h, ny));
    } else if (isResizing) {
      if (activeHandle.classList.contains('se')) {
        state.w = Math.max(0.1, Math.min(1.0 - state.x, startWidth + dx));
        state.h = Math.max(0.1, Math.min(1.0 - state.y, startHeight + dy));
      } else if (activeHandle.classList.contains('sw')) {
        const nw = Math.max(0.1, startWidth - dx);
        state.x = Math.max(0.0, startLeft + (startWidth - nw));
        state.w = nw;
        state.h = Math.max(0.1, Math.min(1.0 - state.y, startHeight + dy));
      } else if (activeHandle.classList.contains('ne')) {
        state.w = Math.max(0.1, Math.min(1.0 - state.x, startWidth + dx));
        const nh = Math.max(0.1, startHeight - dy);
        state.y = Math.max(0.0, startTop + (startHeight - nh));
        state.h = nh;
      } else if (activeHandle.classList.contains('nw')) {
        const nw = Math.max(0.1, startWidth - dx);
        const nh = Math.max(0.1, startHeight - dy);
        state.x = Math.max(0.0, startLeft + (startWidth - nw));
        state.y = Math.max(0.0, startTop + (startHeight - nh));
        state.w = nw;
        state.h = nh;
      }
    }
    updateCropBoxDOM(i);
  });

  window.addEventListener('mouseup', () => {
    isDragging = false;
    isResizing = false;
    activeHandle = null;
  });
}

async function applyCropFraming(i) {
  const btn = document.getElementById(`apply-crop-btn-${i}`);
  const state = window.clipCropState[i] || {
    x: 0.15, y: 0.0, w: 0.5625, h: 1.0, fit: 'cover',
    backdrop: { type: 'blur', brightness: -0.06 }
  };
  const applyAll = document.getElementById(`crop-apply-all-${i}`)?.checked || false;

  btn.disabled = true;
  btn.textContent = 'Cropping...';
  try {
    const payload = {
      canvas: [1080, 1920],
      backdrop: state.backdrop || { type: 'blur', brightness: -0.06 },
      panels: [{
        src: [state.x, state.y, state.w, state.h],
        dst: [0.0, 0.0, 1.0, 1.0],
        fit: state.fit || 'cover',
        focus: [0.5, 0.5]
      }],
      rerender: true,
      apply_to_all: applyAll
    };
    const headers = { 'Content-Type': 'application/json' };
    const res = await fetch(`/api/clips/${videoId}/${i}/framing`, {
      method: 'POST',
      headers: headers,
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      btn.textContent = 'Done';
      showToast(`Clip ${i+1} cropped and re-rendered successfully!`, true);
      const card = document.getElementById(`card-${i}`);
      if (card) {
        const v = card.querySelector('video');
        if (v) {
          v.src = `/api/clip/${videoId}/${i}?t=${Date.now()}`;
          v.load();
        }
      }
    } else {
      throw new Error(data.detail || 'Failed to crop clip');
    }
  } catch (err) {
    alert('Crop error: ' + err.message);
  } finally {
    setTimeout(() => {
      btn.disabled = false;
      btn.textContent = 'Re-Render Crop';
    }, 2500);
  }
}

function resetCrop(i) {
  setCropRatio(i, 'contain');
  showToast('Reset to Full Frame contain.', true);
}

// ── Movable Banner State & Logic ───────────────────────────────────────────
window.clipBannerState = {};

async function toggleBannerEditor(i) {
  const box = document.getElementById(`banner-box-${i}`);
  const wrapper = document.getElementById(`banner-movable-wrapper-${i}`);
  if (!box || !wrapper) return;

  const isOpening = box.style.display === 'none' || box.style.display === '';
  box.style.display = isOpening ? 'flex' : 'none';
  wrapper.style.display = isOpening ? 'block' : 'none';

  if (isOpening) {
    const cropBox = document.getElementById(`crop-box-${i}`);
    if (cropBox) cropBox.style.display = 'none';
    const cropOverlay = document.getElementById(`crop-overlay-wrap-${i}`);
    if (cropOverlay) cropOverlay.style.display = 'none';

    if (!window.clipBannerState[i]) {
      const card = document.getElementById(`card-${i}`);
      const hookTxt = card?.querySelector('.clip-hook')?.textContent || 'WATCH TILL THE END';
      window.clipBannerState[i] = {
        text: hookTxt,
        style: 'viral_pill',
        size: 56,
        timing: 'first',
        rect: [0.1, 0.12, 0.8, 0.08]
      };
      const textInput = document.getElementById(`banner-text-${i}`);
      if (textInput) textInput.value = hookTxt;
    }
    const state = window.clipBannerState[i];
    if (state && state.rect) {
      wrapper.style.left = `${(state.rect[0] * 100).toFixed(1)}%`;
      wrapper.style.top = `${(state.rect[1] * 100).toFixed(1)}%`;
      wrapper.style.width = `${(state.rect[2] * 100).toFixed(1)}%`;
    }
    setupBannerDragging(i);
    fetchBannerPreview(i);
  }
}

function setBannerStyle(i, styleName) {
  const state = window.clipBannerState[i] || {};
  state.style = styleName;
  ['pill', 'yellow', 'glow', 'clean'].forEach(k => {
    document.getElementById(`banner-style-${k}-${i}`)?.classList.remove('red');
  });
  if (styleName === 'viral_pill') document.getElementById(`banner-style-pill-${i}`)?.classList.add('red');
  if (styleName === 'yellow_highlight') document.getElementById(`banner-style-yellow-${i}`)?.classList.add('red');
  if (styleName === 'cyber_glow') document.getElementById(`banner-style-glow-${i}`)?.classList.add('red');
  if (styleName === 'minimal_clean') document.getElementById(`banner-style-clean-${i}`)?.classList.add('red');
  window.clipBannerState[i] = state;
  fetchBannerPreview(i);
}

function onBannerTextInput(i) {
  const state = window.clipBannerState[i] || {};
  const textInput = document.getElementById(`banner-text-${i}`);
  const timingSelect = document.getElementById(`banner-timing-${i}`);
  if (textInput) state.text = textInput.value;
  if (timingSelect) state.timing = timingSelect.value;
  window.clipBannerState[i] = state;

  clearTimeout(window._bannerDebounce);
  window._bannerDebounce = setTimeout(() => { fetchBannerPreview(i); }, 200);
}

function onBannerSizeInput(i, val) {
  const state = window.clipBannerState[i] || {};
  state.size = parseInt(val, 10);
  const valEl = document.getElementById(`banner-size-val-${i}`);
  if (valEl) valEl.textContent = `${val}px`;
  window.clipBannerState[i] = state;

  clearTimeout(window._bannerDebounce);
  window._bannerDebounce = setTimeout(() => { fetchBannerPreview(i); }, 200);
}

async function fetchBannerPreview(i) {
  const state = window.clipBannerState[i];
  const img = document.getElementById(`banner-preview-img-${i}`);
  if (!state || !state.text.trim()) {
    if (img) {
      img.removeAttribute('src');
      img.style.display = 'none';
    }
    return;
  }

  const payload = {
    text: state.text.slice(0, 120),
    rect: state.rect || [0.1, 0.12, 0.8, 0.08],
    font: { family: 'Montserrat-ExtraBold', size_px: state.size || 56 },
    style: state.style || 'viral_pill',
    timing: { mode: state.timing || 'first', seconds: 5 }
  };

  try {
    const headers = { 'Content-Type': 'application/json' };
    const res = await fetch('/api/overlays/preview', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      const uri = data.preview_data_uri || data.data_url;
      if (img && uri) {
        img.src = uri;
      }
    } else {
      if (img) img.style.display = 'none';
    }
  } catch (e) {
    console.debug('Failed loading banner preview:', e);
    if (img) img.style.display = 'none';
  }
}

function setupBannerDragging(i) {
  const wrapper = document.getElementById(`banner-movable-wrapper-${i}`);
  const resizeHandle = document.getElementById(`banner-resize-handle-${i}`);
  const card = document.getElementById(`card-${i}`);
  const thumb = card?.querySelector('.clip-thumb');
  if (!wrapper || !thumb || wrapper._dragInitialized) return;
  wrapper._dragInitialized = true;

  let isDragging = false;
  let isResizing = false;
  let startX = 0, startY = 0;
  let startLeft = 0, startTop = 0, startWidth = 0;

  wrapper.addEventListener('mousedown', (e) => {
    if (e.target === resizeHandle) {
      isResizing = true;
    } else {
      isDragging = true;
    }
    startX = e.clientX;
    startY = e.clientY;
    const rect = wrapper.getBoundingClientRect();
    const thumbRect = thumb.getBoundingClientRect();
    startLeft = (rect.left - thumbRect.left) / thumbRect.width;
    startTop = (rect.top - thumbRect.top) / thumbRect.height;
    startWidth = rect.width / thumbRect.width;
    e.preventDefault();
  });

  window.addEventListener('mousemove', (e) => {
    if (!isDragging && !isResizing) return;
    const thumbRect = thumb.getBoundingClientRect();
    const dx = (e.clientX - startX) / thumbRect.width;
    const dy = (e.clientY - startY) / thumbRect.height;
    const state = window.clipBannerState[i];
    if (!state) return;

    if (isDragging) {
      let nx = Math.max(0.02, Math.min(0.98 - (state.rect[2] || 0.8), startLeft + dx));
      let ny = Math.max(0.02, Math.min(0.9, startTop + dy));
      wrapper.style.left = `${(nx * 100).toFixed(1)}%`;
      wrapper.style.top = `${(ny * 100).toFixed(1)}%`;
      state.rect[0] = nx;
      state.rect[1] = ny;

      const warnEl = document.getElementById(`banner-warning-${i}`);
      if (warnEl) {
        if (ny < 0.115 || ny > 0.75) {
          warnEl.style.display = 'block';
          warnEl.textContent = 'WARN: In platform safe zone (top 220px or bottom 480px: profile / captions may overlap banner).';
        } else {
          warnEl.style.display = 'none';
        }
      }
    } else if (isResizing) {
      let nw = Math.max(0.3, Math.min(0.96, startWidth + dx));
      wrapper.style.width = `${(nw * 100).toFixed(1)}%`;
      state.rect[2] = nw;
    }
  });

  window.addEventListener('mouseup', () => {
    if (isDragging || isResizing) {
      isDragging = false;
      isResizing = false;
      fetchBannerPreview(i);
    }
  });
}

async function applyBannerOverlay(i) {
  const btn = document.getElementById(`save-banner-btn-${i}`);
  const state = window.clipBannerState[i];
  if (!state) return;

  btn.disabled = true;
  btn.textContent = 'Burning...';
  try {
    let panels = [{
      src: [0.0, 0.0, 1.0, 1.0],
      dst: [0.0, 0.0, 1.0, 1.0],
      fit: 'contain'
    }];
    try {
      const fRes = await fetch(`/api/clips/${videoId}/${i}/framing`);
      if (fRes.ok) {
        const fData = await fRes.json();
        if (fData.ok && fData.framing && fData.framing.panels && fData.framing.panels.length > 0) {
          panels = fData.framing.panels;
        }
      }
    } catch (_) {}

    const payload = {
      canvas: [1080, 1920],
      backdrop: { type: 'blur', brightness: -0.06 },
      panels: panels,
      overlays: [{
        id: `banner_${i}`,
        type: 'banner',
        text: state.text.slice(0, 120),
        rect: state.rect || [0.1, 0.12, 0.8, 0.08],
        font: { family: 'Montserrat-ExtraBold', size_px: state.size || 56 },
        style: state.style || 'viral_pill',
        timing: { mode: state.timing || 'first', seconds: 5 }
      }],
      rerender: true
    };
    const headers = { 'Content-Type': 'application/json' };
    const res = await fetch(`/api/clips/${videoId}/${i}/framing`, {
      method: 'POST',
      headers: headers,
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      showToast('Banner burned and re-rendered into clip!', true);
      const card = document.getElementById(`card-${i}`);
      if (card) {
        const v = card.querySelector('video');
        if (v) {
          v.src = `/api/clip/${videoId}/${i}?t=${Date.now()}`;
          v.load();
        }
      }
    } else {
      throw new Error(data.detail || 'Banner burning failed');
    }
  } catch (err) {
    alert('Banner error: ' + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Burn Banner';
  }
}

// ── Ask Your Stream Client ────────────────────────────────────────────────
let currentAskHits = [];
let currentAskIndex = -1;

window.addEventListener('keydown', (e) => {
  const isTyping = document.activeElement && ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName);
  if (e.key === '/' && !isTyping) {
    e.preventDefault();
    const input = document.getElementById('ask-search-input');
    if (input) {
      input.focus();
      input.select();
    }
  } else if ((e.key === 'n' || e.key === 'N') && currentAskHits.length > 0 && !isTyping) {
    e.preventDefault();
    if (e.shiftKey || e.key === 'N') {
      currentAskIndex = (currentAskIndex - 1 + currentAskHits.length) % currentAskHits.length;
    } else {
      currentAskIndex = (currentAskIndex + 1) % currentAskHits.length;
    }
    selectAskHit(currentAskIndex);
  } else if (!isTyping) {
    // ── Timeline Hotkeys (Module B) ──
    if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
      e.preventDefault();
      if (e.shiftKey) redoTimeline(lastFocusedClipIdx);
      else undoTimeline(lastFocusedClipIdx);
    } else if ((e.ctrlKey || e.metaKey) && (e.key === 'y' || e.key === 'Y')) {
      e.preventDefault();
      redoTimeline(lastFocusedClipIdx);
    } else if (e.key === 's' || e.key === 'S') {
      e.preventDefault();
      splitCurrentPlayhead(lastFocusedClipIdx);
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault();
      deleteActiveSegment(lastFocusedClipIdx);
    } else if (e.key === 'i' || e.key === 'I') {
      e.preventDefault();
      setPlayheadIn(lastFocusedClipIdx);
    } else if (e.key === 'o' || e.key === 'O') {
      e.preventDefault();
      setPlayheadOut(lastFocusedClipIdx);
    }
  }
});

async function executeAskStream() {
  const queryInput = document.getElementById('ask-search-input');
  const q = (queryInput ? queryInput.value : '').trim();
  if (!q) return;

  const modeAll = (document.getElementById('ask-mode-all') || {}).checked;
  const audioBoost = (document.getElementById('ask-audio-boost') || {}).checked;
  const btn = document.getElementById('ask-search-btn');
  const drawer = document.getElementById('ask-results-drawer');

  let vid = (window.currentVideoId || '').trim();
  if (!vid) {
    const urlVal = (document.getElementById('source-url') || {}).value || '';
    const match = urlVal.match(/(?:v=|\/shorts\/|\/live\/|youtu\.be\/)([A-Za-z0-9_-]{11})/);
    if (match) vid = match[1];
  }

  if (!vid) {
    showToast('Please enter or process a YouTube video first to search its stream.', false);
    return;
  }

  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Searching...';
  }

  try {
    const mode = modeAll ? 'all' : 'find';
    const audioIntent = audioBoost ? 'loud' : 'none';
    const res = await fetch(`/api/ask?video_id=${vid}&q=${encodeURIComponent(q)}&mode=${mode}&audio_intent=${audioIntent}&top=5`);
    const data = await res.json();

    if (!res.ok || !data.ok) {
      throw new Error(data.error || 'Search failed');
    }

    currentAskHits = data.hits || [];
    currentAskIndex = -1;

    drawer.style.display = 'flex';
    drawer.replaceChildren();

    if (currentAskHits.length === 0) {
      const emptyMsg = document.createElement('div');
      emptyMsg.style.cssText = 'font-size:11px;color:var(--ink-secondary);padding:8px;text-align:center;';
      emptyMsg.textContent = 'No direct matches found. Try rephrasing or broaden terms.';
      drawer.replaceChildren(emptyMsg);
      return;
    }

    renderCoverageTrack(data.coverage);

    currentAskHits.forEach((h, idx) => {
      const card = document.createElement('div');
      card.className = 'ask-hit-card';
      card.id = `ask-hit-${idx}`;
      card.style.cssText = 'background:var(--bg-canvas);border:1px solid var(--border-hairline);border-radius:var(--radius-sharp);padding:8px 10px;cursor:pointer;display:flex;flex-direction:column;gap:5px;';
      card.onclick = () => selectAskHit(idx);

      const confColor = h.confidence === 'high' ? '#15803d' : (h.confidence === 'medium' ? '#b45309' : '#6E6C66');
      const hdr = document.createElement('div');
      hdr.style.cssText = 'display:flex;justify-content:space-between;align-items:center;';
      const leftGrp = document.createElement('div');
      leftGrp.style.cssText = 'display:flex;align-items:center;gap:6px;';
      const tSpan = document.createElement('span');
      tSpan.style.cssText = 'font-family:var(--font-mono);font-size:11px;font-weight:800;color:var(--accent-vermilion);';
      tSpan.textContent = `${h.start_s.toFixed(1)}s – ${h.end_s.toFixed(1)}s`;
      const cSpan = document.createElement('span');
      cSpan.style.cssText = `font-family:var(--font-mono);font-size:8px;font-weight:700;color:#fff;background:${confColor};padding:1px 5px;border-radius:var(--radius-sharp);`;
      cSpan.textContent = String(h.confidence || '').toUpperCase();
      leftGrp.append(tSpan, cSpan);

      const evGrp = document.createElement('div');
      evGrp.style.cssText = 'display:flex;gap:4px;';
      (h.evidence || []).forEach(ev => {
        const b = document.createElement('span');
        b.style.cssText = 'font-family:var(--font-mono);font-size:8px;font-weight:700;padding:1px 5px;border-radius:var(--radius-sharp);background:var(--surface-putty);color:var(--ink-secondary);border:1px solid var(--border-hairline);text-transform:uppercase;';
        b.textContent = String(ev);
        evGrp.appendChild(b);
      });
      hdr.append(leftGrp, evGrp);

      const snipDiv = document.createElement('div');
      snipDiv.style.cssText = 'font-size:11px;color:var(--ink-primary);line-height:1.35;';
      snipDiv.textContent = `"${h.snippet || ''}"`;

      const actRow = document.createElement('div');
      actRow.style.cssText = 'display:flex;justify-content:flex-end;gap:6px;margin-top:2px;';
      const edBtn = document.createElement('button');
      edBtn.className = 'btn-sm';
      edBtn.style.cssText = 'font-size:9px;padding:2px 8px;';
      edBtn.textContent = 'Open in Editor';
      edBtn.addEventListener('click', (e) => { e.stopPropagation(); loadHitIntoEditor(h.start_s, h.end_s); });
      const clipBtn = document.createElement('button');
      clipBtn.className = 'btn-sm vermilion';
      clipBtn.style.cssText = 'font-size:9px;padding:2px 8px;';
      clipBtn.textContent = 'Clip It';
      clipBtn.addEventListener('click', (e) => { e.stopPropagation(); generateClipFromHit(h.start_s, h.end_s); });
      actRow.append(edBtn, clipBtn);

      card.replaceChildren(hdr, snipDiv, actRow);
      drawer.appendChild(card);
    });

  } catch (err) {
    showToast('Ask Your Stream error: ' + err.message, false);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Search';
    }
  }
}

function selectAskHit(idx) {
  if (idx < 0 || idx >= currentAskHits.length) return;
  currentAskIndex = idx;
  const hit = currentAskHits[idx];

  document.querySelectorAll('.ask-hit-card').forEach((c, i) => {
    c.style.borderColor = (i === idx) ? 'var(--accent-vermilion)' : 'var(--border-hairline)';
    c.style.background = (i === idx) ? 'var(--accent-vermilion-subtle)' : 'var(--bg-canvas)';
  });

  loadHitIntoEditor(hit.start_s, hit.end_s);
}

function loadHitIntoEditor(start_s, end_s) {
  const sInput = document.getElementById('trim-start-0');
  const eInput = document.getElementById('trim-end-0');
  const box = document.getElementById('trim-box-0');
  if (sInput && eInput) {
    sInput.value = start_s.toFixed(1);
    eInput.value = end_s.toFixed(1);
    if (box) box.style.display = 'flex';
    showToast(`Loaded moment (${start_s.toFixed(1)}s – ${end_s.toFixed(1)}s) into Trim Handles`, true);
  }
}

function generateClipFromHit(start_s, end_s) {
  loadHitIntoEditor(start_s, end_s);
  const btn = document.getElementById('apply-trim-btn-0');
  if (btn) btn.click();
}

function renderCoverageTrack(coverage) {
  const track = document.getElementById('ask-coverage-track');
  const wrapper = document.getElementById('ask-coverage-wrapper');
  if (!track || !coverage || coverage.length === 0) return;

  wrapper.style.display = 'flex';
  track.replaceChildren();

  const maxTime = coverage.reduce((max, intv) => Math.max(max, intv[1]), 1.0);
  coverage.forEach(intv => {
    const leftPct = (intv[0] / maxTime) * 100;
    const widthPct = ((intv[1] - intv[0]) / maxTime) * 100;
    const bar = document.createElement('div');
    bar.style.cssText = `position:absolute;left:${leftPct}%;width:${Math.max(1, widthPct)}%;height:100%;background:var(--accent-vermilion);border-radius:1px;`;
    track.appendChild(bar);
  });
}

// ── Trend Scout Client (Module C) ──────────────────────────────────────────
let scoutActiveTab = 'top';

function switchScoutTab(tab) {
  scoutActiveTab = tab;
  const topBtn = document.getElementById('scout-tab-top');
  const risingBtn = document.getElementById('scout-tab-rising');
  if (topBtn && risingBtn) {
    if (tab === 'top') {
      topBtn.style.background = 'var(--ink-primary)';
      topBtn.style.color = '#fff';
      topBtn.style.borderColor = 'var(--ink-primary)';
      risingBtn.style.background = 'transparent';
      risingBtn.style.color = 'var(--ink-secondary)';
      risingBtn.style.borderColor = 'var(--border-hairline)';
    } else {
      topBtn.style.background = 'transparent';
      topBtn.style.color = 'var(--ink-secondary)';
      topBtn.style.borderColor = 'var(--border-hairline)';
      risingBtn.style.background = 'var(--ink-primary)';
      risingBtn.style.color = '#fff';
      risingBtn.style.borderColor = 'var(--ink-primary)';
    }
  }
  executeRunScout();
}

async function executeRunScout() {
  const btn = document.getElementById('run-scout-btn');
  const drawer = document.getElementById('scout-results-drawer');
  if (!drawer) return;

  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Scanning...';
  }

  try {
    const res = await fetch(`/api/scout/trends?platform=all&tab=${scoutActiveTab}&limit=12`);
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.detail || 'Failed to scan trends');

    drawer.style.display = 'flex';
    drawer.replaceChildren();

    const items = data.items || [];
    if (items.length === 0) {
      const emptyTrends = document.createElement('div');
      emptyTrends.style.cssText = 'font-size:11px;color:var(--ink-secondary);padding:8px;text-align:center;';
      emptyTrends.textContent = 'No active trends found matching criteria.';
      drawer.replaceChildren(emptyTrends);
      return;
    }

    items.forEach(it => {
      const card = document.createElement('div');
      card.style.cssText = 'background:var(--bg-canvas);border:1px solid var(--border-hairline);border-radius:var(--radius-sharp);padding:8px 10px;display:flex;flex-direction:column;gap:5px;';

      const growthText = `+${Math.round((it.growth_ratio - 1.0) * 100)}%`;
      const importUrl = it.vod_url || it.top_clip_url || '';

      const topRow = document.createElement('div');
      topRow.style.cssText = 'display:flex;justify-content:space-between;align-items:center;';
      const metaLeft = document.createElement('div');
      metaLeft.style.cssText = 'display:flex;align-items:center;gap:6px;';
      const pBadge = document.createElement('span');
      pBadge.style.cssText = `font-family:var(--font-mono);font-size:8px;font-weight:800;color:#fff;background:${it.platform === 'twitch' ? '#9146FF' : '#FF0000'};padding:1px 5px;border-radius:var(--radius-sharp);`;
      pBadge.textContent = it.platform === 'twitch' ? 'TWITCH' : 'YOUTUBE';
      const chSpan = document.createElement('span');
      chSpan.style.cssText = 'font-size:11px;font-weight:800;color:var(--ink-primary);';
      chSpan.textContent = String(it.channel_name || '');
      const vwSpan = document.createElement('span');
      vwSpan.style.cssText = 'font-family:var(--font-mono);font-size:9px;color:var(--ink-secondary);';
      vwSpan.textContent = `${Number(it.current_viewers || 0).toLocaleString()} viewers`;
      const grSpan = document.createElement('span');
      grSpan.style.cssText = 'font-family:var(--font-mono);font-size:9px;font-weight:700;color:#15803d;';
      grSpan.textContent = growthText;
      metaLeft.append(pBadge, chSpan, vwSpan, grSpan);

      const permWrap = document.createElement('div');
      permWrap.style.cssText = 'display:flex;gap:4px;';
      const permBadge = document.createElement('span');
      permBadge.style.cssText = it.is_allowlisted
        ? 'font-family:var(--font-mono);font-size:8px;font-weight:800;color:#15803d;background:rgba(21,128,61,0.1);border:1px solid rgba(21,128,61,0.25);padding:1px 5px;border-radius:var(--radius-sharp);'
        : 'font-family:var(--font-mono);font-size:8px;font-weight:800;color:#b45309;background:rgba(180,83,9,0.1);border:1px solid rgba(180,83,9,0.25);padding:1px 5px;border-radius:var(--radius-sharp);';
      permBadge.textContent = it.is_allowlisted ? 'ALLOWLISTED' : 'NEEDS PERMISSION';
      permWrap.appendChild(permBadge);
      topRow.append(metaLeft, permWrap);

      const titleDiv = document.createElement('div');
      titleDiv.style.cssText = 'font-size:11px;font-weight:600;color:var(--ink-primary);';
      titleDiv.textContent = String(it.stream_title || '');

      const infoRow = document.createElement('div');
      infoRow.style.cssText = 'font-size:10px;color:var(--ink-secondary);display:flex;justify-content:space-between;align-items:center;';
      const catSpan = document.createElement('span');
      const catStrong = document.createElement('strong');
      catStrong.style.color = 'var(--ink-primary)';
      catStrong.textContent = String(it.ai_category || '');
      catSpan.append(document.createTextNode('Category: '), catStrong, document.createTextNode(` — ${it.why_trending || ''}`));
      const velSpan = document.createElement('span');
      velSpan.style.cssText = 'font-family:var(--font-mono);font-size:9px;';
      velSpan.textContent = `Velocity: ${Number(it.velocity_score || 0).toFixed(1)}`;
      infoRow.append(catSpan, velSpan);

      const btnRow = document.createElement('div');
      btnRow.style.cssText = 'display:flex;justify-content:flex-end;gap:6px;margin-top:2px;';
      if (it.platform === 'twitch') {
        const hmBtn = document.createElement('button');
        hmBtn.className = 'btn-sm';
        hmBtn.style.cssText = 'font-size:9px;padding:2px 8px;';
        hmBtn.textContent = 'Heatmap';
        hmBtn.addEventListener('click', () => viewTwitchHeatmap(it.channel_id, it.channel_name));
        btnRow.appendChild(hmBtn);
      }
      if (!it.is_allowlisted) {
        const outBtn = document.createElement('button');
        outBtn.className = 'btn-sm';
        outBtn.style.cssText = 'font-size:9px;padding:2px 8px;color:#b45309;border-color:#d97706;';
        outBtn.textContent = 'Copy Outreach';
        outBtn.addEventListener('click', () => copyOutreachMessage(it.channel_name, it.stream_title));
        btnRow.appendChild(outBtn);
      }
      if (importUrl) {
        const impBtn = document.createElement('button');
        impBtn.className = 'btn-sm vermilion';
        impBtn.style.cssText = 'font-size:9px;padding:2px 8px;';
        impBtn.textContent = 'Import Stream';
        impBtn.addEventListener('click', () => importStreamToStudio(importUrl, it.stream_title));
        btnRow.appendChild(impBtn);
      }

      card.replaceChildren(topRow, titleDiv, infoRow, btnRow);
      drawer.appendChild(card);
    });

  } catch (err) {
    showToast('Trend Scout scan error: ' + err.message, false);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Run Scout';
    }
  }
}

async function copyOutreachMessage(chanName, title) {
  try {
    const res = await fetch(`/api/scout/outreach_template?channel=${encodeURIComponent(chanName)}&title=${encodeURIComponent(title)}`);
    const data = await res.json();
    if (res.ok && data.ok) {
      await navigator.clipboard.writeText(data.message);
      showToast(`Copied creator outreach message for ${chanName} to clipboard!`, true);
    }
  } catch (e) {
    showToast('Failed to copy outreach template: ' + e, false);
  }
}

async function viewTwitchHeatmap(broadcasterId, chanName) {
  try {
    const res = await fetch(`/api/scout/heatmap?broadcaster_id=${broadcasterId}`);
    const data = await res.json();
    if (res.ok && data.ok && data.peaks.length > 0) {
      const topPeak = data.peaks[0];
      showToast(`Twitch Chat Heatmap for ${chanName}: Top peak at ${topPeak.center_s}s (Density ${topPeak.density})`, true);
      loadHitIntoEditor(topPeak.suggested_start_s, topPeak.suggested_end_s);
    } else {
      showToast(`No dense clip clusters found for ${chanName}`, false);
    }
  } catch (e) {
    showToast('Failed to fetch Twitch heatmap: ' + e, false);
  }
}

function importStreamToStudio(url, title) {
  const urlInput = document.getElementById('source-url');
  if (urlInput) {
    urlInput.value = url;
    showToast(`Imported ${title} into studio URL input!`, true);
  }
}

// ── Initialize Default 3 Cards on Load ─────────────────────────────────────
createClipCards(3);


// ── Phase 4: Biometric Consent & Emergency Lockdown ───────────────────────
async function submitBiometricConsent(granted) {
  const res = await fetch('/api/consent/biometric', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ granted: Boolean(granted), details: 'ui_consent_dialog' }),
  });
  const dlg = document.getElementById('biometric-consent-modal');
  if (dlg && typeof dlg.close === 'function') dlg.close();
  if (res.ok) {
    alert(granted ? 'Biometric processing consent granted.' : 'Biometric processing consent revoked.');
  }
}

function openBiometricConsentDialog() {
  const dlg = document.getElementById('biometric-consent-modal');
  if (dlg && typeof dlg.showModal === 'function') dlg.showModal();
}

function closeBiometricConsentDialog() {
  const dlg = document.getElementById('biometric-consent-modal');
  if (dlg && typeof dlg.close === 'function') dlg.close();
}

function grantBiometricConsent() {
  return submitBiometricConsent(true);
}

function revokeBiometricConsent() {
  return submitBiometricConsent(false);
}

async function triggerEmergencyLockdown() {
  if (!window.confirm('Trigger Emergency Lockdown? This pauses publishing, rotates sessions, and revokes active tokens.')) {
    return;
  }
  const res = await fetch('/api/admin/panic', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
  if (res.ok) {
    alert('Emergency Lockdown activated. Publish queue paused and sessions rotated.');
  }
}

// ── DOM Event Wiring & Session Bootstrap ─────────────────────────────────
function _wireUiActions() {
  const actions = {
    scrollTop: () => window.scrollTo({ top: 0, behavior: 'smooth' }),
    openAccountsModal,
    openSchedulesModal,
    openSetupModal,
    toggleManualClipForm,
    runManualClip,
    executeAskStream,
    switchScoutTab,
    executeRunScout,
    startPipeline,
    cancelPipeline,
    clearWorkspace,
    closeSetupModal,
    selectMode,
    runGuidedSetup,
    runSmokeVerification,
    exportDiagnosticReport,
    closeSchedulesModal,
    refreshSchedulesList,
    clearCompletedSchedules,
    closeAccountsModal,
    toggleTokenGuide,
    selectGuideTab,
    testAccountConnection,
    saveAccountsCredentials,
    openBiometricConsentDialog,
    closeBiometricConsentDialog,
    grantBiometricConsent,
    revokeBiometricConsent,
    triggerEmergencyLockdown,
  };
  document.querySelectorAll('[data-action]').forEach(el => {
    const fn = actions[el.dataset.action];
    if (fn) {
      el.addEventListener('click', () => (
        el.dataset.arg !== undefined ? fn(el.dataset.arg) : fn()
      ));
    }
  });
  document.querySelectorAll('[data-change="onPresetChange"]').forEach(el => {
    el.addEventListener('change', () => onPresetChange());
  });
  const acctInput = document.getElementById('accounts-account-id');
  if (acctInput) {
    acctInput.addEventListener('change', () => {
      setActiveAccountId(acctInput.value);
      loadAccountsCredentials();
      checkCredentialsStatus();
    });
  }
  document.querySelectorAll('[data-enter-action="executeAskStream"]').forEach(el => {
    el.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') executeAskStream();
    });
  });
}

bootstrapSessionFromHash();
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', _wireUiActions);
} else {
  _wireUiActions();
}
