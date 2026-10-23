// Shorts Studio Pro - Telegram Mini App Logic
let tg = window.Telegram?.WebApp;
let currentVideoFormat = 'short';
let currentSourceMode = 'upload';
let selectedFile = null;
let currentJobId = null;
let selectedPresetKey = 'gist';
let presetsData = {};
let selectedColorGrade = 'capcut_viral';
let selectedFraming = 'blur';
let selectedAudioMode = 'outro_hook';
let selectedWatermarkStyle = 'cover';
let colorGradesData = {};
let selectedWatermarkPos = 'top';

// Initialize Telegram WebApp
async function apiFetch(url, options = {}) {
  options.headers = {
    'ngrok-skip-browser-warning': 'true',
    ...(options.headers || {})
  };
  return fetch(url, options);
}

document.addEventListener('DOMContentLoaded', async () => {
  if (tg) {
    tg.ready();
    tg.expand();
    const user = tg.initDataUnsafe?.user;
    if (user) {
      document.getElementById('user-name').textContent = user.first_name || 'Creator';
      if (user.photo_url) {
        document.getElementById('user-avatar').innerHTML = `<img src="${user.photo_url}" style="width:100%;height:100%;border-radius:50%">`;
      }
    }
  }

  setupEventListeners();
  await loadPresets();
  await loadColorGrades();
});

// Setup File Drag & Drop and Controls
function setupEventListeners() {
  const dropzone = document.getElementById('dropzone');
  const fileInput = document.getElementById('file-input');
  const previewPlayer = document.getElementById('preview-player');

  dropzone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropzone.classList.add('dragover');
  });

  dropzone.addEventListener('dragleave', () => {
    dropzone.classList.remove('dragover');
  });

  dropzone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropzone.classList.remove('dragover');
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      handleSelectedVideo(e.dataTransfer.files[0]);
    }
  });

  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) {
      handleSelectedVideo(e.target.files[0]);
    }
  });

  // Slider & Time Input Synchronization
  const sStart = document.getElementById('trim-slider-start');
  const sEnd = document.getElementById('trim-slider-end');
  const nStart = document.getElementById('trim-start');
  const nEnd = document.getElementById('trim-end');

  sStart.addEventListener('input', () => {
    let val = parseFloat(sStart.value);
    let endVal = parseFloat(sEnd.value);
    if (val >= endVal) val = Math.max(0, endVal - 5);
    sStart.value = val;
    nStart.value = Math.round(val);
    previewPlayer.currentTime = val;
    updateDurationBadge();
  });

  sEnd.addEventListener('input', () => {
    let val = parseFloat(sEnd.value);
    let startVal = parseFloat(sStart.value);
    if (val <= startVal) val = startVal + 5;
    sEnd.value = val;
    nEnd.value = Math.round(val);
    previewPlayer.currentTime = val;
    updateDurationBadge();
  });

  nStart.addEventListener('change', () => {
    let val = parseFloat(nStart.value) || 0;
    sStart.value = val;
    updateDurationBadge();
  });

  nEnd.addEventListener('change', () => {
    let val = parseFloat(nEnd.value) || 30;
    sEnd.value = val;
    updateDurationBadge();
  });
}

function switchSourceTab(mode) {
  currentSourceMode = mode;
  document.getElementById('tab-upload').classList.toggle('active', mode === 'upload');
  document.getElementById('tab-link').classList.toggle('active', mode === 'link');
  const tabMon = document.getElementById('tab-monitor');
  if (tabMon) tabMon.classList.toggle('active', mode === 'monitor');

  document.getElementById('panel-upload').classList.toggle('active', mode === 'upload');
  document.getElementById('panel-link').classList.toggle('active', mode === 'link');
  const panelMon = document.getElementById('panel-monitor');
  if (panelMon) {
    panelMon.classList.toggle('active', mode === 'monitor');
    if (mode === 'monitor') {
      loadMonitorData();
    }
  }
}

async function loadMonitorData() {
  try {
    const sRes = await apiFetch('/api/monitor/settings');
    if (sRes.ok) {
      const settings = await sRes.json();
      const mode = settings.global_mode || 'approval';
      selectMonitorMode(mode, false);
      const privSelect = document.getElementById('monitor-privacy-select');
      if (privSelect) privSelect.value = settings.youtube_privacy || 'private';
    }

    const srcRes = await apiFetch('/api/monitor/sources');
    if (srcRes.ok) {
      const sources = await srcRes.json();
      renderMonitorSources(sources);
    }

    const pRes = await apiFetch('/api/monitor/pending');
    if (pRes.ok) {
      const pending = await pRes.json();
      renderPendingQueue(pending);
    }
  } catch (err) {
    console.error('Error loading monitor data:', err);
  }
}

function selectMonitorMode(mode, save = true) {
  const isAppr = mode === 'approval';
  const optAppr = document.getElementById('opt-mode-approval');
  const optAuto = document.getElementById('opt-mode-autopilot');
  const tag = document.getElementById('active-mode-tag');

  if (optAppr && optAuto) {
    optAppr.style.border = isAppr ? '2px solid var(--accent-primary)' : '1px solid var(--border-subtle)';
    optAppr.style.background = isAppr ? 'rgba(99,102,241,0.12)' : 'var(--bg-card)';

    optAuto.style.border = !isAppr ? '2px solid var(--accent-cyan)' : '1px solid var(--border-subtle)';
    optAuto.style.background = !isAppr ? 'rgba(6,182,212,0.12)' : 'var(--bg-card)';
  }

  if (tag) {
    tag.textContent = isAppr ? 'Mode A: Approval' : 'Mode B: Auto-Pilot';
    tag.style.color = isAppr ? '#818cf8' : '#22d3ee';
    tag.style.background = isAppr ? 'rgba(99,102,241,0.2)' : 'rgba(6,182,212,0.2)';
  }

  if (save) {
    apiFetch('/api/monitor/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ global_mode: mode })
    });
  }
}

async function updateMonitorPrivacy(priv) {
  await apiFetch('/api/monitor/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ youtube_privacy: priv })
  });
}

async function submitAddSource() {
  const plat = document.getElementById('mon-platform').value;
  const handle = document.getElementById('mon-handle').value.trim();
  if (!handle) {
    alert('Please enter a username or profile URL.');
    return;
  }
  const res = await apiFetch('/api/monitor/sources', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ platform: plat, handle_or_url: handle })
  });
  if (res.ok) {
    document.getElementById('mon-handle').value = '';
    loadMonitorData();
  } else {
    alert('Failed to add source');
  }
}

function renderMonitorSources(sources) {
  const el = document.getElementById('mon-sources-list');
  const countEl = document.getElementById('mon-sources-count');
  if (countEl) countEl.textContent = sources.length;
  if (!sources.length) {
    el.innerHTML = '<p style="font-size: 0.85rem; color: var(--text-dim); text-align: center; padding: 16px 0;">No accounts monitored yet. Add one above!</p>';
    return;
  }
  el.innerHTML = sources.map(s => `
    <div style="display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; background: rgba(255,255,255,0.03); border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); margin-bottom: 8px;">
      <div>
        <div style="font-weight: 600; font-size: 0.88rem; color: #fff;">${s.name} <span style="font-size: 0.72rem; padding: 2px 6px; border-radius: 4px; background: rgba(99,102,241,0.2); color: var(--accent-cyan); text-transform: uppercase;">${s.platform}</span></div>
        <div style="font-size: 0.74rem; color: var(--text-dim); margin-top: 2px;">${s.target_url}</div>
      </div>
      <div style="display: flex; gap: 6px;">
        <button class="btn-secondary" style="padding: 4px 8px; font-size: 0.72rem;" onclick="toggleSource(${s.id})">${s.enabled ? 'Pause' : 'Resume'}</button>
        <button class="btn-secondary" style="padding: 4px 8px; font-size: 0.72rem; color: var(--accent-red);" onclick="deleteSource(${s.id})">Delete</button>
      </div>
    </div>
  `).join('');
}

async function toggleSource(id) {
  await apiFetch(`/api/monitor/sources/${id}/toggle`, { method: 'POST' });
  loadMonitorData();
}

async function deleteSource(id) {
  if (confirm('Delete this monitored source?')) {
    await apiFetch(`/api/monitor/sources/${id}`, { method: 'DELETE' });
    loadMonitorData();
  }
}

async function triggerScanNow() {
  const btn = event.target;
  btn.textContent = '⏳ Scanning...';
  try {
    const res = await apiFetch('/api/monitor/check_now', { method: 'POST' });
    const data = await res.json();
    alert(`Scan completed! Checked ${data.result?.sources_checked || 0} sources. Found ${data.result?.new_posts || 0} new posts.`);
    loadMonitorData();
  } finally {
    btn.textContent = '🔄 Scan Now';
  }
}

function renderPendingQueue(posts) {
  const el = document.getElementById('pending-queue-list');
  const countBadge = document.getElementById('pending-count-badge');
  if (countBadge) countBadge.textContent = `${posts.length} Ready`;
  if (!posts.length) {
    el.innerHTML = '<p style="font-size: 0.85rem; color: var(--text-dim); text-align: center; padding: 16px 0;">No posts currently awaiting approval.</p>';
    return;
  }
  el.innerHTML = posts.map(p => `
    <div style="padding: 12px; background: rgba(255,255,255,0.03); border: 1px solid var(--border-subtle); border-radius: var(--radius-md); margin-bottom: 12px;">
      <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 6px;">
        <span style="font-size: 0.72rem; padding: 2px 6px; border-radius: 4px; background: rgba(245,158,11,0.2); color: var(--accent-gold); text-transform: uppercase;">Awaiting Approval</span>
        <span style="font-size: 0.72rem; color: var(--text-dim);">${p.platform}</span>
      </div>
      <div style="font-weight: 700; font-size: 0.92rem; color: #fff; margin-bottom: 4px;">${p.seo_title || p.title}</div>
      <div style="font-size: 0.76rem; color: var(--text-muted); margin-bottom: 10px;">${(p.seo_desc || '').slice(0, 160)}...</div>
      <div style="display: flex; gap: 8px;">
        <button class="btn-primary" style="flex: 2; padding: 6px 12px; font-size: 0.8rem;" onclick="approvePendingPost(${p.id})">🚀 Approve & Publish</button>
        <button class="btn-secondary" style="flex: 1; padding: 6px 12px; font-size: 0.8rem; color: var(--accent-red);" onclick="discardPendingPost(${p.id})">Discard</button>
      </div>
    </div>
  `).join('');
}

async function approvePendingPost(id) {
  const btn = event.target;
  btn.textContent = 'Publishing...';
  try {
    const res = await apiFetch(`/api/monitor/approve/${id}`, { method: 'POST' });
    const data = await res.json();
    if (data.status === 'success') {
      alert(`🎉 Published successfully to YouTube!\n${data.video_url}`);
      loadMonitorData();
    } else {
      alert(`Upload notice: ${data.message || 'Error uploading'}`);
    }
  } catch (err) {
    alert(`Error: ${err}`);
  }
}

async function discardPendingPost(id) {
  if (confirm('Discard this post?')) {
    await apiFetch(`/api/monitor/discard/${id}`, { method: 'POST' });
    loadMonitorData();
  }
}

function handleSelectedVideo(file) {
  selectedFile = file;
  const url = URL.createObjectURL(file);
  const player = document.getElementById('preview-player');
  player.src = url;

  player.onloadedmetadata = () => {
    const dur = Math.round(player.duration);
    const sStart = document.getElementById('trim-slider-start');
    const sEnd = document.getElementById('trim-slider-end');
    const nEnd = document.getElementById('trim-end');

    sStart.max = dur;
    sEnd.max = dur;
    sStart.value = 0;
    sEnd.value = Math.min(dur, 30);
    nEnd.value = Math.min(dur, 30);

    document.getElementById('section-trim').style.display = 'block';
    updateDurationBadge();
  };
}

function setQuickLength(len) {
  document.querySelectorAll('.chip').forEach(c => c.classList.remove('active'));
  event.target.classList.add('active');

  const startVal = parseFloat(document.getElementById('trim-start').value) || 0;
  const sEnd = document.getElementById('trim-slider-end');
  const nEnd = document.getElementById('trim-end');
  const maxDur = parseFloat(sEnd.max) || 300;

  const targetEnd = Math.min(startVal + len, maxDur);
  sEnd.value = targetEnd;
  nEnd.value = Math.round(targetEnd);
  updateDurationBadge();
}

function updateDurationBadge() {
  const start = parseFloat(document.getElementById('trim-start').value) || 0;
  const end = parseFloat(document.getElementById('trim-end').value) || 30;
  const dur = Math.max(0, end - start);
  const badge = document.getElementById('clip-duration-badge');
  if (dur >= 60) {
    const mins = Math.floor(dur / 60);
    const secs = Math.round(dur % 60);
    badge.textContent = `Clip Duration: ${mins}m ${secs}s`;
  } else {
    badge.textContent = `Clip Duration: ${dur.toFixed(1)}s`;
  }
  if (currentVideoFormat === 'short' && dur > 180) {
    badge.style.color = '#ef4444';
  } else {
    badge.style.color = '#a5b4fc';
  }
}

function setVideoFormat(format) {
  currentVideoFormat = format;
  const isShort = format === 'short';
  const btnShort = document.getElementById('btn-mode-short');
  const btnLong = document.getElementById('btn-mode-long');
  const badge = document.getElementById('current-mode-badge');
  const submitText = document.getElementById('btn-submit-text');

  if (btnShort) btnShort.classList.toggle('active', isShort);
  if (btnLong) btnLong.classList.toggle('active', !isShort);

  if (badge) {
    if (isShort) {
      badge.className = 'mode-badge-shorts';
      badge.textContent = '📱 YouTube Short (9:16)';
    } else {
      badge.className = 'mode-badge-long';
      badge.textContent = '🎬 Full Video (Long-Form)';
    }
  }

  if (submitText) {
    submitText.textContent = isShort ? 'Generate YouTube Short' : 'Render Long-Form Video';
  }

  // Optimize preset recommendation based on mode
  if (!isShort && selectedPresetKey === 'recap') {
    selectPreset('quick_transform');
  } else if (isShort && selectedPresetKey === 'quick_transform') {
    selectPreset('recap');
  }

  // Adjust duration controls
  if (!isShort) {
    setLinkLength('full');
  } else {
    setLinkLength(60);
  }
  updateDurationBadge();
}

async function loadPresets() {
  try {
    const res = await apiFetch('/api/presets');
    if (res.ok) {
      presetsData = await res.json();
    }
  } catch (e) {
    console.warn('Using fallback preset list');
    presetsData = {
      recap: { title: '🎬 Film Recap & Story', voice: 'GuyNeural', prompt: 'Cinematic narrator with suspense.' },
      motivation: { title: '⚡ High-Impact Motivation', voice: 'ChristopherNeural', prompt: 'Powerful message on discipline.' },
      history: { title: '🏛️ History & Mystery', voice: 'RyanNeural', prompt: 'Mysterious documentary history fact.' },
      facts: { title: '🤯 Did You Know / Facts', voice: 'AriaNeural', prompt: 'Curious trivia & fast explanation.' },
      quick_transform: { title: '🚀 Quick Polish (No Voiceover)', voice: null, prompt: 'Color grading & dynamic layout only.' }
    };
  }

  const grid = document.getElementById('presets-grid');
  grid.innerHTML = '';
  for (const [key, p] of Object.entries(presetsData)) {
    const card = document.createElement('div');
    card.className = `preset-card ${key === selectedPresetKey ? 'selected' : ''}`;
    card.onclick = () => selectPreset(key);
    card.innerHTML = `
      <div class="preset-title">${p.title}</div>
      <div class="preset-voice">${p.voice ? `🎙️ ${p.voice}` : '⚡ Direct Audio'}</div>
      <div class="preset-desc">${p.prompt || 'Optimized layout & grading'}</div>
    `;
    grid.appendChild(card);
  }
}

function selectPreset(key) {
  selectedPresetKey = key;
  document.querySelectorAll('.preset-card').forEach((c, i) => {
    c.classList.toggle('selected', Object.keys(presetsData)[i] === key);
  });
  const labelEl = document.getElementById('label-custom-topic');
  const inputEl = document.getElementById('custom-movie');
  if (labelEl && inputEl) {
    if (key === 'gist') {
      labelEl.textContent = 'Topic / Celebrity Headline (Optional)';
      inputEl.placeholder = 'e.g. Medikal & Fella Makafui at Shatta Fest (Leave blank to auto-detect)';
    } else {
      labelEl.textContent = 'Movie / Show Title (Optional)';
      inputEl.placeholder = 'e.g. Harry Potter (Leave blank to auto-detect)';
    }
  }
}

async function loadColorGrades() {
  try {
    const res = await apiFetch('/api/color_grades');
    if (res.ok) {
      colorGradesData = await res.json();
    }
  } catch (e) {
    console.warn('Using fallback color grades list');
    colorGradesData = {
      capcut_viral: { title: '🔥 CapCut Viral (Teal & Orange)', desc: 'The exact viral formula: +18 contrast, -12 desaturated tones, warm skin, teal shadows & sharpen' },
      warm_blockbuster: { title: '🎬 Blockbuster Warm', desc: 'Rich contrast, warm cinematic highlights, texture sharpening & subtle vignette' },
      clean_original: { title: '✨ Clean Original (No Grade)', desc: 'Maintains 100% original colors directly from the source clip' },
      moody_cyber: { title: '🌌 Cyberpunk / Cold Moody', desc: 'Cool blue shadows with crisp punchy highlights' },
      vintage_film: { title: '📼 Vintage 35mm Film', desc: 'Soft warm retro tones and classic film contrast' },
      ultra_vibrant: { title: '⚡ Ultra Vibrant (Social Pop)', desc: 'High saturation and brightness optimized for mobile OLED screens' },
      gritty_dark: { title: '🌑 Dark & Gritty Thriller', desc: 'Dramatic high contrast with muted shadows for suspense' }
    };
  }

  const dotColors = {
    capcut_viral: '#f43f5e',
    warm_blockbuster: '#f59e0b',
    clean_original: '#10b981',
    moody_cyber: '#06b6d4',
    vintage_film: '#fb923c',
    ultra_vibrant: '#ec4899',
    gritty_dark: '#64748b'
  };

  const grid = document.getElementById('color-grades-grid');
  if (!grid) return;
  grid.innerHTML = '';
  for (const [key, g] of Object.entries(colorGradesData)) {
    const card = document.createElement('div');
    card.id = `grade-card-${key}`;
    card.className = `color-grade-card ${key === selectedColorGrade ? 'selected' : ''}`;
    card.onclick = () => selectColorGrade(key);
    const dot = dotColors[key] || '#6366f1';
    card.innerHTML = `
      <div class="grade-header">
        <span class="grade-title">${g.title}</span>
        <span class="grade-dot" style="background-color: ${dot}; color: ${dot};"></span>
      </div>
      <div class="grade-desc">${g.desc || ''}</div>
    `;
    grid.appendChild(card);
  }
}

function selectColorGrade(key) {
  selectedColorGrade = key;
  const gradeObj = colorGradesData[key];
  if (gradeObj) {
    const badge = document.getElementById('grade-badge');
    if (badge) badge.textContent = gradeObj.title.replace(/^[^\w]+/, '');
  }
  document.querySelectorAll('.color-grade-card').forEach((c) => {
    c.classList.remove('selected');
  });
  const el = document.getElementById(`grade-card-${key}`);
  if (el) el.classList.add('selected');
}

function selectWatermarkPos(pos) {
  selectedWatermarkPos = pos;
  ['top', 'middle', 'bottom', 'none'].forEach((p) => {
    const card = document.getElementById(`pos-card-${p}`);
    if (card) card.classList.toggle('selected', p === pos);
  });
}

function selectWatermarkStyle(style) {
  selectedWatermarkStyle = style;
  ['cover', 'transparent'].forEach((s) => {
    const card = document.getElementById(`wm-style-${s}`);
    if (card) card.classList.toggle('selected', s === style);
  });
}

function selectFraming(mode) {
  selectedFraming = mode;
  const blurCard = document.getElementById('frame-card-blur');
  const cropCard = document.getElementById('frame-card-crop');
  const badge = document.getElementById('framing-badge');
  if (blurCard) blurCard.classList.toggle('selected', mode === 'blur');
  if (cropCard) cropCard.classList.toggle('selected', mode === 'crop');
  if (badge) badge.textContent = mode === 'crop' ? 'Action Center Crop' : 'Cinematic Blur';
}

function selectAudioMode(mode) {
  selectedAudioMode = mode;
  ['outro_hook', 'original_only', 'full_ai', 'mute_original'].forEach((m) => {
    const card = document.getElementById(`audio-card-${m}`);
    if (card) card.classList.toggle('selected', m === mode);
  });
  const badge = document.getElementById('audio-badge');
  if (badge) {
    const labels = {
      outro_hook: 'Original + Outro Hook',
      original_only: '100% Original Only',
      full_ai: 'Full AI Narration',
      mute_original: 'Mute Original (AI Only)'
    };
    badge.textContent = labels[mode] || 'Original + Outro Hook';
  }
}

function setLinkLength(len) {
  document.querySelectorAll('[id^="link-len-"]').forEach(c => c.classList.remove('active'));
  const btn = document.getElementById(`link-len-${len}`);
  if (btn) btn.classList.add('active');

  const startVal = parseInt(document.getElementById('link-start-sec').value) || 0;
  if (len === 'full') {
    document.getElementById('link-end-sec').value = 3600;
  } else {
    document.getElementById('link-end-sec').value = startVal + len;
  }
}

function syncLinkTrim() {
  const startVal = parseInt(document.getElementById('link-start-sec').value) || 0;
  const endVal = parseInt(document.getElementById('link-end-sec').value) || 30;
  const diff = Math.max(1, endVal - startVal);
  document.querySelectorAll('[id^="link-len-"]').forEach(c => c.classList.remove('active'));
  const btn = document.getElementById(`link-len-${diff}`);
  if (btn) btn.classList.add('active');
}

async function inspectLink() {
  const url = document.getElementById('link-input').value.trim();
  if (!url) return alert('Please enter a valid video link.');

  const btn = document.getElementById('btn-inspect');
  btn.textContent = 'Inspecting...';
  try {
    const res = await apiFetch(`/api/inspect?url=${encodeURIComponent(url)}`);
    const data = await res.json();
    if (data.ok) {
      const inspectBox = document.getElementById('link-inspect-result');
      const titleEl = document.getElementById('link-source-title');
      const metaEl = document.getElementById('link-source-meta');
      if (inspectBox && titleEl && metaEl) {
        inspectBox.style.display = 'block';
        titleEl.textContent = `🎬 ${data.title}`;
        let durStr = '';
        if (data.duration) {
          const m = Math.floor(data.duration / 60);
          const s = Math.round(data.duration % 60);
          durStr = ` • Length: ${m}m ${s}s`;
        }
        metaEl.textContent = `Creator: ${data.creator || 'Verified'}${durStr} • ${data.license}`;
      }
    } else {
      alert(`Notice: ${data.reason || 'Could not inspect source.'}`);
    }
  } catch (e) {
    alert('Inspection error. Proceeding with standard ingestion.');
  } finally {
    btn.textContent = 'Inspect';
  }
}

let currentOutroCta = 'comment_for_title';

function selectCta(val) {
  currentOutroCta = val;
  document.getElementById('cta-card-comment').classList.toggle('selected', val === 'comment_for_title');
  document.getElementById('cta-card-reveal').classList.toggle('selected', val === 'reveal');
}

async function startGeneration() {
  let startSec = 0;
  let endSec = 30;
  let isFull = false;

  if (currentSourceMode === 'upload') {
    startSec = parseInt(document.getElementById('trim-start').value) || 0;
    endSec = parseInt(document.getElementById('trim-end').value) || (currentVideoFormat === 'long' ? 3600 : 30);
  } else {
    startSec = parseInt(document.getElementById('link-start-sec').value) || 0;
    endSec = parseInt(document.getElementById('link-end-sec').value) || (currentVideoFormat === 'long' ? 3600 : 30);
    const activeChip = document.querySelector('[id^="link-len-"].active');
    if (activeChip && activeChip.id === 'link-len-full') {
      isFull = true;
    }
  }
  const customAngle = document.getElementById('custom-angle').value.trim();
  const watermark = document.getElementById('watermark-input').value.trim();
  const customMovie = document.getElementById('custom-movie').value.trim();
  const customMusic = document.getElementById('custom-music').value.trim();

  const modal = document.getElementById('modal-process');
  const title = document.getElementById('process-title');
  const status = document.getElementById('process-status');
  const fill = document.getElementById('progress-bar-fill');
  const pct = document.getElementById('progress-percent');

  modal.classList.add('active');
  title.textContent = 'Initializing Job...';
  status.textContent = 'Preparing video stream for processing...';
  fill.style.width = '10%';
  pct.textContent = '10%';

  try {
    let jobId = null;

    if (currentSourceMode === 'upload') {
      if (!selectedFile) {
        modal.classList.remove('active');
        return alert('Please select a video file first.');
      }

      // Upload file directly to our web server (Bypasses Telegram 20MB limit!)
      title.textContent = 'Uploading Video Stream...';
      status.textContent = `Streaming ${Math.round(selectedFile.size / (1024*1024))}MB directly to processing cluster...`;

      const formData = new FormData();
      formData.append('video', selectedFile);

      const xhr = new XMLHttpRequest();
      jobId = await new Promise((resolve, reject) => {
        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable) {
            const p = Math.round((e.loaded / e.total) * 45);
            fill.style.width = `${10 + p}%`;
            pct.textContent = `${10 + p}%`;
          }
        };
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            const resp = JSON.parse(xhr.responseText);
            resolve(resp.job_id);
          } else {
            reject(new Error('Upload failed'));
          }
        };
        xhr.onerror = () => reject(new Error('Network error during upload'));
        xhr.open('POST', '/api/upload');
        xhr.setRequestHeader('ngrok-skip-browser-warning', 'true');
        xhr.send(formData);
      });

    } else {
      const link = document.getElementById('link-input').value.trim();
      if (!link) {
        modal.classList.remove('active');
        return alert('Please enter a video URL.');
      }

      const res = await apiFetch('/api/process_link', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: link })
      });
      const data = await res.json();
      jobId = data.job_id;
    }

    currentJobId = jobId;
    fill.style.width = currentSourceMode === 'link' ? '25%' : '50%';
    pct.textContent = currentSourceMode === 'link' ? '25%' : '50%';
    title.textContent = currentSourceMode === 'link' ? 'Downloading Media' : 'Pipeline Active';
    status.textContent = currentSourceMode === 'link' ? 'Fetching source stream from video link...' : 'AI Multimodal Vision & Analysis...';
    if (currentSourceMode === 'link') {
      document.getElementById('step-upload').classList.add('active');
    } else {
      document.getElementById('step-upload').classList.add('done');
      document.getElementById('step-ai').classList.add('active');
    }

    // Trigger Processing
    await apiFetch('/api/process', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        job_id: jobId,
        preset: selectedPresetKey,
        start: startSec,
        end: endSec,
        is_full: isFull,
        video_format: currentVideoFormat,
        note: customAngle,
        watermark: watermark,
        custom_movie_title: customMovie,
        custom_music_track: customMusic,
        outro_cta: currentOutroCta,
        color_grade: selectedColorGrade,
        watermark_pos: selectedWatermarkPos,
        watermark_style: selectedWatermarkStyle,
        framing: selectedFraming,
        audio_mode: selectedAudioMode,
        telegram_user_id: tg?.initDataUnsafe?.user?.id || null
      })
    });

    // Poll for status
    pollJobStatus(jobId);

  } catch (err) {
    modal.classList.remove('active');
    alert(`Generation Error: ${err.message}`);
  }
}

async function pollJobStatus(jobId) {
  const modal = document.getElementById('modal-process');
  const title = document.getElementById('process-title');
  const status = document.getElementById('process-status');
  const fill = document.getElementById('progress-bar-fill');
  const pct = document.getElementById('progress-percent');

  const interval = setInterval(async () => {
    try {
      const res = await apiFetch(`/api/status/${jobId}`);
      if (!res.ok) return;
      const data = await res.json();

      // Render live logs in the modal terminal box
      if (data.logs && data.logs.length) {
        const logBox = document.getElementById('process-live-logs');
        const container = document.getElementById('process-log-container');
        if (logBox) {
          logBox.innerHTML = data.logs.slice(-12).map(l => {
            const isErr = l.includes('[ERROR]') || l.includes('Error') || l.includes('❌');
            const color = isErr ? '#f87171' : '#a5b4fc';
            return `<div style="color:${color}; margin-bottom: 2px;">> ${l}</div>`;
          }).join('');
          if (container) container.scrollTop = container.scrollHeight;
        }
      }

      if (data.step === 'downloading') {
        title.textContent = 'Downloading Source Stream';
        status.textContent = data.last_log || 'Fetching and slicing video stream...';
        fill.style.width = '30%';
        pct.textContent = '30%';
        document.getElementById('step-upload').classList.add('active');
      } else if (data.step === 'script') {
        title.textContent = 'Gemini Multimodal Analysis';
        status.textContent = data.last_log || 'Identifying movie/actors & crafting viral script...';
        fill.style.width = '60%';
        pct.textContent = '60%';
        document.getElementById('step-upload').classList.add('done');
        document.getElementById('step-ai').classList.add('active');
        document.getElementById('step-tts').classList.add('active');
      } else if (data.step === 'tts') {
        title.textContent = 'Neural Voiceover Synthesis';
        status.textContent = data.last_log || 'Generating voice with outro engagement hook...';
        fill.style.width = '78%';
        pct.textContent = '78%';
        document.getElementById('step-tts').classList.add('done');
        document.getElementById('step-render').classList.add('active');
      } else if (data.step === 'render') {
        title.textContent = currentVideoFormat === 'long' ? 'FFmpeg 16:9 Landscape Cinema Render' : 'FFmpeg 9:16 Adaptive Render';
        const rPct = typeof data.render_pct === 'number' ? data.render_pct : 0;
        // Dynamically scale render progress between 80% and 99%
        const currentProgress = Math.min(99, Math.max(80, 80 + Math.round(rPct * 0.19)));
        fill.style.width = `${currentProgress}%`;
        pct.textContent = `${currentProgress}%`;
        status.textContent = data.last_log || (currentVideoFormat === 'long' ? 'Preserving original audio & applying cinema grading...' : 'Dynamic audio ducking & burning safe-zone captions...');
        document.getElementById('step-tts').classList.add('done');
        document.getElementById('step-render').classList.add('active');
      } else if (data.status === 'success') {
        clearInterval(interval);
        fill.style.width = '100%';
        pct.textContent = '100%';
        modal.classList.remove('active');

        if (tg?.HapticFeedback) {
          tg.HapticFeedback.notificationOccurred('success');
        }

        await displayResult(data);
      } else if (data.status === 'error') {
        clearInterval(interval);
        modal.classList.remove('active');
        alert(`Render Error: ${data.error}`);
      }
    } catch (e) {
      console.error('Polling error', e);
    }
  }, 1800);
}

async function displayResult(data) {
  document.getElementById('section-result').style.display = 'block';
  const player = document.getElementById('result-player');
  const dlBtn = document.getElementById('btn-download');

  const cleanTitle = data.title || (currentVideoFormat === 'long' ? 'Cinematic Video' : 'Untitled Short #Shorts');
  document.getElementById('result-title').textContent = cleanTitle;
  document.getElementById('result-script').textContent = data.narration || '(Visual Retouch Only)';

  // Meta Badges
  const isGist = data.content_type === 'gist';
  const topicLabel = isGist ? '🔥 Topic' : '🍿 Movie';
  document.getElementById('badge-movie').textContent = `${topicLabel}: ${data.topic_title || data.movie_title || 'Auto-Detected'}`;
  document.getElementById('badge-music').textContent = `🎵 Music: ${data.music_track || 'Original Audio'}`;

  // Full Description & Disclaimer
  document.getElementById('result-desc').textContent = data.description || '';

  window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });

  // Stream video via Blob with ngrok bypass header to prevent iOS Safari ERR_NGROK_6024
  try {
    const res = await apiFetch(data.video_url);
    if (res.ok) {
      const blob = await res.blob();
      const localUrl = URL.createObjectURL(blob);
      player.src = localUrl;
      dlBtn.href = localUrl;
      dlBtn.download = cleanTitle.replace(/[^\w\s-]/g, '').trim() + '.mp4';
      player.load();
      player.play().catch(() => {});
    } else {
      player.src = data.video_url;
      dlBtn.href = data.video_url;
    }
  } catch (err) {
    console.warn('Blob stream fallback:', err);
    player.src = data.video_url;
    dlBtn.href = data.video_url;
  }
}

async function uploadToYouTube() {
  if (!currentJobId) return;
  const btn = document.getElementById('btn-youtube-upload');
  btn.textContent = '🚀 Uploading to YouTube...';
  try {
    const res = await apiFetch(`/api/youtube_upload/${currentJobId}`, { method: 'POST' });
    const data = await res.json();
    if (data.status === 'success') {
      alert(`🎉 Successfully uploaded to YouTube!\nWatch Short: ${data.video_url}\n(Saved as ${data.privacy} for review)`);
    } else {
      alert(`YouTube Notice: ${data.message}`);
    }
  } catch (e) {
    alert(`Upload error: ${e.message}`);
  } finally {
    btn.textContent = '📤 Upload Directly to YouTube';
  }
}

function copyText(elemId) {
  const text = document.getElementById(elemId).textContent;
  navigator.clipboard.writeText(text);
  if (tg?.HapticFeedback) tg.HapticFeedback.impactOccurred('light');
  alert('Copied to clipboard!');
}

function resetStudio() {
  document.getElementById('section-result').style.display = 'none';
  document.getElementById('section-trim').style.display = 'none';
  selectedFile = null;
  currentJobId = null;
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
