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
let selectedWatermarkStyle = 'wide_torso';
let selectedCaptionStyle = 'frosted_box';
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
  const tabUpload = document.getElementById('tab-upload');
  const tabLink = document.getElementById('tab-link');
  const tabStory = document.getElementById('tab-story');
  const tabMon = document.getElementById('tab-monitor');

  if (tabUpload) tabUpload.classList.toggle('active', mode === 'upload');
  if (tabLink) tabLink.classList.toggle('active', mode === 'link');
  if (tabStory) tabStory.classList.toggle('active', mode === 'story');
  if (tabMon) tabMon.classList.toggle('active', mode === 'monitor');

  const panelUpload = document.getElementById('panel-upload');
  const panelLink = document.getElementById('panel-link');
  const panelStory = document.getElementById('panel-story');
  const panelMon = document.getElementById('panel-monitor');

  if (panelUpload) {
    panelUpload.classList.toggle('active', mode === 'upload');
    panelUpload.style.display = mode === 'upload' ? 'block' : 'none';
  }
  if (panelLink) {
    panelLink.classList.toggle('active', mode === 'link');
    panelLink.style.display = mode === 'link' ? 'block' : 'none';
  }
  if (panelStory) {
    panelStory.classList.toggle('active', mode === 'story');
    panelStory.style.display = mode === 'story' ? 'block' : 'none';
  }
  if (panelMon) {
    panelMon.classList.toggle('active', mode === 'monitor');
    panelMon.style.display = mode === 'monitor' ? 'block' : 'none';
    if (mode === 'monitor') {
      loadMonitorData();
    }
  }

  // Toggle Video Transformer options (presets, reframing, blur, watermark, audio treatment)
  // These are relevant for uploaded/linked source videos, but hidden in Faceless Story or Watcher mode
  const clipTransformer = document.getElementById('section-clip-transformer');
  if (clipTransformer) {
    clipTransformer.style.display = (mode === 'upload' || mode === 'link') ? 'block' : 'none';
  }
}

async function generateFacelessStory() {
  const topicInput = document.getElementById('story-topic-input');
  const topic = topicInput?.value?.trim();
  if (!topic) {
    alert('Please enter a topic or script for your Faceless Short.');
    return;
  }
  const niche = document.getElementById('story-niche-select')?.value || 'curiosity';
  const scenes = parseInt(document.getElementById('story-scenes-select')?.value || '4');
  const voice = document.getElementById('story-voice-select')?.value || 'en-US-ChristopherNeural';
  const captionStyle = document.getElementById('story-caption-style')?.value || 'frosted_box';
  const watermark = document.getElementById('story-watermark-input')?.value || '@ShortsStudio';

  const modal = document.getElementById('modal-process');
  modal.classList.add('active');
  document.getElementById('process-title').textContent = 'AI Faceless Story Studio';
  document.getElementById('process-status').textContent = 'Crafting viral scene-by-scene script with Gemini...';
  document.getElementById('progress-bar-fill').style.width = '15%';
  document.getElementById('progress-percent').textContent = '15%';

  try {
    const res = await apiFetch('/api/story/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        topic: topic,
        niche: niche,
        scenes: scenes,
        voice: voice,
        watermark: watermark,
        caption_style: captionStyle,
        telegram_user_id: tg?.initDataUnsafe?.user?.id || null
      })
    });
    const data = await res.json();
    if (!res.ok || data.error) {
      modal.classList.remove('active');
      alert(`Error: ${data.error || 'Failed to start generation'}`);
      return;
    }
    currentJobId = data.job_id;
    pollJobStatus(data.job_id);
  } catch (err) {
    modal.classList.remove('active');
    alert(`Request error: ${err.message}`);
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

    // Load scraper session cookies status
    loadCookiesStatus();

    // Load YouTube OAuth token status
    loadYtTokenStatus();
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
  const cadence = parseInt(document.getElementById('mon-cadence')?.value || 0);
  const sort = document.getElementById('mon-sort')?.value || 'recent';
  const group = document.getElementById('mon-playlist-group')?.value.trim() || '';

  if (!handle) {
    alert('Please enter a username or profile URL.');
    return;
  }
  const res = await apiFetch('/api/monitor/sources', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      platform: plat,
      handle_or_url: handle,
      cadence_per_day: cadence,
      sort_preference: sort,
      playlist_group: group
    })
  });
  if (res.ok) {
    document.getElementById('mon-handle').value = '';
    if (document.getElementById('mon-playlist-group')) document.getElementById('mon-playlist-group').value = '';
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
  el.innerHTML = sources.map(s => {
    const cadText = s.cadence_per_day > 0 ? `📅 ${s.cadence_per_day} eps/day` : '⚡ Live';
    const sortLabels = { recent: '🆕 Recent', views: '🔥 Top Views', series: '🎬 Series', random: '🎲 Random' };
    const sortText = sortLabels[s.sort_preference] || '🆕 Recent';
    const groupBadge = s.playlist_group ? `<span style="font-size: 0.68rem; padding: 2px 7px; border-radius: 4px; background: rgba(245,158,11,0.18); color: #fbbf24;">📁 ${s.playlist_group}</span>` : '';

    return `
      <div style="display: flex; flex-direction: column; gap: 8px; padding: 12px 14px; background: rgba(255,255,255,0.03); border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); margin-bottom: 10px;">
        <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;">
          <div>
            <div style="font-weight: 700; font-size: 0.9rem; color: #fff; display: flex; align-items: center; gap: 6px;">
              ${s.name}
              <span style="font-size: 0.68rem; padding: 2px 6px; border-radius: 4px; background: rgba(99,102,241,0.2); color: var(--accent-cyan); text-transform: uppercase;">${s.platform}</span>
              ${groupBadge}
            </div>
            <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px; word-break: break-all;">${s.target_url}</div>
          </div>
          <div style="display: flex; gap: 6px; align-items: center;">
            <span style="font-size: 0.7rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: rgba(16,185,129,0.15); color: #6ee7b7; border: 1px solid rgba(16,185,129,0.3);">${cadText}</span>
            <span style="font-size: 0.7rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: rgba(99,102,241,0.15); color: #c7d2fe; border: 1px solid rgba(99,102,241,0.3);">${sortText}</span>
          </div>
        </div>
        <div style="display: flex; gap: 8px; justify-content: flex-end; align-items: center; padding-top: 6px; border-top: 1px solid rgba(255,255,255,0.05);">
          <button class="btn-primary" style="padding: 4px 12px; font-size: 0.76rem;" onclick="openCatalogModal('${s.target_url}', ${s.id}, '${s.name}')">🔍 Inspect Catalog</button>
          <button class="btn-secondary" style="padding: 4px 10px; font-size: 0.74rem;" onclick="toggleSource(${s.id})">${s.enabled ? 'Pause' : 'Resume'}</button>
          <button class="btn-secondary" style="padding: 4px 10px; font-size: 0.74rem; color: var(--accent-red);" onclick="deleteSource(${s.id})">Delete</button>
        </div>
      </div>
    `;
  }).join('');
}

async function loadScheduledQueue() {
  try {
    const res = await apiFetch('/api/monitor/scheduled');
    if (!res.ok) return;
    const items = await res.json();
    const countBadge = document.getElementById('scheduled-count-badge');
    if (countBadge) countBadge.textContent = items.length;

    const el = document.getElementById('scheduled-queue-list');
    if (!el) return;

    if (!items.length) {
      el.innerHTML = '<p style="font-size: 0.82rem; color: var(--text-dim); text-align: center; padding: 14px 0;">No drip episodes queued. Inspect a channel or playlist to queue episodes!</p>';
      return;
    }

    el.innerHTML = items.map(it => {
      const epBadge = it.episode > 0 ? `<span class="pill-badge" style="background: rgba(99,102,241,0.25); color: #818cf8; padding: 2px 6px;">🎬 Part ${it.episode}</span>` : '';
      return `
        <div style="display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; background: rgba(255,255,255,0.03); border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); margin-bottom: 8px;">
          <div style="display: flex; align-items: center; gap: 10px; flex: 1; overflow: hidden;">
            ${it.thumbnail ? `<img src="${it.thumbnail}" style="width: 52px; height: 38px; border-radius: 4px; object-fit: cover;">` : ''}
            <div style="overflow: hidden;">
              <div style="font-weight: 600; font-size: 0.84rem; color: #fff; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                ${epBadge} ${it.title || 'Scheduled Clip'}
              </div>
              <div style="font-size: 0.72rem; color: var(--text-muted); margin-top: 2px;">
                ⏰ Release: <span style="color: var(--accent-gold);">${it.scheduled_for} UTC</span> • Mode: ${it.mode}
              </div>
            </div>
          </div>
          <button class="btn-secondary" style="padding: 3px 8px; font-size: 0.7rem; color: var(--accent-red); margin-left: 8px;" onclick="cancelScheduledPost(${it.id})">Cancel</button>
        </div>
      `;
    }).join('');
  } catch (err) {
    console.error('Error loading scheduled queue:', err);
  }
}

async function cancelScheduledPost(id) {
  if (confirm('Cancel this scheduled drip release?')) {
    await apiFetch(`/api/monitor/scheduled/${id}`, { method: 'DELETE' });
    loadScheduledQueue();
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
  el.innerHTML = posts.map(p => {
    const epBadge = p.episode > 0 ? `<span style="font-size: 0.7rem; font-weight: 800; padding: 2px 7px; border-radius: 4px; background: rgba(99,102,241,0.25); color: #818cf8;">🎬 Part ${p.episode}</span>` : '';
    const viewsBadge = p.view_count > 0 ? `<span style="font-size: 0.7rem; font-weight: 700; padding: 2px 7px; border-radius: 4px; background: rgba(239,68,68,0.2); color: #f87171;">🔥 ${p.view_count >= 1000000 ? (p.view_count/1000000).toFixed(1)+'M' : (p.view_count/1000).toFixed(1)+'K'}</span>` : '';
    
    // Video streaming URL if rendered
    const videoUrl = p.job_dir ? `/api/video/${p.job_dir.split(/[\\\\/]/).pop()}` : '';

    return `
      <div class="pending-post-card">
        <div class="pending-post-header">
          <div style="display: flex; align-items: center; gap: 6px;">
            <span style="font-size: 0.7rem; font-weight: 700; padding: 2px 6px; border-radius: 4px; background: rgba(245,158,11,0.2); color: #fbbf24; text-transform: uppercase;">🛡️ Mode A: Awaiting Approval</span>
            ${epBadge}
            ${viewsBadge}
          </div>
          <span style="font-size: 0.72rem; color: var(--text-dim); text-transform: uppercase;">${p.platform}</span>
        </div>

        <div class="pending-post-body">
          <div>
            ${videoUrl ? `
              <video src="${videoUrl}" controls playsinline preload="metadata" class="pending-video-thumb"></video>
            ` : (p.thumbnail ? `
              <img src="${p.thumbnail}" class="pending-video-thumb">
            ` : `
              <div class="pending-video-thumb" style="display: flex; align-items: center; justify-content: center; color: var(--text-dim); font-size: 0.75rem;">🎬 Ready</div>
            `)}
          </div>
          <div class="pending-details">
            <div>
              <label class="field-label" style="font-size: 0.65rem; color: var(--accent-gold); margin-bottom: 2px;">SEO TITLE (CLICK TO EDIT)</label>
              <input type="text" id="post-title-${p.id}" class="pending-title-input" value="${(p.seo_title || p.title || '').replace(/"/g, '&quot;')}">
            </div>
            <div>
              <label class="field-label" style="font-size: 0.65rem; color: var(--accent-gold); margin-bottom: 2px;">SEO DESCRIPTION & CREDITS</label>
              <textarea id="post-desc-${p.id}" class="pending-desc-input">${p.seo_desc || ''}</textarea>
            </div>
            <div class="pending-actions">
              <button class="btn-primary" style="flex: 2; padding: 8px 14px; font-size: 0.82rem;" onclick="approvePendingPost(${p.id})">🚀 Approve & Publish to YouTube</button>
              <button class="btn-secondary" style="flex: 1; padding: 8px 10px; font-size: 0.78rem;" onclick="savePendingPostEdits(${p.id})">💾 Save</button>
              <button class="btn-secondary" style="flex: 1; padding: 8px 10px; font-size: 0.78rem; color: var(--accent-red);" onclick="discardPendingPost(${p.id})">Discard</button>
            </div>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function savePendingPostEdits(id) {
  const title = document.getElementById(`post-title-${id}`)?.value || '';
  const desc = document.getElementById(`post-desc-${id}`)?.value || '';
  await apiFetch(`/api/monitor/posts/${id}/update`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ seo_title: title, seo_desc: desc })
  });
  alert('Post metadata saved!');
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
    setLinkLength(30);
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
  ['wide_torso', 'cover', 'transparent'].forEach((s) => {
    const card = document.getElementById(`wm-style-${s}`);
    if (card) card.classList.toggle('selected', s === style);
  });
}

function selectCaptionStyle(style) {
  selectedCaptionStyle = style;
  ['frosted_box', 'solid_box', 'karaoke_pop'].forEach((s) => {
    const card = document.getElementById(`cap-style-${s}`);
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
        caption_style: selectedCaptionStyle,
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
  const logBox = document.getElementById('process-live-logs');

  const interval = setInterval(async () => {
    try {
      const res = await apiFetch(`/api/status/${jobId}`);
      if (!res.ok) return;
      const data = await res.json();

      if (data.render_pct !== undefined && data.render_pct > 0) {
        fill.style.width = `${data.render_pct}%`;
        pct.textContent = `${data.render_pct}%`;
      }

      if (data.logs && data.logs.length && logBox) {
        logBox.textContent = data.logs.slice(-10).join('\n');
        const container = document.getElementById('process-log-container');
        if (container) container.scrollTop = container.scrollHeight;
      }

      if (data.status === 'error') {
        clearInterval(interval);
        modal.classList.remove('active');
        alert(`Render Error: ${data.error || 'Pipeline execution failed'}`);
        return;
      }

      if (data.status === 'success') {
        clearInterval(interval);
        fill.style.width = '100%';
        pct.textContent = '100%';
        document.getElementById('step-render')?.classList.remove('active');
        document.getElementById('step-render')?.classList.add('done');
        modal.classList.remove('active');

        if (tg?.HapticFeedback) {
          tg.HapticFeedback.notificationOccurred('success');
        }

        await displayResult(data);
        return;
      }

      if (data.step === 'ingest' || data.step === 'downloading') {
        title.textContent = 'Downloading Media';
        status.textContent = data.last_log || 'Fetching source stream from video link...';
        document.getElementById('step-upload')?.classList.add('active');
        fill.style.width = '25%';
        pct.textContent = '25%';
      } else if (data.step === 'script') {
        title.textContent = currentSourceMode === 'story' ? 'AI Story & Hook Scripting' : 'Gemini Multimodal Analysis';
        status.textContent = data.last_log || 'Crafting viral hook & scene breakdown...';
        document.getElementById('step-upload')?.classList.remove('active');
        document.getElementById('step-upload')?.classList.add('done');
        document.getElementById('step-ai')?.classList.add('active');
        fill.style.width = '45%';
        pct.textContent = '45%';
      } else if (data.step === 'scenes') {
        title.textContent = 'Visual Scene Staging';
        status.textContent = data.last_log || 'Staging visual scenes for motion zoom...';
        document.getElementById('step-upload')?.classList.add('done');
        document.getElementById('step-ai')?.classList.add('done');
        document.getElementById('step-tts')?.classList.add('active');
        fill.style.width = '55%';
        pct.textContent = '55%';
      } else if (data.step === 'tts') {
        title.textContent = 'Neural Voiceover Synthesis';
        status.textContent = data.last_log || 'Generating voice with outro engagement hook...';
        document.getElementById('step-upload')?.classList.add('done');
        document.getElementById('step-ai')?.classList.remove('active');
        document.getElementById('step-ai')?.classList.add('done');
        document.getElementById('step-tts')?.classList.add('active');
        fill.style.width = '60%';
        pct.textContent = '60%';
      } else if (data.step === 'render') {
        document.getElementById('step-upload')?.classList.add('done');
        document.getElementById('step-ai')?.classList.add('done');
        document.getElementById('step-tts')?.classList.add('done');
        document.getElementById('step-render')?.classList.add('active');
        title.textContent = currentSourceMode === 'story' ? 'Ken Burns Motion & Subtitle Render' : (currentVideoFormat === 'long' ? 'FFmpeg 16:9 Cinema Render' : 'FFmpeg 9:16 Adaptive Render');
        
        if (data.render_pct && data.render_pct >= 100) {
          status.textContent = '⚡ Finalizing MP4 container & fast-start metadata (almost ready)...';
          fill.style.width = '100%';
          pct.textContent = '100%';
        } else if (data.render_pct && data.render_pct > 0) {
          status.textContent = data.last_log || 'Rendering frames with safe-zone audio ducking...';
          fill.style.width = `${data.render_pct}%`;
          pct.textContent = `${data.render_pct}%`;
        } else {
          status.textContent = data.last_log || 'In CPU Queue: Waiting for active render slot...';
          fill.style.width = '70%';
          pct.textContent = '70%';
        }
      }
    } catch (e) {
      console.error('Polling error', e);
    }
  }, 1200);
}

async function displayResult(data) {
  document.getElementById('section-result').style.display = 'block';
  const player = document.getElementById('result-player');
  const dlBtn = document.getElementById('btn-download');

  const cleanTitle = data.title || (currentVideoFormat === 'long' ? 'Cinematic Video' : 'Untitled Short #Shorts');
  const titleEl = document.getElementById('result-title');
  if (titleEl) titleEl.textContent = cleanTitle;

  const scriptEl = document.getElementById('result-script');
  if (scriptEl) scriptEl.textContent = data.narration || '(Visual Retouch Only)';

  // Meta Badges
  const isGist = data.content_type === 'gist';
  const topicLabel = isGist ? '🔥 Topic' : '🍿 Movie';
  const badgeMovie = document.getElementById('badge-movie');
  if (badgeMovie) {
    badgeMovie.textContent = `${topicLabel}: ${data.topic_title || data.movie_title || 'Auto-Detected'}`;
  }
  const badgeMusic = document.getElementById('badge-music');
  if (badgeMusic) {
    badgeMusic.textContent = `🎵 Music: ${data.music_track || 'Original Audio'}`;
  }

  // Full Description & Disclaimer
  const descEl = document.getElementById('result-desc');
  if (descEl) descEl.textContent = data.description || '';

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
  if (btn) btn.textContent = '🚀 Uploading to YouTube...';
  try {
    const res = await apiFetch(`/api/youtube_upload/${currentJobId}`, { method: 'POST' });
    const data = await res.json();
    if (data.status === 'success') {
      alert(`🎉 Successfully uploaded to YouTube!\nWatch Short: ${data.video_url}\n(Saved as ${data.privacy} for review)`);
    } else {
      const msg = data.message || 'Upload did not complete';
      const isAuthErr = data.needs_reauth || /expired|revoked|not authorized|invalid_grant/i.test(msg);
      if (isAuthErr && confirm(`⚠️ YouTube Authorization Needed:\n${msg}\n\nWould you like to re-authenticate your YouTube account right now in your browser?`)) {
        switchSourceMode('monitor');
        setTimeout(() => {
          document.getElementById('yt-oauth-start-btn')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
          startYtGoogleOAuth();
        }, 250);
      } else {
        alert(`YouTube Notice: ${msg}`);
      }
    }
  } catch (e) {
    alert(`Upload error: ${e.message}`);
  } finally {
    if (btn) btn.textContent = '📤 Upload Directly to YouTube';
  }
}

function copyText(elemId) {
  const elem = document.getElementById(elemId);
  if (!elem) return;
  const text = elem.textContent;
  navigator.clipboard.writeText(text);
  if (tg?.HapticFeedback) tg.HapticFeedback.impactOccurred('light');
  alert('Copied to clipboard!');
}

function resetStudio() {
  document.getElementById('section-result').style.display = 'none';
  const trimSec = document.getElementById('section-trim');
  if (trimSec) trimSec.style.display = 'none';
  selectedFile = null;
  currentJobId = null;
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

// ==================== Visual Catalog & Series Browser Modal Engine ====================
let currentCatalogItems = [];
let selectedCatalogItemIds = new Set();
let activeCatalogSourceId = 0;
let activeCatalogUrl = '';
let activeCatalogSort = 'recent';

function triggerQuickInspect() {
  const url = document.getElementById('quick-inspect-url')?.value.trim();
  if (!url) {
    alert('Please enter a channel handle (@creator) or video link to inspect.');
    return;
  }
  openCatalogModal(url, 0, 'Catalog Preview');
}

async function openCatalogModal(url, sourceId = 0, name = '') {
  activeCatalogUrl = url;
  activeCatalogSourceId = sourceId;
  activeCatalogSort = 'recent';
  selectedCatalogItemIds.clear();
  updateSelectedCountLabel();

  const modal = document.getElementById('modal-catalog');
  const titleEl = document.getElementById('catalog-channel-title');
  const metaEl = document.getElementById('catalog-channel-meta');
  const gridEl = document.getElementById('catalog-items-grid');
  const loaderEl = document.getElementById('catalog-loading');

  if (titleEl) titleEl.textContent = name || url;
  if (metaEl) metaEl.textContent = 'Fetching catalog entries...';
  if (gridEl) gridEl.innerHTML = '';
  if (loaderEl) loaderEl.style.display = 'block';

  // Set active sort chip
  document.querySelectorAll('.sort-chip').forEach(c => c.classList.remove('active'));
  document.getElementById('sort-recent')?.classList.add('active');

  modal.classList.add('active');

  try {
    const res = await apiFetch('/api/monitor/inspect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: url, limit: 40, sort_by: activeCatalogSort })
    });
    const data = await res.json();
    if (data.ok) {
      currentCatalogItems = data.items || [];
      if (titleEl) titleEl.textContent = data.channel_title || name || url;
      if (metaEl) metaEl.textContent = `Found ${data.total || currentCatalogItems.length} videos • Click cards to select for drip release`;
      renderCatalogGrid(currentCatalogItems);
    } else {
      if (metaEl) metaEl.textContent = `Error: ${data.error || 'Could not load catalog'}`;
      gridEl.innerHTML = `<p style="grid-column: 1/-1; text-align: center; color: var(--accent-red); padding: 30px 0;">Failed to fetch catalog: ${data.error || 'Network error'}</p>`;
    }
  } catch (err) {
    if (metaEl) metaEl.textContent = `Network error: ${err.message}`;
  } finally {
    if (loaderEl) loaderEl.style.display = 'none';
  }
}

function closeCatalogModal() {
  document.getElementById('modal-catalog')?.classList.remove('active');
}

function sortCatalog(sortType) {
  activeCatalogSort = sortType;
  document.querySelectorAll('.sort-chip').forEach(c => c.classList.remove('active'));
  document.getElementById(`sort-${sortType}`)?.classList.add('active');

  if (sortType === 'random') {
    // Pick 3 random
    selectTopCatalog(3, true);
    return;
  }

  // Local sort on currentCatalogItems
  if (sortType === 'views') {
    currentCatalogItems.sort((a, b) => (b.views || 0) - (a.views || 0));
  } else if (sortType === 'series') {
    const hasEp = currentCatalogItems.filter(x => (x.episode || 0) > 0);
    const noEp = currentCatalogItems.filter(x => (x.episode || 0) === 0);
    hasEp.sort((a, b) => (a.episode || 0) - (b.episode || 0));
    currentCatalogItems = [...hasEp, ...noEp];
  }
  renderCatalogGrid(currentCatalogItems);
}

function renderCatalogGrid(items) {
  const gridEl = document.getElementById('catalog-items-grid');
  if (!gridEl) return;

  if (!items.length) {
    gridEl.innerHTML = '<p style="grid-column: 1/-1; text-align: center; color: var(--text-dim); padding: 30px 0;">No video entries available in this catalog.</p>';
    return;
  }

  gridEl.innerHTML = items.map(item => {
    const isSelected = selectedCatalogItemIds.has(item.video_id);
    const epBadge = item.episode > 0 ? `<span class="card-badge-ep">Part ${item.episode}</span>` : '';
    const viewsBadge = item.views > 0 ? `<span class="card-badge-views">🔥 ${item.views_str || item.views}</span>` : '';
    const durBadge = item.duration_str && item.duration_str !== '0:00' ? `<span class="card-badge-dur">${item.duration_str}</span>` : '';
    const thumbUrl = item.thumbnail || 'https://images.unsplash.com/photo-1536240478700-b869070f9279?auto=format&fit=crop&w=400&q=80';

    return `
      <div class="catalog-card ${isSelected ? 'selected' : ''}" onclick="toggleCatalogItem('${item.video_id}')">
        <div class="catalog-card-thumb-wrap">
          <img src="${thumbUrl}" class="catalog-card-thumb" loading="lazy" onerror="this.src='https://images.unsplash.com/photo-1536240478700-b869070f9279?auto=format&fit=crop&w=400&q=80'">
          ${durBadge}
          ${viewsBadge}
          ${epBadge}
          <div class="card-check-box">${isSelected ? '✓' : ''}</div>
        </div>
        <div class="catalog-card-info">
          <div class="catalog-card-title">${item.title}</div>
          <div class="catalog-card-meta">
            <span>${item.uploader || 'Creator'}</span>
            ${item.is_processed ? '<span style="color: #6ee7b7; font-weight: 700;">✓ Ingested</span>' : ''}
          </div>
        </div>
      </div>
    `;
  }).join('');
}

function toggleCatalogItem(videoId) {
  if (selectedCatalogItemIds.has(videoId)) {
    selectedCatalogItemIds.delete(videoId);
  } else {
    selectedCatalogItemIds.add(videoId);
  }
  updateSelectedCountLabel();
  renderCatalogGrid(currentCatalogItems);
}

function selectAllCatalog(selectAll = true) {
  if (selectAll) {
    currentCatalogItems.forEach(item => selectedCatalogItemIds.add(item.video_id));
  } else {
    selectedCatalogItemIds.clear();
  }
  updateSelectedCountLabel();
  renderCatalogGrid(currentCatalogItems);
}

function selectTopCatalog(count = 3, random = false) {
  selectedCatalogItemIds.clear();
  let pool = [...currentCatalogItems];
  if (random) {
    pool.sort(() => 0.5 - Math.random());
  }
  pool.slice(0, count).forEach(item => selectedCatalogItemIds.add(item.video_id));
  updateSelectedCountLabel();
  renderCatalogGrid(currentCatalogItems);
}

function updateSelectedCountLabel() {
  const lbl = document.getElementById('selected-count-label');
  if (lbl) lbl.textContent = selectedCatalogItemIds.size;
}

async function submitCatalogSelection() {
  if (!selectedCatalogItemIds.size) {
    alert('Please select at least one video card from the catalog.');
    return;
  }

  const selectedItems = currentCatalogItems.filter(item => selectedCatalogItemIds.has(item.video_id));
  const mode = document.getElementById('cat-mode-select')?.value || 'approval';
  const cadence = parseInt(document.getElementById('cat-cadence-select')?.value || 0);
  const preset = document.getElementById('cat-preset-select')?.value || 'quick_transform';

  const btn = document.getElementById('btn-queue-selected');
  btn.textContent = '⏳ Queuing...';

  try {
    const res = await apiFetch('/api/monitor/queue_selection', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        source_id: activeCatalogSourceId,
        items: selectedItems,
        mode: mode,
        preset: preset,
        cadence_per_day: cadence,
        start_now: true
      })
    });
    const data = await res.json();
    if (data.ok) {
      const modeMsg = mode === 'approval' ? 'Mode A: Rendered videos will appear in your Approval Queue' : 'Mode B: Will auto-publish to YouTube';
      const dripMsg = cadence > 0 ? `staggered at ${cadence} episodes daily` : 'processing immediately';
      alert(`🎉 Successfully queued ${data.queued} episodes (${dripMsg})!\n\n${modeMsg}.`);
      closeCatalogModal();
      loadMonitorData();
      loadScheduledQueue();
    } else {
      alert(`Queuing notice: ${data.error || 'Failed to queue'}`);
    }
  } catch (err) {
    alert(`Queuing error: ${err.message}`);
  } finally {
    btn.textContent = `🚀 Queue (${selectedCatalogItemIds.size}) Episodes`;
  }
}

// ==================== Cookies Session Management ====================

async function loadCookiesStatus() {
  const badge = document.getElementById('cookies-status-badge');
  const infoBox = document.getElementById('cookies-info-box');
  const platformsEl = document.getElementById('cookies-platforms-list');
  const sizeEl = document.getElementById('cookies-size-detail');
  const dateEl = document.getElementById('cookies-date-detail');
  const dlBtn = document.getElementById('cookies-download-btn');
  const delBtn = document.getElementById('cookies-delete-btn');

  try {
    const res = await apiFetch('/api/cookies');
    if (!res.ok) return;
    const data = await res.json();

    if (data.loaded) {
      if (badge) {
        const platList = data.social_platforms && data.social_platforms.length ? data.social_platforms.join(', ') : `${data.domain_count} domains`;
        badge.textContent = `🍪 Active (${platList})`;
        badge.style.background = 'rgba(16,185,129,0.2)';
        badge.style.color = '#6ee7b7';
      }
      if (infoBox) infoBox.style.display = 'block';
      if (platformsEl) {
        platformsEl.textContent = data.social_platforms && data.social_platforms.length 
          ? data.social_platforms.join(' • ') 
          : `${data.domain_count} authenticated domains`;
      }
      if (sizeEl) sizeEl.textContent = `${data.size_kb} KB (${data.lines_count} lines)`;
      if (dateEl) dateEl.textContent = `Updated: ${data.modified}`;
      if (dlBtn) dlBtn.style.display = 'inline-flex';
      if (delBtn) delBtn.style.display = 'inline-flex';

      const linkBanner = document.getElementById('link-cookies-banner');
      const linkBannerText = document.getElementById('link-cookies-banner-text');
      if (linkBanner) {
        linkBanner.style.display = 'flex';
        const platList = data.social_platforms && data.social_platforms.length ? data.social_platforms.join(', ') : 'TikTok';
        if (linkBannerText) linkBannerText.textContent = `Cloud Session Cookies: Active (${platList}) • Applies to all pasted links`;
      }
    } else {
      if (badge) {
        badge.textContent = '⚠️ No Cookies';
        badge.style.background = 'rgba(239,68,68,0.2)';
        badge.style.color = '#fca5a5';
      }
      if (infoBox) infoBox.style.display = 'none';
      if (dlBtn) dlBtn.style.display = 'none';
      if (delBtn) delBtn.style.display = 'none';

      const linkBanner = document.getElementById('link-cookies-banner');
      if (linkBanner) linkBanner.style.display = 'none';
    }
  } catch (err) {
    console.error('Error loading cookies status:', err);
  }
}

function toggleCookiesPasteBox() {
  const box = document.getElementById('cookies-paste-box');
  if (box) {
    box.style.display = box.style.display === 'none' ? 'block' : 'none';
  }
}

async function handleCookiesFileUpload(input) {
  const file = input.files && input.files[0];
  if (!file) return;

  const formData = new FormData();
  formData.append('cookies_file', file);

  try {
    const res = await fetch('/api/cookies', {
      method: 'POST',
      body: formData
    });
    const data = await res.json();
    if (res.ok && data.status === 'ok') {
      const plats = data.info && data.info.social_platforms && data.info.social_platforms.length ? data.info.social_platforms.join(', ') : 'Loaded';
      alert(`🎉 Session cookies uploaded successfully!\n\nAuthenticated: ${plats}`);
      loadCookiesStatus();
    } else {
      alert(`Upload failed: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    alert(`Upload network error: ${err.message}`);
  } finally {
    input.value = '';
  }
}

async function submitPastedCookies() {
  const content = document.getElementById('cookies-paste-content')?.value.trim();
  if (!content) {
    alert('Please paste the contents of your cookies.txt file.');
    return;
  }

  try {
    const res = await apiFetch('/api/cookies', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content: content })
    });
    const data = await res.json();
    if (res.ok && data.status === 'ok') {
      alert('🎉 Session cookies saved successfully!');
      document.getElementById('cookies-paste-content').value = '';
      toggleCookiesPasteBox();
      loadCookiesStatus();
    } else {
      alert(`Failed to save cookies: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    alert(`Error: ${err.message}`);
  }
}

async function deleteCookiesFile() {
  if (!confirm('Are you sure you want to remove the uploaded cookies.txt? Cloud scrapers may hit login walls.')) {
    return;
  }
  try {
    const res = await apiFetch('/api/cookies', { method: 'DELETE' });
    const data = await res.json();
    if (res.ok && data.status === 'ok') {
      alert('Cookies removed.');
      loadCookiesStatus();
    } else {
      alert(`Failed: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    alert(`Error: ${err.message}`);
  }
}

// ==================== YouTube Channel OAuth Token Management ====================

async function loadYtTokenStatus() {
  const badge = document.getElementById('yt-token-status-badge');
  const infoBox = document.getElementById('yt-token-info-box');
  const statusEl = document.getElementById('yt-token-channel-status');
  const detailEl = document.getElementById('yt-token-detail');
  const delBtn = document.getElementById('yt-token-delete-btn');

  try {
    const res = await apiFetch('/api/youtube_token');
    if (!res.ok) return;
    const data = await res.json();

    if (data.authorized) {
      if (badge) {
        badge.textContent = '🔴 Channel Connected';
        badge.style.background = 'rgba(239,68,68,0.2)';
        badge.style.color = '#fca5a5';
      }
      if (infoBox) infoBox.style.display = 'block';
      if (statusEl) {
        statusEl.textContent = data.source === 'environment' 
          ? 'Authorized via Render Environment' 
          : 'OAuth Token Active';
      }
      if (detailEl) {
        detailEl.textContent = `Client: ${data.client_id || 'Configured'} • ${data.modified || ''}`;
      }
      const copyBtn = document.getElementById('yt-token-copy-btn');
      if (copyBtn) copyBtn.style.display = 'inline-flex';
      if (delBtn) delBtn.style.display = data.source === 'file' ? 'inline-flex' : 'none';
    } else {
      if (badge) {
        badge.textContent = '⚠️ Not Authorized';
        badge.style.background = 'rgba(100,116,139,0.3)';
        badge.style.color = '#94a3b8';
      }
      if (infoBox) infoBox.style.display = 'none';
      const copyBtn = document.getElementById('yt-token-copy-btn');
      if (copyBtn) copyBtn.style.display = 'none';
      if (delBtn) delBtn.style.display = 'none';
    }
  } catch (err) {
    console.error('Error loading YouTube token status:', err);
  }
}

function toggleYtTokenPasteBox() {
  const box = document.getElementById('yt-token-paste-box');
  if (box) {
    box.style.display = box.style.display === 'none' ? 'block' : 'none';
  }
}

async function handleYtTokenFileUpload(input) {
  const file = input.files && input.files[0];
  if (!file) return;

  const formData = new FormData();
  formData.append('token_file', file);

  try {
    const res = await fetch('/api/youtube_token', {
      method: 'POST',
      body: formData
    });
    const data = await res.json();
    if (res.ok && data.status === 'ok') {
      alert('🎉 YouTube authorization token uploaded successfully! You can now publish to YouTube directly.');
      loadYtTokenStatus();
    } else {
      alert(`Upload failed: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    alert(`Upload network error: ${err.message}`);
  } finally {
    input.value = '';
  }
}

async function submitPastedYtToken() {
  const content = document.getElementById('yt-token-paste-content')?.value.trim();
  if (!content) {
    alert('Please paste the contents of your youtube_token.json file.');
    return;
  }

  try {
    const res = await apiFetch('/api/youtube_token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content: content })
    });
    const data = await res.json();
    if (res.ok && data.status === 'ok') {
      alert('🎉 YouTube authorization saved successfully!');
      document.getElementById('yt-token-paste-content').value = '';
      toggleYtTokenPasteBox();
      loadYtTokenStatus();
    } else {
      alert(`Failed to save token: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    alert(`Error: ${err.message}`);
  }
}

async function deleteYtTokenFile() {
  if (!confirm('Are you sure you want to remove the stored YouTube token? Direct publishing will be disabled.')) {
    return;
  }
  try {
    const res = await apiFetch('/api/youtube_token', { method: 'DELETE' });
    const data = await res.json();
    if (res.ok && data.status === 'ok') {
      alert('YouTube token removed.');
      loadYtTokenStatus();
    } else {
      alert(`Failed: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    alert(`Error: ${err.message}`);
  }
}

let activeYtOAuthState = '';

async function startYtGoogleOAuth() {
  const btn = document.getElementById('yt-oauth-start-btn');
  const origHtml = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span>⏳</span> Preparing Google Sign-In...';
  }
  try {
    const res = await apiFetch('/api/youtube/oauth/start');
    const data = await res.json();
    if (!res.ok || !data.auth_url) {
      alert(`OAuth Setup Error: ${data.error || 'Could not start Google OAuth'}`);
      return;
    }

    activeYtOAuthState = data.state || '';
    const reopenLink = document.getElementById('yt-oauth-reopen-link');
    if (reopenLink) reopenLink.href = data.auth_url;

    window.open(data.auth_url, '_blank', 'noopener,noreferrer');

    if (data.mode === 'manual') {
      const box = document.getElementById('yt-oauth-flow-box');
      if (box) {
        box.style.display = 'block';
        document.getElementById('yt-oauth-code-input')?.focus();
      }
    }
  } catch (err) {
    alert(`Failed to start Google OAuth: ${err.message}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml || '<span>🔐</span> Re-Authenticate with Google';
    }
  }
}

async function submitYtOAuthCode() {
  const inputEl = document.getElementById('yt-oauth-code-input');
  const submitBtn = document.getElementById('yt-oauth-submit-btn');
  const rawVal = inputEl ? inputEl.value.trim() : '';
  if (!rawVal) {
    alert('Please paste the full http://localhost/?code=... URL from your browser address bar.');
    return;
  }

  const origText = submitBtn ? submitBtn.textContent : '';
  if (submitBtn) {
    submitBtn.disabled = true;
    submitBtn.textContent = '⏳ Exchanging token...';
  }

  try {
    const res = await apiFetch('/api/youtube/oauth/exchange', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        redirect_url_or_code: rawVal,
        state: activeYtOAuthState
      })
    });
    const data = await res.json();
    if (res.ok && data.status === 'ok') {
      if (inputEl) inputEl.value = '';
      const box = document.getElementById('yt-oauth-flow-box');
      if (box) box.style.display = 'none';
      loadYtTokenStatus();
      alert('🎉 YouTube Channel re-authenticated successfully! You can now publish videos directly.\n\nTip: Click "📋 Copy for Render Env" if you want to also save this token in Render environment variables.');
    } else {
      alert(`Authorization failed: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    alert(`Network error: ${err.message}`);
  } finally {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.textContent = origText || '✅ Complete Authorization';
    }
  }
}

async function copyYtTokenForRender() {
  try {
    const res = await apiFetch('/api/youtube_token/raw');
    const data = await res.json();
    if (res.ok && data.token_json) {
      await navigator.clipboard.writeText(data.token_json);
      alert('📋 Copied! Paste this into your Render Dashboard → Environment → YOUTUBE_TOKEN_JSON so your auth survives server restarts.');
    } else {
      alert(`Could not read token: ${data.error || 'Not found'}`);
    }
  } catch (err) {
    alert(`Clipboard error: ${err.message}`);
  }
}

window.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'yt-oauth-success') {
    loadYtTokenStatus();
    alert('🎉 YouTube Channel re-authenticated successfully!');
  }
});


