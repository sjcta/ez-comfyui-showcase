/**
 * ComfyUI Web v3.9 — 上图下文卡片，点击图片放大，点击文字还原参数
 */
(function () {
  'use strict';
  try {
  console.log('[BOOT] app.js IIFE started');

  // ── Mobile viewport height fix (100vh includes address bar on iOS) ──
  function setVH() {
    document.documentElement.style.setProperty('--vh', `${window.innerHeight * 0.01}px`);
  }
  window.addEventListener('resize', setVH);
  window.addEventListener('orientationchange', setVH);
  setVH();

  const API = window.CW_API_BASE || (location.protocol === 'file:' ? 'http://localhost:18000' : location.pathname.replace(/\/+$/, ''));
  let currentWF = null;
  let advOpen = false;
  let jobs = {};
  let jobFields = {};
  // job_id → fields snapshot
  let historyItems = [];
  let currentTargetInstance = '';
  let currentTargetNodeId = '';
  let activeConfirmResolver = null;

  const $ = (s) => document.querySelector(s);
  const $$ = (s) => document.querySelectorAll(s);
  function escH(s) {
    const d = document.createElement('div');
    d.textContent = s;
    return d.innerHTML;
  }
  function escA(s) {
    return String(s == null ? '' : s).replace(/"/g, '&quot;').replace(/</g, '&lt;');
  }
  const MODAL_TRANSITION_MS = 280;
  function setModalOpen(el, open, opts) {
    if (!el) return;
    opts = opts || {};
    if (el._modalCloseTimer) {
      clearTimeout(el._modalCloseTimer);
      el._modalCloseTimer = null;
    }
    if (open) {
      if (opts.beforeOpen) opts.beforeOpen(el);
      el.classList.remove('modal-closing');
      el.setAttribute('aria-hidden', 'false');
      requestAnimationFrame(function () {
        el.classList.add('open');
      });
      return;
    }
    el.classList.add('modal-closing');
    el.classList.remove('open');
    el.setAttribute('aria-hidden', 'true');
    var delay = opts.duration || MODAL_TRANSITION_MS;
    el._modalCloseTimer = setTimeout(function () {
      el.classList.remove('modal-closing');
      if (opts.removeAfterClose && el.parentNode) el.parentNode.removeChild(el);
      if (typeof opts.afterClose === 'function') opts.afterClose(el);
    }, delay);
  }
  function resolveVisibleConfirm(value) {
    const resolver = activeConfirmResolver;
    activeConfirmResolver = null;
    const modal = $('#confirmModal');
    if (modal) setModalOpen(modal, false);
    if (resolver) resolver(Boolean(value));
  }
  function requestVisibleConfirm(message) {
    const modal = $('#confirmModal');
    const text = $('#confirmText');
    if (!modal || !text) return Promise.resolve(window.confirm(message));
    if (activeConfirmResolver) resolveVisibleConfirm(false);
    text.textContent = String(message || '确认？');
    setModalOpen(modal, true);
    return new Promise((resolve) => {
      activeConfirmResolver = resolve;
    });
  }
  function initSiteVersionBadge() {
    const badge = $('#siteVersionBadge');
    if (!badge) return;
    fetch(API + '/api/version', { cache: 'no-store' })
      .then((r) => r.ok ? r.json() : null)
      .then((data) => {
        const version = data && data.version ? String(data.version).trim() : '';
        if (version) badge.textContent = version;
      })
      .catch(() => {});
  }
  // ── Expose shared state for modules ──
  console.log('[BOOT] before __APP__');
  window.__APP__ = { $, $$, escH, escA, API, jobs, jobFields, historyItems };
  console.log('[BOOT] after __APP__');
  console.log('[BOOT] currentWF before def:', typeof currentWF);
  // Expose currentWF via getter/setter so other IIFE modules can read/write it
  Object.defineProperty(window.__APP__, 'currentWF', {
    get: () => currentWF,
    set: (v) => { currentWF = v; }
  });
  console.log('[BOOT] currentWF after def');
  // Expose advOpen via getter/setter (used by ui.js)
  Object.defineProperty(window.__APP__, 'advOpen', {
    get: () => advOpen,
    set: (v) => { advOpen = v; }
  });
  Object.defineProperty(window.__APP__, 'currentTargetInstance', {
    get: () => currentTargetInstance,
    set: (v) => { currentTargetInstance = v || ''; }
  });
  Object.defineProperty(window.__APP__, 'currentTargetNodeId', {
    get: () => currentTargetNodeId,
    set: (v) => { currentTargetNodeId = v || ''; }
  });
  window.__APP__.manualTargetInstance = false;
  console.log('[BOOT] defineProperties done');

  function shortSeed(s) {
    if (!s) return '—';
    s = String(s);
    return s.length > 10 ? s.slice(0, 4) + '…' + s.slice(-4) : s;
  }
  function getWFType(name) {
    if (!name) return '';
    const n = name.toLowerCase();
    if (n === '__cloud_minimax_text_to_music__') return { text: '音乐', cls: 'wf-tag-music' };
    if (n === '__cloud_minimax_text_to_speech__') return { text: '语音TTS', cls: 'wf-tag-speech' };
    const isH3Video = /(?:mmx[_-]?h3|minimax[_-]?h3|fasth3|fastvideo)/.test(n);
    const isLtxVideo = /(?:^|[-_])ltx(?:\d|video)?(?:[-_.]|$)/.test(n) || n.includes('ltx');
    const isVideo = /(?:^|[-_])(?:t2v|i2v|r2v|v2v|rv2v|video)(?:[-_.]|$)/.test(n) || n.includes('longcat_avatar');
    if (isLtxVideo) return { text: '视频(LTX)', cls: 'wf-tag-video' };
    if (isH3Video) return { text: '视频(MMX-H3)', cls: 'wf-tag-video' };
    if (isVideo) return { text: '视频（其他）', cls: 'wf-tag-video' };
    if (n.startsWith('i2i') || n.includes('-i2i') || n.includes('_i2i')) return { text: '图生图', cls: 'wf-tag-i2i' };
    if (n.startsWith('t2i') || n.includes('-t2i') || n.includes('_t2i')) return { text: '文生图', cls: 'wf-tag-t2i' };
    return '';
  }
  function tagClassForText(text, fallback) {
    const t = String(text || '');
    if (t === '文生图') return 'wf-tag-t2i';
    if (t === '图生图') return 'wf-tag-i2i';
    if (t === '文生视频') return 'wf-tag-t2v';
    if (t === '图生视频') return 'wf-tag-i2v';
    if (t === '视频(MMX-H3)' || t === '视频(LTX)' || t === '视频（其他）') return 'wf-tag-video';
    if (t === '音乐' || /音乐|music/i.test(t)) return 'wf-tag-music';
    if (/语音|TTS/i.test(t)) return 'wf-tag-speech';
    if (/视频/.test(t)) return 'wf-tag-video';
    if (t === '放大') return 'wf-tag-cat';
    if (/^\d+K$/i.test(t)) return 'wf-tag-res';
    return fallback && fallback.cls ? fallback.cls : 'wf-tag-res';
  }
  /** Prefer metadata tags[0] over filename guess, keep CSS class from filename. */
  function wfTag(name, metaTags) {
    const fallback = getWFType(name);
    // Video family is derived from the workflow identity, so stale legacy
    // primary tags such as 文生图/视频制作 cannot put a video card in an
    // image category.
    if (fallback && /^视频/.test(fallback.text)) return fallback;
    if (metaTags && metaTags.length > 0) {
      return { text: metaTags[0], cls: tagClassForText(metaTags[0], fallback) };
    }
    return fallback;
  }

  // ══════════════════════════════════════════════════════════════════════════
  //  Status
  // ══════════════════════════════════════════════════════════════════════════

  async function pollStatus() {
    try {
      const r = await fetch(`${API}/api/status`);
      const d = await r.json();
      updateServices(d);
      updateGPU(d.gpu);
    } catch {}
  }

  function updateServices(d) {
    const insts = d.instances || [];
    const anyUp = insts.some((i) => i.up);
    const totalRun = insts.reduce((s, i) => s + (i.queue_running || 0), 0);
    const totalPend = insts.reduce((s, i) => s + (i.queue_pending || 0), 0);
    const comfyBtn = $('#svcComfyUI');
    const comfyState = $('#comfyState');
    const runningInst = insts.find(function(i) { return i.up && (i.queue_running || 0) > 0; });
    var runningPct = runningInst ? Math.max(0, Math.min(100, Math.round(Number(runningInst.progress || 0) || 0))) : 0;
    if (comfyBtn) comfyBtn.className = 'svc-btn ' + (anyUp ? 'on' : 'off') + (totalRun > 0 ? ' running' : totalPend > 0 ? ' pending' : '');
    if (comfyState) {
      var upCount = insts.filter(function (i) {
        return i.up;
      }).length;
      var busyCount = insts.filter(function (i) {
        return i.up && i.queue_running > 0;
      }).length;
      var pendCount = insts.filter(function (i) {
        return i.up && i.queue_pending > 0;
      }).length;
      if (!anyUp) comfyState.textContent = '全部关闭';
      else if (busyCount > 0) comfyState.textContent = '运行中 ' + runningPct + '%';
      else if (pendCount > 0) comfyState.textContent = '排队中(' + pendCount + ')';
      else comfyState.textContent = '待机(' + upCount + ')';
    }
  }

  function updateGPU(g) {
    if (!g) return;
    const fill = $('#vramFill');
    if (!fill) return;
    const pct = g.vram_pct || 0;
    const temp = g.temp_c || 0;
    fill.style.width = pct + '%';
    // State: green=idle, yellow=busy, red=overloaded.
    // Keep "red" for clearly high pressure so low VRAM usage does not look alarming.
    const isOverload = pct >= 80 || temp >= 85;
    const isBusy = !isOverload && (pct >= 50 || temp >= 70);
    fill.className = 'sb-vram-fill' + (isOverload ? ' overload' : isBusy ? ' busy' : '');
    // Also tint the entire statusbar
    const bar = $('#statusbar');
    if (bar) bar.dataset.state = isOverload ? 'overload' : isBusy ? 'busy' : 'idle';
    var used = Number(g.vram_used_mb || 0);
    var total = Number(g.vram_total_mb || 0);
    if ($('#vramText')) {
      var compactVram = window.matchMedia && window.matchMedia('(max-width: 900px)').matches;
      $('#vramText').textContent = total > 0
        ? `${(used / 1024).toFixed(1)} / ${(total / 1024).toFixed(1)} GB${compactVram ? '' : ` (${pct}%)`} · ${temp} °C`
        : '未获取到 VRAM';
    }
    if ($('#gpuTemp')) $('#gpuTemp').textContent = `${temp} °C`;
    if ($('#gpuUtil')) $('#gpuUtil').textContent = `GPU ${g.util_pct}%`;
    if ($('#vramSegments') && !$('#vramSegments').dataset.done) {
      [25, 50, 75].forEach((pct) => {
        const seg = document.createElement('div');
        seg.className = 'sb-vram-seg';
        seg.style.left = pct + '%';
        $('#vramSegments').appendChild(seg);
      });
      $('#vramSegments').dataset.done = '1';
    }
  }

  // ══════════════════════════════════════════════════════════════════════════
  //  Service toggles
  // ══════════════════════════════════════════════════════════════════════════

  function openInstPopup(mode) {
    var overlay = $('#instPopup');
    var title = $('#v4InstPopupTitle') || $('#instPopupTitle');
    if (!overlay) return;
    overlay.classList.add('open');
    overlay._mode = mode || 'comfyui';
    if (title)
      title.textContent = mode === 'others' ? '\u5176\u4ed6 GPU \u8fdb\u7a0b' : 'ComfyUI \u5b9e\u4f8b\u7ba1\u7406';
    if (mode === 'others') _refreshGpuCards();
    else _refreshInstCards();
  }
  function closeInstPopup() {
    var overlay = $('#instPopup');
    if (overlay) overlay.classList.remove('open');
  }
  function _queueBarHtml(running, pending) {
    var total = running + pending;
    if (total === 0) return '<span class="inst-queue-empty">\u65e0</span>';
    var html = '';
    // Running segment(s) — green
    for (var i = 0; i < running; i++) {
      html += '<div class="inst-queue-segment is-running"></div>';
    }
    // Pending segment(s) — yellow dashed
    for (var i = 0; i < pending; i++) {
      html += '<div class="inst-queue-segment is-pending"></div>';
    }
    if (!html) html = '<div class="inst-queue-segment is-idle"></div>';
    return html;
  }

  async function _refreshInstCards() {
    var box = $('#instCards');
    if (!box) return;
    box.innerHTML = '<div class="inst-card-message">\u52a0\u8f7d\u4e2d...</div>';
    try {
      var r = await fetch(API + '/api/comfyui/status');
      var d = await r.json();
      var grouped = {};
      var order = [];
      for (var gi = 0; gi < (d.instances || []).length; gi++) {
        var item = d.instances[gi];
        var nodeKey = item.node_id || item.node_name || 'default';
        if (!grouped[nodeKey]) {
          grouped[nodeKey] = { name: item.node_name || item.node_id || '默认设备', items: [] };
          order.push(nodeKey);
        }
        grouped[nodeKey].items.push(item);
      }
      var html = '';
      var groupMap = { nunchaku: 'Nunchaku', 'z-image-turbo': 'Z-Image Turbo', seedvr: 'SeedVR' };
      for (var oi = 0; oi < order.length; oi++) {
        var group = grouped[order[oi]];
        html += '<div class="popup-section-title">' + escH(group.name) + ' \u5b9e\u4f8b\u5217\u8868</div>';
        for (var idx = 0; idx < group.items.length; idx++) {
        var inst = group.items[idx];
        var statusCls = inst.up ? 'on' : 'off';
        var btnLabel = inst.up ? '<svg class="inst-card-btn-icon" width="12" height="12" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2" fill="currentColor"/></svg>\u505c\u6b62' : '<svg class="inst-card-btn-icon" width="12" height="12" viewBox="0 0 24 24"><polygon points="5,3 22,12 5,21" fill="currentColor"/></svg>\u542f\u52a8';
        var btnCls = inst.up ? 'stop' : 'start';
        var groupLabel = groupMap[inst.loaded_group] || inst.loaded_group || '';
        var stateText = !inst.up
          ? '\u5173\u95ed'
          : inst.queue_running > 0
            ? '\u51fa\u56fe\u4e2d'
            : inst.queue_pending > 0
              ? '\u6392\u961f\u4e2d'
              : '\u5f85\u673a';
        html +=
          '<div class="inst-card ' + statusCls + '">' +
          '<div class="inst-card-header">' +
          '<div class="inst-card-name"><span class="inst-led ' +
          statusCls +
          '"></span> \u5b9e\u4f8b ' +
          inst.name +
          ' <span class="inst-card-port">:' +
          inst.port +
          '</span></div>' +
          '<button class="inst-card-btn ' +
          btnCls +
          '" onclick="CW.toggleInst(\'' +
          inst.name +
          "'," +
          !inst.up +
          ')" id="instBtn' +
          inst.name +
          '">' +
          btnLabel +
          '</button>' +
          '</div>' +
          '<div class="inst-card-row"><span>\u72b6\u6001</span><span class="val ' +
          (inst.up ? 'active' : '') +
          '">' +
          stateText +
          `</span></div>` +
          `<div class="inst-card-row"><span>\u8fd0\u884c\u4e2d</span><span class="val ` +
          (inst.queue_running ? `active` : ``) +
          `">` +
          inst.queue_running +
          ` \u4efb\u52a1` +
          (inst.queue_running > 0 && inst.current_workflow ? `(\u2009${inst.current_workflow} - ${inst.progress}%)` : ``) +
          `</span></div>` +
          `<div class="inst-card-row"><span>\u6392\u961f</span><span class="val ` +
          (inst.queue_pending ? `pending` : ``) +
          `">` +
          inst.queue_pending +
          ` \u4efb\u52a1` +
          (inst.pending_workflows && inst.pending_workflows.length > 0 ? `(\u2009${inst.pending_workflows.join(' ')}` + `)` : ``) +
          `</span></div>`;
        if (inst.loaded_group) html += '<span class="inst-card-group">' + escH(inst.loaded_group) + '</span>';
        html += '</div>';
        }
      }
      if (!html) html = '<div class="inst-card-message">\u6682\u65e0 ComfyUI \u5b9e\u4f8b</div>';
      box.innerHTML = html;
    } catch (e) {
      box.innerHTML =
        '<div class="inst-card-message is-error">\u52a0\u8f7d\u5931\u8d25: ' + escH(e.message) + '</div>';
    }
  }
  async function _refreshGpuCards() {
    var box = $('#instCards');
    if (!box) return;
    box.innerHTML = '<div class="inst-card-message">\u52a0\u8f7d\u4e2d...</div>';
    try {
      var r = await fetch(API + '/api/gpu-processes');
      var d = await r.json();
      var procs = d.processes || [];
      var html = '<div class="popup-section-title">\u5360\u7528 GPU \u663e\u5b58\u7684\u8fdb\u7a0b</div>';
      if (procs.length === 0)
        html +=
          '<div class="inst-card-message">\u65e0\u5176\u4ed6\u663e\u5b58\u5360\u7528\u8fdb\u7a0b</div>';
      for (var i = 0; i < procs.length; i++) {
        var p = procs[i];
        html +=
          '<div class="gpu-card">' +
          '<div class="gpu-card-info">' +
          '<div class="gpu-card-name" title="' +
          escH(p.process) +
          '">' +
          escH(p.name) +
          '</div>' +
          '<div class="gpu-card-detail">PID ' +
          p.pid +
          ' \u00b7 ' +
          escH(p.process) +
          '</div>' +
          '</div>' +
          '<span class="gpu-card-mem">' +
          p.mem_mb +
          ' MB</span>' +
          '<button class="gpu-card-kill" onclick="CW.killGpuProc(' +
          p.pid +
          ')" id="gpuKill' +
          p.pid +
          '">\u7ec8\u6b62</button>' +
          '</div>';
      }
      box.innerHTML = html;
    } catch (e) {
      box.innerHTML =
        '<div class="inst-card-message is-error">\u52a0\u8f7d\u5931\u8d25: ' + escH(e.message) + '</div>';
    }
  }
  async function toggleInst(name, start) {
    var btn = document.getElementById('instBtn' + name);
    if (btn) {
      btn.disabled = true;
      btn.textContent = '...';
    }
    try {
      var r = await fetch(API + '/api/comfyui/' + name + '/' + (start ? 'start' : 'stop'), { method: 'POST' });
      var d = await r.json();
      if (!r.ok) throw new Error(d.detail || '\u64cd\u4f5c\u5931\u8d25');
    } catch (e) {
      alert('\u64cd\u4f5c\u5931\u8d25: ' + e.message);
    }
    setTimeout(_refreshInstCards, 1500);
    setTimeout(pollStatus, 2000);
  }
  async function killGpuProc(pid) {
    if (!confirm('\u786e\u5b9a\u7ec8\u6b62 PID ' + pid + ' \uff1f')) return;
    var btn = document.getElementById('gpuKill' + pid);
    if (btn) {
      btn.disabled = true;
      btn.textContent = '...';
    }
    try {
      var r = await fetch(API + '/api/gpu-processes/kill', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pid: pid }),
      });
      var d = await r.json();
      if (!r.ok) throw new Error(d.detail || '\u64cd\u4f5c\u5931\u8d25');
    } catch (e) {
      alert('\u64cd\u4f5c\u5931\u8d25: ' + e.message);
    }
    setTimeout(_refreshGpuCards, 1500);
  }
  function initServiceToggles() {
    var comfyBtn = $('#svcComfyUI');
    if (comfyBtn)
      comfyBtn.addEventListener('click', function () {
        if (window.CW && window.CW.openInstPopup && window.CW.openInstPopup !== openInstPopup) {
          window.CW.openInstPopup('comfyui');
        } else {
          openInstPopup('comfyui');
        }
      });
  }
  // ══════════════════════════════════════════════════════════════════════════
  //  Workflows
  // ══════════════════════════════════════════════════════════════════════════

  

  

  
  
  

  

  

  
  console.log("[BOOT] mid-1");

  

  

  // ══════════════════════════════════════════════════════════════════════════
  //  Generate + Restore
  // ══════════════════════════════════════════════════════════════════════════

  

  

  

  

  

  

  // ══════════════════════════════════════════════════════════════════════════
  //  Job formatting helpers
  // ══════════════════════════════════════════════════════════════════════════

  function formatElapsed(startTime) {
    const sec = Math.max(0, Math.floor(Date.now() / 1000 - startTime));
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return m > 0 ? `${m}m${String(s).padStart(2, '0')}s` : `${s}s`;
  }

  function formatJobElapsedWithEstimate(startTime, estimateLabel) {
    const elapsed = formatElapsed(startTime);
    return estimateLabel ? `${elapsed}（${estimateLabel}）` : elapsed;
  }


  // ══════════════════════════════════════════════════════════════════════════
  //  Gallery Filters
  // ══════════════════════════════════════════════════════════════════════════


  

  

  

  

  

  // ══════════════════════════════════════════════════════════════════════════
  //  History
  // ══════════════════════════════════════════════════════════════════════════

  

  

  async function cancelJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    if (j.status === 'error' || j.status === 'retrying') {
      return dismissJob(jobId);
    }
    var label = '终止本次出图？';
    if (!confirm(label)) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/jobs/${jobId}`, { method: 'DELETE' });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw new Error(d.detail || r.status);
      }
      delete jobs[jobId];
      window.CW.renderGallery();
    } catch (e) {
      alert('取消失败: ' + e.message);
    }
  }

  function isCloudJob(job) {
    return !!job && (job.executor_type === 'cloud_api' || String(job.workflow || '').indexOf('__cloud_minimax_') === 0);
  }

  function rerenderAfterCloudControl() {
    if (window.CW.forceGalleryRerender) window.CW.forceGalleryRerender();
    else if (window.CW.renderGallery) window.CW.renderGallery();
  }

  async function pauseCloudJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/me/cloud-jobs/${encodeURIComponent(jobId)}/pause`, { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || r.status);
      if (d.job) jobs[jobId] = d.job;
      rerenderAfterCloudControl();
    } catch (e) {
      alert('暂停云端任务失败: ' + e.message);
    }
  }

  async function resumeCloudJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/me/cloud-jobs/${encodeURIComponent(jobId)}/resume`, { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || r.status);
      if (d.job) jobs[jobId] = d.job;
      rerenderAfterCloudControl();
    } catch (e) {
      alert('恢复云端任务失败: ' + e.message);
    }
  }

  async function retryCloudJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/me/cloud-jobs/${encodeURIComponent(jobId)}/retry`, { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || r.status);
      if (d.job) jobs[jobId] = d.job;
      if (window.CW.toast) window.CW.toast(d.remote_task_reused ? '继续获取已有 MiniMax 任务结果，不会重复提交' : '云端任务已重新排队', 'success');
      rerenderAfterCloudControl();
    } catch (e) {
      alert('重试云端任务失败: ' + e.message);
    }
  }

  async function cancelCloudJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    var activeRemote = !!j.provider_task_id && ['submitting', 'generating', 'downloading'].includes(String(j.status || ''));
    if (activeRemote) {
      alert('该任务已提交到 MiniMax，当前不能删除本地记录；请等待远端任务结束。');
      return;
    }
    if (!await requestVisibleConfirm(j.status === 'done' ? '删除云端任务记录？已保存的结果文件会保留。' : '删除这条云端任务？')) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/me/cloud-jobs/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || r.status);
      delete jobs[jobId];
      rerenderAfterCloudControl();
    } catch (e) {
      alert('删除云端任务失败: ' + e.message);
    }
  }

  async function pauseJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/jobs/${jobId}/pause`, { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || r.status);
      if (d.job) jobs[jobId] = d.job;
      if (window.CW.forceGalleryRerender) window.CW.forceGalleryRerender();
      else if (window.CW.renderGallery) window.CW.renderGallery();
    } catch (e) {
      alert('暂停失败: ' + e.message);
    }
  }

  async function resumeJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/jobs/${jobId}/resume`, { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || r.status);
      if (d.job) jobs[jobId] = d.job;
      if (window.CW.forceGalleryRerender) window.CW.forceGalleryRerender();
      else if (window.CW.renderGallery) window.CW.renderGallery();
    } catch (e) {
      alert('恢复失败: ' + e.message);
    }
  }

  async function dismissJob(jobId) {
    var j = jobs[jobId];
    if (!j) return;
    if (!confirm('删除这条失败记录？')) return;
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/jobs/${jobId}/dismiss`, { method: 'DELETE' });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw new Error(d.detail || r.status);
      }
      delete jobs[jobId];
      window.CW.renderGallery();
    } catch (e) {
      console.error('dismissJob:', e);
    }
  }

  async function retryJob(jobId) {
    try {
      const r = await window.CW.auth.apiFetch(`${API}/api/jobs/${jobId}/retry`, { method: 'POST' });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        alert('重试失败: ' + (d.detail || r.status));
        return;
      }
      const d = await r.json().catch(() => ({}));
      const dismissedId = d.dismissed_job_id || jobId;
      if (dismissedId && jobs[dismissedId]) delete jobs[dismissedId];
      if (window.CW.forceGalleryRerender) window.CW.forceGalleryRerender();
      else if (window.CW.renderGallery) window.CW.renderGallery();
    } catch (e) {
      alert('重试失败: ' + e.message);
    }
  }

  // ══════════════════════════════════════════════════════════════════════════
  //  Lightbox
  // ══════════════════════════════════════════════════════════════════════════

  

  

  

  

  

  document.addEventListener('keydown', (e) => {
    if (!$('#lightbox').classList.contains('open')) return;
    if (e.key === 'Escape' && window.CW.closeLB) window.CW.closeLB();
    if (e.key === 'ArrowLeft' && window.CW.lbNav) window.CW.lbNav(-1);
    if (e.key === 'ArrowRight' && window.CW.lbNav) window.CW.lbNav(1);
  });

  // ══════════════════════════════════════════════════════════════════════════
  //  Advanced toggle / Seed / Init
  // ══════════════════════════════════════════════════════════════════════════

  

  

  

  

function init() {
  if (window.CW.__appInitDone) return;
  window.CW.__appInitDone = true;
  console.log("[BOOT] init function");
    initSiteVersionBadge();
    var statusPoller = (window.CW && window.CW.pollStatus && window.CW.pollStatus !== pollStatus)
      ? window.CW.pollStatus
      : pollStatus;
    statusPoller();
    setInterval(statusPoller, 5000);
    initServiceToggles();
    window.CW.initAdvToggle && window.CW.initAdvToggle();
    window.CW.initRatioGrid && window.CW.initRatioGrid();
    window.CW.initOverlayUpload && window.CW.initOverlayUpload();
    window.CW.initResizeHandle && window.CW.initResizeHandle();
    if (window.CW.initDragScroll) {
      window.CW.initDragScroll('.wf-grid');
      window.CW.initDragScroll('#wfTabs');
    }
  // Clear button clears prompt and focuses input
  // (always visible — toggled in HTML)
  (()=>{
    var direct = $('#btnGenerate');
    if (direct) direct.addEventListener('click', function() {
      if (window.CW.doGenerate) window.CW.doGenerate({ optimizeBeforeSubmit: false });
    });
  })();
    ($('#lightbox')||{})['addEventListener']('click', (e) => {
      var stage = $('#lbStage');
      if (e.target === $('#lbImg') && stage && stage.classList.contains('lb-image-zoomed')) return;
      if (e.target === $('#lightbox') || e.target === $('#lbImg')) { if (window.CW.closeLB) window.CW.closeLB(); }
    });
    (() => {
      var lb = $('#lightbox');
      if (!lb || lb.dataset.swipeBound) return;
      lb.dataset.swipeBound = '1';
      var startX = 0;
      var startY = 0;
      var suppressLightboxNavUntil = 0;
      function suppressLightboxNav(ms) {
        suppressLightboxNavUntil = Math.max(suppressLightboxNavUntil, Date.now() + (ms || 650));
      }
      function isLightboxNavSuppressed() {
        return Date.now() < suppressLightboxNavUntil;
      }
      function resetLightboxSwipeStart() {
        startX = 0;
        startY = 0;
      }
      lb.addEventListener('click', function(e) {
        var nav = e.target && e.target.closest ? e.target.closest('.lb-nav') : null;
        if (!nav || !isLightboxNavSuppressed()) return;
        e.preventDefault();
        e.stopImmediatePropagation();
      }, true);
      lb.addEventListener('touchstart', function(e) {
        if (!e.touches || !e.touches.length) return;
        if (e.touches.length > 1) {
          suppressLightboxNav(800);
          resetLightboxSwipeStart();
          return;
        }
        if (e.target && e.target.closest && e.target.closest('.lb-nav')) {
          resetLightboxSwipeStart();
          return;
        }
        startX = e.touches[0].clientX;
        startY = e.touches[0].clientY;
      }, { passive: true });
      lb.addEventListener('touchmove', function(e) {
        if (e.touches && e.touches.length > 1) {
          suppressLightboxNav(800);
          resetLightboxSwipeStart();
        }
      }, { passive: true });
      lb.addEventListener('touchend', function(e) {
        if (isLightboxNavSuppressed()) {
          resetLightboxSwipeStart();
          return;
        }
        if (!startX || !e.changedTouches || !e.changedTouches.length) return;
        var dx = e.changedTouches[0].clientX - startX;
        var dy = e.changedTouches[0].clientY - startY;
        resetLightboxSwipeStart();
        if (Math.abs(dx) < 44 || Math.abs(dx) < Math.abs(dy) * 1.2) return;
        if (window.CW && CW.lbNav) CW.lbNav(dx < 0 ? 1 : -1);
      }, { passive: true });
      lb.addEventListener('touchcancel', function() {
        suppressLightboxNav(800);
        resetLightboxSwipeStart();
      }, { passive: true });
    })();
    // Workflow management overlay
    try{$('#tbWfMgrBtn').addEventListener('click', function() { if (window.CW.openWfMgr) window.CW.openWfMgr(); });}catch(e){}
    try{$('#wfOverlayClose').addEventListener('click', function() { if (window.CW.closeWfMgr) window.CW.closeWfMgr(); });}catch(e){}
    try{$('#wfEditClose').addEventListener('click', function() { if (window.CW.closeWfEdit) window.CW.closeWfEdit(); });}catch(e){}
    try{$('#wfEditTagInput').addEventListener('keydown', function(e) { if (e.key === 'Enter' && window.CW.onAddWfTag) { window.CW.onAddWfTag(e.target.value); e.target.value = ''; } });}catch(e){}
    try{$('#wfEditCancel').addEventListener('click', function() { if (window.CW.closeWfEdit) window.CW.closeWfEdit(); });}catch(e){}
    try{$('#wfEditSave').addEventListener('click', function() { if (window.CW.saveWfEdit) window.CW.saveWfEdit(); });}catch(e){}
    try{$('#wfEditThumb').addEventListener('click', function() { var el = $('#wfEditThumbInput'); if (el) el.click(); });}catch(e){}
    try{$('#wfEditThumbInput').addEventListener('change', function(e) { if (window.CW.onWfThumbUpload) window.CW.onWfThumbUpload(e); });}catch(e){}

    try{$('#wfDelCancel').addEventListener('click', function() { if (window.CW.closeWfDel) window.CW.closeWfDel(); });}catch(e){}
    try{$('#wfDelConfirm').addEventListener('click', function() { if (window.CW.confirmWfDel) window.CW.confirmWfDel(); });}catch(e){}
    try{$('#nodeEditorClose').addEventListener('click', function() { if (window.CW.closeNodeEditor) window.CW.closeNodeEditor(); });}catch(e){}
    try{$('#nodeEditorCancel').addEventListener('click', function() { if (window.CW.closeNodeEditor) window.CW.closeNodeEditor(); });}catch(e){}
    try{$('#nodeEditorSave').addEventListener('click', function() { if (window.CW.saveNodeConfig) window.CW.saveNodeConfig(); });}catch(e){}
    try{$('#nodeEditorReset').addEventListener('click', function() { if (window.CW.resetNodeConfig) window.CW.resetNodeConfig(); });}catch(e){}
  }

  // ── Workflow Management ──
  let _wfMeta = {};
  let _currentTab = '文生图';
  let _wfEditFilename = '';
  let _wfDelFilename = '';

  // Expose _wf* vars via getter/setter for cross-module access
  Object.defineProperty(window.__APP__, '_wfMeta', {
    get: () => _wfMeta,
    set: (v) => { _wfMeta = v; }
  });
  Object.defineProperty(window.__APP__, '_wfEditFilename', {
    get: () => _wfEditFilename,
    set: (v) => { _wfEditFilename = v; }
  });
  Object.defineProperty(window.__APP__, '_wfDelFilename', {
    get: () => _wfDelFilename,
    set: (v) => { _wfDelFilename = v; }
  });
  Object.defineProperty(window.__APP__, '_currentTab', {
    get: () => _currentTab,
    set: (v) => { _currentTab = v; }
  });

  

  
  

  

  

  

  

  // ── Edit Modal ──
  
  

  

  

  

  

  // ── Delete Modal ──
  
  
  

  

  // ═══ Node Editor ══════════════════════════════════════════════════════

  

  

  

  

  
  async function wfUploadOverlay(files) {
    var zone = $('#wfUploadZone');
    var ok = 0, fail = 0;
    for (var fi = 0; fi < files.length; fi++) {
      var file = files[fi];
      if (!file.name.endsWith('.json')) { fail++; continue; }
      var fd = new FormData();
      fd.append('file', file);
      try {
        var r = await fetch(API + '/api/workflows/upload', { method: 'POST', body: fd });
        if (!r.ok) throw new Error('upload');
        ok++;
      } catch (e) { fail++; }
    }
    var msg = document.createElement('div');
    msg.className = 'wf-upload-progress ' + (fail ? 'wf-upload-err' : 'wf-upload-ok');
    msg.textContent = fail ? '完成：' + ok + ' 成功，' + fail + ' 失败' : '成功上传 ' + ok + ' 个工作流';
    if (zone && zone.parentElement) zone.parentElement.appendChild(msg);
    setTimeout(function() { msg.remove(); }, 3000);
    if (window.CW.loadWfDirs) window.CW.loadWfDirs();
  }

  function rndSeed(btnEl) {
    var input = btnEl ? btnEl.parentElement.querySelector('input[type="number"]') : null;
    if (input) input.value = Math.floor(Math.random() * Math.pow(2, 53));
  }

  // ═══ End Node Editor ═════════════════════════════════════════════════

  console.log('[BOOT] before init, window.CW=', typeof window.CW);
  if (!window.CW) window.CW = {};
  console.log('[BOOT] after window.CW init');
  // DEBUG: verify function exists before Object.assign
  console.log('[DEBUG] getWFType exists:', typeof getWFType !== 'undefined');
  console.log('[DEBUG] cancelJob exists:', typeof cancelJob !== 'undefined');
  console.log('[DEBUG] window.CW keys:', Object.keys(window.CW).length);
  function logWorkflowClass(workflowType, jobId) {
    if (!jobId) return 'log-system';
    if (workflowType === '文生图') return 'log-flow log-flow-t2i';
    if (workflowType === '图生图') return 'log-flow log-flow-i2i';
    if (workflowType === '文生视频') return 'log-flow log-flow-t2v';
    if (workflowType === '图生视频') return 'log-flow log-flow-i2v';
    if (workflowType === '放大') return 'log-flow log-flow-cat';
    if (workflowType) return 'log-flow log-flow-other';
    return 'log-task';
  }
  window.CW._logEntries = [];
  window.CW._onLog = function(entry) {
    window.CW._logEntries.push(entry);
    var body = document.getElementById('logBody');
    if (!body) return;
    var filter = document.getElementById('logLevelFilter');
    var activeLevel = filter ? filter.value : '';
    if (activeLevel && entry.level !== activeLevel) return;
    var el = document.createElement('div');
    el.className = 'log-entry ' + logWorkflowClass(entry.workflow_type || '', entry.job_id || '');
    if (entry.workflow) el.title = entry.workflow;
    var ts = new Date(entry.ts * 1000).toLocaleTimeString();
    el.innerHTML = '<span class="log-time">' + ts + '</span>'
      + '<span class="log-level ' + entry.level + '">' + entry.level.toUpperCase() + '</span>'
      + '<span class="log-phase">[' + entry.phase + ']</span>'
      + '<span class="log-msg">' + (entry.msg || '') + '</span>'
      + (entry.details ? '<div class="log-details">' + entry.details + '</div>' : '');
    body.appendChild(el);
    body.scrollTop = body.scrollHeight;
    var countEl = document.getElementById('logCount');
    if (countEl) countEl.textContent = String((window.CW._logEntries || []).length);
  };
  window.CW.toggleLog = function() {
    var panel = document.getElementById('logPanel');
    if (!panel) return;
    if (!panel.classList.contains('open')) {
      panel.classList.add('open');
      fetch(API + '/api/logs').then(function(r) { return r.json(); }).then(function(entries) {
        window.CW._logEntries = entries;
        var body = document.getElementById('logBody');
        if (body) {
          body.innerHTML = '';
          entries.forEach(function(e) { window.CW._onLog(e); });
        }
      }).catch(function(e) {});
    } else {
      panel.classList.remove('open');
    }
  };
  window.CW.closeLog = function() {
    var panel = document.getElementById('logPanel');
    if (panel) panel.classList.remove('open');
  };
  console.log('[BOOT] before Object.assign');
  Object.assign(window.CW, {
    cancelJob,
    cancelCloudJob,
    _confirmResolve: resolveVisibleConfirm,
    requestVisibleConfirm,
    pauseCloudJob,
    resumeCloudJob,
    retryCloudJob,
    isCloudJob,
    pauseJob,
    resumeJob,
    dismissJob,
    retryJob,
    rndSeed,
    wfUploadOverlay,
    setModalOpen,
    MODAL_TRANSITION_MS,
    getWFType, wfTag, tagClassForText,
    formatElapsed,
    formatJobElapsedWithEstimate,
    shortSeed,
  });

  console.log('[BOOT] after Object.assign');
  console.log('[BOOT] getWFType=', typeof getWFType);
  window.CW = window.CW || {};
  window.CW.refreshForAuthChange = function() {
    window.__APP__.currentTargetInstance = '';
    window.__APP__.currentTargetNodeId = '';
    window.__APP__.manualTargetInstance = false;
    if (window.CW.loadWfMeta) window.CW.loadWfMeta();
    if (window.CW.loadWorkflows) window.CW.loadWorkflows();
    if (window.CW.loadHistory) window.CW.loadHistory();
    if (window.CW.pollStatus) window.CW.pollStatus();
    if (window.CW.pollManager && window.CW.pollManager.reconnect) window.CW.pollManager.reconnect();
  };
  window.CW._bootApp = function() {
    if (window.CW.__appBooted) return;
    window.CW.__appBooted = true;
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  };
  if (!window.CW.__skipAutoBoot) window.CW._bootApp();
  console.log('[BOOT] init queued');
} catch(e) {
  console.error('[FATAL] app.js IIFE error:', e.message, e.stack);
  throw e;
}
})();
