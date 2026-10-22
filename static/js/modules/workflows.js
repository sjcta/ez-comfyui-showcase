/**
 * Workflows Module
 */
(function () {
  'use strict';
  var A = window.__APP__ || {};
  var $ = A.$, $$ = A.$$, escH = A.escH, escA = A.escA;
  var API = A.API, jobs = A.jobs, historyItems = A.historyItems;
  var _loadWorkflowsPromise = null;

  function authFetch(url, opts) {
    opts = opts || {};
    opts.headers = Object.assign({}, opts.headers || {});
    if (window.CW && CW.auth && typeof CW.auth.apiFetch === 'function') {
      return CW.auth.apiFetch(url, opts);
    }
    if (!opts.credentials) opts.credentials = 'include';
    return fetch(url, opts);
  }

  // ── Manager toolbar state ──
  var _mgrFilter = '';  // '' = all
  var _mgrSearch = '';
    var _mgrSortBy = 'manual';
    var _mgrDragFname = '';
    var _mgrDropFname = '';
    var _mgrDropAfter = false;
    var _wfThumbBust = {};
    var _wfThumbBustSeq = 0;
    // Drag-detection for card clicks (prevent drag-to-scroll from triggering select)
    var _wfCardDownX = 0, _wfCardDownY = 0, _wfCardMoved = false;

  function _setWorkflowThumbnailBust(fname, rel) {
    var stamp = String(Date.now()) + '-' + (++_wfThumbBustSeq);
    if (fname) _wfThumbBust[fname] = stamp;
    if (rel) _wfThumbBust[rel] = stamp;
    return stamp;
  }

  function _workflowThumbnailUrl(rel, fname) {
    if (!rel) return '';
    var url = API + '/api/workflows/thumbnail/' + rel;
    var bust = _wfThumbBust[fname] || _wfThumbBust[rel] || '';
    return bust ? url + (url.indexOf('?') >= 0 ? '&' : '?') + 'v=' + encodeURIComponent(bust) : url;
  }

  function _latestWorkflowPreviewItems(items) {
    var previews = {};
    items = items || historyItems;
    for (var i = 0; i < items.length; i++) {
      var item = items[i] || {};
      var wf = item.workflow || '';
      if (!wf || previews[wf]) continue;
      if (item.thumb || item.filename) previews[wf] = item;
    }
    return previews;
  }

  function _workflowPreviewMediaType(item) {
    var explicit = String(item && (item.media_type || item.type) || '').toLowerCase();
    if (explicit === 'image' || explicit === 'video' || explicit === 'audio') return explicit;
    var filename = String(item && (item.filename || item.image || item.image_path || '') || '');
    if (/\.(wav|flac|mp3|m4a|aac|ogg|opus)(?:[?#].*)?$/i.test(filename)) return 'audio';
    if (/\.(mp4|webm|mov|m4v)(?:[?#].*)?$/i.test(filename)) return 'video';
    if (/\.(png|jpe?g|webp|gif|bmp|avif)(?:[?#].*)?$/i.test(filename)) return 'image';
    return '';
  }

  function _isWorkflowPreviewImagePath(path) {
    return /\.(png|jpe?g|webp|gif|bmp|avif)(?:[?#].*)?$/i.test(String(path || ''));
  }

  function _workflowPreviewImageUrl(item) {
    if (!item) return '';
    if (item.thumb) return API + '/api/thumbs/' + item.thumb;
    var mediaType = _workflowPreviewMediaType(item);
    var filename = item.filename || item.image || '';
    if (mediaType && mediaType !== 'image') return '';
    if (filename && _isWorkflowPreviewImagePath(filename)) return API + '/api/images/' + filename;
    return '';
  }

  function _isSensitiveWorkflowPreview(item, displayPrompt) {
    var protectionStatus = String(item && item.protection_status || '').toLowerCase();
    if (protectionStatus === 'protected' || protectionStatus === 'error' || protectionStatus === 'pending') return true;
    if (protectionStatus === 'safe') return false;
    var text = [
      displayPrompt,
      item && item.prompt,
      item && item.prompt_preview
    ].filter(Boolean).join(' ').toLowerCase();
    if (!text) return false;
    return /18\s*\+|18禁|r18|r-18|nsfw|nfsw|成人|成年|裸体|全裸|私处|乳头|生殖器|色情|情色|露点|\bsex\b|\bsexual\b|\bnude\b|\bnudity\b|\bporn\b|\berotic\b/.test(text);
  }

  function _workflowPreviewInfo(fname, meta, latestPreviews) {
    latestPreviews = latestPreviews || _latestWorkflowPreviewItems();
    var item = latestPreviews[fname] || null;
    var src = _workflowPreviewImageUrl(item);
    if (src) {
      return {
        src: src,
        sensitive: _isSensitiveWorkflowPreview(item, item.prompt || item.prompt_preview || ''),
      };
    }
    if (meta && meta.thumbnail) {
      return {
        src: _workflowThumbnailUrl(meta.thumbnail, fname),
        sensitive: false,
      };
    }
    return { src: '', sensitive: false };
  }

  function _workflowPreviewMarkup(info) {
    return info && info.src
      ? '<img src="' + escA(info.src) + '" loading="lazy" alt="" draggable="false">'
      : '<div class="wf-card-icon">' + CW.icon('workflow') + '</div>';
  }

  function refreshWorkflowPreviewFromJob(job) {
    if (!job || !job.workflow || !job.image) return;
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    var currentUid = currentUser && (currentUser.sub || currentUser.id);
    if (currentUser && job.user_id && String(job.user_id) !== String(currentUid || '')) return;
    if (!currentUser && job.user_id) return;

    var meta = (A._wfMeta || {})[job.workflow] || {};
    var info = _workflowPreviewInfo(job.workflow, meta, {});
    var jobSrc = _workflowPreviewImageUrl({
      thumb: job.thumb || '',
      filename: job.image || '',
      image: job.image || '',
      media_type: job.media_type || '',
    });
    if (jobSrc) {
      info.src = jobSrc;
      info.sensitive = _isSensitiveWorkflowPreview(job, job.prompt_preview || job.prompt || '');
    }
    var cards = document.querySelectorAll('.wf-card[data-name]');
    cards.forEach(function(card) {
      if (card.getAttribute('data-name') !== job.workflow) return;
      var preview = card.querySelector('.wf-card-preview');
      if (!preview) return;
      preview.classList.toggle('wf-sensitive', !!info.sensitive);
      preview.innerHTML = _workflowPreviewMarkup(info);
    });
  }

  async function _loadWorkflowPreviewItems() {
    try {
      const r = await authFetch(`${API}/api/workflows/previews`);
      const d = await r.json();
      if (d && d.ok && Array.isArray(d.data)) return d.data;
    } catch (e) {
      console.warn('load workflow previews failed, using loaded history:', e && e.message ? e.message : e);
    }
    return historyItems.slice();
  }

  function _workflowManagerThumbUrl(meta, fname) {
    return meta && meta.thumbnail ? _workflowThumbnailUrl(meta.thumbnail, fname || meta.filename || '') : '';
  }

  function workflowDisplayName(fname, meta) {
    meta = meta || ((A._wfMeta || {})[fname] || {});
    var custom = String((meta && meta.name) || '').trim();
    if (custom) return custom;
    return String(fname || '').replace(/\.json$/i, '');
  }

  window.CW._wfCardDown = function(e) {
    _wfCardDownX = e.clientX;
    _wfCardDownY = e.clientY;
    _wfCardMoved = false;
  };
  window.CW._wfCheckMove = function(e) {
    if (!_wfCardMoved && _wfCardDownX && _wfCardDownY) {
      var dx = Math.abs(e.clientX - _wfCardDownX);
      var dy = Math.abs(e.clientY - _wfCardDownY);
      if (dx > 5 || dy > 5) _wfCardMoved = true;
    }
    return _wfCardMoved;
  };

async function confirmWfDel() {
    if (!A._wfDelFilename) return;
    try {
      await fetch(API + '/api/workflows/' + encodeURIComponent(A._wfDelFilename), { method: 'DELETE' });
      delete A._wfMeta[A._wfDelFilename];
    } catch (e) {}
    closeWfDel();
    renderMgrFilterTabs();
    renderWfGrid();
    loadWorkflows();
  }

function closeWfDel() {
    $('#wfDelModal').classList.remove('open');
  }

function downloadWf(fname) {
    window.open(API + "/api/workflows/" + encodeURIComponent(fname) + "/download", "_blank");
}

function openWfDel(fname) {
    A._wfDelFilename = fname;
    const meta = A._wfMeta[fname] || {};
    const displayName = workflowDisplayName(fname, meta);
    $('#wfDelMsg').textContent = `确定要删除工作流「${displayName}」吗？此操作不可撤销。`;
    $('#wfDelModal').classList.add('open');
  }

function onWfThumbClick(fname) {
    A._wfEditFilename = fname;
    $('#wfEditThumbInput').click();
  }

  function syncWfThumbPreview(src) {
    const img = $('#wfEditThumbImg');
    const ph = $('#wfEditThumbPlaceholder');
    if (!img || !ph) return;
    if (src) {
      img.src = src;
      img.style.display = '';
      ph.style.display = 'none';
    } else {
      img.src = '';
      img.style.display = 'none';
      ph.style.display = '';
    }
  }

async function saveWfEdit() {
    if (!A._wfEditFilename) return;
    const name = $('#wfEditName').value.trim();
    const tags = [...$('#wfEditTags').querySelectorAll('.wf-edit-tag')].map((el) => el.dataset.tag);
    try {
      const r = await authFetch(API + '/api/workflows/meta/' + encodeURIComponent(A._wfEditFilename), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, tags }),
      });
      if (!r.ok) {
        const d = await r.json().catch(function() { return {}; });
        throw new Error(d.detail || '保存失败');
      }
      const saved = await r.json().catch(function() { return {}; });
      A._wfMeta[A._wfEditFilename] = Object.assign({}, A._wfMeta[A._wfEditFilename] || {}, saved || {}, { name, tags });
      CW.toast('工作流名称已保存', 'done');
    } catch (e) {
      CW.toast(e.message || '工作流保存失败', 'error');
      return;
    }
    closeWfEdit();
    renderWfGrid();
    // Also refresh main workflow grid if it shows names
    loadWfMeta();
    loadWorkflows();
  }

async function onWfThumbUpload(e) {
    if (!e || !e.target) return;
    const file = e.target.files[0];
    if (!file || !A._wfEditFilename) return;
    const fd = new FormData();
    fd.append('filename', A._wfEditFilename);
    fd.append('file', file);
    try {
      const r = await authFetch(API + '/api/workflows/meta/thumbnail', { method: 'POST', body: fd });
      if (!r.ok) {
        const d = await r.json().catch(function() { return {}; });
        throw new Error(d.detail || '缩略图上传失败');
      }
      const saved = await r.json().catch(function() { return {}; });
      if (!A._wfMeta[A._wfEditFilename]) A._wfMeta[A._wfEditFilename] = {};
      if (saved && saved.thumbnail) {
        A._wfMeta[A._wfEditFilename].thumbnail = saved.thumbnail;
      }
      var thumbRel = A._wfMeta[A._wfEditFilename].thumbnail || '';
      _setWorkflowThumbnailBust(A._wfEditFilename, thumbRel);
      syncWfThumbPreview(_workflowThumbnailUrl(thumbRel, A._wfEditFilename));
      renderWfGrid();
      loadWfMeta();
      loadWorkflows();
      CW.toast('缩略图已更新', 'done');
    } catch (e) {
      CW.toast(e.message || '缩略图上传失败', 'error');
    }
    e.target.value = '';
  }

function _isWfEditTagRemoveTarget(target) {
    return !!(target && target.closest && target.closest('.wf-edit-tag-remove'));
  }

function _clearWfEditTagDropMarks(tagsDiv) {
    tagsDiv.querySelectorAll('.wf-edit-tag.is-drag-over').forEach(function(tag) {
      tag.classList.remove('is-drag-over');
    });
  }

function _finishWfEditTagDrag(tagsDiv, tag) {
    if (tag) tag.classList.remove('is-dragging');
    tagsDiv.classList.remove('is-dragging');
    _clearWfEditTagDropMarks(tagsDiv);
  }

function _moveWfEditTagAtPoint(tagsDiv, tag, clientX, clientY) {
    var hit = document.elementFromPoint(clientX, clientY);
    var target = hit && hit.closest ? hit.closest('.wf-edit-tag') : null;
    _clearWfEditTagDropMarks(tagsDiv);
    if (!target || target === tag || target.parentElement !== tagsDiv) return false;

    target.classList.add('is-drag-over');
    var rect = target.getBoundingClientRect();
    var insertAfter = clientX > rect.left + rect.width / 2;
    tagsDiv.insertBefore(tag, insertAfter ? target.nextElementSibling : target);
    return true;
  }

function _setWfEditTagValue(span, value) {
    value = String(value || '').trim();
    span.dataset.tag = value;
    span.draggable = true;
    span.classList.remove('is-editing');
    span.title = '双击编辑标签，拖动调整标签顺序';
    span.innerHTML = `${escH(value)} <span class="wf-edit-tag-remove" data-tag="${escA(value)}">${CW.icon('x')}</span>`;

    const removeBtn = span.querySelector('.wf-edit-tag-remove');
    if (!removeBtn) return;
    removeBtn.addEventListener('click', function(event) {
      event.stopPropagation();
      span.remove();
    });
    removeBtn.addEventListener('dragstart', function(event) {
      event.preventDefault();
    });
  }

function _beginWfEditTagRename(tagsDiv, span) {
    if (!span || span.classList.contains('is-editing')) return;
    var original = String(span.dataset.tag || '').trim();
    var input = document.createElement('input');
    input.type = 'text';
    input.className = 'wf-edit-tag-edit-input';
    input.value = original;
    input.setAttribute('aria-label', '编辑工作流标签');
    input.setAttribute('spellcheck', 'false');
    span.classList.add('is-editing');
    span.draggable = false;
    span.innerHTML = '';
    span.appendChild(input);

    var finished = false;
    var finish = function(commit) {
      if (finished) return;
      var next = String(input.value || '').trim();
      if (commit && !next) {
        if (window.CW && CW.toast) CW.toast('标签不能为空', 'warn');
        input.focus();
        return;
      }
      if (commit && next !== original) {
        var duplicate = Array.from(tagsDiv.querySelectorAll('.wf-edit-tag')).some(function(tag) {
          return tag !== span && String(tag.dataset.tag || '').trim() === next;
        });
        if (duplicate) {
          if (window.CW && CW.toast) CW.toast('标签已存在', 'warn');
          input.focus();
          input.select();
          return;
        }
      }
      finished = true;
      _setWfEditTagValue(span, commit ? next : original);
    };

    input.addEventListener('keydown', function(event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        finish(true);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        finish(false);
      }
    });
    input.addEventListener('blur', function() {
      finish(true);
    });
    input.addEventListener('click', function(event) {
      event.stopPropagation();
    });
    input.addEventListener('pointerdown', function(event) {
      event.stopPropagation();
    });
    setTimeout(function() {
      if (!input.isConnected || finished) return;
      input.focus();
      input.select();
    }, 0);
  }

function _createWfEditTag(tagsDiv, value) {
    const span = document.createElement('span');
    span.className = 'wf-edit-tag';
    _setWfEditTagValue(span, value);
    span.addEventListener('dblclick', function(event) {
      if (_isWfEditTagRemoveTarget(event.target)) return;
      event.preventDefault();
      event.stopPropagation();
      _beginWfEditTagRename(tagsDiv, span);
    });

    span.addEventListener('dragstart', function(event) {
      if (span.classList.contains('is-editing') || _isWfEditTagRemoveTarget(event.target)) {
        event.preventDefault();
        return;
      }
      span.classList.add('is-dragging');
      tagsDiv.classList.add('is-dragging');
      if (event.dataTransfer) {
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', span.dataset.tag || '');
      }
    });
    span.addEventListener('dragover', function(event) {
      var activeTag = tagsDiv.querySelector('.wf-edit-tag.is-dragging');
      if (!activeTag || activeTag === span) return;
      event.preventDefault();
      _moveWfEditTagAtPoint(tagsDiv, activeTag, event.clientX, event.clientY);
    });
    span.addEventListener('drop', function(event) {
      var activeTag = tagsDiv.querySelector('.wf-edit-tag.is-dragging');
      if (!activeTag) return;
      event.preventDefault();
      _moveWfEditTagAtPoint(tagsDiv, activeTag, event.clientX, event.clientY);
      _finishWfEditTagDrag(tagsDiv, activeTag);
    });
    span.addEventListener('dragend', function() {
      _finishWfEditTagDrag(tagsDiv, span);
    });

    span.addEventListener('pointerdown', function(event) {
      if (span.classList.contains('is-editing') || event.pointerType === 'mouse' || _isWfEditTagRemoveTarget(event.target)) return;
      var state = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        dragging: false,
      };
      var onMove = function(moveEvent) {
        if (moveEvent.pointerId !== state.pointerId) return;
        if (!state.dragging) {
          var moved = Math.hypot(moveEvent.clientX - state.startX, moveEvent.clientY - state.startY);
          if (moved < 6) return;
          state.dragging = true;
          span.classList.add('is-dragging');
          tagsDiv.classList.add('is-dragging');
          if (span.setPointerCapture) {
            try { span.setPointerCapture(state.pointerId); } catch (err) {}
          }
        }
        moveEvent.preventDefault();
        _moveWfEditTagAtPoint(tagsDiv, span, moveEvent.clientX, moveEvent.clientY);
      };
      var onEnd = function(endEvent) {
        if (endEvent.pointerId !== state.pointerId) return;
        if (state.dragging) _finishWfEditTagDrag(tagsDiv, span);
        document.removeEventListener('pointermove', onMove);
        document.removeEventListener('pointerup', onEnd);
        document.removeEventListener('pointercancel', onEnd);
      };
      document.addEventListener('pointermove', onMove, { passive: false });
      document.addEventListener('pointerup', onEnd);
      document.addEventListener('pointercancel', onEnd);
    });
    return span;
  }

function onAddWfTag(val) {
    if (!val || !val.trim()) return;
    val = val.trim();
    const tagsDiv = $('#wfEditTags');
    // Prevent duplicates
    const existing = [...tagsDiv.querySelectorAll('.wf-edit-tag')].map((el) => el.dataset.tag);
    if (existing.includes(val)) return;
    tagsDiv.appendChild(_createWfEditTag(tagsDiv, val));
    // Add to datalist if not already there
    var dl = document.getElementById('wfEditTagSuggest');
    if (dl) {
      var exists = Array.from(dl.options).some(function(o) { return o.value === val; });
      if (!exists) {
        var opt = document.createElement('option');
        opt.value = val;
        dl.appendChild(opt);
      }
    }
  }

function closeWfEdit() {
    $('#wfEditModal').classList.remove('open');
    // Refresh management grid and filter tags after tag edit
    renderMgrFilterTabs();
    renderWfGrid();
  }

function openWfEdit(fname) {
    const meta = A._wfMeta[fname] || {};
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    var isAdmin = !!(currentUser && currentUser.role === 'admin');
    var currentUid = currentUser ? String(currentUser.sub || currentUser.id || '') : '';
    var canManage = !!(isAdmin || (currentUid && String(meta.owner_id || '') === currentUid));
    if (!canManage) {
      CW.toast('你没有权限编辑该工作流', 'warn');
      return;
    }
    A._wfEditFilename = fname;
    $('#wfEditTitle').textContent = '编辑 ' + workflowDisplayName(fname, meta);
    $('#wfEditName').value = String(meta.name || '').trim();
    // Render tags
    const tagsDiv = $('#wfEditTags');
    tagsDiv.innerHTML = '';
    (meta.tags || []).forEach((t) => {
      tagsDiv.appendChild(_createWfEditTag(tagsDiv, t));
    });
    // Thumbnail
    const thumbUrl = meta.thumbnail ? _workflowThumbnailUrl(meta.thumbnail, fname) : '';
    syncWfThumbPreview(thumbUrl);
    // Clear tag input
    var tagInput = $('#wfEditTagInput');
    if (tagInput) tagInput.value = '';
    // Load versions
    loadWfVersions(fname);
    // Setup version upload handler
    var vFileInput = $('#wfEditVersionFile');
    if (vFileInput && !vFileInput._bound) {
      vFileInput._bound = true;
      vFileInput.addEventListener('change', async function(e) {
        var file = e.target.files[0];
        if (!file || !A._wfEditFilename) return;
        var fd = new FormData();
        fd.append('file', file);
        try {
          var r = await fetch(API + '/api/workflows/' + encodeURIComponent(A._wfEditFilename) + '/upload-version', { method: 'POST', body: fd });
          if (!r.ok) { var d = await r.json(); throw new Error(d.detail || 'Upload failed'); }
          var d = await r.json();
          alert('版本 ' + d.version + ' 上传成功');
          loadWfVersions(A._wfEditFilename);
          loadWorkflows(); // refresh field cache
        } catch (e) { alert('上传失败: ' + e.message); }
        e.target.value = '';
      });
    }
    $('#wfEditModal').classList.add('open');
    // Focus tag input
    setTimeout(function() {
      var ti = $('#wfEditTagInput');
      if (ti) ti.focus();
    }, 100);
  }

function _tagCls(t) {
    if (t === '图生图') return 'i2i';
    if (t === '文生图') return 't2i';
    if (t === '放大') return 'cat';
    if (t === '文生视频') return 't2v';
    if (t === '图生视频') return 'i2v';
    if (t === '视频(MMX-H3)' || t === '视频(LTX)' || t === '视频（其他）') return 'video';
    if (/视频/.test(t)) return 'video';
    return 'res';
  }

  function _mgrSortEntries(entries) {
    entries.sort(function(a, b) {
      var oa = (a[1] && a[1].sort_order != null) ? Number(a[1].sort_order) : 9999;
      var ob = (b[1] && b[1].sort_order != null) ? Number(b[1].sort_order) : 9999;
      if (isNaN(oa)) oa = 9999;
      if (isNaN(ob)) ob = 9999;
      if (oa !== ob) return oa - ob;
      return a[0].localeCompare(b[0], 'zh', { numeric: true, sensitivity: 'base' });
    });
    return entries;
  }

  function _mgrVisibleEntries() {
    var entries = Object.entries(A._wfMeta || {});
    if (_mgrFilter) {
      entries = entries.filter(function(e) {
        return _getPrimaryTag(e[0], e[1]) === _mgrFilter;
      });
    }
    if (_mgrSearch) {
      var q = _mgrSearch.toLowerCase();
      entries = entries.filter(function(e) {
        var fname = String(e[0] || '').toLowerCase();
        var meta = e[1] || {};
        var display = workflowDisplayName(e[0], meta).toLowerCase();
        var tags = (meta.tags || []).join(' ').toLowerCase();
        return fname.indexOf(q) >= 0 || display.indexOf(q) >= 0 || tags.indexOf(q) >= 0;
      });
    }
    return _mgrSortEntries(entries);
  }

  function renderMgrFilterTabs() {
    var tabsEl = $('#wfMgrFilterTabs');
    if (!tabsEl) return;
    var entries = Object.entries(A._wfMeta || {});
    var tagCounts = {};
    tagCounts['全部'] = entries.length;
    for (var i = 0; i < entries.length; i++) {
      var fname = entries[i][0];
      var meta = entries[i][1];
      var mainTag = _getPrimaryTag(fname, meta);
      if (mainTag) tagCounts[mainTag] = (tagCounts[mainTag] || 0) + 1;
    }
    var tagOrder = ['全部', '文生图', '图生图', '放大', '文生视频', '图生视频', '其他'];
    var allTags = Object.keys(tagCounts);
    allTags.sort(function(a, b) {
      if (a === '全部') return -1;
      if (b === '全部') return 1;
      var ai = tagOrder.indexOf(a), bi = tagOrder.indexOf(b);
      if (ai >= 0 && bi >= 0) return ai - bi;
      if (ai >= 0) return -1;
      if (bi >= 0) return 1;
      return a.localeCompare(b, 'zh');
    });
    var html = '';
    for (var k = 0; k < allTags.length; k++) {
      var t = allTags[k];
      var active = _mgrFilter === t || (t === '全部' && !_mgrFilter);
      html += '<button class="wf-mgr-filter-tab' + (active ? ' active' : '') + '" data-mgr-tag="' + escA(t) + '" onclick="CW.mgrFilterTag(\'' + escA(t) + '\')">' + escH(t) + '<span class="count">' + tagCounts[t] + '</span></button>';
    }
    tabsEl.innerHTML = html;
  }

  function _getPrimaryTag(fname, meta) {
    return _primaryWorkflowTag(fname, meta);
  }

  function _primaryWorkflowTag(fname, meta) {
    meta = meta || {};
    var tags = meta.tags || [];
    var typeTag = window.CW.getWFType(fname);
    // Keep video family classification stable even when an older metadata
    // row still has 文生图/图生图/视频制作 as its first tag.
    if (typeTag && /^视频/.test(typeTag.text)) return typeTag.text;
    return tags[0] || (typeTag ? typeTag.text : '其他');
  }

  function mgrFilterTag(tag) {
    _mgrFilter = (tag === '全部') ? '' : tag;
    renderMgrFilterTabs();
    renderWfGrid();
  }

function _patchWfMgrGrid(grid, html) {
    var tpl = document.createElement('template');
    tpl.innerHTML = html;
    var next = Array.prototype.slice.call(tpl.content.children);
    var oldByKey = {};
    Array.prototype.slice.call(grid.children).forEach(function(child) {
      var key = child.getAttribute && child.getAttribute('data-fname');
      if (key) oldByKey[key] = child;
    });
    next.forEach(function(newChild) {
      var key = newChild.getAttribute('data-fname');
      var oldChild = key ? oldByKey[key] : null;
      if (oldChild) {
        delete oldByKey[key];
        if (oldChild.outerHTML !== newChild.outerHTML) {
          oldChild.replaceWith(newChild);
          newChild.classList.add('is-entering');
          requestAnimationFrame(function() { newChild.classList.remove('is-entering'); });
        } else {
          grid.appendChild(oldChild);
        }
      } else {
        newChild.classList.add('is-entering');
        grid.appendChild(newChild);
        requestAnimationFrame(function() { newChild.classList.remove('is-entering'); });
      }
    });
    Object.keys(oldByKey).forEach(function(key) {
      var oldChild = oldByKey[key];
      oldChild.classList.add('is-exiting');
      setTimeout(function() { if (oldChild.parentNode) oldChild.remove(); }, 180);
    });
  }

function renderWfGrid() {
    const grid = $('#wfOverlayGrid');
    const empty = $('#wfOverlayEmpty');
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    var isAdmin = !!(currentUser && currentUser.role === 'admin');
    var currentUid = currentUser ? String(currentUser.sub || currentUser.id || '') : '';
    var entries = _mgrVisibleEntries();
    if (!entries.length) {
      grid.innerHTML = '';
      empty.style.display = '';
      return;
    }
    empty.style.display = 'none';

    let html = '';
    for (var _mi = 0; _mi < entries.length; _mi++) {
      var fname = entries[_mi][0], meta = entries[_mi][1];
      var canManage = !!(isAdmin || (currentUid && String(meta.owner_id || '') === currentUid));
      const displayName = workflowDisplayName(fname, meta);
      const tags = meta.tags || [];
      const thumbUrl = _workflowManagerThumbUrl(meta, fname);
      const newBadge = meta.is_new ? '<span class="wf-new-badge wf-new-badge-inline" title="最近 7 天更新或新增" aria-label="最近 7 天更新或新增">NEW</span>' : '';
      const sharedTag = meta.shared ? '<span class="wf-mgr-tag res">共享</span>' : '';
      const tagHtml = tags.map(function(t) {
        return '<span class="wf-mgr-tag ' + _tagCls(t) + '">' + escH(t) + '</span>';
      }).join('');
      var _pcat = _getPrimaryTag(fname, meta);
      html += '<div class="wf-mgr-card" data-fname="' + escA(fname) + '" data-cat="' + escA(_pcat) + '" data-is-new="' + (meta.is_new ? 'true' : 'false') + '" ondragover="WF_MGR._mgrDragOver(event)" ondragleave="WF_MGR._mgrDragLeave(event)" ondrop="WF_MGR._mgrDrop(event)">' +
      (canManage ? '<div class="wf-mgr-drag" draggable="true" ondragstart="WF_MGR._mgrDragStart(event)" ondragend="WF_MGR._mgrDragEnd(event)" ontouchstart="WF_MGR._touchDragStart(event)" ontouchmove="WF_MGR._touchDragMove(event)" ontouchend="WF_MGR._touchDragEnd(event)" title="拖拽排序">⠿</div>' : '<div class="wf-mgr-drag is-disabled" title="无排序权限">⠿</div>') +
      '<div class="wf-mgr-card-thumb' + (canManage ? '' : ' is-readonly') + '"' + (canManage ? ' onclick="CW.onWfThumbClick(\'' + escA(fname) + '\')"' : '') + '>' +
        (thumbUrl ? '<img src="' + thumbUrl + '" alt="">' : '<div class="wf-mgr-card-thumb-placeholder">'+CW.icon('camera')+'</div>') +
      '</div>' +
      '<div class="wf-mgr-card-body">' +
        '<div class="wf-mgr-info">' +
          '<div class="wf-mgr-card-name" title="' + escA(displayName) + '">' + escH(displayName) + newBadge + ' ' + ((tagHtml || sharedTag) ? '<span class="wf-mgr-tags">' + tagHtml + sharedTag + '</span>' : '') + '</div>' +
          '<div class="wf-mgr-card-filename" title="' + escA(fname) + '">' + escH(fname) + '</div>' +
        '</div>' +
        '<div class="wf-mgr-card-actions">' +
          (canManage ? '<button class="wf-mgr-btn" onclick="CW.openWfEdit(\'' + escA(fname) + '\')">'+CW.icon('pencil')+' 编辑</button>' : '') +
          (canManage ? '<button class="wf-mgr-btn" onclick="CW.openNodeEditor(\'' + escA(fname) + '\')">'+CW.icon('settings')+' 节点</button>' : '') +
          '<button class="wf-mgr-btn" onclick="CW.downloadWf(\'' + escA(fname) + '\')">'+CW.icon('download')+' 下载</button>' +
          (isAdmin ? '<button class="wf-mgr-btn wf-share-btn ' + (meta.shared ? 'is-shared' : 'is-private') + '" title="' + (meta.shared ? '点击取消共享' : '点击设为共享') + '" onclick="CW.toggleWfShare(\'' + escA(fname) + '\',' + (!meta.shared) + ')">' + CW.icon('share') + (meta.shared ? ' 已共享' : ' 未共享') + '</button>' : '') +
          (canManage ? '<button class="wf-mgr-btn danger" onclick="CW.openWfDel(\'' + escA(fname) + '\')">'+CW.icon('trash-2')+' 删除</button>' : '') +
        '</div>' +
      '</div>' +
    '</div>';
    }
    _patchWfMgrGrid(grid, html);
  }

  function _updateWfShareCard(fname) {
    var card = document.querySelector('.wf-mgr-card[data-fname="' + fname.replace(/"/g, '\\"') + '"]');
    if (!card) return;
    var meta = (A._wfMeta && A._wfMeta[fname]) || {};
    var shared = !!meta.shared;
    var shareBtn = card.querySelector('.wf-share-btn');
    if (shareBtn) {
      shareBtn.classList.toggle('is-shared', shared);
      shareBtn.classList.toggle('is-private', !shared);
      shareBtn.title = shared ? '点击取消共享' : '点击设为共享';
      shareBtn.innerHTML = CW.icon('share') + (shared ? ' 已共享' : ' 未共享');
      shareBtn.setAttribute('onclick', "CW.toggleWfShare('" + escA(fname) + "'," + (!shared) + ")");
    }
    var nameRow = card.querySelector('.wf-mgr-card-name');
    var tagsWrap = nameRow ? nameRow.querySelector('.wf-mgr-tags') : null;
    if (!nameRow) return;
    var sharedTag = tagsWrap ? Array.from(tagsWrap.querySelectorAll('.wf-mgr-tag')).find(function(el) {
      return (el.textContent || '').trim() === '共享';
    }) : null;
    if (shared) {
      if (!tagsWrap) {
        tagsWrap = document.createElement('span');
        tagsWrap.className = 'wf-mgr-tags';
        nameRow.appendChild(document.createTextNode(' '));
        nameRow.appendChild(tagsWrap);
      }
      if (!sharedTag) {
        sharedTag = document.createElement('span');
        sharedTag.className = 'wf-mgr-tag res';
        sharedTag.textContent = '共享';
        tagsWrap.appendChild(sharedTag);
      }
    } else if (sharedTag) {
      sharedTag.remove();
      if (tagsWrap && !tagsWrap.children.length) tagsWrap.remove();
    }
  }

async function loadWfMeta() {
    try {
      const r = await authFetch(API + '/api/workflows/meta');
      A._wfMeta = await r.json();
    } catch (e) {
      A._wfMeta = {};
    }
    renderMgrFilterTabs();
    renderWfGrid();
  }

async function removeWfDir(path) {
    if (!confirm(`移除目录？\n${path}\n\n（不会删除目录中的文件）`)) return;
    try {
      const r = await fetch(API + `/api/workflow-dirs?path=${encodeURIComponent(path)}`, { method: 'DELETE' });
      if (!r.ok) {
        const d = await r.json();
        throw new Error(d.detail || '移除失败');
      }
      loadWfDirs();
      loadWorkflows();
    } catch (e) {
      alert('移除失败: ' + e.message);
    }
  }

async function addWfDir() {
    const input = $('#wfDirInput');
    if (!input) return;
    const path = input.value.trim();
    if (!path) return;
    try {
      const r = await fetch(API + '/api/workflow-dirs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path }),
      });
      if (!r.ok) {
        const d = await r.json();
        throw new Error(d.detail || '添加失败');
      }
      hideAddDir();
      loadWfDirs();
      loadWorkflows();
    } catch (e) {
      alert('添加失败: ' + e.message);
    }
  }

function hideAddDir() {
    const el = $('#wfDirsAdd');
    if (el) {
      el.style.display = 'none';
      $('#wfDirInput').value = '';
    }
  }

function showAddDir() {
    const el = $('#wfDirsAdd');
    if (el) {
      el.style.display = 'flex';
      $('#wfDirInput').focus();
    }
  }

async function loadWfDirs() {
    try {
      const r = await authFetch(API + '/api/workflow-dirs');
      const dirs = await r.json();
      const list = $('#wfDirsList');
      if (!list) return;
      list.innerHTML = dirs
        .map((d) => {
          const escPath = escA(d.path);
          const status = d.exists
            ? `<span class="wf-dir-count">${d.count} workflows</span>`
            : `<span class="wf-dir-missing">${CW.icon('alert-triangle')} 不存在</span>`;
          const delBtn =
            dirs.length > 1
              ? `<button class="wf-dir-del" onclick="CW.removeWfDir('${escPath}')" title="移除">${CW.icon('x')}</button>`
              : '';
          return `<div class="wf-dir-item">
        <span class="wf-dir-path" title="${escPath}">${escH(d.path)}</span>
        ${status}
        ${delBtn}
      </div>`;
        })
        .join('');
    } catch (e) {
      console.error('loadWfDirs:', e);
    }
  }

function closeWfMgr() {
    $('#wfOverlay').classList.remove('open');
    // Sync selection bar tabs after management changes
    _syncSelectionBar();
  }

  function _syncSelectionBar() {
    // Keep manager close lightweight; do not refresh history/workflow grids here.
    renderMgrFilterTabs();
  }

function openWfMgr() {
    $('#wfOverlay').classList.add('open');
    if (window.CW && CW.showWfTab) CW.showWfTab();
    else { loadWfMeta(); }
    // Populate device select for sync
    _populateSyncDevice();
  }

  async function _populateSyncDevice() {
    var sel = $('#wfMgrDeviceSelect');
    if (!sel) return;
    try {
      var r = await authFetch(API + '/api/nodes');
      var d = await r.json();
      if (!d.ok) return;
      sel.innerHTML = '<option value="">选择设备...</option>';
      for (var n of d.data) {
        if (n.connection === 'local') continue;
        var opt = document.createElement('option');
        opt.value = n.id;
        opt.textContent = n.name + ' (' + n.connection + ')';
        sel.appendChild(opt);
      }
    } catch (e) { /* ignore */ }
  }

async function delWF(name) {
    if (!confirm(`删除 ${name}？`)) return;
    await fetch(`${API}/api/workflows/${encodeURIComponent(name)}`, { method: 'DELETE' });
    if (A.currentWF === name) A.currentWF = null;
    loadWorkflows();
  }

async function uploadWF(file) {
    if (!file.name.endsWith('.json')) {
      alert('需要 .json 文件');
      return;
    }
    const fd = new FormData();
    fd.append('file', file);
    try {
      const r = await fetch(`${API}/api/workflows/upload`, { method: 'POST', body: fd });
      if (!r.ok) {
        const d = await r.json();
        throw new Error(d.detail || '上传失败');
      }
      loadWorkflows();
    } catch (e) {
      alert('上传失败: ' + e.message);
    }
  }

  function toggleWfShare(fname, shared) {
    authFetch(API + '/api/workflows/meta/' + encodeURIComponent(fname), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shared: shared })
    }).then(function(r) {
      if (!r.ok) return r.json().then(function(d) { throw new Error(d.detail || '操作失败'); });
      return r.json();
    }).then(function(saved) {
      if (!A._wfMeta[fname]) A._wfMeta[fname] = {};
      A._wfMeta[fname] = Object.assign({}, A._wfMeta[fname], saved || {});
      if (!!A._wfMeta[fname].shared !== !!shared) {
        throw new Error('共享状态未保存，请刷新后重试');
      }
      _updateWfShareCard(fname);
    }).then(function() {
      CW.toast(shared ? '工作流已共享' : '已取消共享', 'done');
    }).catch(function(e) {
      CW.toast(e.message || '共享状态保存失败，请确认当前账号是管理员', 'error');
    });
  }

function _applyTabFilter() {
    const tab = A._currentTab || '全部';
    [...$$('.wf-card')].forEach((el) => {
      if (tab === '全部') { el.style.display = ''; return; }
      const cat = el.dataset.cat || '';
      // Tabs represent the primary workflow category. Secondary tags remain
      // visible on cards but must not duplicate test/video cards into image
      // categories such as 图生图 or 文生图.
      el.style.display = cat === tab ? '' : 'none';
    });
  }

function switchTab(tab) {
    A._currentTab = tab || '全部';
    // Update active tab button
    $$('.wf-tab').forEach((el) => el.classList.toggle('active', el.dataset.tab === tab));
    _applyTabFilter();
  }

function clearWF() {
    A.currentWF = '';
    highlightWF();
    var genTitle = $('#genTitle');
    var genForm = $('#genForm');
    var genFooter = $('.gen-footer');
    if (genTitle) genTitle.style.display = 'none';
    if (genForm) {
      genForm.style.display = 'none';
      genForm.classList.remove('mobile-open');
    }
    if (genFooter) {
      genFooter.style.display = 'none';
      genFooter.classList.remove('mobile-open');
    }
  }

function highlightWF() {
    $$('.wf-card').forEach((el) => el.classList.toggle('active', el.dataset.name === A.currentWF));
  }

function _isInView(el, container) {
  var cr = el.getBoundingClientRect();
  var vr = container.getBoundingClientRect();
  return cr.right <= vr.right && cr.left >= vr.left && cr.bottom <= vr.bottom && cr.top >= vr.top;
}


async function selectWF(name) {
    A.currentWF = name;
    try {
      localStorage.setItem('cw:lastWF', name);
    } catch {}
    highlightWF();
    // Switch tab to match this workflow category
    var grid = $('#wfGrid');
    var snapType = grid ? grid.style.scrollSnapType : '';
    if (grid) grid.style.scrollSnapType = 'none';
    var _tag = window.CW.wfTag(name, (A._wfMeta[name] || {}).tags);
    if (_tag && window.CW.switchTab) window.CW.switchTab(_tag.text);
    // Scroll active card into view (wait for layout after tab switch)
    requestAnimationFrame(function() {
      var ac = $$('.wf-card.active')[0];
      if (ac) {
        if (grid && !_isInView(ac, grid)) {
          ac.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'center' });
        }
      }
      if (grid) grid.style.scrollSnapType = snapType || '';
    });
    // Show gen section when workflow is selected
    var genTitle = $('#genTitle');
    var genForm = $('#genForm');
    var genFooter = $('.gen-footer');
    var displayName = workflowDisplayName(name, A._wfMeta[name] || {});
    if (genTitle) {
      var genTitleText = $('#genTitleText');
      genTitle.style.display = '';
      genTitle.classList.add('is-open');
      if (genTitleText) {
        genTitleText.textContent = displayName + ' 任务面板';
      } else {
        genTitle.textContent = displayName + ' 任务面板';
      }
      var genArrow = $('#genArrow');
      if (genArrow) genArrow.textContent = '\u25B4';
    }
    if (genForm) {
      genForm.style.display = '';
      genForm.classList.add('mobile-open');
    }
    if (genFooter) {
      genFooter.style.display = '';
      genFooter.classList.add('mobile-open');
    }
    const ws = $('#wfSummary');
    if (ws) ws.textContent = displayName;
    try {
      // Preserve uploaded reference materials (image / video / audio) across the
      // form rebuild — otherwise switching workflows silently drops them.
      var _savedRefVal = $('#refImageValue')?.value || '';
      var _savedRefSrc = $('#refImagePreview')?.src || '';
      var _savedVideoVal = $('#refVideoValue')?.value || '';
      var _savedVideoSrc = $('#refVideoPreview')?.src || '';
      var _savedAudioVal = $('#refAudioValue')?.value || '';
      var _savedAudioSrc = $('#refAudioPreview')?.src || '';
      var _savedAudioName = $('#refAudioName')?.textContent || '';
      const r = await authFetch(`${API}/api/workflows/${encodeURIComponent(name)}/fields`);
      const d = await r.json().catch(function() { return {}; });
      if (!r.ok) {
        throw new Error(d.detail || ('工作流参数加载失败（HTTP ' + r.status + '）'));
      }
      const fields = d.fields || [];
      window.__APP__._wfFieldWorkflow = name;
      window.__APP__._wfFieldMeta = fields.map((f) => ({
        key: f.node_id + '::' + f.field,
        node_id: f.node_id,
        class_type: f.class_type,
        field: f.field,
        zone: f.zone,
        visible: f.visible !== false,
        type: f.type,
        label: f.label,
        value: f.value,
        role: f.role,
        options: f.options,
        step: f.step,
        min: f.min,
        max: f.max,
        order: f.order,
      }));
      if (window.CW.renderAdvFields) window.CW.renderAdvFields(fields);
      // Quick form is dynamically built from workflow fields
      if (window.CW.renderQuickForm) { try { window.CW.renderQuickForm(fields); } catch(e) { console.error('renderQuickForm error:', e); } }
      // Restore reference image if the new workflow has a LoadImage field
      var _newRefInput = $('#refImageValue');
      if (_newRefInput && _savedRefVal) {
        _newRefInput.value = _savedRefVal;
        var _preview = $('#refImagePreview');
        var _ph = $('#refImagePlaceholder');
        if (_preview) { _preview.src = _savedRefSrc || (API + '/api/input-image/' + encodeURIComponent(_savedRefVal)); _preview.style.display = ''; }
        if (_ph) _ph.style.display = 'none';
      }
      // Restore reference video if the new workflow has a reference-video field
      var _newVideoInput = $('#refVideoValue');
      if (_newVideoInput && _savedVideoVal) {
        _newVideoInput.value = _savedVideoVal;
        var _vPrev = $('#refVideoPreview');
        var _vPh = $('#refVideoPlaceholder');
        if (_vPrev) {
          _vPrev.src = _savedVideoSrc || (API + '/api/input-video/' + encodeURIComponent(_savedVideoVal));
          _vPrev.style.display = '';
          _vPrev.classList.remove('hidden');
          if (_vPrev.load) _vPrev.load();
        }
        if (_vPh) _vPh.style.display = 'none';
      }
      // Restore reference audio if the new workflow has a reference-audio field
      var _newAudioInput = $('#refAudioValue');
      if (_newAudioInput && _savedAudioVal) {
        _newAudioInput.value = _savedAudioVal;
        var _aPrev = $('#refAudioPreview');
        var _aPh = $('#refAudioPlaceholder');
        var _aActions = $('#refAudioActions');
        var _aName = $('#refAudioName');
        if (_aPrev) {
          _aPrev.src = _savedAudioSrc || (API + '/api/input-audio/' + encodeURIComponent(_savedAudioVal));
          _aPrev.style.display = '';
          _aPrev.classList.remove('hidden');
          if (_aPrev.load) _aPrev.load();
        }
        if (_aActions) _aActions.classList.remove('hidden');
        if (_aName) _aName.textContent = _savedAudioName || _savedAudioVal;
        if (_aPh) _aPh.style.display = 'none';
      }
    } catch (e) {
      console.error('selectWF:', e);
      // Never leave controls from the previous workflow visible after a
      // permission/network failure.  Stale controls can submit values for a
      // different graph and are especially confusing for H3 variants.
      window.__APP__._wfFieldWorkflow = name;
      window.__APP__._wfFieldMeta = [];
      if (window.CW.renderAdvFields) window.CW.renderAdvFields([]);
      if (window.CW.renderQuickForm) window.CW.renderQuickForm([]);
      if (window.CW.toast) window.CW.toast(e.message || '工作流参数加载失败', 'error');
    }
  }

async function loadWorkflows() {
    if (_loadWorkflowsPromise) return _loadWorkflowsPromise;
    _loadWorkflowsPromise = (async function() {
    try {
      const [r, metaR, previewItems] = await Promise.all([
        authFetch(`${API}/api/workflows`),
        authFetch(`${API}/api/workflows/meta`),
        _loadWorkflowPreviewItems()
      ]);
      const wfs = await r.json();
      var cloudCards = [];
      try {
        var cloudResponse = await authFetch(`${API}/api/generation-cards`);
        if (cloudResponse.ok) {
          var cloudPayload = await cloudResponse.json();
          cloudCards = (Array.isArray(cloudPayload.items) ? cloudPayload.items : []).filter(function(card) {
            // A legacy card can remain in the database after its connection is
            // converted from dual-key to a single Token Plan key. Keep it
            // visible in API management, but never offer an unsupported card
            // in the generation picker.
            return card.enabled !== false && card.available !== false;
          });
        }
      } catch (cloudError) {
        console.warn('cloud generation cards unavailable:', cloudError && cloudError.message ? cloudError.message : cloudError);
      }
      try {
        A._wfMeta = await metaR.json();
      } catch (e) {
        A._wfMeta = {};
      }
      // Sort wfs by manual sort_order from _wfMeta
      wfs.sort(function(a, b) {
        var oa = ((A._wfMeta[a.name] || {}).sort_order != null) ? A._wfMeta[a.name].sort_order : 9999;
        var ob = ((A._wfMeta[b.name] || {}).sort_order != null) ? A._wfMeta[b.name].sort_order : 9999;
        if (oa !== ob) return oa - ob;
        return a.name.localeCompare(b.name);
      });
      var wfCountEl = $('#wfCount');
      if (wfCountEl) wfCountEl.textContent = `(${wfs.length + cloudCards.length})`;
      const grid = $('#wfGrid');
      if (!wfs.length && !cloudCards.length) {
        grid.innerHTML =
          '<div class="wf-empty">无 workflow</div>';
        return;
      }
      // Count history items per workflow + find latest current-user preview per workflow
      const wfCounts = {};
      const latestPreviews = _latestWorkflowPreviewItems(previewItems);
      for (const h of previewItems) {
        const wf = h.workflow || '';
        wfCounts[wf] = Math.max(wfCounts[wf] || 0, Number(h.workflow_count || 0) || 1);
      }
      // Build wfTagMap BEFORE card loop (first tag = primary category)
      const PRIORITY_TAGS = ['文生图', '图生图', '视频(MMX-H3)', '视频(LTX)', '视频（其他）', '文生视频', '图生视频', '放大'];
      const wfTagMap = {};
      const wfAllTags = {};
      wfs.forEach(w => {
        const meta = A._wfMeta[w.name] || {};
        const tags = meta.tags || [];
        const mainTag = _primaryWorkflowTag(w.name, meta);
        wfTagMap[w.name] = mainTag;
        wfAllTags[w.name] = tags;
      });
      // Tag color scheme (const avoids TDZ/hoisting issues)
      var _tagColor = function(t) {
        if (t === '图生图') return 'wf-tag-i2i';
        if (t === '文生图') return 'wf-tag-t2i';
        if (t === '文生视频') return 'wf-tag-t2v';
        if (t === '图生视频') return 'wf-tag-i2v';
        if (/视频/.test(t)) return 'wf-tag-video';
        if (t === '放大') return 'wf-tag-cat';
        if (/^\d+K$/.test(t)) return 'wf-tag-res';
        return '';
      };
      let cards = wfs
        .map((w) => {
          const meta = A._wfMeta[w.name] || {};
          const displayName = workflowDisplayName(w.name, meta);
          const count = wfCounts[w.name] || 0;
          const previewInfo = _workflowPreviewInfo(w.name, meta, latestPreviews);
          const previewImg = _workflowPreviewMarkup(previewInfo);
          const catText = wfTagMap[w.name] || '其他';
          const newBadge = meta.is_new ? '<span class="wf-new-badge" title="最近 7 天更新或新增" aria-label="最近 7 天更新或新增">NEW</span>' : '';
          const extraTags = (wfAllTags[w.name] || []).filter(t => t !== catText).map(t =>
            `<span class="wf-tag ${_tagColor(t)} wf-tag-sm">${escH(t)}</span>`
          ).join('');
          return `<div class="wf-card" data-name="${escA(w.name)}" data-cat="${escH(catText)}" data-is-new="${meta.is_new ? 'true' : 'false'}" onmousedown="CW._wfCardDown(event)" onclick="if(!CW._wfCheckMove(event))CW.selectWF('${escA(w.name)}')">
        <div class="wf-card-preview${previewInfo.sensitive ? ' wf-sensitive' : ''}">${previewImg}${newBadge}</div>
        <div class="wf-card-body">
          <div class="wf-card-name" title="${escA(displayName)}">
            <span class="wf-card-name-text">${escH(displayName)}</span>
            ${extraTags}
          </div>
        </div>
      </div>`;
        })
        .join('');
      cards += cloudCards.map(function(card) {
        var cloudName = card.display_name || '云端生成卡片';
        var status = card.connection_status === 'available' ? 'API' : 'API · 需处理';
        var isMusic = card.capability === 'text_to_music';
        var cloudIcon = isMusic ? 'audio-wave' : ({video: 'video', image: 'image', audio: 'mic'}[card.media_type] || 'zap');
        var mediaTag = isMusic ? '音乐' : ({video: '视频', image: '图片', audio: '语音'}[card.media_type] || '云端');
        return `<div class="wf-card wf-card-cloud" data-name="${escA(card.id)}" data-cat="API" data-cloud-card="true" data-cloud-card-id="${escA(card.id)}" onclick="CW.selectCloudCard('${escA(card.id)}')">
          <div class="wf-card-preview"><div class="wf-card-cloud-mark">${CW.icon(cloudIcon)}</div><span class="wf-new-badge">${escH(status)}</span></div>
          <div class="wf-card-body"><div class="wf-card-name" title="${escA(cloudName)}"><span class="wf-card-name-text">${escH(cloudName)}</span><span class="wf-tag wf-tag-i2v wf-tag-sm">${escH(mediaTag)}</span></div></div>
        </div>`;
      }).join('');
      grid.innerHTML = cards;
      // Build dynamic tabs from all workflow tags
      const allTags = new Set();
      wfs.forEach(w => {
        const meta = A._wfMeta[w.name] || {};
        const mainTag = _primaryWorkflowTag(w.name, meta);
        wfTagMap[w.name] = mainTag;
        if (mainTag) allTags.add(mainTag);
      });
      if (cloudCards.length) allTags.add('API');
      // Sort: priority tags first, then alphabetically
      const sortedTags = [...allTags].sort((a, b) => {
        const ai = PRIORITY_TAGS.indexOf(a), bi = PRIORITY_TAGS.indexOf(b);
        if (ai >= 0 && bi >= 0) return ai - bi;
        if (ai >= 0) return -1;
        if (bi >= 0) return 1;
        return a.localeCompare(b, 'zh');
      });
      const tabsEl = $('#wfTabs');
      if (tabsEl) {
        let tabHtml = `<button class="wf-tab ${A._currentTab === '全部' ? 'active' : ''}" data-tab="全部" onclick="CW.switchTab('全部')"><span>全部</span> (${wfs.length + cloudCards.length})</button>`;
        for (const t of sortedTags) {
          const catWfs = wfs.filter(w => {
            const meta = A._wfMeta[w.name] || {};
            const mainTag = _primaryWorkflowTag(w.name, meta);
            return mainTag === t;
          });
          const catCount = t === 'API' ? cloudCards.length : catWfs.length;
          tabHtml += `<button class="wf-tab wf-tab-${_tagCls(t)} ${A._currentTab === t ? 'active' : ''}" data-tab="${t}" onclick="CW.switchTab('${t}')"><span>${t}</span> (${catCount})</button>`;
        }
        tabsEl.innerHTML = tabHtml;
        if (window.CW && typeof CW.refreshHistoryTypeFilters === 'function') {
          CW.refreshHistoryTypeFilters();
        }
      }
      // Apply current tab filter
      _applyTabFilter();
      var firstTextToImage = wfs.find(function(w) {
        var meta = A._wfMeta[w.name] || {};
        var mainTag = _primaryWorkflowTag(w.name, meta);
        return mainTag === '文生图';
      });
      const target =
        A.currentWF && wfs.find((w) => w.name === A.currentWF)
          ? A.currentWF
          : firstTextToImage
            ? firstTextToImage.name
            : (wfs[0] && wfs[0].name);
      if (target) {
        // A persisted workflow selection can survive a refresh while the
        // task-panel DOM still contains an older field renderer.  Music3 has
        // a stable marker for its segmented vocal/instrumental control, so
        // rebuild the form when that marker is missing.
        var music3FormNeedsRefresh = /minimax_music3_local/i.test(String(target || ''))
          && !document.querySelector('#quickFormFields [data-music3-vocal-mode]');
        if (!A.currentWF || A.currentWF !== target || music3FormNeedsRefresh) await selectWF(target);
        else highlightWF();
      }
    } catch (e) {
      console.error("loadWorkflows:", e.message || "", e.stack || "(no stack)");
    }
    })();
    return _loadWorkflowsPromise.finally(function() {
      _loadWorkflowsPromise = null;
    });
  }


async function loadWfVersions(fname) {
    var list = $('#wfEditVersionList');
    var hint = $('#wfEditVersionHint');
    if (!list) return;
    list.innerHTML = '<span class="dim-tag">加载中...</span>';
    try {
      var r = await authFetch(API + '/api/workflows/' + encodeURIComponent(fname) + '/versions');
      var d = await r.json();
      var versions = d.versions || {};
      var active = d.active_version || '';
      var keys = Object.keys(versions).sort(function(a, b) {
        var na = parseInt(String(a).replace(/^v/i, ''), 10);
        var nb = parseInt(String(b).replace(/^v/i, ''), 10);
        if (!isNaN(na) && !isNaN(nb)) return na - nb;
        return String(a).localeCompare(String(b));
      });
      if (!keys.length) {
        // Show base version (current file) with download
        var baseHtml = '';
        if (d.base && d.base.filename) {
          baseHtml = '<div class="wf-version-item active">' +
            '<span class="wf-version-name">基础版本</span>' +
            '<span class="wf-version-filename">' + escH(d.base.filename) + '</span>' +
            '<div class="wf-version-actions">' +
              '<span class="wf-version-badge">'+CW.icon('check-circle')+' 当前</span>' +
              '<button class="wf-mgr-btn" onclick="CW.downloadWf(\'' + escA(d.base.filename) + '\')">'+CW.icon('download')+' 下载</button>' +
            '</div></div>';
        }
        list.innerHTML = baseHtml || '<span class="dim-tag">尚无版本</span>';
        if (hint) hint.textContent = '上传将保留当前版本';
        return;
      }
      var html = '';
      // Show base version first
      if (d.base && d.base.filename) {
        var isBaseActive = !active;
        html += '<div class="wf-version-item' + (isBaseActive ? ' active' : '') + '">';
        html += '<span class="wf-version-name">基础版本</span>';
        html += '<span class="wf-version-filename">' + escH(d.base.filename) + '</span>';
        html += '<div class="wf-version-actions">';
        if (isBaseActive) html += '<span class="wf-version-badge">'+CW.icon('check-circle')+' 当前</span>';
        html += '<button class="wf-mgr-btn" onclick="CW.downloadWf(\'' + escA(d.base.filename) + '\')">'+CW.icon('download')+' 下载</button>';
        html += '</div></div>';
      }
      for (var k of keys) {
        var isActive = k === active;
        html += '<div class="wf-version-item' + (isActive ? ' active' : '') + '">';
        html += '<span class="wf-version-name">' + escH(k) + '</span>';
        html += '<div class="wf-version-actions">';
        if (isActive) {
          html += '<span class="wf-version-badge">'+CW.icon('check-circle')+' 当前</span>';
          html += '<button class="wf-mgr-btn" onclick="CW.downloadWf(\'' + escA(fname) + '\',\'' + escA(k) + '\')">'+CW.icon('download')+' 下载</button>';
        } else {
          html += '<button class="wf-mgr-btn wf-version-activate" onclick="CW.activateWfVersion(\'' + escA(fname) + '\',\'' + escA(k) + '\')">激活</button>';
          html += '<button class="wf-mgr-btn" onclick="CW.downloadWf(\'' + escA(fname) + '\',\'' + escA(k) + '\')">'+CW.icon('download')+' 下载</button>';
        }
        // Delete (v1 cannot be deleted)
        if (k !== 'v1') {
          html += '<button class="wf-mgr-btn danger" onclick="CW.delVersion(\'' + escA(fname) + '\',\'' + escA(k) + '\')" title="删除版本">'+CW.icon('trash-2')+' 删除</button>';
        }
        html += '</div></div>';
      }
      list.innerHTML = html;
      if (hint) hint.textContent = keys.length + ' 个版本';
    } catch (e) {
      list.innerHTML = '<span class="wf-err-tag">加载失败</span>';
    }
  }

  async function activateWfVersion(fname, version) {
    try {
      var r = await fetch(API + '/api/workflows/' + encodeURIComponent(fname) + '/activate-version', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ version: version }),
      });
      if (!r.ok) { var d = await r.json(); throw new Error(d.detail || 'Activate failed'); }
      alert('✅ 已切换到版本 ' + version);
      loadWfVersions(fname);
      loadWorkflows();
    } catch (e) { alert('激活失败: ' + e.message); }
  }

  async function delVersion(fname, version) {
    if (!confirm('确定删除版本 ' + version + ' 吗？')) return;
    try {
      var r = await fetch(API + '/api/workflows/' + encodeURIComponent(fname) + '/versions/' + encodeURIComponent(version), { method: 'DELETE' });
      if (!r.ok) { var d = await r.json(); throw new Error(d.detail || '删除失败'); }
      if (window.CW && window.CW.loadWfVersions) CW.loadWfVersions(fname);
    } catch(e) { alert('删除失败: ' + e.message); }
  }

  if (!window.CW) window.CW = {};

function setMgrFilter(val) {
    _mgrSearch = (val || '').trim();
    renderMgrFilterTabs();
    renderWfGrid();
}

function onWfMgrDeviceChange(deviceId) {
    var btn = $('#wfMgrSyncBtn');
    if (btn) btn.disabled = !deviceId;
}

function manualSyncWorkflows() {
    var sel = $('#wfMgrDeviceSelect');
    var deviceId = sel ? sel.value : '';
    if (!deviceId) return;
    syncRemoteWorkflows();
}

  window.CW.selectWF = selectWF;
  window.CW.highlightWF = highlightWF;
  window.CW.loadWfVersions = loadWfVersions;
  window.CW.activateWfVersion = activateWfVersion;
window.CW.delVersion = delVersion;
  window.CW.clearWF = clearWF;
  window.CW.delWF = delWF;
  window.CW.uploadWF = uploadWF;
  window.CW.toggleWfShare = toggleWfShare;
  window.CW.openWfMgr = openWfMgr;
  window.CW.closeWfMgr = closeWfMgr;
  window.CW.openWfEdit = openWfEdit;
  window.CW.closeWfEdit = closeWfEdit;
  window.CW.saveWfEdit = saveWfEdit;
  window.CW.onAddWfTag = onAddWfTag;
  window.CW.onWfThumbUpload = onWfThumbUpload;
  window.CW.onWfThumbClick = onWfThumbClick;
  window.CW.workflowDisplayName = workflowDisplayName;
  window.CW.downloadWf = downloadWf;
  window.CW.openWfDel = openWfDel;
  window.CW.closeWfDel = closeWfDel;
  window.CW.confirmWfDel = confirmWfDel;
  window.CW.loadWfDirs = loadWfDirs;
  window.CW.showAddDir = showAddDir;
  window.CW.hideAddDir = hideAddDir;
  window.CW.addWfDir = addWfDir;
  window.CW.removeWfDir = removeWfDir;
  // ── Drag-to-reorder (desktop + mobile touch) ──
  var WF_MGR = {};
  WF_MGR._mgrDragStart = function(e) {
    var card = e.currentTarget.closest('.wf-mgr-card');
    _mgrDragFname = card ? (card.dataset.fname || '') : '';
    e.currentTarget.style.opacity = '.4';
    if (card) card.classList.add('is-dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', _mgrDragFname);
  };
  WF_MGR._mgrDragOver = function(e) {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    var card = e.currentTarget.closest('.wf-mgr-card');
    _mgrMarkDrop(card, e.clientY);
  };
  WF_MGR._mgrDragLeave = function(e) {
    var card = e.currentTarget.closest('.wf-mgr-card');
    if (card && !card.contains(e.relatedTarget)) _mgrClearDropMarks(card);
  };
  WF_MGR._mgrDrop = function(e) {
    e.preventDefault();
    var card = e.currentTarget.closest('.wf-mgr-card');
    _mgrMarkDrop(card, e.clientY);
    _mgrApplyReorder(_mgrDropFname, _mgrDropAfter);
  };
  WF_MGR._mgrDragEnd = function(e) {
    _mgrDragFname = '';
    _mgrDropFname = '';
    _mgrDropAfter = false;
    e.currentTarget.style.opacity = '';
    var card = e.currentTarget.closest('.wf-mgr-card');
    if (card) card.classList.remove('is-dragging');
    $$('.wf-mgr-card').forEach(_mgrClearDropMarks);
  };

  // Shared reorder logic
  function _mgrMarkDrop(card, clientY) {
    if (!card || !_mgrDragFname) return;
    var fname = card.dataset.fname || '';
    if (!fname || fname === _mgrDragFname) return;
    _mgrDropFname = fname;
    var rect = card.getBoundingClientRect();
    _mgrDropAfter = clientY > rect.top + rect.height / 2;
    $$('.wf-mgr-card').forEach(_mgrClearDropMarks);
    card.classList.add(_mgrDropAfter ? 'drop-after' : 'drop-before');
  }

  function _mgrClearDropMarks(card) {
    if (!card) return;
    card.classList.remove('drop-before', 'drop-after');
  }

  function _mgrApplyReorder(targetFname, placeAfter) {
    var draggedFname = _mgrDragFname;
    if (!draggedFname || !targetFname || draggedFname === targetFname) return;
    var entries = Object.entries(A._wfMeta || {});
    _mgrSortEntries(entries);
    var fromIdx = entries.findIndex(function(e) { return e[0] === draggedFname; });
    if (fromIdx < 0) return;
    var moved = entries.splice(fromIdx, 1)[0];
    var targetIdx = entries.findIndex(function(e) { return e[0] === targetFname; });
    if (targetIdx < 0) return;
    entries.splice(targetIdx + (placeAfter ? 1 : 0), 0, moved);
    for (var i = 0; i < entries.length; i++) {
      var fn = entries[i][0];
      if (!A._wfMeta[fn]) A._wfMeta[fn] = {};
      A._wfMeta[fn].sort_order = i;
    }
    _mgrSaveSortOrder(entries);
    renderWfGrid();
  }

  function _mgrSaveSortOrder(entries) {
    authFetch(API + '/api/workflows/meta/sort', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(Object.fromEntries(
        entries.map(function(e, i) { return [e[0], i]; })
      ))
    }).then(function(r) {
      if (!r.ok) {
        return r.json().catch(function() { return {}; }).then(function(d) {
          throw new Error(d.detail || '排序保存失败');
        });
      }
      return r.json().catch(function() { return {}; });
    }).then(function(d) {
      if (d && d.meta) A._wfMeta = d.meta;
      renderWfGrid();
      loadWorkflows();
    }).catch(function(err) {
      console.error('sort save failed:', err);
      if (window.CW && CW.toast) CW.toast(err.message || '排序保存失败', 'error');
      loadWfMeta();
    });
  }

  // Touch-based drag for mobile
  var _touchDragEl = null;
  var _touchStartY = 0;
  var _touchStartIdx = -1;
  var _touchGhost = null;
  var _touchTargetIdx = -1;

  WF_MGR._touchDragStart = function(e) {
    var handle = e.currentTarget;
    var card = handle.closest('.wf-mgr-card');
    if (!card) return;
    _touchDragEl = card;
    _touchStartIdx = _mgrVisibleEntries().findIndex(function(e) { return e[0] === card.dataset.fname; });
    _touchStartY = e.touches[0].clientY;
    _touchTargetIdx = _touchStartIdx;
    _mgrDragFname = card.dataset.fname || '';
    // Create ghost element
    _touchGhost = card.cloneNode(true);
    _touchGhost.style.position = 'fixed';
    _touchGhost.style.zIndex = '9999';
    _touchGhost.style.opacity = '0.85';
    _touchGhost.style.pointerEvents = 'none';
    _touchGhost.style.width = card.offsetWidth + 'px';
    _touchGhost.style.left = card.getBoundingClientRect().left + 'px';
    _touchGhost.style.top = (e.touches[0].clientY - 20) + 'px';
    _touchGhost.style.boxShadow = '0 4px 20px rgba(0,0,0,.3)';
    document.body.appendChild(_touchGhost);
    card.style.opacity = '0.3';
    e.preventDefault();
  };

  WF_MGR._touchDragMove = function(e) {
    if (!_touchGhost) return;
    e.preventDefault();
    var y = e.touches[0].clientY;
    _touchGhost.style.top = (y - 20) + 'px';
    // Find target card under touch point
    _touchGhost.style.display = 'none';
    var el = document.elementFromPoint(e.touches[0].clientX, y);
    _touchGhost.style.display = '';
    if (!el) return;
    var targetCard = el.closest('.wf-mgr-card');
    if (targetCard && targetCard !== _touchDragEl) {
      _touchTargetIdx = _mgrVisibleEntries().findIndex(function(e) { return e[0] === targetCard.dataset.fname; });
      _mgrMarkDrop(targetCard, y);
    }
  };

  WF_MGR._touchDragEnd = function(e) {
    if (_touchGhost) {
      _touchGhost.remove();
      _touchGhost = null;
    }
    if (_touchDragEl) {
      _touchDragEl.style.opacity = '';
      _touchDragEl = null;
    }
    $$('.wf-mgr-card').forEach(_mgrClearDropMarks);
    if (_touchTargetIdx !== _touchStartIdx && _touchTargetIdx >= 0) {
      _mgrApplyReorder(_mgrDropFname, _mgrDropAfter);
    }
    _touchTargetIdx = -1;
    _mgrDragFname = '';
    _mgrDropFname = '';
    _mgrDropAfter = false;
  };

  // Expose as window.WF_MGR too
  window.WF_MGR = WF_MGR;

  // ── Remote Workflow Sync ──
  var _syncing = false;

  async function syncRemoteWorkflows() {
    if (_syncing) return;
    var sel = $('#wfMgrDeviceSelect');
    var deviceId = sel ? sel.value : '';
      if (!deviceId) {
      if (label) { label.textContent = '请先选择要同步的设备'; label.className = 'wf-sync-err'; }
      return;
    }
    _syncing = true;
    var btn = $('#wfSyncBtn');
    var label = $('#wfSyncLabel');
    if (btn) { btn.disabled = true; btn.textContent = '同步中...'; }
    if (label) { label.textContent = '同步远程工作流中...'; label.className = ''; }
    try {
      var r = await fetch(API + '/api/workflows/sync?device=' + encodeURIComponent(deviceId), { method: 'POST' });
      var d = await r.json();
      if (d.ok && d.data) {
        var data = d.data;
        var msg = '';
        if (data.synced > 0) msg += '已同步 ' + data.synced + ' 个工作流';
        else msg += '已是最新';
        if (data.errors > 0) msg += '，' + data.errors + ' 个错误';
        msg += '（共扫描 ' + data.total + ' 个）';
        if (label) { label.textContent = msg; label.className = 'wf-sync-ok'; }
        if (data.synced > 0) {
          // Refresh workflow lists
          loadWorkflows();
          loadWfMeta();
        }
      } else {
        if (label) { label.textContent = '同步失败: ' + (d.detail || JSON.stringify(d)); label.className = 'wf-sync-err'; }
      }
    } catch (e) {
      if (label) { label.textContent = '同步出错: ' + e.message; label.className = 'wf-sync-err'; }
    } finally {
      _syncing = false;
      if (btn) { btn.disabled = false; btn.textContent = '同步'; }
      // Auto-clear status after 10 seconds
      setTimeout(function() {
        var lbl = $('#wfSyncLabel');
        if (lbl && lbl.className !== 'wf-sync-err') {
          lbl.textContent = '点击同步从远程设备拉取工作流';
          lbl.className = 'dim-tag';
        }
      }, 10000);
    }
  }

  window.CW.switchTab = switchTab;
  window.CW.loadWorkflows = loadWorkflows;
  window.CW.refreshWorkflowPreviewFromJob = refreshWorkflowPreviewFromJob;
  window.CW.setMgrFilter = setMgrFilter;
  window.CW.onWfMgrDeviceChange = onWfMgrDeviceChange;
  window.CW.manualSyncWorkflows = manualSyncWorkflows;
  window.CW.syncRemoteWorkflows = syncRemoteWorkflows;
  window.CW.loadWfMeta = loadWfMeta;
  window.CW.mgrFilterTag = mgrFilterTag;
  window.CW.renderMgrFilterTabs = renderMgrFilterTabs;
  window.CW.getMgrSortBy = function() { return 'manual'; };

})();
