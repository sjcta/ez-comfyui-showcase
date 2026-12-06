/* User asset library: one management surface plus field-aware picker mode. */
(function () {
  'use strict';

  // Keep the same deployment-prefix contract as app.js. A public site can
  // live below /comfy/, where a root-relative /api/assets request is served by
  // the static SPA fallback (HTML) instead of FastAPI JSON.
  var API = (window.__APP__ && window.__APP__.API)
    || window.CW_API_BASE
    || (location.protocol === 'file:' ? 'http://localhost:18000' : location.pathname.replace(/\/+$/, ''));
  var state = { context: null, selected: {}, items: [], dragAssetId: '', deleteMode: false };

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>'"]/g, function (char) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char];
    });
  }

  function icon(name, size) {
    return window.CW && CW.icon ? CW.icon(name, size || 16) : '';
  }

  function assetFetch(url, options) {
    if (window.CW && CW.auth && typeof CW.auth.apiFetch === 'function') return CW.auth.apiFetch(API + url, options || {});
    return fetch(API + url, options || {});
  }

  function readAssetJson(response) {
    return response.text().then(function (text) {
      try {
        return JSON.parse(text);
      } catch (error) {
        if (/^\s*</.test(text || '')) throw new Error('资源库接口返回了网页而非数据，请刷新页面后重试');
        throw new Error('资源库接口返回了无法识别的数据');
      }
    });
  }

  function assetContentUrl(asset) {
    var source = asset && (asset.preview_url || asset.content_url) || '';
    if (!source || /^(?:https?:)?\/\//i.test(source)) return source;
    return API && source.charAt(0) === '/' ? API + source : source;
  }

  function videoThumbnailUrl(asset) {
    var source = assetContentUrl(asset);
    if (!source || /^data:/i.test(source)) return source;
    return source + (source.indexOf('#') >= 0 ? '' : '#t=0.1');
  }

  function selectedItems() {
    return state.items.filter(function (item) { return !!state.selected[item.asset_id]; });
  }

  function formatBytes(bytes) {
    var value = Number(bytes || 0);
    if (value < 1024 * 1024) return Math.max(1, Math.round(value / 1024)) + ' KB';
    return (value / (1024 * 1024)).toFixed(value >= 10 * 1024 * 1024 ? 0 : 1) + ' MB';
  }

  function acceptedKinds() {
    return (state.context && state.context.acceptKinds) || ['image', 'video', 'audio'];
  }

  function ensureOverlay() {
    var existing = document.getElementById('assetLibraryOverlay');
    if (existing) return existing;
    var holder = document.createElement('div');
    holder.innerHTML = '<div class="asset-library-overlay" id="assetLibraryOverlay" role="dialog" aria-modal="false" aria-hidden="true" aria-label="资源库">'
      + '<section class="asset-library-panel" tabindex="-1">'
      + '<header class="asset-library-header">'
      + '<div><span class="asset-library-eyebrow">MEDIA ARCHIVE</span><h2>' + icon('library', 19) + ' 资源库</h2><p id="assetLibrarySubtitle">复用已上传的参考素材</p></div>'
      + '<button type="button" class="asset-library-close" data-asset-close aria-label="关闭">' + icon('x', 18) + '</button>'
      + '</header>'
      + '<div class="asset-library-toolbar">'
      + '<div class="asset-library-tabs" role="tablist">'
      + '<button type="button" data-asset-kind="" class="active">全部</button>'
      + '<button type="button" data-asset-kind="image">图片</button>'
      + '<button type="button" data-asset-kind="video">视频</button>'
      + '<button type="button" data-asset-kind="audio">音频</button>'
      + '</div>'
      + '<button type="button" class="asset-library-delete-toggle" id="assetLibraryDeleteToggle" title="进入删除模式" aria-label="进入删除模式" aria-pressed="false">' + icon('trash-2', 15) + '<span>删除</span></button>'
      + '<label class="asset-library-upload">' + icon('upload', 15) + '<span>上传素材</span><input id="assetLibraryUpload" type="file" multiple hidden></label>'
      + '</div>'
      + '<div class="asset-library-status" id="assetLibraryStatus"></div>'
      + '<div class="asset-library-grid" id="assetLibraryGrid"></div>'
      + '<div class="asset-library-empty hidden" id="assetLibraryEmpty">还没有可复用的素材。上传一次，后续任务就能直接选择。</div>'
      + '<footer class="asset-library-footer"><span id="assetLibrarySelection">管理你的图片、视频和音频参考素材</span><div class="asset-library-footer-actions"><button type="button" class="asset-library-batch-delete hidden" id="assetLibraryBatchDelete" disabled>' + icon('trash-2', 14) + ' 删除选中</button><button type="button" class="asset-library-add hidden" id="assetLibraryAdd">添加到当前任务</button></div></footer>'
      + '</section>'
      + '</div>';
    existing = holder.firstElementChild;
    document.body.appendChild(existing);
    existing.addEventListener('click', function (event) {
      if (event.target.closest('[data-asset-close]')) close();
    });
    existing.addEventListener('keydown', function (event) {
      if (event.key !== 'Escape') return;
      var lightbox = document.getElementById('lightbox');
      if (lightbox && lightbox.classList.contains('open')) return;
      close();
    });
    existing.querySelector('.asset-library-tabs').addEventListener('click', function (event) {
      var button = event.target.closest('[data-asset-kind]');
      if (!button) return;
      state.kind = button.getAttribute('data-asset-kind') || '';
      loadAssets();
    });
    existing.querySelector('#assetLibraryDeleteToggle').addEventListener('click', toggleDeleteMode);
    existing.querySelector('#assetLibraryUpload').addEventListener('change', uploadFiles);
    existing.querySelector('#assetLibraryAdd').addEventListener('click', applySelection);
    existing.querySelector('#assetLibraryBatchDelete').addEventListener('click', deleteSelectedAssets);
    return existing;
  }

  function setStatus(message, tone) {
    var node = document.getElementById('assetLibraryStatus');
    if (!node) return;
    node.textContent = message || '';
    node.className = 'asset-library-status' + (tone ? ' is-' + tone : '');
  }

  function previewHtml(asset) {
    var source = esc(assetContentUrl(asset));
    if (asset.kind === 'image') return '<img src="' + source + '" alt="' + esc(asset.name) + '">';
    if (asset.kind === 'video') return '<video src="' + esc(videoThumbnailUrl(asset)) + '" muted playsinline preload="auto" data-asset-video-thumbnail aria-label="' + esc(asset.name) + '"></video><span class="asset-card-video-fallback" aria-hidden="true">' + icon('video', 27) + '</span><span class="asset-card-type" title="视频" aria-label="视频">' + icon('video', 16) + '</span>';
    return '<span class="asset-card-audio">' + icon('audio-wave', 28) + '</span><span class="asset-card-type">' + icon('music', 15) + '</span>';
  }

  function initVideoThumbnails(root) {
    if (!root) return;
    root.querySelectorAll('[data-asset-video-thumbnail]').forEach(function (video) {
      var shell = video.parentNode;
      function markFrameReady() {
        if (shell && shell.classList) shell.classList.add('has-video-frame');
        try { video.pause(); } catch (error) {}
      }
      function seekFirstFrame() {
        try {
          var duration = Number(video.duration || 0);
          var position = duration > 0 ? Math.min(0.1, Math.max(0.001, duration / 1000)) : 0.001;
          video.currentTime = position;
        } catch (error) {}
      }
      video.addEventListener('loadeddata', markFrameReady, { once: true });
      video.addEventListener('seeked', markFrameReady, { once: true });
      video.addEventListener('loadedmetadata', seekFirstFrame, { once: true });
      if (video.readyState >= 2) markFrameReady();
      else if (video.readyState >= 1) seekFirstFrame();
      try { video.load(); } catch (error) {}
    });
  }

  function renderAssets() {
    var grid = document.getElementById('assetLibraryGrid');
    var empty = document.getElementById('assetLibraryEmpty');
    var add = document.getElementById('assetLibraryAdd');
    var deleteToggle = document.getElementById('assetLibraryDeleteToggle');
    var batchDelete = document.getElementById('assetLibraryBatchDelete');
    var selection = document.getElementById('assetLibrarySelection');
    if (!grid || !empty || !add || !deleteToggle || !batchDelete || !selection) return;
    var isPicker = !!state.context;
    var isDeleteMode = !isPicker && state.deleteMode;
    var canSelect = isPicker || isDeleteMode;
    var max = Number((state.context && state.context.maxItems) || 1);
    var selectedCount = selectedItems().length;
    grid.innerHTML = state.items.map(function (asset) {
      var selected = !!state.selected[asset.asset_id];
      var capacityDisabled = isPicker && !selected && !canSelectAsset(asset);
      var preview = canSelect
        ? '<button type="button" class="asset-card-select" aria-pressed="' + (selected ? 'true' : 'false') + '" aria-disabled="' + (capacityDisabled ? 'true' : 'false') + '"' + (capacityDisabled ? ' disabled' : '') + ' aria-label="选择 ' + esc(asset.name) + '">' + previewHtml(asset) + '<span class="asset-card-check">' + icon('check', 14) + '</span></button>'
        : '<button type="button" class="asset-card-preview" data-asset-preview aria-label="放大查看 ' + esc(asset.name) + '">' + previewHtml(asset) + '</button>';
      var singleDelete = !isPicker && !isDeleteMode
        ? '<button type="button" class="asset-card-delete" data-asset-delete title="删除素材" aria-label="删除 ' + esc(asset.name) + '">' + icon('trash-2', 14) + '</button>'
        : '';
      return '<article class="asset-library-card' + (selected ? ' is-selected' : '') + (isDeleteMode ? ' is-delete-mode' : '') + (capacityDisabled ? ' is-capacity-disabled' : '') + '" data-asset-id="' + esc(asset.asset_id) + '" draggable="' + ((!isDeleteMode && !capacityDisabled) ? 'true' : 'false') + '" title="拖拽到素材输入区即可复用">'
        + preview
        + singleDelete
        + '<div class="asset-card-meta"><strong title="' + esc(asset.name) + '">' + esc(asset.name) + '</strong><span>' + esc(asset.kind.toUpperCase()) + ' · ' + formatBytes(asset.size_bytes) + '</span></div>'
        + '</article>';
    }).join('');
    initVideoThumbnails(grid);
    empty.classList.toggle('hidden', state.items.length > 0);
    add.classList.toggle('hidden', !isPicker);
    deleteToggle.classList.toggle('hidden', isPicker);
    deleteToggle.classList.toggle('active', isDeleteMode);
    deleteToggle.setAttribute('aria-pressed', isDeleteMode ? 'true' : 'false');
    deleteToggle.setAttribute('title', isDeleteMode ? '退出删除模式' : '进入删除模式');
    deleteToggle.setAttribute('aria-label', isDeleteMode ? '退出删除模式' : '进入删除模式');
    batchDelete.classList.toggle('hidden', !isDeleteMode);
    add.disabled = selectedCount === 0;
    batchDelete.disabled = selectedCount === 0;
    batchDelete.innerHTML = icon('trash-2', 14) + ' 删除选中' + (selectedCount ? '（' + selectedCount + '）' : '');
    add.textContent = '添加 ' + selectedCount + ' 项';
    selection.textContent = isPicker
      ? (state.context.capacityText || ('本次还可选 ' + max + ' 项')) + ' · 本次已选 ' + selectedCount + ' 项'
      : (isDeleteMode ? '已选 ' + selectedCount + ' 项 · 点击资源可复选' : '共 ' + state.items.length + ' 项 · 已按上传时间排序');
    grid.querySelectorAll('[data-asset-id]').forEach(function (card) {
      card.addEventListener('click', function (event) {
        if (event.target.closest('[data-asset-delete]')) return;
        if (!canSelect) return;
        toggleSelection(card.getAttribute('data-asset-id'));
      });
      card.addEventListener('dragstart', function (event) {
        var assetId = card.getAttribute('data-asset-id') || '';
        state.dragAssetId = assetId;
        card.classList.add('is-dragging');
        if (event.dataTransfer) {
          event.dataTransfer.effectAllowed = 'copy';
          event.dataTransfer.setData('application/x-ez-asset-id', assetId);
          event.dataTransfer.setData('text/plain', assetId);
        }
        document.body.classList.add('asset-library-dragging');
      });
      card.addEventListener('dragend', clearDragState);
    });
    grid.querySelectorAll('[data-asset-preview]').forEach(function (button) {
      button.addEventListener('click', function (event) {
        event.stopPropagation();
        var card = button.closest('[data-asset-id]');
        if (card) openAssetPreview(card.getAttribute('data-asset-id'), button);
      });
    });
    grid.querySelectorAll('[data-asset-delete]').forEach(function (button) {
      button.addEventListener('click', function (event) {
        event.preventDefault();
        event.stopPropagation();
        var card = button.closest('[data-asset-id]');
        if (card) deleteSingleAsset(card.getAttribute('data-asset-id'));
      });
    });
  }

  function openAssetPreview(assetId, sourceEl) {
    var asset = state.items.filter(function (item) { return item.asset_id === assetId; })[0];
    if (!asset || !window.CW || typeof CW.openAssetLB !== 'function') return;
    CW.openAssetLB({
      assetId: asset.asset_id,
      name: asset.name,
      kind: asset.kind,
      sizeBytes: asset.size_bytes,
      contentUrl: assetContentUrl(asset)
    }, sourceEl);
  }

  function requestDeleteConfirmation(message) {
    if (window.CW && typeof CW.requestVisibleConfirm === 'function') return CW.requestVisibleConfirm(message);
    return Promise.resolve(window.confirm(message));
  }

  function deleteSingleAsset(assetId) {
    var asset = state.items.filter(function (item) { return item.asset_id === assetId; })[0];
    if (!asset) return;
    requestDeleteConfirmation('确定将“' + asset.name + '”移入回收站？已完成的历史任务不会受影响。').then(function (confirmed) {
      if (!confirmed) return;
      setStatus('正在删除“' + asset.name + '”…');
      return assetFetch('/api/assets/' + encodeURIComponent(asset.asset_id), { method: 'DELETE' }).then(function (response) {
        if (!response.ok) throw new Error('删除失败');
        if (window.CW && CW.toast) CW.toast('素材已移入回收站', 'success');
        return loadAssets();
      }).catch(function (error) {
        setStatus(error.message || '删除失败', 'error');
      });
    });
  }

  function clearDragState() {
    state.dragAssetId = '';
    document.body.classList.remove('asset-library-dragging');
    document.querySelectorAll('.asset-library-card.is-dragging, .asset-drop-target.is-asset-dragover').forEach(function (node) {
      node.classList.remove('is-dragging', 'is-asset-dragover');
    });
  }

  function dragAssetFromEvent(event) {
    var transfer = event && event.dataTransfer;
    var assetId = '';
    if (transfer) assetId = transfer.getData('application/x-ez-asset-id') || transfer.getData('text/plain') || '';
    assetId = assetId || state.dragAssetId;
    return state.items.filter(function (asset) { return asset && asset.asset_id === assetId; })[0] || null;
  }

  function acceptedKindsFor(context) {
    return (context && context.acceptKinds) || ['image', 'video', 'audio'];
  }

  function refreshPickerContext(context) {
    context = context || {};
    var next = Object.assign({}, context);
    var capacity = window.CW && typeof CW.getReferenceCapacity === 'function'
      ? CW.getReferenceCapacity()
      : null;
    if (!capacity || ['multi', 'h3', 'generic'].indexOf(context.target) < 0) return next;

    var accepted = acceptedKindsFor(context);
    var remainingByKind = {
      image: accepted.indexOf('image') >= 0 ? Number(capacity.imageRemaining || 0) : 0,
      video: accepted.indexOf('video') >= 0 ? Number(capacity.videoRemaining || 0) : 0,
      audio: accepted.indexOf('audio') >= 0 ? Number(capacity.audioRemaining || 0) : 0
    };
    var imageText = remainingByKind.image > 0
      ? '本次还可选 ' + remainingByKind.image + ' 张参考图（总上限 ' + capacity.maxImages + ' 张）'
      : '已达到参考图上限 ' + capacity.maxImages + ' 张';
    var extraKinds = [];
    if (remainingByKind.video > 0) extraKinds.push('1 个视频');
    if (remainingByKind.audio > 0) extraKinds.push('1 个音频');
    if (context.target === 'multi') {
      next.maxItems = remainingByKind.image;
      next.perKindLimits = { image: remainingByKind.image };
      next.capacityText = imageText;
    } else {
      next.maxItems = remainingByKind.image + remainingByKind.video + remainingByKind.audio;
      next.perKindLimits = remainingByKind;
      next.capacityText = imageText + (extraKinds.length ? '；还可选' + extraKinds.join('、') : '');
    }
    next.currentCounts = {
      image: Number(capacity.imageCount || 0),
      video: Number(capacity.videoCount || 0),
      audio: Number(capacity.audioCount || 0)
    };
    return next;
  }

  function selectionCapacityMessage(asset) {
    var context = state.context || {};
    var limits = context.perKindLimits || {};
    if (asset && Object.prototype.hasOwnProperty.call(limits, asset.kind) && Number(limits[asset.kind] || 0) <= 0) {
      return '该类型素材已达到当前工作流上限';
    }
    return context.capacityText || '已达到当前工作流的素材数量上限';
  }

  function canSelectAsset(asset) {
    if (!state.context || !asset) return true;
    if (state.selected[asset.asset_id]) return true;
    var selected = selectedItems();
    var limits = state.context.perKindLimits || {};
    if (Object.prototype.hasOwnProperty.call(limits, asset.kind)
      && selected.filter(function (item) { return item.kind === asset.kind; }).length >= Number(limits[asset.kind] || 0)) {
      return false;
    }
    return selected.length < Number(state.context.maxItems || 0);
  }

  function addDropTarget(section, context) {
    if (!section || section.getAttribute('data-asset-drop-bound') === '1') return;
    section.setAttribute('data-asset-drop-bound', '1');
    section.classList.add('asset-drop-target');
    section.addEventListener('dragenter', function (event) {
      if (!dragAssetFromEvent(event)) return;
      event.preventDefault();
      section.classList.add('is-asset-dragover');
    }, true);
    section.addEventListener('dragover', function (event) {
      if (!dragAssetFromEvent(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
      section.classList.add('is-asset-dragover');
    }, true);
    section.addEventListener('dragleave', function (event) {
      if (!section.contains(event.relatedTarget)) section.classList.remove('is-asset-dragover');
    }, true);
    section.addEventListener('drop', function (event) {
      var asset = dragAssetFromEvent(event);
      if (!asset) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      section.classList.remove('is-asset-dragover');
      clearDragState();
      if (acceptedKindsFor(context).indexOf(asset.kind) < 0) {
        if (window.CW && CW.toast) CW.toast('该输入不支持此类素材', 'info');
        return;
      }
      if (window.CW && typeof CW.applyAssetSelection === 'function') CW.applyAssetSelection(refreshPickerContext(context), [asset]);
    }, true);
  }

  function toggleSelection(assetId) {
    if (!state.context && !state.deleteMode) return;
    if (state.selected[assetId]) delete state.selected[assetId];
    else {
      var asset = state.items.filter(function (item) { return item.asset_id === assetId; })[0];
      if (!canSelectAsset(asset)) {
        if (window.CW && CW.toast) CW.toast(selectionCapacityMessage(asset), 'info');
        return;
      }
      state.selected[assetId] = true;
    }
    renderAssets();
  }

  function loadAssets() {
    var overlay = ensureOverlay();
    var kind = state.kind || '';
    if (state.context && acceptedKinds().length === 1) kind = acceptedKinds()[0];
    overlay.querySelectorAll('[data-asset-kind]').forEach(function (button) {
      button.classList.toggle('active', (button.getAttribute('data-asset-kind') || '') === kind);
    });
    var params = new URLSearchParams();
    if (kind) params.set('kind', kind);
    setStatus('正在读取资源库…');
    return assetFetch('/api/assets?' + params.toString()).then(function (response) {
      if (response.status === 401) throw new Error('请先登录后使用资源库');
      return readAssetJson(response).then(function (body) {
        if (!response.ok || !body.ok) throw new Error(body.detail || '资源库读取失败');
        state.items = (body.items || []).filter(function (item) { return acceptedKinds().indexOf(item.kind) >= 0; });
        setStatus('');
        renderAssets();
      });
    }).catch(function (error) {
      state.items = [];
      renderAssets();
      setStatus(error.message || '资源库读取失败', 'error');
    });
  }

  function open(context) {
    if (!window.CW || !CW.auth || !CW.auth.isLoggedIn || !CW.auth.isLoggedIn()) {
      if (window.CW && CW.auth && CW.auth.showLogin) CW.auth.showLogin();
      return;
    }
    state.context = context ? refreshPickerContext(context) : null;
    state.selected = {};
    state.deleteMode = false;
    state.kind = context && context.acceptKinds && context.acceptKinds.length === 1 ? context.acceptKinds[0] : '';
    var overlay = ensureOverlay();
    var subtitle = overlay.querySelector('#assetLibrarySubtitle');
    subtitle.textContent = context
      ? ('点击选择，或拖拽' + (context.label || '参考素材') + '到左侧素材区')
      : '浏览、复用或拖拽素材到当前工作流的输入区';
    overlay.classList.add('open');
    overlay.setAttribute('aria-hidden', 'false');
    var panel = overlay.querySelector('.asset-library-panel');
    if (panel) panel.focus();
    loadAssets();
  }

  function close() {
    var overlay = document.getElementById('assetLibraryOverlay');
    if (!overlay) return;
    overlay.classList.remove('open');
    overlay.setAttribute('aria-hidden', 'true');
    clearDragState();
    state.context = null;
    state.selected = {};
    state.deleteMode = false;
  }

  function toggle() {
    var overlay = document.getElementById('assetLibraryOverlay');
    if (overlay && overlay.classList.contains('open')) {
      close();
      return;
    }
    open(null);
  }

  function toggleDeleteMode() {
    if (state.context) return;
    state.deleteMode = !state.deleteMode;
    state.selected = {};
    renderAssets();
  }

  function applySelection() {
    var assets = selectedItems();
    if (!assets.length || !state.context) return;
    if (window.CW && typeof CW.applyAssetSelection === 'function') CW.applyAssetSelection(state.context, assets);
    close();
  }

  function deleteSelectedAssets() {
    var assets = selectedItems();
    if (!assets.length || !state.deleteMode) return;
    if (!window.confirm('确定将选中的 ' + assets.length + ' 项素材移入回收站？已完成的历史任务不会受影响。')) return;
    setStatus('正在删除 ' + assets.length + ' 项素材…');
    Promise.all(assets.map(function (asset) {
      return assetFetch('/api/assets/' + encodeURIComponent(asset.asset_id), { method: 'DELETE' }).then(function (response) {
        if (!response.ok) throw new Error('删除失败');
        return response;
      });
    })).then(function () {
      state.selected = {};
      state.deleteMode = false;
      return loadAssets();
    }).catch(function (error) {
      setStatus(error.message || '删除失败', 'error');
    });
  }

  function uploadFiles(event) {
    var input = event.target;
    var files = Array.prototype.slice.call(input.files || []);
    if (!files.length) return;
    setStatus('正在上传 ' + files.length + ' 项素材…');
    var jobs = files.map(function (file) {
      var type = file.type || '';
      var name = file.name || '';
      var kind = type.indexOf('video/') === 0 || /\.(mp4|webm|mov|m4v)$/i.test(name) ? 'video'
        : (type.indexOf('audio/') === 0 || /\.(wav|mp3|m4a|aac|flac|ogg|opus)$/i.test(name) ? 'audio' : 'image');
      var body = new FormData();
      body.append('file', file);
      return assetFetch('/api/upload-' + kind, { method: 'POST', body: body }).then(function (response) {
        return readAssetJson(response).then(function (result) {
          if (!response.ok || !result.ok) throw new Error(result.detail || '上传失败');
          return result;
        });
      });
    });
    Promise.all(jobs).then(function (results) {
      if (results.some(function (item) { return item.deduplicated; }) && window.CW && CW.toast) CW.toast('已复用资源库中的同一文件，未重复占用空间', 'success');
      input.value = '';
      return loadAssets();
    }).catch(function (error) {
      input.value = '';
      setStatus(error.message || '上传失败', 'error');
    });
  }

  function addCue(section, context) {
    if (!section || section.querySelector('[data-asset-cue]')) return;
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'asset-inline-picker';
    button.setAttribute('data-asset-cue', '1');
    button.innerHTML = icon('library', 15) + '<span>从资源库选择' + esc(context.label || '素材') + '</span>';
    button.addEventListener('click', function (event) {
      event.preventDefault();
      event.stopPropagation();
      open(context);
    });
    section.appendChild(button);
  }

  function bindReferenceCues(root) {
    root = root || document;
    var multi = root.querySelector('#multiRefSection');
    if (multi) {
      var isH3 = multi.getAttribute('data-h3-unified-refs') === '1';
      var isGeneric = multi.getAttribute('data-generic-unified-refs') === '1';
      var max = Number(multi.getAttribute('data-max-refs') || 3);
      if (isH3) {
        var h3Context = { target: 'h3', acceptKinds: ['image', 'video', 'audio'], maxItems: max + 2, perKindLimits: { image: max, video: 1, audio: 1 }, label: '参考素材' };
        addCue(multi, h3Context);
        addDropTarget(multi, h3Context);
      } else if (isGeneric) {
        var accepts = [];
        var limits = {};
        if (multi.getAttribute('data-allow-image') === '1') { accepts.push('image'); limits.image = max || 1; }
        if (multi.getAttribute('data-allow-video') === '1') { accepts.push('video'); limits.video = 1; }
        if (multi.getAttribute('data-allow-audio') === '1') { accepts.push('audio'); limits.audio = 1; }
        var genericContext = { target: 'generic', acceptKinds: accepts, maxItems: (limits.image || 0) + (limits.video || 0) + (limits.audio || 0), perKindLimits: limits, label: '参考素材' };
        addCue(multi, genericContext);
        addDropTarget(multi, genericContext);
      } else {
        var multiContext = { target: 'multi', acceptKinds: ['image'], maxItems: max, perKindLimits: { image: max }, label: '参考图' };
        addCue(multi, multiContext);
        addDropTarget(multi, multiContext);
      }
    }
    var image = root.querySelector('#refImageZone');
    if (image && !(multi && multi.getAttribute('data-i2i-unified-refs') === '1')) {
      var imageSection = image.closest('.ref-image-section') || image.parentNode;
      var imageContext = { target: 'image', acceptKinds: ['image'], maxItems: 1, label: '图片' };
      addCue(imageSection, imageContext);
      addDropTarget(imageSection, imageContext);
    }
    var video = root.querySelector('#refVideoZone');
    if (video) {
      var videoSection = video.closest('.ref-image-section') || video.parentNode;
      var videoContext = { target: 'video', acceptKinds: ['video'], maxItems: 1, label: '视频' };
      addCue(videoSection, videoContext);
      addDropTarget(videoSection, videoContext);
    }
    var audio = root.querySelector('#refAudioZone');
    if (audio) {
      var audioSection = audio.closest('.ref-image-section') || audio.parentNode;
      var audioContext = { target: 'audio', acceptKinds: ['audio'], maxItems: 1, label: '参考音频' };
      addCue(audioSection, audioContext);
      addDropTarget(audioSection, audioContext);
    }
  }

  window.CW = window.CW || {};
  window.CW.openAssetLibrary = function () { open(null); };
  window.CW.toggleAssetLibrary = toggle;
  window.CW.openAssetPicker = open;
  window.CW.closeAssetLibrary = close;
  window.CW.bindAssetReferenceCues = bindReferenceCues;
})();
