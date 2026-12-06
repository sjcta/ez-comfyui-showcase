/**
 * History Module
 */
(function () {
  'use strict';
  var A = window.__APP__ || {};
  var $ = A.$, $$ = A.$$, escH = A.escH, escA = A.escA;
  var API = A.API, jobs = A.jobs, historyItems = A.historyItems;
  var _sentinelObs = null;
  var _histVisibleCount = 0;
  var _lastRenderedHistCount = 0;
  var _lastGalleryHash = '';
  var _filteredHistory = [];
  var _pinnedHistoryIds = [];
  var _optimisticHistoryById = {};
  var _galleryBatchItems = {};
  var _loadHistoryPromise = null;
  var _historyDataSignature = '';
  var _historyTotal = 0;
  var _historyNextOffset = 0;
  var _historyLoadedAll = false;
  var _historyLoadingMore = false;
  var _historyInitialLoading = false;
  var _historyLoadError = '';
  var _historyFilterAutoLoads = 0;
  var _historyScope = '';
  var _historyWindowType = '';
  var _historyFilterToken = 0;
  var _atomicDeleteRenderBlockUntil = 0;
  var _sentinelRearmTimer = 0;
  var _sentinelRearmAfterScroll = false;
  var _sentinelRearmScrollSeen = false;
  var _sentinelRearmScrollBound = false;
  var _deletedHistoryIds = {};
  var _historyDetailPromises = {};
  var _historyDetailCache = {};
  var _historyDetailOrder = [];
  var lbIdx = -1;
  var lbItems = [];
  var _galleryFilters = { owner: 'all', type: '', style: '' };
  var _renderTimer = null;
  var _galleryRenderReason = '';
  var _lbLoadToken = 0;
  var _lbCurrentItem = null;
  var _lbH3PromptCopyText = '';
  var _lbVideoEditorActive = false;
  var _lbFavorites = {};
  var _lbCompareState = {
    generatedSrc: '',
    originalSrc: '',
    showingOriginal: false,
  };
  var _lbCompareResourceCache = {};
  var _lbZoomState = {
    scale: 1,
    x: 0,
    y: 0,
    mode: '',
    pinch: null,
    pan: null,
    pointer: null,
    baseWidth: 0,
    baseHeight: 0,
  };
  var HISTORY_PAGE_SIZE = 80;
  var HISTORY_WINDOW_MAX_ITEMS = HISTORY_PAGE_SIZE * 4;
  var HISTORY_DETAIL_CACHE_LIMIT = 24;
  var HISTORY_DELETE_TOMBSTONE_TTL_MS = 5 * 60 * 1000;
  var HISTORY_FILTER_AUTO_LOAD_PAGE_LIMIT = 3;
  var LIGHTBOX_ZOOM_MIN = 1;
  var LIGHTBOX_ZOOM_MAX = 4;
  var LIGHTBOX_ZOOM_STEP = 0.25;

  function _currentHistoryScope() {
    var user = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    return user && user.role === 'admin' ? 'all' : 'gallery';
  }

  function _historySignature(items, total) {
    var parts = ['total:' + String(Number(total || 0) || 0)];
    (items || []).forEach(function(item) {
      parts.push([
        item && item.id || '',
        item && item.filename || '',
        item && item.thumb || '',
        item && item.is_public ? '1' : '0',
        item && item.is_hidden ? '1' : '0',
        item && item.hidden_at || '',
        item && item.deleted_at || '',
        item && item.protection_status || '',
        item && item.protection_score || '',
        item && item.protection_source || '',
        item && item.protection_checked_at || '',
        item && item.sort_index || '',
      ].join(':'));
    });
    return parts.join('|');
  }

  function _pruneDeletedHistoryIds(now) {
    now = now || Date.now();
    Object.keys(_deletedHistoryIds).forEach(function(id) {
      if (!_deletedHistoryIds[id] || now - _deletedHistoryIds[id] > HISTORY_DELETE_TOMBSTONE_TTL_MS) {
        delete _deletedHistoryIds[id];
      }
    });
  }

  function _markHistoryIdsDeleted(ids) {
    var now = Date.now();
    (ids || []).forEach(function(id) {
      id = String(id || '');
      if (id) _deletedHistoryIds[id] = now;
    });
  }

  function _unmarkHistoryIdsDeleted(ids) {
    (ids || []).forEach(function(id) {
      delete _deletedHistoryIds[String(id || '')];
    });
  }

  function _isHistoryIdLocallyDeleted(id) {
    _pruneDeletedHistoryIds();
    return !!_deletedHistoryIds[String(id || '')];
  }

  function _filterDeletedHistoryItems(items) {
    _pruneDeletedHistoryIds();
    return (items || []).filter(function(item) {
      var id = String(item && item.id || '');
      return !id || !_deletedHistoryIds[id];
    });
  }

  function _historyTotalAfterTombstones(total) {
    _pruneDeletedHistoryIds();
    return Math.max(0, (Number(total || 0) || 0) - Object.keys(_deletedHistoryIds).length);
  }

  function _nextHistoryFetchOffset() {
    _pruneDeletedHistoryIds();
    return Math.max(
      Number(_historyNextOffset || 0) || 0,
      (historyItems || []).length + Object.keys(_deletedHistoryIds).length
    );
  }

  function _lastLoadedHistoryCursorId() {
    var sorted = _sortHistoryItems(historyItems || []);
    var tail = sorted.length ? sorted[sorted.length - 1] : null;
    return String(tail && tail.id || '');
  }

  function _syncHistoryLoadedAllAfterLocalRemoval() {
    // Keep the server offset monotonic. Deleting/hiding shrinks local rows and total,
    // but the next offset must still point after the rows already fetched from server.
    _historyLoadedAll = _historyNextOffset >= _historyTotal;
  }

  function _syncDerivedHistoryState(options) {
    options = options || {};
    if (options.dataSignature !== false) {
      _historyDataSignature = _historySignature(historyItems, _historyTotal);
    }
    _filteredHistory = _applyPinnedHistoryOrder(_filterHistory(historyItems));
  }

  function _bumpHistoryFilterToken() {
    _historyFilterToken += 1;
    return _historyFilterToken;
  }

  function _resetHistoryPagingForFilter() {
    _historyNextOffset = 0;
    _historyLoadedAll = false;
    _historyLoadingMore = false;
    _historyLoadError = '';
    _historyFilterAutoLoads = 0;
    _histVisibleCount = 0;
    _lastRenderedHistCount = 0;
    _lastGalleryHash = '';
  }

  function _isAtomicDeleteRenderBlocked() {
    return !!(_atomicDeleteRenderBlockUntil && Date.now() < _atomicDeleteRenderBlockUntil);
  }

  function _atomicDeleteBlockRemainingMs() {
    return Math.max(0, (_atomicDeleteRenderBlockUntil || 0) - Date.now());
  }

  function _bindSentinelRearmScroll() {
    if (_sentinelRearmScrollBound) return;
    _sentinelRearmScrollBound = true;
    _historyBackTopRoots().forEach(function(root) {
      root.addEventListener('scroll', _onSentinelRearmScroll, { passive: true });
    });
  }

  function _unbindSentinelRearmScroll() {
    if (!_sentinelRearmScrollBound) return;
    _sentinelRearmScrollBound = false;
    _historyBackTopRoots().forEach(function(root) {
      root.removeEventListener('scroll', _onSentinelRearmScroll);
    });
  }

  function _finishSentinelRearmAfterDelete() {
    if (_isAtomicDeleteRenderBlocked()) {
      _scheduleSentinelRearmAfterAtomicDelete();
      return;
    }
    _sentinelRearmAfterScroll = false;
    _sentinelRearmScrollSeen = false;
    _unbindSentinelRearmScroll();
    _attachSentinel();
    _triggerVisibleSentinelLoad();
  }

  function _onSentinelRearmScroll() {
    if (!_sentinelRearmAfterScroll) return;
    _sentinelRearmScrollSeen = true;
    if (!_isAtomicDeleteRenderBlocked()) {
      _finishSentinelRearmAfterDelete();
    }
  }

  function _scheduleSentinelRearmAfterAtomicDelete() {
    _sentinelRearmAfterScroll = true;
    _bindSentinelRearmScroll();
    if (_sentinelRearmTimer) return;
    _sentinelRearmTimer = setTimeout(function() {
      _sentinelRearmTimer = 0;
      _finishSentinelRearmAfterDelete();
    }, _atomicDeleteBlockRemainingMs() + 40);
  }

  function _isSentinelNearViewport(sentinel) {
    if (!sentinel || !sentinel.getBoundingClientRect) return false;
    var rect = sentinel.getBoundingClientRect();
    var viewportH = window.innerHeight || document.documentElement.clientHeight || 0;
    var preloadPx = _historyLazyPreloadDistance();
    return rect.top < viewportH + preloadPx && rect.bottom >= -preloadPx;
  }

  function _historyLazyPreloadDistance() {
    var gallery = document.getElementById('gallery');
    var cards = gallery ? Array.from(gallery.querySelectorAll('.gi[data-hist-id]')).slice(-8) : [];
    var heights = cards.map(function(card) {
      return Math.round(card.getBoundingClientRect().height || card.offsetHeight || 0);
    }).filter(function(height) {
      return height > 80;
    }).sort(function(a, b) {
      return a - b;
    });
    var median = heights.length ? heights[Math.floor(heights.length / 2)] : 0;
    return Math.max(320, Math.min(900, median || 0));
  }

  function _triggerVisibleSentinelLoad() {
    if (_isAtomicDeleteRenderBlocked()) return;
    var sentinel = document.getElementById('masonrySentinel');
    if (!_isSentinelNearViewport(sentinel)) return;
    var activeItems = _groupHistoryForGallery(_hasActiveGalleryFilters() ? _filteredHistory : historyItems);
    if (_histVisibleCount < activeItems.length) {
      _histVisibleCount = Math.min(_histVisibleCount + _batchSize(), activeItems.length);
      _appendNewHistoryCards();
    } else if (!_historyLoadedAll && _canAutoLoadMoreHistory()) {
      _loadMoreHistory();
    }
  }

  function _scheduleGalleryRender(reason, options) {
    options = options || {};
    _galleryRenderReason = reason || _galleryRenderReason || 'state:update';
    if (options.force) _lastGalleryHash = '';
    if (options.clearDeleteBlock) _atomicDeleteRenderBlockUntil = 0;
    if (_isAtomicDeleteRenderBlocked()) return;

    var run = function() {
      _renderTimer = null;
      if (_isAtomicDeleteRenderBlocked()) return;
      _renderGalleryImpl();
      _scheduleHistoryBackTopSync();
    };

    if (options.immediate) {
      if (_renderTimer) {
        cancelAnimationFrame(_renderTimer);
        _renderTimer = null;
      }
      run();
      return;
    }

    if (_renderTimer) return;
    _renderTimer = requestAnimationFrame(run);
  }

  var _galleryStore = {
    schedule: function(reason, options) {
      _scheduleGalleryRender(reason, options);
    },
    commit: function(reason, mutate, options) {
      if (typeof mutate === 'function') mutate();
      _scheduleGalleryRender(reason, Object.assign({ force: true }, options || {}));
    }
  };

  function _historyPromptPreview(text, maxLen) {
    text = String(text || '').trim();
    maxLen = maxLen || 320;
    return text.length > maxLen ? text.slice(0, maxLen).trim() + '...' : text;
  }

  function _compactHistoryRecord(item) {
    if (!item) return item;
    var record = Object.assign({}, item);
    if (!record.prompt_preview && record.prompt) record.prompt_preview = _historyPromptPreview(record.prompt);
    record.prompt = '';
    delete record.field_values;
    record.__compact = true;
    return record;
  }

  function _touchHistoryDetailCache(id) {
    id = String(id || '');
    if (!id) return;
    _historyDetailOrder = _historyDetailOrder.filter(function(existing) { return existing !== id; });
    _historyDetailOrder.unshift(id);
    while (_historyDetailOrder.length > HISTORY_DETAIL_CACHE_LIMIT) {
      var evicted = _historyDetailOrder.pop();
      delete _historyDetailCache[evicted];
    }
  }

  function _cacheHistoryDetail(detail) {
    if (!detail || !detail.id) return detail;
    var id = String(detail.id || '');
    var cached = Object.assign({}, detail);
    delete cached.__compact;
    _historyDetailCache[id] = cached;
    _touchHistoryDetailCache(id);
    return cached;
  }

  function _cachedHistoryDetail(id) {
    id = String(id || '');
    var cached = id ? _historyDetailCache[id] : null;
    if (cached) _touchHistoryDetailCache(id);
    return cached || null;
  }

  function _removeOptimisticHistoryIds(ids) {
    (ids || []).forEach(function(id) {
      delete _optimisticHistoryById[String(id || '')];
      delete _historyDetailCache[String(id || '')];
      _historyDetailOrder = _historyDetailOrder.filter(function(cachedId) { return cachedId !== String(id || ''); });
    });
  }

  function _encodeMediaPath(filename) {
    return String(filename || '').split('/').map(encodeURIComponent).join('/');
  }

  function _lightboxImageUrl(filename) {
    return `${API}/api/images/${_encodeMediaPath(filename)}`;
  }

  function _lightboxMediaUrl(item) {
    if (item && item.__asset_content_url) return String(item.__asset_content_url);
    return _lightboxImageUrl(item && item.filename || '');
  }

  function _lightboxDownloadUrl(filename) {
    return `${_lightboxImageUrl(filename)}?download=1`;
  }

  function _thumbImageUrl(filename) {
    return `${API}/api/thumbs/${_encodeMediaPath(filename)}`;
  }

  function _lightboxInputImageUrl(filename) {
    return `${API}/api/input-image/${_encodeMediaPath(filename)}`;
  }

  function _mediaType(itemOrType, filename) {
    var explicit = typeof itemOrType === 'string'
      ? itemOrType
      : (itemOrType && itemOrType.media_type);
    explicit = String(explicit || '').toLowerCase();
    if (explicit === 'video') return 'video';
    if (explicit === 'audio') return 'audio';
    var name = String(filename || (itemOrType && itemOrType.filename) || '');
    if (/\.(wav|flac|mp3|m4a|aac|ogg|opus)(\?|$)/i.test(name)) return 'audio';
    return /\.(mp4|webm|mov|m4v)(\?|$)/i.test(name) ? 'video' : 'image';
  }

  function _isVideoItem(item) {
    return _mediaType(item) === 'video';
  }

  function _isAudioItem(item) {
    return _mediaType(item) === 'audio';
  }

  function _audioKind(item) {
    var capability = String(item && item.capability || '').toLowerCase();
    var workflow = String(item && item.workflow || '').toLowerCase();
    var workflowType = String(item && item.workflow_type || '').toLowerCase();
    var workflowName = String(item && item.workflow_name || '').toLowerCase();
    var hint = capability + ' ' + workflow + ' ' + workflowType + ' ' + workflowName;
    if (capability === 'text_to_music' || /text_to_music|音乐|music/.test(hint)) return 'music';
    if (capability === 'text_to_speech' || /text_to_speech|语音|tts|speech/.test(hint)) return 'speech';
    return 'audio';
  }

  function _audioKindLabel(kind) {
    return kind === 'music' ? '音乐' : (kind === 'speech' ? '语音' : '音频');
  }

  function _audioKindIcon(kind) {
    return kind === 'speech' ? 'mic' : 'audio-wave';
  }

  function _lightboxDownloadName(filename) {
    if (!filename) return 'image.png';
    var parts = String(filename).split('/');
    return parts[parts.length - 1] || 'image.png';
  }

  async function _historyJsonOrThrow(response, label) {
    if (!response.ok) {
      throw new Error(`${label}失败（${response.status}）`);
    }
    var data = await response.json();
    if (!data || !data.ok) {
      throw new Error(`${label}失败`);
    }
    return data;
  }

  function _mergeHistoryDetail(detail) {
    if (!detail || !detail.id) return detail;
    var fullDetail = _cacheHistoryDetail(detail);
    var id = String(detail.id || '');
    var compact = _compactHistoryRecord(fullDetail);
    [historyItems, _filteredHistory, lbItems].forEach(function(list) {
      (list || []).forEach(function(item) {
        if (String(item && item.id || '') === id) {
          Object.assign(item, compact);
        }
      });
    });
    if (_lbCurrentItem && String(_lbCurrentItem.id || '') === id) {
      _lbCurrentItem = Object.assign({}, fullDetail);
    }
    _lastGalleryHash = '';
    return fullDetail;
  }

  async function getHistoryDetail(itemOrId) {
    var item = typeof itemOrId === 'object' ? itemOrId : null;
    var id = String((item && item.id) || itemOrId || '');
    if (!id) return item;
    var cached = _cachedHistoryDetail(id);
    if (cached) return _mergeHistoryDetail(cached);
    if (item && !item.__compact && item.field_values) return _mergeHistoryDetail(item);
    if (_historyDetailPromises[id]) return _historyDetailPromises[id];
    _historyDetailPromises[id] = (async function() {
      var authHeaders = window.CW && CW.auth && CW.auth.getAuthHeaders ? CW.auth.getAuthHeaders() : {};
      var r = await fetch(`${API}/api/history/${encodeURIComponent(id)}`, { headers: Object.assign({}, authHeaders) });
      var d = await _historyJsonOrThrow(r, '加载复刻信息');
      return _mergeHistoryDetail(d.data || {});
    })();
    try {
      return await _historyDetailPromises[id];
    } finally {
      delete _historyDetailPromises[id];
    }
  }

  function _syncLightboxDownload(filename, mediaType) {
    var link = $('#lbDownload');
    if (!link) return;
    var imageUrl = _lightboxImageUrl(filename || '');
    var url = _lightboxDownloadUrl(filename || '');
    var downloadName = _lightboxDownloadName(filename || '');
    var resolvedType = _mediaType(mediaType || '', filename || '');
    link.href = url;
    link.setAttribute('download', downloadName);
    link.dataset.url = url;
    link.dataset.imageUrl = imageUrl;
    link.dataset.filename = downloadName;
    link.dataset.mediaType = resolvedType;
    link.title = resolvedType === 'video' ? '下载视频' : (resolvedType === 'audio' ? '下载音频' : '下载原图');
  }

  function _syncLightboxDirectDownload(mediaUrl, filename, mediaType) {
    var link = $('#lbDownload');
    if (!link) return;
    var resolvedType = _mediaType(mediaType || '', filename || mediaUrl || '');
    var downloadName = _lightboxDownloadName(filename || '') || 'asset';
    link.href = mediaUrl || '';
    link.setAttribute('download', downloadName);
    link.dataset.url = mediaUrl || '';
    link.dataset.imageUrl = mediaUrl || '';
    link.dataset.filename = downloadName;
    link.dataset.mediaType = resolvedType;
    link.title = resolvedType === 'video' ? '下载视频' : (resolvedType === 'audio' ? '下载音频' : '下载原图');
  }

  function _historyOriginalImageRef(item) {
    if (!item || _isVideoItem(item) || _isAudioItem(item)) return '';
    var fields = item.field_values || item.fields || {};
    if (!fields || typeof fields !== 'object') return '';
    var imageExts = /\.(png|jpe?g|webp|bmp)(\?|$)/i;
    for (var key in fields) {
      if (!Object.prototype.hasOwnProperty.call(fields, key)) continue;
      var value = fields[key];
      if (typeof value !== 'string') continue;
      var field = String(key || '').split('::').pop().toLowerCase();
      if (!(field.indexOf('image') === 0 || field === 'upload')) continue;
      var rel = value.replace(/\\/g, '/').replace(/^\/+/, '');
      if (imageExts.test(rel)) return rel;
    }
    return '';
  }

  function _setCompareButtonActive(active) {
    var btn = $('#lbCompareBtn');
    if (!btn) return;
    btn.classList.toggle('is-active', !!active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  }

  function _clearLightboxCompareResourceCache() {
    Object.keys(_lbCompareResourceCache).forEach(function(src) {
      var entry = _lbCompareResourceCache[src];
      if (entry) entry.active = false;
      if (entry && entry.objectUrl && window.URL && typeof window.URL.revokeObjectURL === 'function') {
        window.URL.revokeObjectURL(entry.objectUrl);
      }
    });
    _lbCompareResourceCache = {};
  }

  function _loadLightboxCompareResource(src) {
    src = String(src || '');
    if (!src) return Promise.reject(new Error('empty image source'));
    var cached = _lbCompareResourceCache[src];
    if (cached) return cached.promise;
    var entry = { active: true, objectUrl: '', promise: null };
    entry.promise = fetch(src, { credentials: 'same-origin' })
      .then(function(response) {
        if (!response.ok) throw new Error('image request failed');
        return response.blob();
      })
      .then(function(blob) {
        if (!entry.active) throw new Error('stale image resource');
        if (!window.URL || typeof window.URL.createObjectURL !== 'function') {
          return { src: src, width: 0, height: 0 };
        }
        entry.objectUrl = window.URL.createObjectURL(blob);
        return new Promise(function(resolve, reject) {
          var probe = new Image();
          probe.onload = function() {
            if (!entry.active) {
              window.URL.revokeObjectURL(entry.objectUrl);
              reject(new Error('stale image resource'));
              return;
            }
            resolve({
              src: entry.objectUrl,
              width: probe.naturalWidth || probe.width || 0,
              height: probe.naturalHeight || probe.height || 0,
            });
          };
          probe.onerror = function() {
            reject(new Error('image decode failed'));
          };
          probe.src = entry.objectUrl;
        });
      })
      .catch(function(error) {
        if (entry.objectUrl && window.URL && typeof window.URL.revokeObjectURL === 'function') {
          window.URL.revokeObjectURL(entry.objectUrl);
        }
        if (_lbCompareResourceCache[src] === entry) delete _lbCompareResourceCache[src];
        throw error;
      });
    _lbCompareResourceCache[src] = entry;
    return entry.promise;
  }

  function _isLightboxCompareGeneratedSource(src) {
    return !!(
      src &&
      _lbCompareState.generatedSrc === src &&
      _lbCompareState.originalSrc
    );
  }

  function _syncLightboxCompare(item) {
    var btn = $('#lbCompareBtn');
    var originalRef = _historyOriginalImageRef(item);
    var canCompare = !!(item && item.filename && originalRef);
    var previousGeneratedSrc = _lbCompareState.generatedSrc;
    var previousOriginalSrc = _lbCompareState.originalSrc;
    _lbCompareState = {
      generatedSrc: canCompare ? _lightboxImageUrl(item.filename) : '',
      originalSrc: canCompare ? _lightboxInputImageUrl(originalRef) : '',
      showingOriginal: false,
    };
    if (
      previousGeneratedSrc !== _lbCompareState.generatedSrc ||
      previousOriginalSrc !== _lbCompareState.originalSrc
    ) {
      _clearLightboxCompareResourceCache();
    }
    if (canCompare) {
      _loadLightboxCompareResource(_lbCompareState.generatedSrc).catch(function() {});
      _loadLightboxCompareResource(_lbCompareState.originalSrc).catch(function() {});
    }
    if (btn) {
      btn.style.display = canCompare ? '' : 'none';
      btn.disabled = !canCompare;
      btn.classList.toggle('is-disabled', !canCompare);
      btn.classList.remove('is-active');
      btn.setAttribute('aria-pressed', 'false');
      btn.title = '图片对比';
    }
  }

  function _setLightboxCompareImage(src, showingOriginal) {
    if (!src) return;
    var fullImg = $('#lbFullImg');
    var stage = $('#lbStage');
    if (stage) stage.classList.add('is-live');
    _lbCompareState.showingOriginal = !!showingOriginal;
    _setCompareButtonActive(!!showingOriginal);
    if (!fullImg) return;
    var token = ++_lbLoadToken;
    _loadLightboxCompareResource(src).then(function(resource) {
      if (token !== _lbLoadToken) return;
      fullImg.src = resource.src;
      fullImg.classList.add('lb-full-visible');
    }).catch(function() {
      if (token !== _lbLoadToken) return;
      _lbCompareState.showingOriginal = false;
      _setCompareButtonActive(false);
      if (window.CW && CW.toast) CW.toast('图片加载失败', 'error');
    });
  }

  function _isMinimaxH3HistoryItem(item) {
    if (!item) return false;
    var haystack = [
      item.workflow,
      item.workflow_name,
      item.workflow_type,
      item.executor_type,
      item.provider_model,
    ].filter(Boolean).join(' ');
    return /(?:mini\s*max|mmx)[^\n]{0,36}h3|h3[^\n]{0,36}(?:mini\s*max|mmx)/i.test(haystack);
  }

  function _h3FinalPromptText(item) {
    var fields = item && (item.field_values || item.fields);
    return String(
      (item && item.final_prompt) ||
      (item && item.finalPrompt) ||
      (item && item.__h3_final_prompt) ||
      (fields && (fields.__h3_final_prompt || fields['__h3_final_prompt'])) ||
      ''
    ).trim();
  }

  function _h3FieldValue(item, key) {
    var fields = item && (item.field_values || item.fields);
    if (!fields || typeof fields !== 'object') return '';
    if (Object.prototype.hasOwnProperty.call(fields, key)) return fields[key];
    var suffix = '::' + key;
    var names = Object.keys(fields);
    for (var i = 0; i < names.length; i += 1) {
      if (String(names[i]).endsWith(suffix)) return fields[names[i]];
    }
    return '';
  }

  function _h3ParseJsonField(value) {
    if (Array.isArray(value) || (value && typeof value === 'object')) return value;
    if (typeof value !== 'string' || !value.trim()) return null;
    try { return JSON.parse(value); } catch (err) { return null; }
  }

  function _h3PromptStagePlan(item) {
    var parsed = _h3ParseJsonField(_h3FieldValue(item, '__h3_addguide_stage_prompt_plan'));
    return Array.isArray(parsed) ? parsed : [];
  }

  function _h3PromptCaptureCount(item) {
    var parsed = _h3ParseJsonField(_h3FieldValue(item, '__h3_prompt_capture_ids'));
    return Array.isArray(parsed) ? parsed.length : 0;
  }

  function _h3PromptStageWindow(planEntry) {
    if (!planEntry || typeof planEntry !== 'object') return null;
    var value = planEntry.source_window || planEntry.global_window || planEntry.window;
    if (!Array.isArray(value) || value.length < 2) return null;
    var start = Number(value[0]);
    var end = Number(value[1]);
    if (!Number.isFinite(start) || !Number.isFinite(end)) return null;
    return [start, end];
  }

  function _h3PromptStageWindowLabel(windowValue) {
    if (!windowValue || windowValue.length < 2) return '';
    return '全局 ' + Number(windowValue[0]).toFixed(2) + '–' + Number(windowValue[1]).toFixed(2) + ' 秒';
  }

  function _splitH3PromptStages(text, expectedCount) {
    text = String(text || '').trim();
    expectedCount = Number(expectedCount || 0);
    if (!text || expectedCount <= 1) return text ? [text] : [];

    // New records have a structured stages field. These prefixes only exist
    // for compatibility with older jobs whose final_prompt was joined from
    // multiple capture nodes without a delimiter.
    var prefixRe = /(^|\n)[ \t]*(?:subject_definitions\s*:|MiniMax-H3\s+reference\s+binding\s*:|\[公共连续性信息\])/g;
    var starts = [];
    var match;
    while ((match = prefixRe.exec(text))) {
      starts.push(match.index + (match[1] ? match[1].length : 0));
    }
    if (starts.length >= expectedCount) {
      starts = starts.slice(0, expectedCount);
      if (starts[0] > 0) starts[0] = 0;
      return starts.map(function(start, index) {
        var end = index + 1 < starts.length ? starts[index + 1] : text.length;
        return text.slice(start, end).trim();
      }).filter(Boolean);
    }
    return [text];
  }

  function _h3FinalPromptStages(item, text) {
    text = String(text || '').trim();
    var rawStages = _h3ParseJsonField(_h3FieldValue(item, '__h3_final_prompt_stages'));
    if (rawStages && !Array.isArray(rawStages) && Array.isArray(rawStages.stages)) {
      rawStages = rawStages.stages;
    }
    var stagePlan = _h3PromptStagePlan(item);
    if (Array.isArray(rawStages)) {
      var structured = rawStages.map(function(entry, index) {
        if (typeof entry === 'string') {
          return {
            text: entry.trim(),
            stage: index + 1,
            sourceWindow: _h3PromptStageWindow(stagePlan[index]),
          };
        }
        if (!entry || typeof entry !== 'object') return null;
        return {
          text: String(entry.text || entry.prompt || entry.final_prompt || '').trim(),
          stage: entry.stage || index + 1,
          sourceWindow: _h3PromptStageWindow(entry) || _h3PromptStageWindow(stagePlan[index]),
        };
      }).filter(function(entry) { return entry && entry.text; });
      if (structured.length > 1) return structured;
      if (structured.length === 1 && stagePlan.length <= 1) return structured;
    }

    var expectedCount = stagePlan.length || _h3PromptCaptureCount(item);
    var split = _splitH3PromptStages(text, expectedCount);
    if (split.length > 1) {
      return split.map(function(value, index) {
        return {
          text: value,
          stage: index + 1,
          sourceWindow: _h3PromptStageWindow(stagePlan[index]),
        };
      });
    }
    return text ? [{ text: text }] : [];
  }

  function _renderH3PromptInfo(item, text) {
    var container = $('#h3PromptInfoStages');
    var stages = _h3FinalPromptStages(item, text);
    _lbH3PromptCopyText = String(text || '').trim();
    if (!container) {
      var legacy = $('#h3PromptInfoText');
      if (legacy) legacy.textContent = _lbH3PromptCopyText;
      return stages;
    }
    if (stages.length <= 1) {
      container.classList.remove('is-multi');
      container.innerHTML = '<pre id="h3PromptInfoText" class="h3-prompt-info-text"></pre>';
      var single = $('#h3PromptInfoText');
      if (single) single.textContent = stages[0] ? stages[0].text : _lbH3PromptCopyText;
      return stages;
    }
    container.classList.add('is-multi');
    container.innerHTML = stages.map(function(stage, index) {
      var stageNumber = Number(stage.stage || index + 1) || index + 1;
      var windowLabel = _h3PromptStageWindowLabel(stage.sourceWindow);
      return '<article class="h3-prompt-info-stage">'
        + '<div class="h3-prompt-info-stage-head">'
        + '<strong>第' + stageNumber + '段</strong>'
        + (windowLabel ? '<span>' + escH(windowLabel) + '</span>' : '')
        + '</div>'
        + '<pre class="h3-prompt-info-stage-text">' + escH(stage.text) + '</pre>'
        + '</article>';
    }).join('');
    return stages;
  }

  function _syncH3PromptInfoButton(item) {
    var button = $('#lbH3PromptInfoBtn');
    if (!button) return;
    var visible = _isMinimaxH3HistoryItem(item) && !!_h3FinalPromptText(item);
    button.style.display = visible ? '' : 'none';
    button.disabled = false;
    button.classList.remove('is-disabled');
    button.title = visible ? '查看最终采样提示词' : '';
    button.setAttribute('aria-label', '查看最终采样提示词');
  }

	  function _syncLightboxActions(item) {
	    _lbCurrentItem = item || null;
	    _syncH3PromptInfoButton(item);
	    var favBtn = $('#lbFavoriteBtn');
	    var shareBtn = $('#lbShareBtn');
	    var deleteBtn = $('#lbDeleteBtn');
	    var hideBtn = $('#lbHideBtn');
	    var protectionBtn = $('#lbProtectionBtn');
	    var videoEditBtn = $('#lbVideoEditBtn');
	    var imageExportMenu = $('#lbImageExportMenu');
	    var audioExportMenu = $('#lbAudioExportMenu');
	    var copyMediaUrlBtn = $('#lbCopyMediaUrlBtn');
	    var copyAudioUrlBtn = $('#lbCopyAudioUrlBtn');
	    var imageShareHomeBtn = $('#lbImageShareHomeBtn');
	    var actionState = _historyActionState(item);
	    var canExport = _canExportLightboxItem(item);
	    var mediaType = _mediaType(item, item && item.filename);
	    var mediaLabel = mediaType === 'video' ? '视频' : (mediaType === 'audio' ? '音频' : '图片');
	    var canCopyMediaUrl = !!(item && item.filename && canExport);
	    var isFav = !!(actionState && actionState.isFavorited);
	    var isHidden = !!(item && item.is_hidden);
	    var protectionStatus = String(item && item.protection_status || 'safe').toLowerCase();
	    var isProtected = protectionStatus === 'protected';
	    if (!item) _hideLBImageExportMenu();
	    if (favBtn) {
	      favBtn.style.display = actionState.canFavorite ? '' : 'none';
      favBtn.classList.toggle('is-active', isFav);
      favBtn.disabled = !actionState.canFavorite;
      favBtn.classList.toggle('is-disabled', !actionState.canFavorite);
      favBtn.title = isFav ? '取消收藏' : '收藏';
    }
	    if (shareBtn) {
	      shareBtn.style.display = canExport ? '' : 'none';
	      shareBtn.classList.toggle('is-shared', !!(item && item.is_public));
	      shareBtn.disabled = !canExport;
	      shareBtn.classList.toggle('is-disabled', !canExport);
	      shareBtn.title = _isAudioItem(item) ? '导出音频' : '导出';
	      shareBtn.setAttribute('aria-label', _isAudioItem(item) ? '导出音频' : '导出');
	      var activeExportMenu = _isAudioItem(item) ? audioExportMenu : imageExportMenu;
	      shareBtn.setAttribute('aria-expanded', activeExportMenu && !activeExportMenu.hidden ? 'true' : 'false');
	    }
	    [copyMediaUrlBtn, copyAudioUrlBtn].forEach(function(button) {
	      if (!button) return;
	      button.disabled = !canCopyMediaUrl;
	      button.classList.toggle('is-disabled', !canCopyMediaUrl);
	      button.title = canCopyMediaUrl ? '复制' + mediaLabel + ' URL' : '';
	      button.setAttribute('aria-label', canCopyMediaUrl ? '复制' + mediaLabel + ' URL' : '复制当前素材 URL');
	    });
	    if (imageShareHomeBtn) {
      var shared = !!(item && item.is_public);
      imageShareHomeBtn.style.display = actionState.canShare ? '' : 'none';
      imageShareHomeBtn.classList.toggle('is-shared', shared);
	      imageShareHomeBtn.title = shared ? '取消首页分享' : '分享到首页列表';
	      imageShareHomeBtn.setAttribute('aria-label', shared ? '取消首页分享' : '分享到首页列表');
	    }
	    if (deleteBtn) {
	      var canDelete = !!(item && item.id && actionState.canDelete);
	      deleteBtn.style.display = canDelete ? '' : 'none';
	      deleteBtn.disabled = !canDelete;
	      deleteBtn.classList.toggle('is-disabled', !canDelete);
	      deleteBtn.dataset.historyId = canDelete ? String(item.id) : '';
	      deleteBtn.title = canDelete ? '删除' : '';
	    }
	    if (hideBtn) {
	      var canHide = !!(item && item.id && actionState.canHide);
	      var hideIcon = hideBtn.querySelector('use');
	      hideBtn.style.display = canHide ? '' : 'none';
	      hideBtn.disabled = !canHide;
	      hideBtn.classList.toggle('is-disabled', !canHide);
	      hideBtn.classList.toggle('is-active', isHidden);
	      hideBtn.dataset.historyId = canHide ? String(item.id) : '';
	      hideBtn.title = isHidden ? '取消隐藏' : '隐藏';
	      hideBtn.setAttribute('aria-label', isHidden ? '取消隐藏' : '隐藏');
	      if (hideIcon) hideIcon.setAttribute('href', isHidden ? '#icon-eye-off' : '#icon-eye');
	    }
	    if (protectionBtn) {
	      var canProtect = !!(item && item.id && actionState.canProtect);
	      protectionBtn.style.display = canProtect ? '' : 'none';
	      protectionBtn.disabled = !canProtect;
	      protectionBtn.classList.toggle('is-disabled', !canProtect);
	      protectionBtn.classList.toggle('is-active', isProtected);
	      protectionBtn.dataset.historyId = canProtect ? String(item.id) : '';
	      protectionBtn.title = isProtected ? '取消图片保护标记' : '标记为需要保护';
	      protectionBtn.setAttribute('aria-label', isProtected ? '取消图片保护标记' : '标记为需要保护');
	    }
	    if (videoEditBtn) {
	      var canEditVideo = !!(item && item.id && _isVideoItem(item));
	      videoEditBtn.style.display = canEditVideo ? '' : 'none';
	      videoEditBtn.disabled = !canEditVideo;
	      videoEditBtn.classList.toggle('is-disabled', !canEditVideo);
	    }
	  }

  function _historyFavoriteKey(item) {
    if (!item) return '';
    return String(item.id || item.filename || item.original || item.prompt || '');
  }

  function _isHistoryFavorited(item) {
    if (!item) return false;
    if (window.CW && CW.auth && typeof CW.auth.getHistoryActionState === 'function') {
      return !!CW.auth.getHistoryActionState(item).isFavorited;
    }
    var key = _historyFavoriteKey(item);
    return !!(key && _lbFavorites[key]);
  }

  function _historyActionState(item) {
    if (window.CW && CW.auth && typeof CW.auth.getHistoryActionState === 'function') {
      return CW.auth.getHistoryActionState(item);
    }
    return {
      hasUser: false,
      canFavorite: false,
      canShare: false,
      canHide: false,
      canProtect: false,
      canDelete: false,
      isFavorited: false
    };
  }

  function _canExportLightboxItem(item) {
    return !!(item && item.__asset_library) || !!_historyActionState(item).canShare;
  }

  function _favoriteBadgeHtml(item) {
    var actionState = _historyActionState(item);
    var isFav = !!actionState.isFavorited;
    var id = item && item.id ? String(item.id) : '';
    if (!actionState.canFavorite) return '';
    if (!id || !(window.CW && CW.auth && typeof CW.auth.toggleHistoryFavorite === 'function')) return '';
    return '<button class="gi-fav-btn' + (isFav ? ' is-active' : '') + '" type="button" title="' + (isFav ? '取消收藏' : '收藏') + '" aria-label="' + (isFav ? '取消收藏' : '收藏') + '" onclick="event.stopPropagation();CW.auth.toggleHistoryFavorite(\'' + escA(id) + '\')"><svg class="cw-icon" width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21.2 10.7 20C5.8 15.6 2.5 12.6 2.5 8.8 2.5 5.8 4.8 3.5 7.8 3.5c1.7 0 3.3.8 4.2 2.1.9-1.3 2.5-2.1 4.2-2.1 3 0 5.3 2.3 5.3 5.3 0 3.8-3.3 6.8-8.2 11.2L12 21.2Z"/></svg></button>';
  }

function _attachSentinel() {
    const sentinel = document.getElementById('masonrySentinel');
    if (!sentinel) return;
    if (sentinel.dataset.autoLoadDisabled === '1') return;
    if (_isAtomicDeleteRenderBlocked()) {
      _scheduleSentinelRearmAfterAtomicDelete();
      return;
    }
    if (_sentinelObs) _sentinelObs.disconnect();
    _sentinelObs = new IntersectionObserver(
      (entries) => {
        if (_isAtomicDeleteRenderBlocked()) {
          _scheduleSentinelRearmAfterAtomicDelete();
          return;
        }
        if (entries[0].isIntersecting) _triggerVisibleSentinelLoad();
      },
      { root: null, rootMargin: _historyLazyPreloadDistance() + 'px', threshold: 0 },
    );
    _sentinelObs.observe(sentinel);
  }

  _sentinelObs = null;
  // ═══ Unified card rendering ═══
  const _EXECUTION_JOB_STATUSES = new Set([
    'dispatching', 'preparing', 'starting_comfyui', 'submitting',
    'generating', 'downloading', 'checking'
  ]);

  function _isExecutionJobStatus(status) {
    return _EXECUTION_JOB_STATUSES.has(String(status || '').toLowerCase());
  }

  function _jobTimerTs(j) {
    if (!j || !_isExecutionJobStatus(j.status)) return 0;
    // Queue time is deliberately excluded. The backend provides a
    // post-queue runtime start so cold-start preparation is counted too.
    const candidates = [j.runtime_started_at, j.semaphore_acquired_at, j.generating_at, j.submitted_at];
    for (const value of candidates) {
      const ts = Number(value || 0);
      if (Number.isFinite(ts) && ts > 0) return ts > 100000000000 ? ts / 1000 : ts;
    }
    return 0;
  }

  function _jobShowsTimer(j) {
    return !!_jobTimerTs(j);
  }

  function _jobHasLiveProgress(j) {
    var tracking = j && j.remote_tracking;
    if (!tracking || typeof tracking !== 'object') return true;
    if (tracking.progress_source === 'websocket') return true;
    return tracking.progress_known !== false && tracking.progress_source !== 'remote_status' && !['running', 'pending', 'unavailable', 'missing'].includes(tracking.state);
  }

  function _jobProgressPct(j) {
    if (!_jobHasLiveProgress(j)) return 0;
    var pct = Number(j && j.progress ? j.progress.pct : 0);
    if (!isFinite(pct)) pct = 0;
    return Math.max(0, Math.min(100, pct));
  }

  function _jobProgressClass(j) {
    var status = j && j.status;
    return _jobProgressPct(j) <= 0 && (status === 'generating' || status === 'submitting') ? ' progress-unknown' : '';
  }

  function _jobStatusOverlayHtml(content) {
    return `<div class="job-status-overlay">${content}</div>`;
  }

  function _jobTimerHtml(j) {
    if (!_jobShowsTimer(j)) return '';
    var ts = _jobTimerTs(j);
    if (!ts) return '';
    var estimateLabel = j.estimated_duration_label || '';
    var timerText = window.CW.formatJobElapsedWithEstimate
      ? window.CW.formatJobElapsedWithEstimate(ts, estimateLabel)
      : window.CW.formatElapsed(ts);
    return `<div class="gi-timer-row"><span class="gi-timer" data-ts="${escA(ts)}" data-estimate-label="${escA(estimateLabel)}">${escH(timerText)}</span></div>`;
  }

  function _neutralJobStatusMessage(value) {
    const text = String(value || '');
    const image = '图' + '片';
    const picture = '图' + '像';
    return text
      .replace(/出图失败/g, '任务失败')
      .replace(/出图中/g, '任务执行中')
      .replace(/结束出图/g, '任务成功')
      .replace(/^error$/i, '任务失败')
      .replace(/^done$/i, '任务成功')
      .replace(/^paused$/i, '任务暂停')
      .replace(/^queued$/i, '任务排队中')
      .replace(new RegExp('正在拉取' + image, 'g'), '正在保存结果')
      .replace(new RegExp('拉取' + image + '超时', 'g'), '保存结果超时')
      .replace(new RegExp(image + '校验中', 'g'), '内容校验中')
      .replace(new RegExp(image + '保存中', 'g'), '结果保存中')
      .replace(new RegExp('保存' + image, 'g'), '保存结果')
      .replace(new RegExp('解码' + picture, 'g'), '解码内容')
      .replace(new RegExp('编码' + picture, 'g'), '编码内容')
      .replace(new RegExp(picture + '缩放', 'g'), '缩放内容')
      .replace(new RegExp('合成' + picture, 'g'), '合成内容')
      .replace(new RegExp('保存' + picture, 'g'), '保存结果');
  }

  function _jobStatusLabel(j, detail) {
    const status = String((j && j.status) || '').toLowerCase();
    if (status === 'queued') return '任务排队中';
    if (status === 'paused') return '任务暂停';
    if (status === 'submitting') return j && j.executor_type === 'cloud_api' ? '云端提交中' : '任务准备中';
    if (status === 'preparing' || status === 'dispatching' || status === 'starting_comfyui') return '任务准备中';
    if (status === 'generating') return '任务执行中';
    if (status === 'downloading') return '任务保存中';
    if (status === 'checking') return '任务校验中';
    if (status === 'done') return '任务成功';
    if (status === 'error') return '任务失败';
    if (status === 'retrying') return '任务重试中';
    return detail || status || '任务状态';
  }

  function _jobDetailNodeLabel(detail) {
    const msg = String(detail || '').trim();
    if (!msg || msg === '任务执行中' || msg === '任务执行中...' || msg === 'generating') return '';
    if (/^(任务准备中|任务排队中|任务保存中|任务校验中|提交工作流|等待实例开始执行|准备中)/.test(msg)) return '';
    if (/^(完成|任务成功|任务失败)$/.test(msg)) return '';
    return msg.replace(/\.{3,}/g, '').trim();
  }

  function _jobCurrentNodeLabel(j, detail) {
    const progress = (j && j.progress && typeof j.progress === 'object') ? j.progress : {};
    const currentNode = String(progress.current_node || '').trim();
    const samplerCur = Number(progress.sampler_cur || 0);
    const samplerTotal = Number(progress.sampler_total || 0);
    const detailNode = _jobDetailNodeLabel(detail);
    if (detailNode) return detailNode;
    if (currentNode) {
      if (samplerCur > 0 && samplerTotal > 0) return `${currentNode} ${samplerCur}/${samplerTotal}`;
      return currentNode;
    }
    return '';
  }

  function _jobStatusDisplayLabel(j, detail) {
    const label = _jobStatusLabel(j, detail);
    const status = String((j && j.status) || '').toLowerCase();
    if (status !== 'generating' && status !== 'submitting') return label;
    if (!_jobHasLiveProgress(j)) return label;
    const nodeLabel = status === 'generating' ? _jobCurrentNodeLabel(j, detail) : '';
    return nodeLabel || label;
  }

  function _jobProgressLabel(j) {
    const status = String((j && j.status) || '').toLowerCase();
    if (status !== 'generating' && status !== 'submitting') return '';
    if (!_jobHasLiveProgress(j)) return '';
    return `${Math.round(_jobProgressPct(j))}%`;
  }

  function _jobProgressBarHtml(j) {
    const label = _jobProgressLabel(j);
    if (!label) return '';
    const pct = Math.round(_jobProgressPct(j));
    return `<div class="gi-progress-top${_jobProgressClass(j)}" style="--progress-pct:${pct}%"><div class="gi-progress-fill" data-progress-width="${_jobProgressPct(j)}"></div><span class="gi-progress-label">${escH(label)}</span></div>`;
  }

  function _jobStatusTextHtml(status, label, detail) {
    const cls = escH(status || '');
    const title = detail && detail !== label ? ` title="${escA(detail)}"` : '';
    return `<div class="job-status-text ${cls}"${title}>${escH(label)}</div>`;
  }

  function _renderJobCard(j) {
    const rawLabel = j.prompt_preview || j.workflow?.replace('.json', '') || '...';
    const label = _displayPromptForWorkflowItem(j, rawLabel) || rawLabel;
    const statusMsg = _neutralJobStatusMessage(j.message || j.status);
    const statusLabel = _jobStatusDisplayLabel(j, statusMsg);
    const isExecutionJob = _isExecutionJobStatus(j.status);
    const executionClass = isExecutionJob ? ' job-card-running' : '';
    const hasImage = !!j.image;
    const jobCardMediaType = _mediaType(j.media_type, j.image);
    const isVideo = jobCardMediaType === 'video';
    const isAudio = jobCardMediaType === 'audio';
    const checkingPreview = j.status === 'checking' && (j.pending_thumb || j.pending_image);
    const imgSrc = hasImage && !isVideo ? _lightboxImageUrl(j.image) : '';
    const checkingImgSrc = checkingPreview
      ? (j.pending_thumb ? _thumbImageUrl(j.pending_thumb) : _lightboxImageUrl(j.pending_image))
      : '';
    const checkingSensitiveCls = j.status === 'checking' ? ' gi-sensitive' : '';

    // ── Image area ──
    let imgHtml = '';
    if (hasImage) {
      imgHtml = isAudio
        ? _mediaPreviewHtml(Object.assign({}, j, { filename: j.image, media_type: 'audio' }))
        : (imgSrc ? `<img src="${escA(imgSrc)}" loading="lazy" alt="">` : _videoPreviewHtml(j.image, j.thumb));
    } else {
      let statusHtml = '';
      if (checkingPreview) {
        imgHtml = `<img class="job-checking-preview" src="${escA(checkingImgSrc)}" loading="lazy" alt="">`;
      }
      if (isExecutionJob) {
        statusHtml += `<div class="job-spinner"></div>`;
      }
      // Every active state uses the same spinner → current node → runtime order.
      statusHtml += _jobStatusTextHtml(j.status, statusLabel, statusMsg);
      statusHtml += _jobTimerHtml(j);
      imgHtml += _jobStatusOverlayHtml(statusHtml);
    }

    // ── Badge ──
    const wfMeta = A._wfMeta[j.workflow] || {};
    const wfLabel = _itemWorkflowDisplayName(j);
    const wfTag = _itemTypeTag(j, wfMeta.tags);
    const tagHtml = wfTag ? `<div class="gi-type-badge ${wfTag.cls}">${wfTag.text}</div>` : '';

    // ── Info area ──
    // Type class for border color
    const _jTag1 = _itemTypeTag(j, wfMeta.tags);
    const _jCls1 = _jTag1 ? _jTag1.cls : '';
    const jTypeCls = _jCls1 ? 'gi-type-' + _jCls1.replace('wf-tag-', '') : '';
    const isCloudJob = window.CW.isCloudJob ? window.CW.isCloudJob(j) : j.executor_type === 'cloud_api';
    // A synchronous MiniMax request may not have a provider task id at all;
    // it is still already submitted and the backend correctly rejects delete.
    const cloudRemoteActive = isCloudJob && ['submitting', 'generating', 'downloading'].includes(String(j.status || ''));
    const canPauseJob = isCloudJob ? j.status === 'queued' : (j.status === 'queued' || j.status === 'dispatching');
    const isPausedJob = j.status === 'paused';
    const pauseAction = isPausedJob
      ? `<button class="gi-pause is-resume" type="button" onclick="event.stopPropagation();${isCloudJob ? 'CW.resumeCloudJob' : 'CW.resumeJob'}('${escA(j.id)}')" title="恢复排队" aria-label="恢复排队">${CW.icon("play", 12)}</button>`
      : (canPauseJob ? `<button class="gi-pause" type="button" onclick="event.stopPropagation();${isCloudJob ? 'CW.pauseCloudJob' : 'CW.pauseJob'}('${escA(j.id)}')" title="暂停排队" aria-label="暂停排队">${CW.icon("pause", 12)}</button>` : '');
    const cloudDeleteTitle = cloudRemoteActive ? '已提交远端，暂不可删除' : (j.status === 'done' ? '删除任务记录（结果保留）' : '删除云端任务');
    const deleteAction = isCloudJob
      ? (cloudRemoteActive
        ? `<button class="gi-del is-disabled" type="button" disabled aria-disabled="true" title="${cloudDeleteTitle}">${CW.icon("lock", 12)}</button>`
        : `<button class="gi-del" onclick="event.stopPropagation();CW.cancelCloudJob('${escA(j.id)}')" title="${cloudDeleteTitle}">${CW.icon("trash-2", 12)}</button>`)
      : `<button class="gi-del" onclick="event.stopPropagation();${_isDismissibleJobStatus(j.status) ? 'CW.dismissJob' : 'CW.cancelJob'}('${escA(j.id)}')" title="${_isDismissibleJobStatus(j.status) ? '删除记录' : '取消'}"><svg class="cw-icon" width="12" height="12" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-trash-2"/></svg></button>`;
    const jobCardMediaClick = isAudio
      ? ` onclick="event.stopPropagation();CW.openJobLB('${escA(j.image)}','${escA(j.prompt_preview || '')}',this,'${escA(j.media_type || '')}','${escA(j.id || '')}')"`
      : '';
    return `<div class="gi job-card ${escH(j.status)}${executionClass} ${jTypeCls}" data-job-id="${escA(j.id)}">
      <div class="gi-img ${hasImage ? '' : 'job-placeholder'}${checkingSensitiveCls}"${jobCardMediaClick}>
        ${imgHtml}
        ${j.status === "error" ? `<div class="gi-retry-row"><button class="btn-retry" onclick="event.stopPropagation();${isCloudJob ? 'CW.retryCloudJob' : 'CW.retryJob'}('${escA(j.id)}')">重新尝试</button></div>` : ""}
        ${pauseAction}
        ${deleteAction}
        ${tagHtml}
      </div>
      <div class="gi-info" onclick="event.stopPropagation();CW.restoreJob('${escA(j.id)}')">
        ${_jobProgressBarHtml(j)}
        ${wfLabel ? `<div class="gi-wf-label" title="${escA(wfLabel)}">${escH(wfLabel)}</div>` : ''}
        <div class="gi-prompt" title="${escA(label)}">${escH(label)}</div>
        ${!isExecutionJob ? `<div class="gi-meta">
          ${j.queued_at ? `<span>${CW.icon("clock")} ${j.queued_at}</span>` : ''}
          <div class="gi-meta-row">
            ${j.width && j.height ? `<span>${CW.icon("ruler")} ${j.width}×${j.height}</span>` : ''}
          </div>
        </div>` : ''}
        ${j.seed ? `<div class="gi-seed">${CW.icon("sprout")} ${j.seed}</div>` : ''}
      </div>
    </div>`;
  }

  // ═══ In-place DOM patching (no full rebuild) ═══
  function _patchJobCard(job) {
    const card = document.querySelector(`[data-job-id="${job.id}"]`);
    if (!card) return;
    // CSS class
    var _tag2 = _itemTypeTag(job, (A._wfMeta[job.workflow] || {}).tags);
    var _typeCls = _tag2 ? 'gi-type-' + _tag2.cls.replace('wf-tag-', '') : '';
    card.className = `gi job-card ${job.status}` + (_isExecutionJobStatus(job.status) ? ' job-card-running' : '') + (_typeCls ? ' ' + _typeCls : '');
    // Status text — update in image area
    const st = card.querySelector('.job-status-text');
    if (st) {
      const detail = _neutralJobStatusMessage(job.message || job.status);
      const label = _jobStatusDisplayLabel(job, detail);
      st.textContent = label;
      if (detail && detail !== label) st.setAttribute('title', detail);
      else st.removeAttribute('title');
      st.className = `job-status-text ${job.status}`;
    }
    // For downloading state, show specific message without progress bar
    if (job.status === 'downloading') {
      const bar = card.querySelector('.gi-progress-top');
      if (bar) bar.style.display = 'none';
    } else {
      const bar = card.querySelector('.gi-progress-top');
      if (bar) {
        const showLiveProgress = _jobHasLiveProgress(job);
        bar.style.display = showLiveProgress ? '' : 'none';
        bar.classList.toggle('progress-unknown', showLiveProgress && _jobProgressPct(job) <= 0 && (job.status === 'generating' || job.status === 'submitting'));
      }
    }
    // Progress bar
    const progressTop = card.querySelector('.gi-progress-top');
    const progressFill = card.querySelector('.gi-progress-fill');
    const progressLabel = card.querySelector('.gi-progress-label');
    const progressPct = Math.round(_jobProgressPct(job));
    if (progressTop) {
      progressTop.style.setProperty('--progress-pct', progressPct + '%');
      if (progressLabel) progressLabel.textContent = progressPct + '%';
    }
    if (progressFill) progressFill.style.width = _jobProgressPct(job) + '%';
    // Timer
    const timerEl = card.querySelector('.gi-timer');
    if (_jobShowsTimer(job)) {
      const timerTs = _jobTimerTs(job);
      if (timerTs) {
        let liveTimerEl = timerEl;
        if (!liveTimerEl) {
          const imgBox = card.querySelector('.gi-img');
          if (imgBox) {
            const tpl = document.createElement('template');
            tpl.innerHTML = _jobTimerHtml(job);
            const timerRowNew = tpl.content.firstElementChild;
            const statusOverlay = imgBox.querySelector('.job-status-overlay');
            const statusText = statusOverlay ? statusOverlay.querySelector('.job-status-text') : imgBox.querySelector('.job-status-text');
            if (timerRowNew) {
              if (statusOverlay) statusOverlay.appendChild(timerRowNew);
              else if (statusText && statusText.nextSibling) imgBox.insertBefore(timerRowNew, statusText.nextSibling);
              else if (statusText) imgBox.appendChild(timerRowNew);
              else imgBox.insertBefore(timerRowNew, imgBox.querySelector('.gi-del'));
              liveTimerEl = card.querySelector('.gi-timer');
            }
          }
        }
        if (liveTimerEl) {
          liveTimerEl.dataset.ts = timerTs;
          liveTimerEl.dataset.estimateLabel = job.estimated_duration_label || liveTimerEl.dataset.estimateLabel || '';
          liveTimerEl.textContent = window.CW.formatJobElapsedWithEstimate
            ? window.CW.formatJobElapsedWithEstimate(timerTs, liveTimerEl.dataset.estimateLabel)
            : window.CW.formatElapsed(timerTs);
        }
      }
    } else if (timerEl) {
      const timerRow = timerEl.closest ? timerEl.closest('.gi-timer-row') : null;
      if (timerRow && timerRow.parentNode) timerRow.parentNode.removeChild(timerRow);
    }
    _ensureJobCardOrder();
  }

  function _refreshWorkflowPreviewFromJob(job) {
    if (window.CW && typeof CW.refreshWorkflowPreviewFromJob === 'function') {
      CW.refreshWorkflowPreviewFromJob(job);
    }
  }

  function _refreshWorkflowCardsAfterJobDone(job) {
    _refreshWorkflowPreviewFromJob(job);
    if (window.CW && typeof CW.loadWorkflows === 'function') {
      Promise.resolve(CW.loadWorkflows()).catch(function(e) {
        console.warn('refresh workflow previews failed:', e && e.message ? e.message : e);
      });
    }
  }

  function _onJobDone(job) {
    if (!job.image) return; // Wait for image to arrive
    _refreshWorkflowPreviewFromJob(job);
    // Immediate visual: blur the progress card away while the finished image card fades in.
    const card = document.querySelector(`[data-job-id="${job.id}"]`);
    var cleanupDelay = 980;
    if (card) {
      const frontHtml = card.innerHTML;
      const wfMeta = (A._wfMeta || {})[job.workflow] || {};
      const wfTag = _itemTypeTag(job, wfMeta.tags);
      const tagBadge = wfTag ? `<div class="gi-type-badge ${wfTag.cls}">${wfTag.text}</div>` : '';
      const wfLabel = _itemWorkflowDisplayName(job);
      const rawDisplayPrompt = job.prompt_preview || (job.workflow ? job.workflow.replace('.json', '') : '出图完成');
      const displayPrompt = _displayPromptForWorkflowItem(job, rawDisplayPrompt) || rawDisplayPrompt;
      const jobBatchCount = Number(job.batch_count || (Array.isArray(job.images) ? job.images.length : 1) || 1);
      const jobBatchBadge = jobBatchCount > 1 ? `<div class="gi-batch-badge">×${jobBatchCount}</div>` : '';
      const protectionStatus = String(job.protection_status || '').toLowerCase();
      const sensitiveCls = (protectionStatus === 'protected' || protectionStatus === 'error') ? ' gi-sensitive' : '';
      const jobMediaType = _mediaType(job.media_type, job.image);
      const isVideo = jobMediaType === 'video';
      const isAudio = jobMediaType === 'audio';
      const mediaHtml = isAudio
        ? _mediaPreviewHtml(Object.assign({}, job, { filename: job.image, media_type: 'audio' }))
        : (isVideo ? _videoPreviewHtml(job.image, job.thumb) : `<img src="${escA(_lightboxImageUrl(job.image))}" loading="lazy" alt="">`);
      const completeMediaClickAction = isAudio
        ? `CW.openJobLB('${escA(job.image)}','${escA(job.prompt_preview || '')}',this,'${escA(job.media_type || '')}','${escA(job.id || '')}')`
        : `CW.openJobLB('${escA(job.image)}','${escA(job.prompt_preview || '')}', this, '${escA(job.media_type || '')}')`;
      const completeHtml =
        `<div class="gi-img${sensitiveCls}" onclick="event.stopPropagation();${completeMediaClickAction}">` +
          mediaHtml +
          tagBadge +
          jobBatchBadge +
        `</div>` +
        `<div class="gi-info">` +
          (wfLabel ? `<div class="gi-wf-label" title="${escA(wfLabel)}">${escH(wfLabel)}</div>` : '') +
          `<div class="gi-prompt" title="${escA(displayPrompt)}">${escH(displayPrompt)}</div>` +
          `<div class="gi-meta"><span>${CW.icon("clock")} 刚刚</span>` +
            `<div class="gi-meta-row">` +
              `<span>${CW.icon("timer")} ${_fmtElapsed(job.elapsed || 0)}</span>` +
              `<span>${CW.icon("ruler")} ${job.width && job.height ? job.width + '×' + job.height : '—'}</span>` +
            `</div></div>` +
          (job.seed ? `<div class="gi-seed">${CW.icon("sprout")} ${escH(String(job.seed))}</div>` : '') +
        `</div>`;
      card.className = 'gi job-card done completing job-card-complete-blurfade';
      card.innerHTML =
        `<div class="job-card-complete-transition">` +
          `<div class="job-card-complete-old">${frontHtml}</div>` +
          `<div class="job-card-complete-new">${completeHtml}</div>` +
        `</div>`;
      setTimeout(function() {
        if (!card.parentNode) return;
        card.classList.remove('completing', 'job-card-complete-blurfade');
        card.innerHTML = completeHtml;
      }, cleanupDelay);
    }
    setTimeout(function() {
      _promoteCompletedJobToHistory(job);
      delete jobs[job.id];
      _galleryStore.schedule('job:complete', { force: true });
      var historyPromise = window.CW.loadHistory ? window.CW.loadHistory() : null;
      Promise.resolve(historyPromise).then(function() {
        _refreshWorkflowCardsAfterJobDone(job);
      });
    }, cleanupDelay);
  }

  function _onJobError(job) {
    jobs[job.id] = job;
    _galleryStore.schedule('job:error', { force: true });
  }

    
  // ── Format helpers for meta display ──
  function _fmtElapsed(sec) {
    if (!sec && sec !== 0) return '—';
    sec = Math.round(sec);
    if (sec < 60) return sec + '秒';
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return m + '分' + (s > 0 ? s + '秒' : '');
  }
  function _fmtTime(t) {
    if (!t) return '—';
    // t = "2026-05-06 22:18:47"
    return t;
  }

function _histKey(h) {
    return String((h && (h.id || h.filename || h.thumb)) || '');
  }

  function _currentLightboxHistoryItems() {
    return _groupHistoryForGallery(_hasActiveGalleryFilters() ? _filteredHistory : historyItems);
  }

  function _syncLightboxHistoryItems(items) {
    lbItems = Array.isArray(items) ? items : _currentLightboxHistoryItems();
    if (window.__APP__) window.__APP__._lbItems = lbItems;
    return lbItems;
  }

  function _lightboxKeyFromSource(sourceEl) {
    var card = sourceEl && sourceEl.closest ? sourceEl.closest('.gi[data-hist-id]') : null;
    return String(card && card.getAttribute('data-hist-id') || '');
  }

function _galleryChildKey(el) {
    if (!el || !el.getAttribute) return '';
    if (el.hasAttribute('data-job-id')) return 'job:' + el.getAttribute('data-job-id');
    if (el.hasAttribute('data-hist-id')) return 'hist:' + el.getAttribute('data-hist-id');
    if (el.id === 'masonrySentinel') return 'sentinel';
    if (el.classList && el.classList.contains('empty-hint')) return 'empty';
    return '';
  }

  function _stableGalleryHTML(html) {
    return String(html || '')
      .replace(/\sstyle\s*=\s*"[^"]*--gi-info-height:[^"]*"/g, '')
      .replace(/\sdata-video-mask-bound="[^"]*"/g, '')
      .replace(/\sdata-hist-idx="[^"]*"/g, '')
      .replace(/CW\.fillFormFromHistory\(\d+(?:,\s*'[^']*')?\)/g, 'CW.fillFormFromHistory(#)')
      .replace(/CW\.openLB\(\d+(?:,\s*this)?(?:,\s*'[^']*')?\)/g, 'CW.openLB(#)');
  }

function _placeGalleryChild(gallery, child, cursor) {
    if (!gallery || !child) return cursor;
    if (child === cursor) return child.nextSibling;
    gallery.insertBefore(child, cursor);
    return child.nextSibling;
  }

function _patchHistoryCardIndex(oldChild, newChild) {
    if (!oldChild || !newChild || !oldChild.hasAttribute('data-hist-id')) return false;
    if (_stableGalleryHTML(oldChild.outerHTML) !== _stableGalleryHTML(newChild.outerHTML)) return false;
    var nextIdx = newChild.getAttribute('data-hist-idx') || '0';
    oldChild.setAttribute('data-hist-idx', nextIdx);
    oldChild.removeAttribute('onclick');
    var oldImg = oldChild.querySelector('.gi-img');
    var newImg = newChild.querySelector('.gi-img');
    if (oldImg && newImg) oldImg.setAttribute('onclick', newImg.getAttribute('onclick') || '');
    var oldReuse = oldChild.querySelector('.gi-reuse');
    var newReuse = newChild.querySelector('.gi-reuse');
    if (oldReuse && newReuse) oldReuse.setAttribute('onclick', newReuse.getAttribute('onclick') || '');
    return true;
  }

function _jobCardStatusClass(card) {
    if (!card || !card.classList) return '';
    var statuses = ['queued', 'paused', 'preparing', 'dispatching', 'starting_comfyui', 'submitting', 'generating', 'downloading', 'checking'];
    for (var i = 0; i < statuses.length; i++) {
      if (card.classList.contains(statuses[i])) return statuses[i];
    }
    return '';
  }

function _patchStableJobCard(oldChild, newChild) {
    if (!oldChild || !newChild || !oldChild.hasAttribute('data-job-id') || !newChild.hasAttribute('data-job-id')) return false;
    var id = oldChild.getAttribute('data-job-id') || '';
    if (!id || id !== (newChild.getAttribute('data-job-id') || '')) return false;
    if (_jobCardStatusClass(oldChild) !== _jobCardStatusClass(newChild)) return false;
    var job = jobs && jobs[id];
    if (!job || job.status === 'done' || job.status === 'error') return false;
    _patchJobCard(job);
    return true;
  }

function _patchGalleryHTML(gallery, html) {
    var tpl = document.createElement('template');
    tpl.innerHTML = html;
    var next = Array.prototype.slice.call(tpl.content.children);
    var oldByKey = {};
    Array.prototype.slice.call(gallery.children).forEach(function(child) {
      var key = _galleryChildKey(child);
      if (key) oldByKey[key] = child;
    });
    var cursor = gallery.firstChild;
    next.forEach(function(newChild) {
      var key = _galleryChildKey(newChild);
      var oldChild = key ? oldByKey[key] : null;
      var childToPlace = newChild;
      if (oldChild) {
        delete oldByKey[key];
        if (oldChild.outerHTML !== newChild.outerHTML && !_patchStableJobCard(oldChild, newChild) && !_patchHistoryCardIndex(oldChild, newChild)) {
          var replacingCursor = oldChild === cursor;
          var afterOldChild = oldChild.nextSibling;
          oldChild.replaceWith(newChild);
          if (replacingCursor) cursor = newChild;
          else if (cursor && cursor.parentNode !== gallery) cursor = afterOldChild;
        } else {
          childToPlace = oldChild;
        }
      } else {
        if (newChild.hasAttribute('data-job-id') && newChild.classList.contains('queued')) {
          newChild.classList.add('queue-entering');
          setTimeout(function() { newChild.classList.remove('queue-entering'); }, 360);
        }
      }
      cursor = _placeGalleryChild(gallery, childToPlace, cursor);
    });
    Object.keys(oldByKey).forEach(function(key) {
      var oldChild = oldByKey[key];
      if (oldChild.parentNode) oldChild.remove();
    });
    gallery.querySelectorAll('[data-progress-width]').forEach(function(fill) {
      fill.style.width = (fill.getAttribute('data-progress-width') || '0') + '%';
    });
    _scheduleVideoPreviewMaskSync(gallery);
  }

  var _videoMaskObserver = null;

  function _setVideoPreviewMaskHeight(card) {
    if (!card) return;
    var info = card.querySelector('.gi-info');
    if (!info) return;
    var height = Math.ceil(info.getBoundingClientRect().height || info.offsetHeight || 0);
    if (height > 0) card.style.setProperty('--gi-info-height', height + 'px');
  }

  function _syncVideoPreviewMasks(root) {
    var scope = root && root.querySelectorAll ? root : document;
    var cards = scope.querySelectorAll('.gi:not(.job-card)');
    if (!_videoMaskObserver && 'ResizeObserver' in window) {
      _videoMaskObserver = new ResizeObserver(function(entries) {
        entries.forEach(function(entry) {
          _setVideoPreviewMaskHeight(entry.target && entry.target.closest ? entry.target.closest('.gi:not(.job-card)') : null);
        });
      });
    }
    Array.prototype.forEach.call(cards, function(card) {
      if (!card.querySelector('.gi-video-poster, .gi-audio-preview')) return;
      _setVideoPreviewMaskHeight(card);
      if (card.dataset.videoMaskBound === '1') return;
      card.dataset.videoMaskBound = '1';
      card.addEventListener('mouseenter', function() {
        requestAnimationFrame(function() { _setVideoPreviewMaskHeight(card); });
      });
      card.addEventListener('mouseleave', function() {
        requestAnimationFrame(function() { _setVideoPreviewMaskHeight(card); });
      });
      if (_videoMaskObserver) {
        var info = card.querySelector('.gi-info');
        if (info) _videoMaskObserver.observe(info);
      }
    });
  }

  function _scheduleVideoPreviewMaskSync(root) {
    requestAnimationFrame(function() { _syncVideoPreviewMasks(root); });
  }

function _renderHistCard(h, i) {
    const entry = h;
    h = _batchCover(entry);
    const isBatch = !!(entry && entry.__isBatch);
    const batchCount = isBatch ? Number(entry.batch_count || (entry.items && entry.items.length) || 1) : 1;
    const canDelete = _batchCanDelete(entry, h);
    const deleteTargetId = _batchDeleteTargetId(entry, h);
    const deleteTitle = isBatch ? '删除本批次' : '删除';
    const batchStackImages = _batchStackImages(entry, h);
    const mainText1 = _historyItemType(h);
    const mainCls1 = _typeClass(mainText1, h.workflow);
    const displayPrompt = _historyDisplayPrompt(h);
    const wfLabel = _itemWorkflowDisplayName(h);
    const sensitiveCls = _isSensitivePreview(h, displayPrompt) ? ' gi-sensitive' : '';
    const tagBadge = mainText1 ? `<div class="gi-type-badge ${mainCls1}">${mainText1}</div>` : '';
    const typeCls1 = mainCls1 ? 'gi-type-' + mainCls1.replace('wf-tag-', '') : '';
    const histKey = _histKey(h);
    const entryKey = _galleryEntryKey(entry);
    const openAction = isBatch
      ? `CW.openBatchLB('${escA(entry.batch_id)}', this)`
      : `CW.openLB(${i}, this, '${escA(histKey)}')`;
    const mediaClickAction = openAction;
    const batchBadge = isBatch ? `<div class="gi-batch-badge">×${batchCount}</div>` : '';
    const mediaTag = _infoAudioTagHtml(h) || _infoVideoTagHtml(h);

	    return `<div class="gi ${typeCls1}${isBatch ? ' gi-batch-stack' : ''}" data-wf="${escA(h.workflow || '')}" data-hist-id="${escA(entryKey || histKey)}" data-hist-idx="${i}" data-favorited="${_isHistoryFavorited(h) ? '1' : '0'}">
	      <div class="gi-img${sensitiveCls}" onclick="event.stopPropagation();${mediaClickAction}">
	        ${batchStackImages}
	        ${_mediaPreviewHtml(h)}
	        ${_favoriteBadgeHtml(h)}
	        ${tagBadge}
        ${canDelete && deleteTargetId ? `<button class="gi-del" onclick="event.stopPropagation();CW.delHist('${escA(deleteTargetId)}', event)" title="${deleteTitle}"><svg class="cw-icon" width="12" height="12" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-trash-2"/></svg></button>` : ''}
      </div>
      <div class="gi-info">
	        <div class="gi-info-actions">
	          ${mediaTag}
	          ${batchBadge}
	        <button class="gi-reuse" onclick="event.stopPropagation();CW.fillFormFromHistory(${i}, '${escA(histKey)}')" title="复刻出图" aria-label="复刻出图">${CW.icon("copy")}</button>
	        </div>
        ${wfLabel ? `<div class="gi-wf-label" title="${escA(wfLabel)}">${escH(wfLabel)}</div>` : ''}
        <div class="gi-prompt" title="${escA(displayPrompt)}">${escH(displayPrompt)}</div>
        <div class="gi-meta">
          <span>${CW.icon("clock")} ${_fmtTime(h.time)}</span>
          <div class="gi-meta-row">
            <span>${CW.icon("timer")} ${_fmtElapsed(h.elapsed)}</span>
            <span>${CW.icon("ruler")} ${h.width && h.height ? h.width + '×' + h.height : '—'}</span>
          </div>
        </div>
        ${h.seed ? `<div class="gi-seed">${CW.icon("sprout")} ${h.seed}</div>` : ''}
      </div>
    </div>`;
  }

function _isAdminHistoryView() {
    var user = window.CW && window.CW.auth && window.CW.auth.getCurrentUser
      ? window.CW.auth.getCurrentUser()
      : null;
    return !!(user && user.role === 'admin');
  }

function _canDeleteHistoryItem(h) {
    return !!_historyActionState(h).canDelete;
  }

function _clearHistoryDeleteFocus() {
    var active = document.activeElement;
    if (active && active.blur && active.classList && active.classList.contains('gi-del')) {
      active.blur();
    }
    requestAnimationFrame(function() {
      var current = document.activeElement;
      if (current && current.blur && current.classList && current.classList.contains('gi-del')) {
        current.blur();
      }
    });
  }

  function _isScrollableHistoryRoot(el) {
    if (!el) return false;
    var style = window.getComputedStyle ? window.getComputedStyle(el) : null;
    var overflowY = style ? style.overflowY : '';
    return el.scrollHeight > el.clientHeight + 1 && /auto|scroll|overlay/.test(overflowY || '');
  }

  function _historyScrollRoot() {
    var candidates = [
      document.querySelector('.col-center'),
      document.querySelector('.workspace'),
      document.scrollingElement || document.documentElement
    ];
    for (var i = 0; i < candidates.length; i += 1) {
      var el = candidates[i];
      if (el && el.scrollTop > 0) return el;
    }
    for (var j = 0; j < candidates.length; j += 1) {
      var scrollEl = candidates[j];
      if (_isScrollableHistoryRoot(scrollEl)) return scrollEl;
    }
    return document.scrollingElement || document.documentElement;
  }

  function _captureHistoryScroll(excludedEntryKeys) {
    var root = _historyScrollRoot();
    var snapshot = {
      root: root,
      top: root ? root.scrollTop : 0,
      left: root ? root.scrollLeft : 0
    };
    if (!root || !root.getBoundingClientRect) return snapshot;
    var rootRect = root.getBoundingClientRect();
    var cards = Array.prototype.slice.call(document.querySelectorAll('#gallery .gi[data-hist-id]'));
    var anchor = null;
    for (var i = 0; i < cards.length; i += 1) {
      var card = cards[i];
      var key = card.getAttribute('data-hist-id') || '';
      if (excludedEntryKeys && excludedEntryKeys.has && excludedEntryKeys.has(key)) continue;
      var rect = card.getBoundingClientRect();
      if (rect.bottom <= rootRect.top + 1) continue;
      if (rect.top >= rootRect.bottom - 1) break;
      anchor = {
        id: key,
        offsetTop: rect.top - rootRect.top
      };
      break;
    }
    if (anchor && anchor.id) snapshot.anchor = anchor;
    return snapshot;
  }

  function _restoreHistoryScroll(snapshot) {
    if (!snapshot || !snapshot.root) return;
    var root = snapshot.root;
    var top = snapshot.top || 0;
    var left = snapshot.left || 0;
    var apply = function() {
      if (snapshot.anchor && snapshot.anchor.id && root.getBoundingClientRect) {
        var selector = '#gallery .gi[data-hist-id="' + _cssAttrEscape(snapshot.anchor.id) + '"]';
        var anchorEl = document.querySelector(selector);
        if (anchorEl && anchorEl.getBoundingClientRect) {
          var rootRect = root.getBoundingClientRect();
          var anchorRect = anchorEl.getBoundingClientRect();
          root.scrollTop += (anchorRect.top - rootRect.top) - snapshot.anchor.offsetTop;
        } else {
          root.scrollTop = top;
        }
      } else {
        root.scrollTop = top;
      }
      root.scrollLeft = left;
    };
    apply();
    requestAnimationFrame(function() {
      apply();
      requestAnimationFrame(apply);
    });
    [80, 180, 360, 720].forEach(function(delay) {
      setTimeout(apply, delay);
    });
  }

  var _historyBackTopBound = false;
  var _historyBackTopRaf = 0;

  function _historyBackTopButton() {
    return document.getElementById('historyBackTop');
  }

  function _scheduleHistoryBackTopSync() {
    if (_historyBackTopRaf) return;
    _historyBackTopRaf = requestAnimationFrame(function() {
      _historyBackTopRaf = 0;
      _syncHistoryBackTopButton();
    });
  }

  function _syncHistoryBackTopButton() {
    var btn = _historyBackTopButton();
    if (!btn) return;
    var root = _historyScrollRoot();
    var threshold = root ? (root.clientHeight || window.innerHeight || 0) : 0;
    var top = root ? (root.scrollTop || 0) : 0;
    var visible = top > Math.max(1, threshold);
    btn.classList.toggle('is-visible', visible);
    btn.setAttribute('aria-hidden', visible ? 'false' : 'true');
  }

  function _historyBackTopRoots() {
    return [
      document.querySelector('.col-center'),
      document.querySelector('.workspace'),
      window
    ].filter(function(root, index, arr) {
      return !!root && arr.indexOf(root) === index;
    });
  }

  function _bindHistoryBackTopButton() {
    if (_historyBackTopBound) return;
    var btn = _historyBackTopButton();
    if (!btn) return;
    _historyBackTopBound = true;
    btn.addEventListener('click', function() {
      scrollHistoryToTop();
    });
    _historyBackTopRoots().forEach(function(root) {
      root.addEventListener('scroll', _scheduleHistoryBackTopSync, { passive: true });
    });
    window.addEventListener('resize', _scheduleHistoryBackTopSync, { passive: true });
    _scheduleHistoryBackTopSync();
  }

  function scrollHistoryToTop() {
    var root = _historyScrollRoot();
    if (!root) return;
    if (root.scrollTo) {
      try {
        root.scrollTo({ top: 0, left: 0, behavior: 'smooth' });
      } catch (e) {
        root.scrollTop = 0;
        root.scrollLeft = 0;
      }
    } else {
      root.scrollTop = 0;
      root.scrollLeft = 0;
    }
    setTimeout(_scheduleHistoryBackTopSync, 260);
  }

  function _blockGalleryRenderForAtomicDelete(ms) {
    _atomicDeleteRenderBlockUntil = Math.max(_atomicDeleteRenderBlockUntil, Date.now() + (ms || 1200));
    _scheduleSentinelRearmAfterAtomicDelete();
  }

  function _renderGalleryAfterHistoryRemoval(deletedEntryKeys) {
    _lastGalleryHash = '';
    _removeDeletedHistoryCardsFromDom(deletedEntryKeys);
    _syncVisibleHistoryCardIndices();
  }

  function _historyEmptyHintHtml(message, subText, actionHtml) {
    return `<div class="empty-hint"><div class="eh-icon">${CW.icon("image", 32)}</div><p>${escH(message)}</p>${subText ? `<p class="hint-sub">${escH(subText)}</p>` : ''}${actionHtml || ''}</div>`;
  }

  function _activeHistoryFilterHasNoMatches() {
    return _hasActiveGalleryFilters() && _groupHistoryForGallery(_filteredHistory).length === 0;
  }

  function _hasUndisplayedHistoryItems() {
    var activeItems = _groupHistoryForGallery(_hasActiveGalleryFilters() ? _filteredHistory : historyItems);
    return _histVisibleCount < activeItems.length;
  }

  function _canAutoLoadMoreHistory() {
    if (_historyLoadingMore || _historyLoadError) return false;
    if (_hasUndisplayedHistoryItems()) return true;
    if (_historyLoadedAll) return false;
    if (!_activeHistoryFilterHasNoMatches()) return true;
    return _historyFilterAutoLoads < HISTORY_FILTER_AUTO_LOAD_PAGE_LIMIT;
  }

  function _sentinelHtml() {
    if (_historyLoadingMore) {
      return `<div class="masonry-sentinel is-loading" id="masonrySentinel"><span class="gallery-loading-dot"></span><span>正在加载历史...</span></div>`;
    }
    if (_historyLoadError) {
      return `<div class="masonry-sentinel is-error" id="masonrySentinel" data-auto-load-disabled="1"><button class="gallery-load-more-btn" onclick="event.stopPropagation();CW.loadMoreHistory && CW.loadMoreHistory(true)">重试加载</button></div>`;
    }
    if (!_canAutoLoadMoreHistory()) {
      return '';
    }
    return `<div class="masonry-sentinel" id="masonrySentinel"></div>`;
  }

  function _syncHistorySentinelState() {
    var gallery = $('#gallery');
    if (!gallery) return;
    var sentinel = gallery.querySelector('.masonry-sentinel');
    var html = _sentinelHtml();
    if (!sentinel) {
      if (html) gallery.insertAdjacentHTML('beforeend', html);
      _attachSentinel();
      return;
    }
    if (!html) {
      sentinel.remove();
      if (_sentinelObs) _sentinelObs.disconnect();
      return;
    }
    var wrap = document.createElement('div');
    wrap.innerHTML = html;
    var next = wrap.firstElementChild;
    if (next) sentinel.replaceWith(next);
    _attachSentinel();
  }

  function _historyEntryKeysForItems(items) {
    var keys = new Set();
    (items || []).forEach(function(item) {
      var key = _batchKey(item);
      keys.add(key ? 'batch:' + key : _galleryEntryKey(item));
    });
    return keys;
  }

  function _cssAttrEscape(value) {
    value = String(value == null ? '' : value);
    if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape(value);
    return value.replace(/\\/g, '\\\\').replace(/"/g, '\\"');
  }

  function _removeDeletedHistoryCardsFromDom(entryKeys) {
    var gallery = $('#gallery');
    if (!gallery || !entryKeys || !entryKeys.size) return 0;
    var removed = 0;
    Array.prototype.slice.call(gallery.querySelectorAll('.gi[data-hist-id]')).forEach(function(card) {
      var key = card.getAttribute('data-hist-id') || '';
      if (!entryKeys.has(key)) return;
      card.remove();
      removed += 1;
    });
    return removed;
  }

  function _patchVisibleHistoryCardsFromData(entryKeysToRemove) {
    var gallery = $('#gallery');
    if (!gallery) return false;
    var filteredArr = _hasActiveGalleryFilters() ? _filteredHistory : historyItems;
    var displayArr = _groupHistoryForGallery(filteredArr);
    var visibleItems = displayArr.slice(0, Math.min(_histVisibleCount, displayArr.length));
    var visibleJobs = Object.values(jobs).filter(_isJobVisibleToCurrentUser);
    if (!visibleItems.length) {
      if (!visibleJobs.length) return false;
      Array.prototype.slice.call(gallery.querySelectorAll('.gi[data-hist-id]')).forEach(function(card) {
        card.remove();
      });
      _syncHistoryCountText(filteredArr);
      lbItems = displayArr;
      if (window.__APP__) window.__APP__._lbItems = displayArr;
      _lastRenderedHistCount = 0;
      _lastGalleryHash = _galleryHash(jobs, historyItems);
      _attachSentinel();
      return true;
    }
    var expectedKeys = new Set(visibleItems.map(_galleryEntryKey));
    if (entryKeysToRemove && entryKeysToRemove.size) _removeDeletedHistoryCardsFromDom(entryKeysToRemove);
    Array.prototype.slice.call(gallery.querySelectorAll('.gi[data-hist-id]')).forEach(function(card) {
      var key = card.getAttribute('data-hist-id') || '';
      if (!expectedKeys.has(key)) card.remove();
    });
    var cursor = Array.prototype.slice.call(gallery.children).find(function(child) {
      return !(child && child.hasAttribute && child.hasAttribute('data-job-id'));
    }) || null;
    visibleItems.forEach(function(entry, idx) {
      var entryKey = _galleryEntryKey(entry);
      var selector = '.gi[data-hist-id="' + _cssAttrEscape(entryKey) + '"]';
      var card = gallery.querySelector(selector);
      if (!card) {
        var html = _histCardHTML(entry, idx);
        if (cursor) cursor.insertAdjacentHTML('beforebegin', html);
        else gallery.insertAdjacentHTML('beforeend', html);
        card = gallery.querySelector(selector);
        _scheduleVideoPreviewMaskSync(gallery);
      }
      if (!card) return;
      if (card !== cursor) gallery.insertBefore(card, cursor);
      cursor = card.nextSibling;
    });
    _syncVisibleHistoryCardIndices();
    _scheduleVideoPreviewMaskSync(gallery);
    _attachSentinel();
    return true;
  }

  function _syncHistoryCountText(filteredArr) {
    var histCountEl = $('#histCount');
    if (!histCountEl) return;
    var filtered = filteredArr || (_hasActiveGalleryFilters() ? _filteredHistory : historyItems);
    var totalText = (!_hasActiveGalleryFilters() && _historyTotal > historyItems.length)
      ? String(historyItems.length) + ' / ' + String(_historyTotal)
      : (_galleryFilters.type && _historyTotal > historyItems.length)
        ? String(filtered.length) + ' / ' + String(_historyTotal)
      : String(filtered.length) + ' / ' + String(historyItems.length);
    histCountEl.textContent = totalText;
  }

  function _syncVisibleHistoryCardIndices() {
    var gallery = $('#gallery');
    if (!gallery) return;
    var filteredArr = _hasActiveGalleryFilters() ? _filteredHistory : historyItems;
    var displayArr = _groupHistoryForGallery(filteredArr);
    lbItems = displayArr;
    if (window.__APP__) window.__APP__._lbItems = displayArr;
    _syncHistoryCountText(filteredArr);
    displayArr.forEach(function(entry, idx) {
      var cover = _batchCover(entry);
      var entryKey = _galleryEntryKey(entry);
      var histKey = _histKey(cover);
      var card = gallery.querySelector('.gi[data-hist-id="' + _cssAttrEscape(entryKey) + '"]');
      if (!card) return;
      card.setAttribute('data-hist-idx', String(idx));
      card.removeAttribute('onclick');
      var image = card.querySelector('.gi-img');
      if (image) {
        if (entry && entry.__isBatch) {
          image.setAttribute('onclick', "event.stopPropagation();CW.openBatchLB('" + escA(entry.batch_id) + "', this)");
        } else {
          image.setAttribute('onclick', "event.stopPropagation();CW.openLB(" + idx + ", this, '" + escA(histKey) + "')");
        }
      }
      var reuse = card.querySelector('.gi-reuse');
      if (reuse) {
        reuse.setAttribute('onclick', "event.stopPropagation();CW.fillFormFromHistory(" + idx + ", '" + escA(histKey) + "')");
      }
      var del = card.querySelector('.gi-del');
      if (del) {
        var canDelete = _batchCanDelete(entry, cover);
        var deleteTargetId = _batchDeleteTargetId(entry, cover);
        if (canDelete && deleteTargetId) {
          del.setAttribute('onclick', "event.stopPropagation();CW.delHist('" + escA(deleteTargetId) + "', event)");
          del.setAttribute('title', entry && entry.__isBatch ? '删除本批次' : '删除');
        } else {
          del.remove();
        }
      }
    });
    _lastRenderedHistCount = gallery.querySelectorAll('.gi[data-hist-id]').length;
    _lastGalleryHash = _galleryHash(jobs, historyItems);
  }

function _currentUserId() {
    var user = window.CW && window.CW.auth && window.CW.auth.getCurrentUser
      ? window.CW.auth.getCurrentUser()
      : null;
    return user && (user.sub || user.id || user.user_id) ? String(user.sub || user.id || user.user_id) : '';
  }

function _isJobVisibleToCurrentUser(job) {
    if (!job) return false;
    var user = window.CW && window.CW.auth && window.CW.auth.getCurrentUser
      ? window.CW.auth.getCurrentUser()
      : null;
    if (user && user.role === 'admin') return true;
    var owner = String(job.user_id || '');
    if (!owner) return true;
    var uid = _currentUserId();
    return !!uid && owner === uid;
  }

function _typeClass(typeText, workflowName) {
    var fallback = window.CW && CW.getWFType ? CW.getWFType(workflowName || '') : null;
    if (fallback && fallback.text === typeText) return fallback.cls;
    if (typeText === '文生图') return 'wf-tag-t2i';
    if (typeText === '图生图') return 'wf-tag-i2i';
    if (typeText === '文生视频') return 'wf-tag-t2v';
    if (typeText === '图生视频') return 'wf-tag-i2v';
    if (typeText === '音乐' || /音乐|music/i.test(typeText || '')) return 'wf-tag-music';
    if (/语音|TTS/i.test(typeText || '')) return 'wf-tag-speech';
    if (/视频/.test(typeText || '')) return 'wf-tag-video';
    if (/音频/i.test(typeText || '')) return 'wf-tag-audio';
    if (typeText === '放大') return 'wf-tag-cat';
    return typeText ? 'wf-tag-res' : '';
  }

  function _historyItemType(item) {
    var explicit = String(item && item.workflow_type || '').trim();
    if (/音乐|music/i.test(explicit)) return '音乐';
    if (/语音|speech|tts/i.test(explicit)) return '语音TTS';
    if (explicit) return explicit;
    if (_isAudioItem(item)) {
      if (_audioKind(item) === 'music') return '音乐';
      return '语音TTS';
    }
    var workflow = item && item.workflow ? item.workflow : '';
    var meta = (A._wfMeta || {})[workflow] || {};
    var tag = window.CW && CW.wfTag ? CW.wfTag(workflow, meta.tags) : null;
    return tag && tag.text ? tag.text : '';
  }

  function _itemTypeTag(item, metaTags) {
    var typeText = _historyItemType(item);
    if (typeText) return { text: typeText, cls: _typeClass(typeText, item && item.workflow || '') };
    var workflow = item && item.workflow || '';
    return window.CW && CW.wfTag ? CW.wfTag(workflow, metaTags) : '';
  }

  function _cloudWorkflowDisplayName(workflow) {
    var match = /^__cloud_minimax_([^_]+(?:_[^_]+)*)__$/i.exec(String(workflow || ''));
    if (!match) return '';
    return {
      image_to_video: 'MiniMax Hailuo 2.3 · 图生视频',
      multimodal_video: 'MiniMax H3 · 多模态视频',
      text_to_image: 'MiniMax Image 01 · 图片生成',
      text_to_speech: 'MiniMax Speech 2.8 HD · 语音合成',
      text_to_music: 'MiniMax Music 3.0 · 音乐生成'
    }[match[1]] || '';
  }

  function _itemWorkflowDisplayName(item) {
    var explicit = String(item && item.workflow_name || '').trim();
    return explicit || _workflowDisplayName(item && item.workflow || '');
  }

  function _workflowDisplayName(workflow) {
    workflow = String(workflow || '');
    if (!workflow) return '';
    var cloudName = _cloudWorkflowDisplayName(workflow);
    if (cloudName) return cloudName;
    var meta = (A._wfMeta || {})[workflow] || {};
    var display = window.CW && CW.workflowDisplayName
      ? CW.workflowDisplayName(workflow, meta)
      : String(meta.name || '').trim();
    display = String(display || '').trim();
    return display || workflow.replace(/\.json$/i, '');
  }

  function _workflowCustomDisplayName(workflow) {
    workflow = String(workflow || '');
    if (!workflow) return '';
    var display = _workflowDisplayName(workflow);
    var fallback = workflow.replace(/\.json$/i, '');
    if (display && display !== workflow && display !== fallback) return display;
    return '';
  }

  function _isGenericUpscaleLabel(text) {
    text = String(text || '').trim();
    return /^(?:放大|(?:\d+(?:\.\d+)?P|[248]K)\s*放大)$/i.test(text);
  }

  function _displayPromptForWorkflowItem(item, text) {
    text = String(text || '').trim();
    if (_historyItemType(item) !== '放大') return text;
    var workflow = item && item.workflow ? String(item.workflow) : '';
    var customName = _workflowCustomDisplayName(workflow);
    if (!customName) return text;
    var fallback = workflow.replace(/\.json$/i, '');
    if (!text || text === workflow || text === fallback || _isGenericUpscaleLabel(text)) {
      return customName;
    }
    return text;
  }

  function _historyDisplayPrompt(item) {
    if (!item) return '—';
    var text = item.prompt || item.prompt_preview || '';
    if (text) return _displayPromptForWorkflowItem(item, text);
    if (_historyItemType(item) === '放大') {
      var fields = item.field_values || {};
      var resolution = 0;
      Object.keys(fields).some(function(key) {
        var field = String(key).split('::').pop();
        if (field !== 'resolution' && field !== 'max_resolution') return false;
        resolution = parseInt(fields[key], 10) || 0;
        return true;
      });
      if (resolution >= 3840) return _displayPromptForWorkflowItem(item, '4K 放大');
      if (resolution >= 1920) return _displayPromptForWorkflowItem(item, '2K 放大');
      return _displayPromptForWorkflowItem(item, resolution > 0 ? (resolution + 'P 放大') : '放大');
    }
    return '—';
  }

  function _isSensitivePreview(item, displayPrompt) {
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

  function _patchHistoryProtectionCard(id, data) {
    var gallery = document.getElementById('gallery');
    if (!gallery || !id) return;
    var item = (historyItems || []).find(function(entry) { return String(entry && entry.id || '') === id; }) || data || {};
    var shouldProtect = _isSensitivePreview(item, _historyDisplayPrompt(item));
    var keys = [id];
    if (item && item.batch_id) keys.push('batch:' + String(item.batch_id));
    keys.forEach(function(key) {
      var card = gallery.querySelector('.gi[data-hist-id="' + _cssAttrEscape(key) + '"]');
      var image = card ? card.querySelector('.gi-img') : null;
      if (image) image.classList.toggle('gi-sensitive', shouldProtect);
    });
  }

function _syncOwnerFilterButtons() {
    var val = _galleryFilters.owner || 'all';
    var buttons = document.querySelectorAll('[data-owner-filter]');
    buttons.forEach(function(btn) {
      var active = btn.getAttribute('data-owner-filter') === val;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

function setHistoryOwnerFilter(value) {
    _galleryFilters.owner = value || 'all';
    _syncOwnerFilterButtons();
    applyFilters();
  }

function _syncTypeFilterButtons() {
    _renderTypeFilterButtons();
    var val = _galleryFilters.type || '';
    var buttons = document.querySelectorAll('[data-type-filter]');
    buttons.forEach(function(btn) {
      var active = btn.getAttribute('data-type-filter') === val;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    var current = document.querySelector('.gf-type-current');
    if (current) current.textContent = val || '全部类型';
  }

  function _closeHistoryTypeMenus() {
    document.querySelectorAll('.gf-type-segment.open').forEach(function(menu) {
      menu.classList.remove('open');
      var trigger = menu.querySelector('.gf-type-trigger');
      if (trigger) trigger.setAttribute('aria-expanded', 'false');
    });
  }

  function _toggleHistoryTypeMenu(e) {
    if (e && e.stopPropagation) e.stopPropagation();
    var trigger = e && e.currentTarget ? e.currentTarget : null;
    var wrap = trigger && trigger.closest ? trigger.closest('.gf-type-segment') : null;
    if (!wrap) return;
    var open = wrap.classList.contains('open');
    _closeHistoryTypeMenus();
    wrap.classList.toggle('open', !open);
    trigger.setAttribute('aria-expanded', !open ? 'true' : 'false');
  }

  function _ensureHistoryTypeMenuCloseBound() {
    var root = document.documentElement;
    if (!root || root.dataset.historyTypeMenuBound === '1') return;
    root.dataset.historyTypeMenuBound = '1';
    document.addEventListener('click', function(e) {
      if (e.target && e.target.closest && e.target.closest('.gf-type-segment')) return;
      if (window.CW && CW.closeHistoryTypeMenus) CW.closeHistoryTypeMenus();
    });
    document.addEventListener('keydown', function(e) {
      if (e.key === 'Escape' && window.CW && CW.closeHistoryTypeMenus) {
        CW.closeHistoryTypeMenus();
      }
    });
  }

function _historyTypeOptions() {
    var set = new Set();
    historyItems.forEach(function(item) {
      var type = _historyItemType(item);
      if (type) set.add(type);
    });
    Object.keys(A._wfMeta || {}).forEach(function(fname) {
      var meta = A._wfMeta[fname] || {};
      var tags = meta.tags || [];
      var typeTag = window.CW && CW.getWFType ? CW.getWFType(fname) : null;
      var mainTag = (typeTag && /^视频/.test(typeTag.text)) ? typeTag.text : (tags[0] || (typeTag ? typeTag.text : ''));
      if (mainTag) set.add(mainTag);
    });
    return _sortTypeOptions(Array.from(set));
  }

function _sortTypeOptions(items) {
    var priority = ['文生图', '图生图', '视频(MMX-H3)', '视频(LTX)', '视频（其他）', '放大', '文生视频', '图生视频', '其他'];
    return items.sort(function(a, b) {
      var ai = priority.indexOf(a), bi = priority.indexOf(b);
      if (ai >= 0 && bi >= 0) return ai - bi;
      if (ai >= 0) return -1;
      if (bi >= 0) return 1;
      return a.localeCompare(b, 'zh');
    });
  }

function _renderTypeFilterButtons() {
    var wrap = document.querySelector('.gf-type-segment');
    if (!wrap) return;
    _ensureHistoryTypeMenuCloseBound();
    var options = _historyTypeOptions();
    if (_galleryFilters.type && options.indexOf(_galleryFilters.type) < 0) {
      _galleryFilters.type = '';
    }
    var currentLabel = _galleryFilters.type || '全部类型';
    var caret = window.CW && CW.icon ? CW.icon('chevron-right', 12) : '';
    var html = '<button class="gf-type-trigger" type="button" aria-haspopup="menu" aria-expanded="false" onclick="CW.toggleHistoryTypeMenu(event)"><span class="gf-type-current">' + escH(currentLabel) + '</span><span class="gf-type-caret">' + caret + '</span></button>';
    html += '<div class="gf-type-menu" role="menu">';
    html += '<button class="gf-segment-btn" type="button" role="menuitemradio" data-type-filter="" onclick="CW.setHistoryTypeFilter(this.dataset.typeFilter)">全部类型</button>';
    options.forEach(function(t) {
      html += '<button class="gf-segment-btn" type="button" role="menuitemradio" data-type-filter="' + escA(t) + '" onclick="CW.setHistoryTypeFilter(this.dataset.typeFilter)">' + escH(t) + '</button>';
    });
    html += '</div>';
    wrap.innerHTML = html;
  }

function setHistoryTypeFilter(value) {
    _galleryFilters.type = value || '';
    _syncTypeFilterButtons();
    _closeHistoryTypeMenus();
    applyFilters();
  }

  function _hasActiveGalleryFilters() {
    return (_galleryFilters.owner && _galleryFilters.owner !== 'all') ||
      !!_galleryFilters.type ||
      !!_galleryFilters.style;
  }

  function _jobSortPriority(status) {
    if (status === 'queued' || status === 'paused') return 0;
    if (status === 'preparing' || status === 'starting_comfyui' || status === 'submitting' || status === 'dispatching') return 1;
    if (status === 'generating' || status === 'downloading' || status === 'checking') return 2;
    if (status === 'error' || status === 'retrying') return 4;
    return 5;
  }

  function _jobSortTimestamp(job) {
    if (!job) return 0;
    var raw = job.created_at_ts || job._local_submitted_at || job.submitted_at || job.queued_at || job.created_at || job.generating_at || job.time || job.last_update || '';
    if (!raw) return 0;
    if (typeof raw === 'number') return raw;
    var parsed = Date.parse(raw);
    if (!Number.isNaN(parsed)) return parsed;
    if (typeof raw === 'string') {
      var timeMatch = raw.match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?$/);
      if (timeMatch) {
        return (parseInt(timeMatch[1], 10) * 3600) +
          (parseInt(timeMatch[2], 10) * 60) +
          parseInt(timeMatch[3] || '0', 10);
      }
    }
    return 0;
  }

  function _isDismissibleJobStatus(status) {
    return status === 'error' || status === 'retrying';
  }

  function _isActiveJobStatus(status) {
    return status !== 'done' && status !== 'cancelled' && !_isDismissibleJobStatus(status);
  }

  function _sortJobCards(items) {
    return items.slice().sort(function(a, b) {
      var prioDiff = _jobSortPriority(a.status) - _jobSortPriority(b.status);
      if (prioDiff !== 0) return prioDiff;
      var aTs = _jobSortTimestamp(a);
      var bTs = _jobSortTimestamp(b);
      var tsDiff = bTs - aTs;
      if (tsDiff !== 0) return tsDiff;
      return String(b.id || '').localeCompare(String(a.id || ''));
    });
  }

  function _ensureJobCardOrder() {
    var gallery = $('#gallery');
    if (!gallery) return;
    var cards = Array.prototype.slice.call(gallery.children).filter(function(el) {
      return el && el.hasAttribute && el.hasAttribute('data-job-id');
    });
    if (cards.length < 1) return;
    var sorted = cards.slice().sort(function(a, b) {
      var ja = jobs[a.getAttribute('data-job-id')] || {};
      var jb = jobs[b.getAttribute('data-job-id')] || {};
      return _sortJobCards([ja, jb])[0] === ja ? -1 : 1;
    });
    var firstNonJob = Array.prototype.slice.call(gallery.children).find(function(el) {
      return !(el && el.hasAttribute && el.hasAttribute('data-job-id'));
    }) || null;
    var changed = sorted.some(function(card, idx) { return card !== cards[idx]; }) ||
      (firstNonJob && cards.some(function(card) {
        return !!(card.compareDocumentPosition(firstNonJob) & Node.DOCUMENT_POSITION_PRECEDING);
      }));
    if (!changed) return;
    sorted.forEach(function(card) {
      gallery.insertBefore(card, firstNonJob);
    });
  }

  function _historySortTimestamp(item) {
    if (!item) return 0;
    var raw = item.time || item.created_at || item.completed_at || '';
    if (!raw) return 0;
    if (typeof raw === 'number') return raw;
    var parsed = Date.parse(raw);
    return Number.isNaN(parsed) ? 0 : parsed;
  }

  function _sortHistoryItems(items) {
    return (items || []).slice().sort(function(a, b) {
      var tsDiff = _historySortTimestamp(b) - _historySortTimestamp(a);
      if (tsDiff !== 0) return tsDiff;
      var sortDiff = Number(b && b.sort_index || 0) - Number(a && a.sort_index || 0);
      if (sortDiff !== 0) return sortDiff;
      return String(b && b.id || '').localeCompare(String(a && a.id || ''));
    });
  }

  function _pinHistoryId(id) {
    id = String(id || '');
    if (!id) return;
    _pinnedHistoryIds = _pinnedHistoryIds.filter(function(x) { return x !== id; });
    _pinnedHistoryIds.unshift(id);
    _pinnedHistoryIds = _pinnedHistoryIds.slice(0, 8);
  }

  function _applyPinnedHistoryOrder(items) {
    var arr = (items || []).slice();
    if (!_pinnedHistoryIds.length) return arr;
    var found = new Set(arr.map(function(item) { return String(item && item.id || ''); }));
    _pinnedHistoryIds = _pinnedHistoryIds.filter(function(id) { return found.has(id); });
    if (!_pinnedHistoryIds.length) return arr;
    var pinRank = {};
    _pinnedHistoryIds.forEach(function(id, idx) { pinRank[id] = idx; });
    return arr.sort(function(a, b) {
      var aid = String(a && a.id || '');
      var bid = String(b && b.id || '');
      var ap = Object.prototype.hasOwnProperty.call(pinRank, aid);
      var bp = Object.prototype.hasOwnProperty.call(pinRank, bid);
      if (ap || bp) {
        if (ap && bp) return pinRank[aid] - pinRank[bid];
        return ap ? -1 : 1;
      }
      return 0;
    });
  }

  function _batchKey(item) {
    if (!item) return '';
    var count = Number(item.batch_count || 1);
    var batchId = String(item.batch_id || '');
    return count > 1 && batchId ? batchId : '';
  }

  function _batchIndex(item) {
    var n = Number(item && item.batch_index);
    return Number.isFinite(n) ? n : 0;
  }

  function _batchCover(entry) {
    return entry && entry.__isBatch ? entry.cover : entry;
  }

  function _historyImageSrc(item) {
    if (!item) return '';
    if (_isVideoItem(item)) return '';
    if (item.thumb) return _thumbImageUrl(item.thumb);
    return item.filename ? _lightboxImageUrl(item.filename) : '';
  }

  function _videoPosterHtml() {
    return `<div class="gi-video-poster" aria-hidden="true">${CW.icon ? CW.icon("play") : '▶'}</div>`;
  }

  function _infoVideoTagHtml(item) {
    if (!_isVideoItem(item)) return '';
    return `<span class="gi-video-chip" title="视频" aria-label="视频">${CW.icon ? CW.icon("video", 16) : '▣'}</span>`;
  }

  function _infoAudioTagHtml(item) {
    if (!_isAudioItem(item)) return '';
    var kind = _audioKind(item);
    var label = _audioKindLabel(kind);
    var iconName = _audioKindIcon(kind);
    return `<span class="gi-video-chip gi-audio-chip gi-audio-${kind}-chip" title="${label}" aria-label="${label}">${CW.icon ? CW.icon(iconName, 16) : label}<span class="gi-audio-chip-label">${label}</span></span>`;
  }

  function _videoPreviewSrc(filename) {
    return filename ? `${_lightboxImageUrl(filename)}#t=0.1` : '';
  }

  function _videoPreviewHtml(filename, thumb) {
    if (thumb) return `<img class="gi-video-thumb" src="${escA(_thumbImageUrl(thumb))}" loading="lazy" alt="">${_videoPosterHtml()}`;
    var src = _videoPreviewSrc(filename);
    if (!src) return _videoPosterHtml();
    return `<video class="gi-video-preview" src="${escA(src)}" muted playsinline preload="metadata"></video>${_videoPosterHtml()}`;
  }

  function _audioPreviewCanvasHtml() {
    return '<canvas class="gi-audio-canvas" aria-hidden="true"></canvas>';
  }

  function _audioPreviewButtonHtml(disabled, kind) {
    var audioKind = kind || 'audio';
    var iconName = _audioKindIcon(audioKind);
    var label = _audioKindLabel(audioKind);
    var iconHtml = CW.icon ? (iconName === 'audio-wave' ? CW.icon("audio-wave", 34) : CW.icon(iconName, 34)) : '≋';
    return `<button class="gi-audio-play" type="button" tabindex="-1" title="${disabled ? label + '不可用' : '播放' + label}" aria-label="${disabled ? label + '不可用' : '播放' + label}"${disabled ? ' disabled' : ''} onclick="CW.toggleAudioCardPreview(event,this)">${iconHtml}</button>`;
  }

  function _mediaPreviewHtml(item) {
    if (_isVideoItem(item)) return _videoPreviewHtml(item.filename, item.thumb);
    if (_isAudioItem(item)) {
      var kind = _audioKind(item);
      var label = _audioKindLabel(kind);
      var audioSrc = item && item.filename ? _lightboxImageUrl(item.filename) : '';
      return audioSrc
        ? `<div class="gi-audio-preview gi-audio-${kind}" data-audio-kind="${kind}" role="button" tabindex="0" aria-label="打开${label}详情；播放按钮可直接播放" onclick="if(event.target&&event.target.closest&&event.target.closest('.gi-audio-play'))return;" onkeydown="if((event.key==='Enter'||event.key===' ')&&!event.target.closest('.gi-audio-play')){event.preventDefault();var box=event.currentTarget.closest('.gi-img');if(box)box.click();}">${_audioPreviewCanvasHtml()}${_audioPreviewButtonHtml(false, kind)}<audio class="gi-audio-el" preload="metadata" src="${escA(audioSrc)}"></audio></div>`
        : `<div class="gi-audio-preview gi-audio-${kind} is-disabled" data-audio-kind="${kind}" data-audio-disabled="1" aria-label="${label}不可用" onclick="event.stopPropagation()">${_audioPreviewCanvasHtml()}${_audioPreviewButtonHtml(true, kind)}</div>`;
    }
    var src = _historyImageSrc(item);
    if (src) return `<img src="${escA(src)}" loading="lazy" alt="">`;
    return '';
  }

  function _setAudioCardButtonState(button, playing) {
    if (!button) return;
    var preview = button.closest ? button.closest('.gi-audio-preview') : null;
    var kind = preview && preview.dataset ? (preview.dataset.audioKind || 'audio') : 'audio';
    var label = _audioKindLabel(kind);
    if (preview) preview.classList.toggle('is-playing', !!playing);
    button.classList.toggle('is-playing', !!playing);
    button.title = playing ? '暂停' + label : '播放' + label;
    button.setAttribute('aria-label', playing ? '暂停' + label : '播放' + label);
    var iconName = _audioKindIcon(kind);
    button.innerHTML = (CW.icon ? (iconName === 'audio-wave' ? CW.icon("audio-wave", 34) : CW.icon(iconName, 34)) : '≋');
  }

  var audioCardVizContext = null;
  var audioCardVizPi2 = Math.PI * 2;

  function _audioCardWebAudioContext() {
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!audioCardVizContext) audioCardVizContext = new Ctx();
    return audioCardVizContext;
  }

  function _resumeAudioCardVizContext() {
    if (!audioCardVizContext || audioCardVizContext.state !== 'suspended') return null;
    try { return audioCardVizContext.resume(); } catch (err) { return null; }
  }

  function _avgAudioData(values) {
    if (!values || !values.length) return 0;
    var sum = 0;
    for (var i = 0; i < values.length; i += 2) sum += values[i];
    return sum / Math.ceil(values.length / 2);
  }

  function _audioVizNow() {
    return (window.performance && performance.now) ? performance.now() : Date.now();
  }

  function _advanceAudioVizFade(viz) {
    var now = _audioVizNow();
    var elapsed = viz.lastFrameTime ? Math.min(64, now - viz.lastFrameTime) : 16;
    viz.lastFrameTime = now;
    var target = typeof viz.fadeTarget === 'number' ? viz.fadeTarget : 1;
    var duration = target > viz.fadeAlpha ? 280 : 560;
    var delta = elapsed / duration;
    if (target > viz.fadeAlpha) {
      viz.fadeAlpha = Math.min(target, viz.fadeAlpha + delta);
    } else if (target < viz.fadeAlpha) {
      viz.fadeAlpha = Math.max(target, viz.fadeAlpha - delta);
    }
    return viz.fadeAlpha;
  }

  function _resetAudioVizStar(viz, star, nearCenter) {
    var angle = Math.random() * audioCardVizPi2;
    var span = Math.max(viz.w, viz.h);
    var depth = nearCenter ? Math.random() * span * 0.18 : Math.random() * span * 0.56;
    star.x = Math.cos(angle) * depth;
    star.y = Math.sin(angle) * depth;
    star.dx = Math.cos(angle) * (0.22 + Math.random() * 0.88);
    star.dy = Math.sin(angle) * (0.22 + Math.random() * 0.88);
    star.r = 0.32 + Math.random() * 1.15;
    star.special = Math.random() > 0.965;
  }

  function _fitAudioCardCanvas(viz) {
    var rect = viz.canvas.getBoundingClientRect();
    var width = Math.max(1, Math.round(rect.width || viz.canvas.clientWidth || 1));
    var height = Math.max(1, Math.round(rect.height || viz.canvas.clientHeight || 1));
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    if (viz.w === width && viz.h === height && viz.dpr === dpr) return;
    viz.w = width;
    viz.h = height;
    viz.dpr = dpr;
    viz.cx = width / 2;
    viz.cy = height / 2;
    viz.canvas.width = Math.round(width * dpr);
    viz.canvas.height = Math.round(height * dpr);
    viz.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    viz.stars = [];
    var starCount = Math.max(72, Math.min(220, Math.round((width * height) / 240)));
    for (var i = 0; i < starCount; i++) {
      var star = {};
      _resetAudioVizStar(viz, star, false);
      viz.stars.push(star);
    }
  }

  function _ensureAudioCardVisualizer(audio, preview) {
    if (!audio || !preview) return null;
    if (audio.__ezAudioViz) return audio.__ezAudioViz;
    var canvas = preview.querySelector('.gi-audio-canvas');
    var ctx = canvas && canvas.getContext ? canvas.getContext('2d') : null;
    var audioContext = _audioCardWebAudioContext();
    if (!canvas || !ctx || !audioContext) return null;
    try {
      var analyser = audioContext.createAnalyser();
      analyser.fftSize = 1024;
      analyser.minDecibels = -100;
      analyser.maxDecibels = -30;
      analyser.smoothingTimeConstant = 0.82;
      var source = audio.__ezAudioVizSource || audioContext.createMediaElementSource(audio);
      audio.__ezAudioVizSource = source;
      source.connect(analyser);
      analyser.connect(audioContext.destination);
      audio.__ezAudioViz = {
        audio: audio,
        preview: preview,
        canvas: canvas,
        ctx: ctx,
        analyser: analyser,
        frequencyData: new Uint8Array(analyser.frequencyBinCount),
        timeData: new Uint8Array(analyser.frequencyBinCount),
        stars: [],
        animationId: 0,
        running: false,
        fadeAlpha: 0,
        fadeTarget: 0,
        lastFrameTime: 0,
        rotation: 0,
        w: 0,
        h: 0,
        dpr: 0
      };
      _fitAudioCardCanvas(audio.__ezAudioViz);
    } catch (err) {
      audio.__ezAudioViz = null;
    }
    return audio.__ezAudioViz;
  }

  function _drawAudioCardStars(viz, avg, hit) {
    var ctx = viz.ctx;
    var tick = (hit ? (0.62 + avg / 42) : (0.24 + avg / 95)) * Math.max(0.2, viz.fadeAlpha || 0);
    ctx.save();
    ctx.translate(viz.cx, viz.cy);
    ctx.globalCompositeOperation = 'lighter';
    for (var i = 0; i < viz.stars.length; i++) {
      var star = viz.stars[i];
      star.x += star.dx * tick;
      star.y += star.dy * tick;
      if (Math.abs(star.x) > viz.cx + 12 || Math.abs(star.y) > viz.cy + 12) {
        _resetAudioVizStar(viz, star, true);
      }
      ctx.beginPath();
      ctx.fillStyle = star.special || hit
        ? 'rgba(244,81,186,.72)'
        : (star.y > viz.cy * .35 ? 'rgba(181,191,212,.54)' : 'rgba(70,86,119,.56)');
      ctx.arc(star.x, star.y, star.r * (hit ? 1.35 : 1), 0, audioCardVizPi2);
      ctx.fill();
    }
    ctx.restore();
  }

  function _drawAudioCardAverage(viz, avg, hit) {
    var ctx = viz.ctx;
    var base = Math.min(viz.w, viz.h) * 0.11;
    var radius = base + avg * 0.17;
    ctx.beginPath();
    ctx.lineWidth = 1;
    ctx.strokeStyle = hit ? 'rgba(77,218,248,.95)' : 'rgba(77,218,248,.68)';
    ctx.fillStyle = hit ? 'rgba(29,36,57,.05)' : 'rgba(29,36,57,.12)';
    ctx.arc(viz.cx, viz.cy, radius, 0, audioCardVizPi2);
    ctx.stroke();
    ctx.fill();
  }

  function _drawAudioCardWaveform(viz, avg, hit) {
    var ctx = viz.ctx;
    var data = viz.timeData;
    var total = Math.min(180, data.length);
    var radius = Math.min(viz.w, viz.h) * 0.16;
    var amp = Math.min(viz.w, viz.h) * 0.115;
    viz.rotation += hit ? 0.035 : -0.018;
    ctx.save();
    ctx.translate(viz.cx, viz.cy);
    ctx.rotate(viz.rotation);
    ctx.beginPath();
    for (var i = 0; i <= total; i++) {
      var idx = Math.floor((i % total) * data.length / total);
      var value = (data[idx] - 128) / 128;
      var energy = avg / 255;
      var r = radius + value * amp + energy * 18;
      var angle = (i / total) * audioCardVizPi2;
      var x = Math.cos(angle) * r;
      var y = Math.sin(angle) * r;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.lineWidth = hit ? 1.35 : 1;
    ctx.strokeStyle = hit ? 'rgba(157,242,157,.88)' : 'rgba(157,242,157,.32)';
    ctx.fillStyle = hit ? 'rgba(0,0,0,0)' : 'rgba(29,36,57,.10)';
    ctx.stroke();
    ctx.fill();
    ctx.restore();
  }

  function _drawAudioCardVisualizer(viz) {
    if (!viz || !viz.running || !viz.audio) return;
    _fitAudioCardCanvas(viz);
    var isAudible = !viz.audio.paused && !viz.audio.ended;
    if (isAudible) {
      viz.analyser.getByteFrequencyData(viz.frequencyData);
      viz.analyser.getByteTimeDomainData(viz.timeData);
    } else if (viz.fadeTarget > 0) {
      viz.fadeTarget = 0;
    }
    var alpha = _advanceAudioVizFade(viz);
    var avg = _avgAudioData(viz.frequencyData);
    var hit = avg > 92 && alpha > 0.6;
    var ctx = viz.ctx;
    var gradient = ctx.createLinearGradient(0, 0, 0, viz.h);
    gradient.addColorStop(0, '#000011');
    gradient.addColorStop(0.86, '#060D1F');
    gradient.addColorStop(1, '#02243F');
    ctx.globalCompositeOperation = 'source-over';
    ctx.clearRect(0, 0, viz.w, viz.h);
    ctx.globalAlpha = alpha;
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, viz.w, viz.h);
    _drawAudioCardStars(viz, avg, hit);
    _drawAudioCardAverage(viz, avg, hit);
    _drawAudioCardWaveform(viz, avg, hit);
    ctx.globalAlpha = 1;
    if (viz.fadeTarget <= 0 && alpha <= 0.01) {
      viz.running = false;
      viz.animationId = 0;
      if (viz.preview) viz.preview.classList.remove('is-visualizing');
      ctx.clearRect(0, 0, viz.w, viz.h);
      return;
    }
    viz.animationId = window.requestAnimationFrame(function() {
      _drawAudioCardVisualizer(viz);
    });
  }

  function _startAudioCardVisualizer(audio, button) {
    var preview = button && button.closest ? button.closest('.gi-audio-preview') : null;
    var viz = _ensureAudioCardVisualizer(audio, preview);
    if (!viz) return;
    _resumeAudioCardVizContext();
    if (viz.animationId) window.cancelAnimationFrame(viz.animationId);
    if (viz.preview) viz.preview.classList.add('is-visualizing');
    viz.fadeTarget = 1;
    viz.lastFrameTime = 0;
    viz.running = true;
    _drawAudioCardVisualizer(viz);
  }

  function _stopAudioCardVisualizer(audio) {
    var viz = audio && audio.__ezAudioViz;
    if (!viz) return;
    viz.fadeTarget = 0;
    if (viz.preview) viz.preview.classList.add('is-visualizing');
    if (!viz.running) {
      if (viz.animationId) window.cancelAnimationFrame(viz.animationId);
      viz.animationId = 0;
      viz.running = true;
      viz.lastFrameTime = 0;
      _drawAudioCardVisualizer(viz);
    }
  }

  function _audioPreviewFromTarget(target) {
    if (!target || !target.closest) return null;
    var preview = target.closest('.gi-audio-preview');
    if (preview) return preview;
    var mediaBox = target.closest('.gi-img');
    if (mediaBox) return mediaBox.querySelector('.gi-audio-preview');
    var card = target.closest('.gi');
    return card ? card.querySelector('.gi-audio-preview') : null;
  }

  function _bindAudioCardPreview(audio, button) {
    if (!audio || audio.dataset.previewBound === '1') return;
    audio.dataset.previewBound = '1';
    audio.addEventListener('play', function() {
      _setAudioCardButtonState(button, true);
      _startAudioCardVisualizer(audio, button);
    });
    audio.addEventListener('pause', function() {
      _setAudioCardButtonState(button, false);
      _stopAudioCardVisualizer(audio);
    });
    audio.addEventListener('ended', function() {
      _setAudioCardButtonState(button, false);
      _stopAudioCardVisualizer(audio);
    });
    audio.addEventListener('error', function() {
      _setAudioCardButtonState(button, false);
      _stopAudioCardVisualizer(audio);
    });
  }

  function toggleAudioCardPreview(event, button) {
    if (event && event.preventDefault) event.preventDefault();
    if (event && event.stopPropagation) event.stopPropagation();
    var preview = _audioPreviewFromTarget(button || (event && (event.currentTarget || event.target)));
    var playButton = preview ? preview.querySelector('.gi-audio-play') : null;
    if (!preview || preview.dataset.audioDisabled === '1' || !playButton || playButton.disabled) return;
    var audio = preview.querySelector('audio');
    if (!audio) return;
    _bindAudioCardPreview(audio, playButton);
    if (!audio.paused && !audio.ended) {
      audio.pause();
      return;
    }
    document.querySelectorAll('.gi-audio-preview audio').forEach(function(other) {
      if (other !== audio) {
        try { other.pause(); } catch (err) {}
      }
    });
    if (audio.ended) {
      try { audio.currentTime = 0; } catch (err) {}
    }
    _audioCardWebAudioContext();
    var resumePromise = _resumeAudioCardVizContext();
    if (resumePromise && resumePromise.catch) resumePromise.catch(function() {});
    var playPromise = audio.play();
    if (playPromise && playPromise.catch) {
      playPromise.catch(function() {
        _setAudioCardButtonState(playButton, false);
        _stopAudioCardVisualizer(audio);
        if (window.CW && CW.toast) CW.toast('音频暂时无法播放', 'error');
      });
    }
  }

  function _batchStackImages(entry, cover) {
    if (!(entry && entry.__isBatch && Array.isArray(entry.items))) return '';
    return entry.items
      .filter(function(item) { return item && item !== cover && (item.thumb || item.filename); })
      .slice(0, 2)
      .map(function(item, idx) {
        var src = _historyImageSrc(item);
        return src ? `<img class="gi-batch-layer gi-batch-layer-${idx + 1}" src="${escA(src)}" loading="lazy" alt="">` : '';
      })
      .join('');
  }

  function _batchCanDelete(entry, cover) {
    if (entry && entry.__isBatch && Array.isArray(entry.items)) {
      return entry.items.some(function(item) { return _canDeleteHistoryItem(item); });
    }
    return _canDeleteHistoryItem(cover);
  }

  function _batchDeleteTargetId(entry, cover) {
    var target = entry && entry.__isBatch && Array.isArray(entry.items)
      ? entry.items.find(function(item) { return _canDeleteHistoryItem(item); })
      : null;
    if (!target) target = entry && entry.__isBatch && entry.cover ? entry.cover : cover;
    return String(target && target.id || '');
  }

  function _historyItemsForDeleteTarget(id, sourceEvent) {
    id = String(id || '');
    var item = historyItems.find(function(h) { return String(h && h.id || '') === id; });
    var cardKey = '';
    var target = sourceEvent && sourceEvent.target;
    var card = target && target.closest ? target.closest('.gi[data-hist-id]') : null;
    if (card) cardKey = String(card.getAttribute('data-hist-id') || '');
    var batchKey = item ? _batchKey(item) : '';
    if (!batchKey && cardKey.indexOf('batch:') === 0) batchKey = cardKey.slice(6);
    if (batchKey) {
      return historyItems.filter(function(h) { return _batchKey(h) === batchKey; });
    }
    if (!item && cardKey) {
      item = historyItems.find(function(h) {
        return _galleryEntryKey(h) === cardKey || _histKey(h) === cardKey;
      });
    }
    return item ? [item] : [];
  }

  function _galleryEntryKey(entry) {
    if (entry && entry.__isBatch) return 'batch:' + entry.batch_id;
    return String(entry && (entry.id || entry.filename || entry.original || '') || '');
  }

  function _groupHistoryForGallery(items) {
    var out = [];
    var map = {};
    _galleryBatchItems = {};
    (items || []).forEach(function(item) {
      var key = _batchKey(item);
      if (!key) {
        out.push(item);
        return;
      }
      if (!map[key]) {
        map[key] = {
          __isBatch: true,
          id: 'batch:' + key,
          batch_id: key,
          batch_count: Number(item.batch_count || 1),
          cover: item,
          items: [],
        };
        out.push(map[key]);
      }
      map[key].items.push(item);
    });
    Object.keys(map).forEach(function(key) {
      var entry = map[key];
      entry.items.sort(function(a, b) { return _batchIndex(a) - _batchIndex(b); });
      entry.cover = entry.items[0] || entry.cover;
      entry.batch_count = Math.max(entry.items.length, Number(entry.cover && entry.cover.batch_count || entry.batch_count || 1));
      _galleryBatchItems[key] = entry.items;
    });
    if (window.__APP__) window.__APP__._galleryBatchItems = _galleryBatchItems;
    return out;
  }

  function _historyRecordFromJob(job) {
    var finalPrompt = String(
      (job && job.final_prompt) ||
      (job && job.finalPrompt) ||
      (job && job.fields && (job.fields.__h3_final_prompt || job.fields['__h3_final_prompt'])) ||
      ''
    ).trim();
    var fields = Object.assign({}, (job && job.fields) || {});
    if (finalPrompt && !fields.__h3_final_prompt) fields.__h3_final_prompt = finalPrompt;
    return {
      id: job.id,
      filename: job.image || '',
      thumb: job.thumb || '',
      workflow: job.workflow || '',
      workflow_type: job.workflow_type || _historyItemType(job),
      prompt: job.prompt_preview || '',
      prompt_preview: job.prompt_preview || '',
      seed: job.seed || '',
      width: job.width || 0,
      height: job.height || 0,
      elapsed: job.elapsed || 0,
      time: new Date().toISOString(),
      user_id: job.user_id || '',
      is_public: false,
      batch_id: job.batch_id || '',
      batch_index: Number(job.batch_index || 0),
      batch_count: Number(job.batch_count || 1),
      protection_status: job.protection_status || 'safe',
      protection_score: job.protection_score || 0,
      protection_source: job.protection_source || '',
      protection_reason: job.protection_reason || '',
      final_prompt: finalPrompt,
      field_values: fields
    };
  }

  function _promoteCompletedJobToHistory(job) {
    if (!job || !job.id || !job.image) return;
    var jobRecords = Array.isArray(job.batch_items) && job.batch_items.length
      ? job.batch_items.map(function(item, idx) {
          return Object.assign({}, _historyRecordFromJob(job), item, {
            batch_id: item.batch_id || job.batch_id || (job.batch_items.length > 1 ? job.id : ''),
            batch_index: Number(item.batch_index != null ? item.batch_index : idx),
            batch_count: Number(item.batch_count || job.batch_count || job.batch_items.length || 1),
          });
        })
      : [_historyRecordFromJob(job)];
    jobRecords.forEach(function(item) {
      _cacheHistoryDetail(item);
    });
    var displayRecords = jobRecords.map(_compactHistoryRecord);
    var ids = new Set(jobRecords.map(function(item) { return String(item && item.id || ''); }));
    for (var i = historyItems.length - 1; i >= 0; i--) {
      if (ids.has(String(historyItems[i] && historyItems[i].id || ''))) historyItems.splice(i, 1);
    }
    displayRecords.forEach(function(item) {
      _optimisticHistoryById[item.id] = item;
    });
    _pinHistoryId(displayRecords[0].id);
    for (var r = displayRecords.length - 1; r >= 0; r--) {
      historyItems.unshift(displayRecords[r]);
    }
    historyItems.splice(0, historyItems.length, ..._applyPinnedHistoryOrder(_sortHistoryItems(historyItems)));
    _filteredHistory = _applyPinnedHistoryOrder(_filterHistory(historyItems));
    if (_histVisibleCount <= 0) _histVisibleCount = Math.min(_batchSize(), historyItems.length);
    else _histVisibleCount = Math.min(Math.max(_histVisibleCount, 1), historyItems.length);
    _lastGalleryHash = '';
  }

function _renderGalleryImpl() {
    const gallery = $('#gallery');

    // Ensure we have an initial batch size on first render
    _ensureInitialBatch();

    const visibleJobs = Object.values(jobs).filter(_isJobVisibleToCurrentUser);
    const activeJobs = visibleJobs.filter((j) => _isActiveJobStatus(j.status));
    const retainedJobs = _sortJobCards(visibleJobs.filter((j) => _isDismissibleJobStatus(j.status))).slice(0, 10);

    const jobCards = [..._sortJobCards(activeJobs), ...retainedJobs];

    // ── Hash check: skip rebuild if nothing changed ──
    const hash = _galleryHash(jobs, historyItems);
    if (hash === _lastGalleryHash) return;
    _lastGalleryHash = hash;

    var html = '';

    // ── Job cards always stay before history cards, even after history deletes/rebuilds.
    for (const j of jobCards) {
      html += _renderJobCard(j);
    }

    // ── History items ──
    const filteredArr = _hasActiveGalleryFilters() ? _filteredHistory : historyItems;
    const displayArr = _groupHistoryForGallery(filteredArr);
    var histCountEl = $('#histCount');
    if (histCountEl) {
      var totalText = (!_hasActiveGalleryFilters() && _historyTotal > historyItems.length)
        ? String(historyItems.length) + ' / ' + String(_historyTotal)
        : (_galleryFilters.type && _historyTotal > historyItems.length)
          ? String(filteredArr.length) + ' / ' + String(_historyTotal)
        : String(filteredArr.length) + ' / ' + String(historyItems.length);
      histCountEl.textContent = totalText;
    }
    lbItems = displayArr;
    if (window.__APP__) window.__APP__._lbItems = displayArr;
    _histVisibleCount = Math.min(Math.max(_histVisibleCount, _batchSize()), displayArr.length);
    const visibleItems = displayArr.slice(0, _histVisibleCount);
    for (let i = 0; i < visibleItems.length; i++) {
      html += _renderHistCard(visibleItems[i], i);
    }

    if (displayArr.length > _histVisibleCount || !_historyLoadedAll || _historyLoadingMore || _historyLoadError) {
      html += _sentinelHtml();
    }

    if (!jobCards.length && !displayArr.length) {
      if (_historyInitialLoading) {
        html = _historyEmptyHintHtml('正在加载历史...', '请稍候');
      } else if (_historyLoadError) {
        html = _historyEmptyHintHtml('历史加载失败', _historyLoadError, `<button class="gallery-load-more-btn" onclick="event.stopPropagation();CW.loadHistory && CW.loadHistory()">重试</button>`);
      } else if (_hasActiveGalleryFilters() && !_historyLoadedAll && _canAutoLoadMoreHistory()) {
        html = _historyEmptyHintHtml('当前筛选暂无匹配', '正在加载更多历史') + _sentinelHtml();
      } else if (_hasActiveGalleryFilters()) {
        html = _historyEmptyHintHtml('当前筛选暂无匹配', '可调整筛选条件');
      } else {
        html = _historyEmptyHintHtml('暂无历史', '出图后自动出现在这里');
      }
    }

    try { _patchGalleryHTML(gallery, html); } catch(e) { console.error("[GALLERY ERROR]", e); var ediv = document.getElementById("gallery"); if(ediv) ediv.innerHTML = '<div class="gallery-render-error">Render error: ' + escH(e && e.message ? e.message : 'unknown') + '</div>'; }

    _lastRenderedHistCount = visibleItems.length;
    lbItems = displayArr;
    if (window.__APP__) window.__APP__._lbItems = displayArr;
    _attachSentinel();
  }
function _galleryHash(jobsObj, histArr) {
    // Only structural changes trigger full rebuild: job added/removed, status transitions, history items added/removed
    var s = '';
    for (const j of Object.values(jobsObj).filter(_isJobVisibleToCurrentUser)) {
      s += j.id + j.status + '|';
    }
    var histSig = (histArr || []).slice(0, Math.max(_histVisibleCount || 0, 24)).map(function(item) {
      return String(item && item.id || '');
    }).join('|');
    return s + '::' + histArr.length + '::total:' + _historyTotal + '::loaded:' + (_historyLoadedAll ? '1' : '0') + '::' + histSig + '::pin:' + _pinnedHistoryIds.join(',');
  }

  function _nextUnrenderedHistoryIndex(displayArr) {
    var gallery = $('#gallery');
    if (!gallery) return Math.max(0, _lastRenderedHistCount || 0);
    var cards = Array.prototype.slice.call(gallery.querySelectorAll('.gi[data-hist-id]'));
    if (!cards.length) return 0;
    var indexByKey = {};
    (displayArr || []).forEach(function(entry, idx) {
      indexByKey[_galleryEntryKey(entry)] = idx;
    });
    for (var i = cards.length - 1; i >= 0; i -= 1) {
      var key = cards[i].getAttribute('data-hist-id') || '';
      if (Object.prototype.hasOwnProperty.call(indexByKey, key)) {
        return indexByKey[key] + 1;
      }
    }
    return Math.max(0, _lastRenderedHistCount || 0);
  }

function _appendNewHistoryCards() {
    const gallery = $('#gallery');
    if (!gallery) return;
    if (_isAtomicDeleteRenderBlocked()) {
      _scheduleSentinelRearmAfterAtomicDelete();
      return;
    }
    const sentinel = gallery.querySelector('.masonry-sentinel');
    const filteredArr2 = _groupHistoryForGallery(_hasActiveGalleryFilters() ? _filteredHistory : historyItems);
    _syncLightboxHistoryItems(filteredArr2);
    const prevCount = _nextUnrenderedHistoryIndex(filteredArr2);
    const newCount = Math.min(_histVisibleCount, filteredArr2.length);
    if (newCount <= prevCount) {
      if (!_historyLoadedAll && _canAutoLoadMoreHistory()) _loadMoreHistory();
      if (sentinel) _attachSentinel();
      return;
    }

    var fragment = '';
    for (let i = prevCount; i < newCount; i++) {
      fragment += _histCardHTML(filteredArr2[i], i);
    }

    if (sentinel) sentinel.insertAdjacentHTML('beforebegin', fragment);
    else gallery.insertAdjacentHTML('beforeend', fragment);
    _scheduleVideoPreviewMaskSync(gallery);

    _lastRenderedHistCount = newCount;

    if (newCount >= filteredArr2.length && sentinel && _historyLoadedAll) {
      sentinel.remove();
      if (_sentinelObs) _sentinelObs.disconnect();
      return;
    }

    // Re-check: if sentinel is still visible after appending, load more immediately
    if (sentinel && (_histVisibleCount < filteredArr2.length || !_historyLoadedAll)) {
      requestAnimationFrame(() => {
        if (_isAtomicDeleteRenderBlocked()) {
          _scheduleSentinelRearmAfterAtomicDelete();
          return;
        }
        const rect = sentinel.getBoundingClientRect();
        if (rect.top < window.innerHeight + 200 && _histVisibleCount < filteredArr2.length) {
          _histVisibleCount = Math.min(_histVisibleCount + _batchSize(), filteredArr2.length);
          _appendNewHistoryCards();
        } else if (rect.top < window.innerHeight + 200 && !_historyLoadedAll && _canAutoLoadMoreHistory()) {
          _loadMoreHistory();
        } else {
          _attachSentinel();
        }
      });
    }
  }
function _histCardHTML(h, i) {
    var entry = h;
    h = _batchCover(entry);
    var isBatch = !!(entry && entry.__isBatch);
    var batchCount = isBatch ? Number(entry.batch_count || (entry.items && entry.items.length) || 1) : 1;
    const user = window.CW.auth.getCurrentUser && window.CW.auth.getCurrentUser();
    const canEdit = !!user;
    const canDelete = _batchCanDelete(entry, h);
    const deleteTargetId = _batchDeleteTargetId(entry, h);
    const deleteTitle = isBatch ? '删除本批次' : '删除';
    const batchStackImages = _batchStackImages(entry, h);
    const mainText2 = _historyItemType(h);
    const mainCls2 = _typeClass(mainText2, h.workflow);
    const displayPrompt = _historyDisplayPrompt(h);
    const wfLabel = _itemWorkflowDisplayName(h);
    const sensitiveCls = _isSensitivePreview(h, displayPrompt) ? ' gi-sensitive' : '';
    const tagBadge = mainText2 ? `<div class="gi-type-badge ${mainCls2}">${mainText2}</div>` : '';
    const typeCls2 = mainCls2 ? 'gi-type-' + mainCls2.replace('wf-tag-', '') : '';
    const histKey = _histKey(h);
    var entryKey = _galleryEntryKey(entry);
    var openAction = isBatch ? `CW.openBatchLB('${escA(entry.batch_id)}', this)` : `CW.openLB(${i}, this, '${escA(histKey)}')`;
    var mediaClickAction = _isAudioItem(h) ? 'CW.toggleAudioCardPreview(event,this)' : openAction;
    var batchBadge = isBatch ? `<div class="gi-batch-badge">×${batchCount}</div>` : '';
    var mediaTag = _infoAudioTagHtml(h) || _infoVideoTagHtml(h);
    return `<div class="gi ${typeCls2}${isBatch ? ' gi-batch-stack' : ''}" data-wf="${escA(h.workflow || '')}" data-hist-id="${escA(entryKey || histKey)}" data-hist-idx="${i}" data-favorited="${_isHistoryFavorited(h) ? '1' : '0'}">
    <div class="gi-img lazy-img${sensitiveCls}" onclick="event.stopPropagation();${mediaClickAction}">
      ${batchStackImages}
      ${_mediaPreviewHtml(h)}
      ${_favoriteBadgeHtml(h)}
      ${tagBadge}
      ${canDelete && deleteTargetId ? `<button class="gi-del" onclick="event.stopPropagation();CW.delHist('${escA(deleteTargetId)}', event)" title="${deleteTitle}"><svg class="cw-icon" width="12" height="12" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-trash-2"/></svg></button>` : ''}
    </div>
    <div class="gi-info">
      <div class="gi-info-actions">
        ${mediaTag}
        ${batchBadge}
      ${canEdit ? `<button class="gi-reuse" onclick="event.stopPropagation();CW.fillFormFromHistory(${i}, '${escA(histKey)}')" title="复刻出图" aria-label="复刻出图">${CW.icon("copy")}</button>` : ''}
      </div>
      ${wfLabel ? `<div class="gi-wf-label" title="${escA(wfLabel)}">${escH(wfLabel)}</div>` : ''}
      <div class="gi-prompt" title="${escA(displayPrompt)}">${escH(displayPrompt)}</div>
      <div class="gi-meta">
        <span>${CW.icon("clock")} ${_fmtTime(h.time)}</span>
        <div class="gi-meta-row">
          <span>${CW.icon("timer")} ${_fmtElapsed(h.elapsed)}</span>
          <span>${CW.icon("ruler")} ${h.width && h.height ? h.width + '×' + h.height : '—'}</span>
        </div>
      </div>
      ${h.seed ? `<div class="gi-seed">${CW.icon("sprout")} ${h.seed}</div>` : ''}
    </div>
  </div>`;
  }

  _lastGalleryHash = '';

  _renderTimer = null;
function _populateFilterOptions() {
    var styles = new Set();
    for(var k = 0; k < historyItems.length; k++) {
      var j = historyItems[k];
      try {
        var pObj = JSON.parse(j.prompt || '{}');
        if(pObj.style && typeof pObj.style === 'string') {
          var s = pObj.style.trim();
          if(s.length > 0) styles.add(s);
        }
      } catch(e) {}
    }
    _syncTypeFilterButtons();
    var styleInput = document.getElementById("gfStyle");
    if(styleInput && styles.size > 0) {
      var dlId = 'styleDatalist';
      var dl = document.getElementById(dlId);
      if(!dl) {
        dl = document.createElement('datalist');
        dl.id = dlId;
        document.body.appendChild(dl);
        styleInput.setAttribute('list', dlId);
      }
      var sorted = Array.from(styles).sort();
      dl.innerHTML = sorted.map(function(s) { return '<option value="' + escH(s) + '">'; }).join('');
    }
  }
function _filterHistory(arr) {
    return arr.filter(function(j) {
      if (_galleryFilters.owner && _galleryFilters.owner !== 'all') {
        var uid = _currentUserId();
        var owner = j && j.user_id ? String(j.user_id) : '';
        if (_galleryFilters.owner === 'mine' && (!uid || owner !== uid)) return false;
        if (_galleryFilters.owner === 'favorite' && !_isHistoryFavorited(j)) return false;
        if (_galleryFilters.owner === 'other' && uid && owner === uid) return false;
      }
      if(_galleryFilters.type) {
        if(_historyItemType(j) !== _galleryFilters.type) return false;
      }
      if(_galleryFilters.style) {
        var searchText = '';
        searchText += (j.prompt_preview || '').toLowerCase() + ' ';
        try {
          var pObj = JSON.parse(j.prompt || '{}');
          function _extractText(obj) {
            var t = '';
            if(typeof obj === 'string') return obj + ' ';
            if(typeof obj === 'object' && obj !== null) {
              for(var key in obj) { t += _extractText(obj[key]); }
            }
            return t;
          }
          searchText += _extractText(pObj).toLowerCase();
        } catch(e) {
          searchText += (j.prompt || '').toLowerCase();
        }
        if(searchText.indexOf(_galleryFilters.style) === -1) return false;
      }
      return true;
    });
  }

  _filteredHistory = [];

  _galleryFilters = { owner: 'all', type: '', style: '' };
function _ensureInitialBatch() {
    if (_histVisibleCount > 0) return;
    var initialItems = _hasActiveGalleryFilters() ? _filteredHistory : historyItems;
    _histVisibleCount = Math.min(_batchSize(), initialItems.length);
  }
function _batchSize() {
    return _getColumnCount() * 2;
  }
function _maxRetainedHistoryVisibleCount() {
    return Math.max(HISTORY_PAGE_SIZE, _batchSize() * 4);
  }
function _historyRefreshWindowLimit() {
    return Math.max(HISTORY_PAGE_SIZE, Math.min(HISTORY_WINDOW_MAX_ITEMS, _maxRetainedHistoryVisibleCount()));
  }
function _clampHistoryVisibleCount(count, total) {
    var safeTotal = Math.max(0, Number(total || 0) || 0);
    if (!safeTotal) return 0;
    var safeCount = Math.max(0, Number(count || 0) || 0);
    return Math.min(safeCount, safeTotal);
  }
function _getColumnCount() {
    const gallery = $('#gallery');
    if (!gallery) return 3;
    const w = gallery.clientWidth;
    const gap = 10;
    const minCol = 140;
    return Math.max(1, Math.floor((w + gap) / (minCol + gap)));
  }

function lbNav(dir) {
    if (window.__APP__ && Array.isArray(window.__APP__._lbItems)) lbItems = window.__APP__._lbItems;
    lbIdx = Math.max(0, Math.min(lbIdx + dir, lbItems.length - 1));
    renderLB();
  }

  function _lightboxPreviewUrl(item) {
    if (!item) return '';
    return item.thumb ? _thumbImageUrl(item.thumb) : _lightboxImageUrl(item.filename);
  }

  function _resetLightboxVideo() {
    var video = $('#lbVideo');
    var stage = $('#lbStage');
    _hideLightboxVideoEditor();
    if (!video) return;
    try { video.pause(); } catch (e) {}
    if (stage) stage.classList.remove('lb-video-playing');
    video.classList.remove('lb-video-visible');
    video.onloadedmetadata = null;
    video.onloadeddata = null;
    video.ontimeupdate = null;
    video.onplay = null;
    video.onpause = null;
    video.onended = null;
    video.onclick = null;
    video.onerror = null;
    video.controls = false;
    video.removeAttribute('src');
    video.removeAttribute('poster');
    try { video.load(); } catch (e) {}
  }

  function _resetLightboxAudio() {
    var audio = $('#lbAudio');
    var stage = $('#lbStage');
    if (stage) stage.classList.remove('lb-audio-playing');
    if (!audio) return;
    try { audio.pause(); } catch (e) {}
    audio.onloadedmetadata = null;
    audio.onloadeddata = null;
    audio.onplay = null;
    audio.onpause = null;
    audio.onended = null;
    audio.onerror = null;
    audio.controls = false;
    audio.classList.remove('lb-audio-visible');
    audio.removeAttribute('src');
    try { audio.load(); } catch (e) {}
  }

  function _clampLightboxZoomScale(scale) {
    scale = Number(scale || 1);
    if (!Number.isFinite(scale)) scale = 1;
    return Math.max(LIGHTBOX_ZOOM_MIN, Math.min(LIGHTBOX_ZOOM_MAX, scale));
  }

  function _lightboxZoomControlElements() {
    return {
      root: $('#lbZoomControls'),
      range: $('#lbZoomRange'),
      value: $('#lbZoomValue'),
      zoomOut: $('#lbZoomOut'),
      zoomIn: $('#lbZoomIn'),
      reset: $('#lbZoomReset'),
    };
  }

  function _syncLightboxZoomControls(visible) {
    var els = _lightboxZoomControlElements();
    var scale = _clampLightboxZoomScale(_lbZoomState.scale);
    if (!els.root) return;
    if (typeof visible === 'boolean') els.root.hidden = !visible;
    if (els.range) els.range.value = String(scale);
    if (els.value) els.value.textContent = Math.round(scale * 100) + '%';
    if (els.zoomOut) els.zoomOut.disabled = scale <= LIGHTBOX_ZOOM_MIN + 0.01;
    if (els.reset) els.reset.disabled = scale <= LIGHTBOX_ZOOM_MIN + 0.01;
    if (els.zoomIn) els.zoomIn.disabled = scale >= LIGHTBOX_ZOOM_MAX - 0.01;
    if (!els.root.hidden) _positionLightboxActions();
  }

  function _setLightboxZoomControlsVisible(visible) {
    _syncLightboxZoomControls(!!visible);
  }

  function _clampLightboxPan(x, y, scale) {
    var stage = $('#lbStage');
    var rect = stage && stage.getBoundingClientRect ? stage.getBoundingClientRect() : null;
    if (!rect || scale <= 1) return { x: 0, y: 0 };
    var maxX = Math.max(0, rect.width * (scale - 1) / 2);
    var maxY = Math.max(0, rect.height * (scale - 1) / 2);
    return {
      x: Math.max(-maxX, Math.min(maxX, Number(x || 0))),
      y: Math.max(-maxY, Math.min(maxY, Number(y || 0))),
    };
  }

  function _applyLightboxImageZoom() {
    var stage = $('#lbStage');
    if (!stage) return;
    var scale = _clampLightboxZoomScale(_lbZoomState.scale);
    var isZoomed = scale > LIGHTBOX_ZOOM_MIN + 0.01;
    var isControlZoom = _lbZoomState.mode === 'control';
    stage.classList.toggle('lb-image-zoomed', isZoomed && !isControlZoom);
    stage.classList.toggle('lb-image-control-zoomed', isZoomed && isControlZoom);
    var pan = _clampLightboxPan(_lbZoomState.x, _lbZoomState.y, scale);
    _lbZoomState.scale = scale;
    _lbZoomState.x = pan.x;
    _lbZoomState.y = pan.y;
    stage.style.setProperty('--lb-image-zoom', String(scale));
    stage.style.setProperty('--lb-image-pan-x', pan.x.toFixed(2) + 'px');
    stage.style.setProperty('--lb-image-pan-y', pan.y.toFixed(2) + 'px');
    _syncLightboxZoomControls();
  }

  function _resetLightboxImageZoom() {
    _restoreLightboxZoomBaseSize();
    _lbZoomState.scale = 1;
    _lbZoomState.x = 0;
    _lbZoomState.y = 0;
    _lbZoomState.mode = '';
    _lbZoomState.pinch = null;
    _lbZoomState.pan = null;
    _lbZoomState.pointer = null;
    _applyLightboxImageZoom();
    _lbZoomState.baseWidth = 0;
    _lbZoomState.baseHeight = 0;
  }

  function setLBImageZoom(value, e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var stage = $('#lbStage');
    if (!stage || stage.classList.contains('is-video')) return false;
    var scale = _clampLightboxZoomScale(value);
    if (scale <= LIGHTBOX_ZOOM_MIN + 0.01) {
      _resetLightboxImageZoom();
      return false;
    }
    _lockLightboxZoomBaseSize();
    _lbZoomState.mode = 'control';
    _lbZoomState.scale = scale;
    _applyLightboxImageZoom();
    return false;
  }

  function adjustLBImageZoom(delta, e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var amount = Number(delta || 0);
    if (!Number.isFinite(amount) || !amount) amount = LIGHTBOX_ZOOM_STEP;
    return setLBImageZoom(_lbZoomState.scale + amount, e);
  }

  function resetLBImageZoom(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    _resetLightboxImageZoom();
    return false;
  }

  function _lockLightboxZoomBaseSize() {
    var img = $('#lbImg');
    var full = $('#lbFullImg');
    if (!img || !img.getBoundingClientRect) return;
    if (!_lbZoomState.baseWidth || !_lbZoomState.baseHeight) {
      var styledWidth = parseFloat(img.style.width || '');
      var styledHeight = parseFloat(img.style.height || '');
      if (styledWidth > 0 && styledHeight > 0) {
        _lbZoomState.baseWidth = styledWidth;
        _lbZoomState.baseHeight = styledHeight;
      } else {
        var rect = img.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        _lbZoomState.baseWidth = rect.width;
        _lbZoomState.baseHeight = rect.height;
      }
    }
    img.style.width = _lbZoomState.baseWidth + 'px';
    img.style.height = _lbZoomState.baseHeight + 'px';
    if (full) {
      full.style.width = _lbZoomState.baseWidth + 'px';
      full.style.height = _lbZoomState.baseHeight + 'px';
    }
  }

  function _restoreLightboxZoomBaseSize() {
    if (!_lbZoomState.baseWidth || !_lbZoomState.baseHeight) return;
    var img = $('#lbImg');
    var full = $('#lbFullImg');
    if (img) {
      img.style.width = _lbZoomState.baseWidth + 'px';
      img.style.height = _lbZoomState.baseHeight + 'px';
    }
    if (full) {
      full.style.width = _lbZoomState.baseWidth + 'px';
      full.style.height = _lbZoomState.baseHeight + 'px';
    }
  }

  function _touchDistance(a, b) {
    var dx = a.clientX - b.clientX;
    var dy = a.clientY - b.clientY;
    return Math.sqrt(dx * dx + dy * dy);
  }

  function _touchCenter(a, b) {
    return {
      x: (a.clientX + b.clientX) / 2,
      y: (a.clientY + b.clientY) / 2,
    };
  }

  function _lightboxTouchPoint(a, b) {
    var center = _touchCenter(a, b);
    var viewportWidth = window.innerWidth || document.documentElement.clientWidth || 0;
    var viewportHeight = window.innerHeight || document.documentElement.clientHeight || 0;
    return {
      x: center.x - viewportWidth / 2,
      y: center.y - viewportHeight / 2,
    };
  }

  function _isImageZoomTarget(target) {
    var stage = $('#lbStage');
    if (!stage || stage.classList.contains('is-video')) return false;
    if (!target || !target.closest) return false;
    return !!target.closest('#lbStage');
  }

  function _ensureLightboxImageZoomBound() {
    var stage = $('#lbStage');
    if (!stage || stage.dataset.imageZoomBound === '1') return;
    stage.dataset.imageZoomBound = '1';
    stage.addEventListener('touchstart', function(e) {
      if (!_isImageZoomTarget(e.target) || !e.touches) return;
      if (e.touches.length === 2) {
        _lockLightboxZoomBaseSize();
        _lbZoomState.mode = 'touch';
        var rect = stage.getBoundingClientRect();
        var startPoint = _lightboxTouchPoint(e.touches[0], e.touches[1]);
        var viewportWidth = window.innerWidth || document.documentElement.clientWidth || rect.width;
        var viewportHeight = window.innerHeight || document.documentElement.clientHeight || rect.height;
        var stageOffsetX = rect.left + rect.width / 2 - viewportWidth / 2;
        var stageOffsetY = rect.top + rect.height / 2 - viewportHeight / 2;
        _lbZoomState.pinch = {
          distance: Math.max(1, _touchDistance(e.touches[0], e.touches[1])),
          scale: _lbZoomState.scale,
          x: _lbZoomState.x + stageOffsetX,
          y: _lbZoomState.y + stageOffsetY,
          anchorX: startPoint.x,
          anchorY: startPoint.y,
        };
        _lbZoomState.pan = null;
        e.preventDefault();
        e.stopPropagation();
      } else if (e.touches.length === 1 && _lbZoomState.scale > 1.01) {
        _lbZoomState.pan = {
          x: _lbZoomState.x,
          y: _lbZoomState.y,
          touchX: e.touches[0].clientX,
          touchY: e.touches[0].clientY,
        };
        e.preventDefault();
        e.stopPropagation();
      }
    }, { passive: false });
    stage.addEventListener('touchmove', function(e) {
      if (!_isImageZoomTarget(e.target) || !e.touches) return;
      if (e.touches.length === 2 && _lbZoomState.pinch) {
        var pinch = _lbZoomState.pinch;
        var nextScale = _clampLightboxZoomScale(pinch.scale * (_touchDistance(e.touches[0], e.touches[1]) / pinch.distance));
        var ratio = nextScale / Math.max(1, pinch.scale);
        var currentPoint = _lightboxTouchPoint(e.touches[0], e.touches[1]);
        _lbZoomState.scale = nextScale;
        _lbZoomState.x = currentPoint.x - (pinch.anchorX - pinch.x) * ratio;
        _lbZoomState.y = currentPoint.y - (pinch.anchorY - pinch.y) * ratio;
        _applyLightboxImageZoom();
        e.preventDefault();
        e.stopPropagation();
      } else if (e.touches.length === 1 && _lbZoomState.pan && _lbZoomState.scale > 1.01) {
        _lbZoomState.x = _lbZoomState.pan.x + (e.touches[0].clientX - _lbZoomState.pan.touchX);
        _lbZoomState.y = _lbZoomState.pan.y + (e.touches[0].clientY - _lbZoomState.pan.touchY);
        _applyLightboxImageZoom();
        e.preventDefault();
        e.stopPropagation();
      }
    }, { passive: false });
    stage.addEventListener('touchend', function(e) {
      if (!_isImageZoomTarget(e.target)) return;
      if (_lbZoomState.scale <= 1.01) _resetLightboxImageZoom();
      _lbZoomState.pinch = null;
      _lbZoomState.pan = null;
      if (_lbZoomState.scale > 1.01) {
        e.preventDefault();
        e.stopPropagation();
      }
    }, { passive: false });
    stage.addEventListener('touchcancel', function() {
      _lbZoomState.pinch = null;
      _lbZoomState.pan = null;
      if (_lbZoomState.scale <= 1.01) _resetLightboxImageZoom();
    }, { passive: true });
    stage.addEventListener('pointerdown', function(e) {
      if (e.pointerType === 'touch') return;
      if (!_isImageZoomTarget(e.target) || _lbZoomState.scale <= LIGHTBOX_ZOOM_MIN + 0.01) return;
      _lbZoomState.pointer = {
        id: e.pointerId,
        x: _lbZoomState.x,
        y: _lbZoomState.y,
        startX: e.clientX,
        startY: e.clientY,
      };
      if (stage.setPointerCapture) {
        try { stage.setPointerCapture(e.pointerId); } catch (err) {}
      }
      e.preventDefault();
      e.stopPropagation();
    });
    stage.addEventListener('pointermove', function(e) {
      var pointer = _lbZoomState.pointer;
      if (!pointer || pointer.id !== e.pointerId) return;
      _lbZoomState.x = pointer.x + (e.clientX - pointer.startX);
      _lbZoomState.y = pointer.y + (e.clientY - pointer.startY);
      _applyLightboxImageZoom();
      e.preventDefault();
      e.stopPropagation();
    });
    function clearPointerPan(e) {
      var pointer = _lbZoomState.pointer;
      if (!pointer || (e && pointer.id !== e.pointerId)) return;
      if (stage.releasePointerCapture && e) {
        try { stage.releasePointerCapture(e.pointerId); } catch (err) {}
      }
      _lbZoomState.pointer = null;
    }
    stage.addEventListener('pointerup', clearPointerPan);
    stage.addEventListener('pointercancel', clearPointerPan);
  }

  function _videoEditorElements() {
    return {
      root: $('#lbVideoEditor'),
      timeline: $('#lbVideoTimeline'),
      time: $('#lbVideoTime'),
      ticks: $('#lbVideoTicks'),
      exportBtn: $('#lbVideoExportBtn'),
      exportMenu: $('#lbVideoExportMenu'),
    };
  }

  function _imageExportElements() {
    return {
      btn: $('#lbShareBtn'),
      menu: $('#lbImageExportMenu'),
      audioMenu: $('#lbAudioExportMenu'),
      shareHomeBtn: $('#lbImageShareHomeBtn'),
    };
  }

  function _inferVideoFps(item) {
    if (!item) return 24;
    var direct = Number(item.fps || item.frame_rate || item.frameRate || 0);
    if (Number.isFinite(direct) && direct > 0) return direct;
    var fields = item.field_values || item.fields || {};
    var preferred = [
      '320:300::value',
      'frame_rate',
      'fps',
      'rate',
    ];
    for (var i = 0; i < preferred.length; i += 1) {
      var exact = Number(fields[preferred[i]] || 0);
      if (Number.isFinite(exact) && exact > 0 && exact <= 240) return exact;
    }
    for (var key in fields) {
      if (!Object.prototype.hasOwnProperty.call(fields, key)) continue;
      var lower = String(key || '').toLowerCase();
      if (!(lower.indexOf('frame') >= 0 || lower.indexOf('fps') >= 0)) continue;
      var value = Number(fields[key] || 0);
      if (Number.isFinite(value) && value > 0 && value <= 240) return value;
    }
    return 24;
  }

  function _formatVideoTime(sec) {
    var value = Number(sec || 0);
    if (!Number.isFinite(value)) value = 0;
    return value.toFixed(2) + 's';
  }

  function _formatVideoTimeFrame(sec, fps) {
    var value = Number(sec || 0);
    var rate = Number(fps || 24);
    if (!Number.isFinite(value)) value = 0;
    if (!Number.isFinite(rate) || rate <= 0) rate = 24;
    return value.toFixed(2) + 's / f' + String(Math.round(value * rate)).padStart(3, '0');
  }

  function _formatVideoTickLabel(sec, fps) {
    var value = Number(sec || 0);
    var rate = Number(fps || 24);
    if (!Number.isFinite(value)) value = 0;
    if (!Number.isFinite(rate) || rate <= 0) rate = 24;
    return '<span class="lb-video-tick-time">' + escH(value.toFixed(2) + 's') + '</span>' +
      '<span class="lb-video-tick-frame">' + escH('f' + String(Math.round(value * rate)).padStart(3, '0')) + '</span>';
  }

  function _hideLightboxVideoEditor() {
    _lbVideoEditorActive = false;
    var els = _videoEditorElements();
    if (els.root) els.root.hidden = true;
    if (els.exportMenu) els.exportMenu.hidden = true;
    if (els.exportBtn) els.exportBtn.setAttribute('aria-expanded', 'false');
    var overlay = $('#lightbox');
    if (overlay) overlay.classList.remove('lb-has-video-editor', 'lb-video-editing');
  }

  function _hideLBImageExportMenu() {
    var els = _imageExportElements();
    if (els.menu) els.menu.hidden = true;
    if (els.audioMenu) els.audioMenu.hidden = true;
    if (els.btn) els.btn.setAttribute('aria-expanded', 'false');
  }

  function _hideLBVideoExportMenu() {
    var els = _videoEditorElements();
    if (els.exportMenu) els.exportMenu.hidden = true;
    if (els.exportBtn) els.exportBtn.setAttribute('aria-expanded', 'false');
  }

  function _currentLightboxPromptText() {
    var info = $('#lbInfo');
    var text = String(info && info.textContent || '').trim();
    return text === '—' ? '' : text;
  }

  function _copyTextToClipboard(text) {
    text = String(text || '');
    function fallbackCopy() {
      return new Promise(function(resolve, reject) {
      var area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', 'readonly');
      area.style.position = 'fixed';
      area.style.left = '-9999px';
      area.style.top = '0';
      document.body.appendChild(area);
      area.select();
      try {
        if (!document.execCommand('copy')) throw new Error('copy failed');
        resolve();
      } catch (err) {
        reject(err);
      } finally {
        area.remove();
      }
    });
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function() {
        return fallbackCopy();
      });
    }
    return fallbackCopy();
  }

  function _lightboxCopyUrl(item) {
    var mediaUrl = _lightboxMediaUrl(item);
    if (!mediaUrl) return '';
    try {
      return new URL(mediaUrl, window.location.href).href;
    } catch (err) {
      return mediaUrl;
    }
  }

  function copyLBPrompt(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var text = _currentLightboxPromptText();
    if (!text) {
      if (window.CW && CW.toast) CW.toast('当前图片没有可复制的提示词', 'info');
      return false;
    }
    _copyTextToClipboard(text).then(function() {
      if (window.CW && CW.toast) CW.toast('提示词已复制', 'done');
    }).catch(function() {
      if (window.CW && CW.toast) CW.toast('提示词复制失败', 'error');
    });
    return false;
  }

  async function openLBH3PromptInfo(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var item = _lbCurrentItem;
    if (!item || !_isMinimaxH3HistoryItem(item)) return false;
    var metaEl = $('#h3PromptInfoMeta');
    var copyBtn = $('#h3PromptInfoCopyBtn');
    var modal = $('#h3PromptInfoModal');
    var initialText = _h3FinalPromptText(item);
    _renderH3PromptInfo(item, initialText || '正在读取该任务的最终采样提示词...');
    if (metaEl) metaEl.textContent = 'MiniMax-H3 采样节点实际收到的字符串';
    if (copyBtn) {
      copyBtn.disabled = !initialText;
      copyBtn.classList.toggle('is-disabled', !initialText);
    }
    if (window.CW && CW.setModalOpen) CW.setModalOpen(modal, true);
    else if (modal) modal.classList.add('open');

    var detail = item;
    var detailError = false;
    if (item.id && (item.__compact || !item.field_values)) {
      try {
        detail = await getHistoryDetail(item);
      } catch (err) {
        detail = item;
        detailError = true;
      }
    }
    // A compact/live task can already carry the final prompt while its detail
    // request is stale, unavailable, or produced an older-shaped record.
    // Never replace a known prompt with an empty detail response.
    var text = _h3FinalPromptText(detail) || initialText;
    var displayText = text
      || (detailError
        ? '读取该任务详情失败，请刷新页面后重试。'
        : '该任务没有记录最终采样提示词。\n\n可能原因：这是功能上线前的旧任务，或该次 ComfyUI 执行没有返回捕获节点的文本输出。');
    _renderH3PromptInfo(detail, displayText);
    if (metaEl) {
      var workflow = String(detail && (detail.workflow_name || detail.workflow) || '').trim();
      metaEl.textContent = workflow
        ? '工作流：' + workflow + ' · MiniMax-H3 采样节点实际收到的字符串'
        : 'MiniMax-H3 采样节点实际收到的字符串';
    }
    if (copyBtn) {
      copyBtn.disabled = !text;
      copyBtn.classList.toggle('is-disabled', !text);
    }
    return false;
  }

  function closeLBH3PromptInfo() {
    var modal = $('#h3PromptInfoModal');
    if (window.CW && CW.setModalOpen) CW.setModalOpen(modal, false);
    else if (modal) modal.classList.remove('open');
  }

  function copyLBH3Prompt(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var textEl = $('#h3PromptInfoText');
    var text = String(_lbH3PromptCopyText || (textEl && textEl.textContent) || '').trim();
    if (!text || text.indexOf('该任务没有记录最终采样提示词。') === 0) return false;
    _copyTextToClipboard(text).then(function() {
      if (window.CW && CW.toast) CW.toast('最终采样提示词已复制', 'done');
    }).catch(function() {
      if (window.CW && CW.toast) CW.toast('提示词复制失败', 'error');
    });
    return false;
  }

  function copyLBMediaUrl(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    _hideLBImageExportMenu();
    if (!_lbCurrentItem || !_lbCurrentItem.filename) return false;
    var mediaType = _mediaType(_lbCurrentItem, _lbCurrentItem.filename);
    var mediaLabel = mediaType === 'video' ? '视频' : (mediaType === 'audio' ? '音频' : '图片');
    var mediaUrl = _lightboxCopyUrl(_lbCurrentItem);
    if (!mediaUrl) return false;
    _copyTextToClipboard(mediaUrl).then(function() {
      if (window.CW && CW.toast) CW.toast(mediaLabel + ' URL 已复制', 'done');
    }).catch(function() {
      if (window.CW && CW.toast) CW.toast(mediaLabel + ' URL 复制失败', 'error');
    });
    return false;
  }

  function copyLBAudioLink(e) {
    return copyLBMediaUrl(e);
  }

  function toggleLBImageExportMenu(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var els = _imageExportElements();
    if (!els.menu || !els.btn) return;
    if (!_canExportLightboxItem(_lbCurrentItem)) return;
    var menu = _isAudioItem(_lbCurrentItem) ? els.audioMenu : els.menu;
    if (!menu) return;
    var nextOpen = !!els.menu.hidden;
    if (_isAudioItem(_lbCurrentItem)) nextOpen = !!els.audioMenu.hidden;
    _hideLBVideoExportMenu();
    menu.hidden = !nextOpen;
    els.btn.setAttribute('aria-expanded', nextOpen ? 'true' : 'false');
  }

  function toggleLBVideoExportMenu(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var els = _videoEditorElements();
    if (!els.exportMenu || !els.exportBtn) return;
    var nextOpen = !!els.exportMenu.hidden;
    _hideLBImageExportMenu();
    els.exportMenu.hidden = !nextOpen;
    els.exportBtn.setAttribute('aria-expanded', nextOpen ? 'true' : 'false');
  }

  function _renderLightboxVideoTicks(duration, fps) {
    var els = _videoEditorElements();
    if (!els.ticks) return;
    var total = Number(duration || 0);
    if (!Number.isFinite(total) || total <= 0) {
      els.ticks.innerHTML = '';
      return;
    }
    var trackWidth = Number(els.ticks.clientWidth || 0);
    var widthCap = trackWidth > 0
      ? (trackWidth < 520 ? 3 : (trackWidth < 760 ? 4 : (trackWidth < 1040 ? 5 : 6)))
      : 5;
    var count = Math.min(widthCap, Math.max(3, Math.floor(total) + 1));
    var labels = [];
    for (var i = 0; i < count; i += 1) {
      var t = count === 1 ? 0 : (total * i / (count - 1));
      var pct = count === 1 ? 0 : (100 * i / (count - 1));
      labels.push('<span class="lb-video-tick" data-video-tick-left="' + pct.toFixed(4) + '">' + _formatVideoTickLabel(t, fps) + '</span>');
    }
    els.ticks.innerHTML = labels.join('');
    els.ticks.querySelectorAll('[data-video-tick-left]').forEach(function(tick) {
      tick.style.left = tick.getAttribute('data-video-tick-left') + '%';
    });
  }

  function _lastLightboxVideoFrameTime(duration, fps) {
    var total = Number(duration || 0);
    if (!Number.isFinite(total) || total <= 0) return 0;
    var rate = Math.max(1, Number(fps || 24) || 24);
    var margin = Math.max(1 / rate, 0.04);
    margin = Math.min(margin, total / 2);
    return Math.max(0, total - margin);
  }

  function _syncLightboxVideoTimeline() {
    var video = $('#lbVideo');
    var els = _videoEditorElements();
    if (!video || !els.root || !els.timeline) return;
    var duration = Number(video.duration || 0);
    var current = Number(video.currentTime || 0);
    var fps = _inferVideoFps(_lbCurrentItem);
    if (Number.isFinite(duration) && duration > 0) {
      els.timeline.max = String(_lastLightboxVideoFrameTime(duration, fps));
      els.timeline.step = String(1 / Math.max(1, fps));
      els.timeline.dataset.fps = String(fps);
      _renderLightboxVideoTicks(duration, fps);
    }
    if (Number.isFinite(current)) {
      var safeCurrent = Math.max(0, Math.min(current, Number(els.timeline.max || duration || current || 0)));
      els.timeline.value = String(safeCurrent);
      if (els.time) els.time.textContent = _formatVideoTimeFrame(safeCurrent, fps);
    }
  }

  function _ensureLightboxVideoEditorBound() {
    var els = _videoEditorElements();
    if (!els.root || !els.timeline || els.root.dataset.bound === '1') return;
    els.root.dataset.bound = '1';
    [
      'click',
      'dblclick',
      'mousedown',
      'mouseup',
      'mousemove',
      'pointerdown',
      'pointermove',
      'pointerup',
      'touchstart',
      'touchmove',
      'touchend',
      'wheel',
    ].forEach(function(eventName) {
      els.root.addEventListener(eventName, function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
      }, { passive: true });
    });
    els.timeline.addEventListener('input', function() {
      var video = $('#lbVideo');
      if (!video) return;
      var value = Number(els.timeline.value || 0);
      if (!Number.isFinite(value)) value = 0;
      var maxTime = Number(els.timeline.max || 0);
      if (Number.isFinite(maxTime) && maxTime > 0) value = Math.min(value, maxTime);
      els.timeline.value = String(Math.max(0, value));
      _lbVideoEditorActive = true;
      try { video.pause(); } catch (e) {}
      try { video.currentTime = value; } catch (e) {}
      window.setTimeout(function() {
        try { video.pause(); } catch (e) {}
      }, 80);
      if (els.time) els.time.textContent = _formatVideoTimeFrame(value, Number(els.timeline.dataset.fps || 24));
    });
    els.timeline.addEventListener('change', function() {
      var video = $('#lbVideo');
      if (!video) return;
      try { video.pause(); } catch (e) {}
    });
  }

  function _prepareLightboxVideoEditor(item) {
    var video = $('#lbVideo');
    var els = _videoEditorElements();
    if (!video || !els.root || !els.timeline || !item || !item.id) {
      _hideLightboxVideoEditor();
      return;
    }
    _ensureLightboxVideoEditorBound();
    var duration = Number(video.duration || 0);
    var fps = _inferVideoFps(item);
    els.timeline.min = '0';
    els.timeline.max = Number.isFinite(duration) && duration > 0 ? String(_lastLightboxVideoFrameTime(duration, fps)) : '0';
    els.timeline.step = String(1 / Math.max(1, fps));
    els.timeline.dataset.fps = String(fps);
    _renderLightboxVideoTicks(duration, fps);
    _syncLightboxVideoTimeline();
  }

  function enableLBVideoEditor(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (!_lbCurrentItem || !_isVideoItem(_lbCurrentItem)) return;
    var video = $('#lbVideo');
    var els = _videoEditorElements();
    if (!video || !els.root) return;
    _lbVideoEditorActive = true;
    _prepareLightboxVideoEditor(_lbCurrentItem);
    els.root.hidden = false;
    var overlay = $('#lightbox');
    if (overlay) overlay.classList.add('lb-has-video-editor', 'lb-video-editing');
    video.controls = false;
    try { video.pause(); } catch (err) {}
    _syncLightboxVideoTimeline();
  }

  function _currentLightboxVideoTime() {
    var video = $('#lbVideo');
    var slider = $('#lbVideoTimeline');
    var value = video && Number.isFinite(Number(video.currentTime)) ? Number(video.currentTime) : Number(slider && slider.value || 0);
    if (!Number.isFinite(value)) value = 0;
    var fps = _inferVideoFps(_lbCurrentItem);
    var duration = Number(video && video.duration || 0);
    var maxTime = Number.isFinite(duration) && duration > 0
      ? _lastLightboxVideoFrameTime(duration, fps)
      : Number(slider && slider.max || 0);
    return Math.max(0, maxTime > 0 ? Math.min(value, maxTime) : value);
  }

  async function _requestLightboxVideoFrame(opts) {
    opts = opts || {};
    if (!_lbCurrentItem || !_lbCurrentItem.id || !_isVideoItem(_lbCurrentItem)) {
      throw new Error('当前视频暂不支持帧操作');
    }
    var headers = { 'Content-Type': 'application/json' };
    if (window.CW && CW.auth && typeof CW.auth.getAuthHeaders === 'function') {
      headers = Object.assign(headers, CW.auth.getAuthHeaders());
    }
    var resp = await fetch(API + '/api/history/' + encodeURIComponent(_lbCurrentItem.id) + '/video-frame', {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({
        time: _currentLightboxVideoTime(),
        set_cover: !!opts.setCover,
        import_input: !!opts.importInput,
      }),
    });
    var data = await resp.json().catch(function() { return {}; });
    if (!resp.ok || !data || !data.ok) {
      throw new Error((data && data.detail) || '视频帧处理失败');
    }
    return data;
  }

  function _syncHistoryItemFrameThumb(itemId, thumb, protection) {
    if (!itemId || !thumb) return;
    protection = protection || {};
    [historyItems, _filteredHistory].forEach(function(list) {
      (list || []).forEach(function(item) {
        if (item && String(item.id || '') === String(itemId)) {
          item.thumb = thumb;
          if (protection.protection_status) {
            item.protection_status = protection.protection_status;
            item.protection_score = protection.protection_score || 0;
            item.protection_reason = protection.protection_reason || '';
            item.protection_source = protection.protection_source || '';
            item.protection_checked_at = protection.protection_checked_at || '';
          }
        }
      });
    });
    if (_lbCurrentItem && String(_lbCurrentItem.id || '') === String(itemId)) {
      _lbCurrentItem.thumb = thumb;
      if (protection.protection_status) {
        _lbCurrentItem.protection_status = protection.protection_status;
        _lbCurrentItem.protection_score = protection.protection_score || 0;
        _lbCurrentItem.protection_reason = protection.protection_reason || '';
        _lbCurrentItem.protection_source = protection.protection_source || '';
        _lbCurrentItem.protection_checked_at = protection.protection_checked_at || '';
      }
    }
    _lastGalleryHash = '';
    renderGallery();
  }

  async function setLBVideoCover(e) {
    if (e && e.preventDefault) e.preventDefault();
    _hideLBVideoExportMenu();
    var btn = e && e.currentTarget ? e.currentTarget : $('#lbVideoCoverBtn');
    if (btn) btn.disabled = true;
    try {
      var data = await _requestLightboxVideoFrame({ setCover: true });
      var thumb = data.thumb || data.frame || '';
      _syncHistoryItemFrameThumb(_lbCurrentItem && _lbCurrentItem.id, thumb, data);
      var video = $('#lbVideo');
      if (video && thumb) video.poster = _thumbImageUrl(thumb);
      if (window.CW && CW.toast) CW.toast('已设为卡片封面', 'done');
    } catch (err) {
      if (window.CW && CW.toast) CW.toast(err && err.message ? err.message : '设置封面失败', 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function _workflowTypeForName(name) {
    var meta = (A._wfMeta || {})[name] || {};
    var tag = window.CW && CW.wfTag ? CW.wfTag(name, meta.tags || []) : null;
    return tag && tag.text ? tag.text : ((meta.tags || [])[0] || '');
  }

  function _workflowMatchesImportType(name, typeText) {
    var text = _workflowTypeForName(name);
    var meta = (A._wfMeta || {})[name] || {};
    var tags = meta.tags || [];
    if (text === typeText || tags.indexOf(typeText) >= 0) return true;
    if (typeText === '视频制作') {
      return text === '图生视频' || tags.indexOf('图生视频') >= 0 || /(^i2v|[-_]i2v)/i.test(name || '');
    }
    if (typeText === '图生视频') {
      return text === '视频制作' || tags.indexOf('视频制作') >= 0 || /(^i2v|[-_]i2v)/i.test(name || '');
    }
    return false;
  }

  function _findWorkflowByType(typeText) {
    var cards = Array.prototype.slice.call(document.querySelectorAll('.wf-card[data-name]'));
    var names = cards.map(function(card) { return card.dataset.name || ''; }).filter(Boolean);
    if (!names.length) names = Object.keys(A._wfMeta || {});
    var exact = names.find(function(name) { return _workflowMatchesImportType(name, typeText); });
    if (exact) return exact;
    if (typeText === '放大') {
      return names.find(function(name) {
        var text = _workflowTypeForName(name);
        var meta = (A._wfMeta || {})[name] || {};
        return text === '放大' || /upscale|seedvr/i.test(name) || (meta.tags || []).indexOf('放大') >= 0;
      }) || '';
    }
    return '';
  }

  function _setImportedReferenceImage(filename) {
    filename = String(filename || '').trim();
    if (window.CW && typeof CW.setImportedReferenceImage === 'function') {
      return !!CW.setImportedReferenceImage(filename);
    }
    var vInput = document.querySelector('#refImageValue');
    var preview = document.querySelector('#refImagePreview');
    var ph = document.querySelector('#refImagePlaceholder');
    if (!filename || !vInput) return false;
    if (vInput) vInput.value = filename;
    vInput.dispatchEvent(new Event('input', { bubbles: true }));
    if (preview) {
      preview.src = API + '/api/input-image/' + encodeURIComponent(filename);
      preview.style.display = '';
      preview.classList.remove('hidden');
    }
    if (ph) ph.style.display = 'none';
    if (window.CW && typeof CW.syncQwenAngleReferencePreview === 'function') {
      CW.syncQwenAngleReferencePreview();
    }
    return true;
  }

  function _lightboxImageImportName(filename) {
    var parts = String(filename || '').split('/').filter(Boolean);
    var name = parts.length ? parts[parts.length - 1] : 'lightbox-image.png';
    return name || 'lightbox-image.png';
  }

  async function _requestLightboxImageInput() {
    if (!_lbCurrentItem || !_lbCurrentItem.filename || _isVideoItem(_lbCurrentItem)) {
      throw new Error('当前图片暂不支持导出');
    }
    return _requestLightboxAsset('image');
  }

  async function _requestLightboxAsset(expectedType) {
    if (!_lbCurrentItem || !_lbCurrentItem.filename) {
      throw new Error('当前素材暂不支持导出');
    }
    var mediaType = _mediaType(_lbCurrentItem, _lbCurrentItem.filename);
    if (expectedType && mediaType !== expectedType) {
      throw new Error('当前素材类型不支持此操作');
    }
    var mediaResp = await fetch(_lightboxMediaUrl(_lbCurrentItem), { credentials: 'same-origin' });
    if (!mediaResp.ok) throw new Error('素材读取失败');
    var blob = await mediaResp.blob();
    if (!blob || !blob.size) throw new Error('素材内容为空');
    var fd = new FormData();
    fd.append('file', blob, _lightboxImageImportName(_lbCurrentItem.filename));
    var uploadUrl = API + '/api/upload-' + mediaType;
    var uploadResp = (window.CW && window.CW.auth && typeof window.CW.auth.apiFetch === 'function')
      ? await window.CW.auth.apiFetch(uploadUrl, { method: 'POST', body: fd })
      : await fetch(uploadUrl, { method: 'POST', body: fd });
    var data = await uploadResp.json().catch(function() { return {}; });
    if (!uploadResp.ok || !data || !data.ok || !data.filename || !data.asset_id) {
      throw new Error((data && data.detail) || '素材导入失败');
    }
    return data;
  }

  async function saveLBMediaToAssetLibrary(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var btn = e && e.currentTarget ? e.currentTarget : null;
    _hideLBImageExportMenu();
    _hideLBVideoExportMenu();
    if (btn) btn.disabled = true;
    try {
      var data = await _requestLightboxAsset();
      var message = data.deduplicated ? '素材库中已有该素材，已复用' : '已导出到素材库';
      if (window.CW && CW.toast) CW.toast(message, 'done');
    } catch (err) {
      if (window.CW && CW.toast) CW.toast(err && err.message ? err.message : '导出到素材库失败', 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
    return false;
  }

  async function importLBImage(typeText, e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    var btn = e && e.currentTarget ? e.currentTarget : null;
    _hideLBImageExportMenu();
    if (btn) btn.disabled = true;
    try {
      if (window.CW && typeof CW.loadWorkflows === 'function') await CW.loadWorkflows();
      var target = _findWorkflowByType(typeText);
      if (!target) throw new Error('没有找到可导入的' + typeText + '工作流');
      var data = await _requestLightboxImageInput();
      if (window.CW && typeof CW.selectWF === 'function') await CW.selectWF(target);
      if (!_setImportedReferenceImage(data.filename)) throw new Error('参考图导入失败，请重新选择图生图工作流');
      if (window.CW && CW.toast) CW.toast('已导入到 ' + typeText + ' 工作流', 'done');
      closeLB();
      var left = document.querySelector('.col-left');
      if (left && left.scrollTo) left.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err) {
      if (window.CW && CW.toast) CW.toast(err && err.message ? err.message : '导入失败', 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function importLBVideoFrame(typeText, e) {
    if (e && e.preventDefault) e.preventDefault();
    var btn = e && e.currentTarget ? e.currentTarget : null;
    _hideLBVideoExportMenu();
    if (btn) btn.disabled = true;
    try {
      if (window.CW && typeof CW.loadWorkflows === 'function') await CW.loadWorkflows();
      var target = _findWorkflowByType(typeText);
      if (!target) throw new Error('没有找到可导入的' + typeText + '工作流');
      var data = await _requestLightboxVideoFrame({ importInput: true });
      if (!data.input_filename) throw new Error('视频帧导入失败');
      if (window.CW && typeof CW.selectWF === 'function') await CW.selectWF(target);
      if (!_setImportedReferenceImage(data.input_filename)) throw new Error('参考图导入失败，请重新选择图生图工作流');
      if (window.CW && CW.toast) CW.toast('已导入到 ' + typeText + ' 工作流', 'done');
      closeLB();
      var left = document.querySelector('.col-left');
      if (left && left.scrollTo) left.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err) {
      if (window.CW && CW.toast) CW.toast(err && err.message ? err.message : '导入失败', 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function _syncLightboxVideoPlayingState() {
    var video = $('#lbVideo');
    var stage = $('#lbStage');
    if (!video || !stage) return;
    stage.classList.toggle('lb-video-playing', !!(!video.paused && !video.ended));
  }

  function _lockLightboxVideoSize(video) {
    if (!video) return null;
    var width = Number(video.videoWidth || 0);
    var height = Number(video.videoHeight || 0);
    if (!width || !height) return null;
    return _lockLightboxDisplaySize({ width: width, height: height });
  }

  function _lockLightboxDisplaySize(size) {
    var lbImg = $('#lbImg');
    var fullImg = $('#lbFullImg');
    var video = $('#lbVideo');
    var stage = $('#lbStage');
    var rect = _finalLightboxImageRectForAspect(size);
    if (!lbImg || !rect) return null;
    lbImg.style.width = rect.width + 'px';
    lbImg.style.height = rect.height + 'px';
    if (fullImg) {
      fullImg.style.width = rect.width + 'px';
      fullImg.style.height = rect.height + 'px';
    }
    if (video) {
      video.style.width = rect.width + 'px';
      video.style.height = rect.height + 'px';
    }
    if (stage) {
      stage.style.width = rect.width + 'px';
      stage.style.height = rect.height + 'px';
    }
    return rect;
  }

  function _clearLightboxDisplaySize() {
    var lbImg = $('#lbImg');
    var fullImg = $('#lbFullImg');
    var video = $('#lbVideo');
    var stage = $('#lbStage');
    if (lbImg) {
      lbImg.style.width = '';
      lbImg.style.height = '';
    }
    if (fullImg) {
      fullImg.style.width = '';
      fullImg.style.height = '';
    }
    if (video) {
      video.style.width = '';
      video.style.height = '';
    }
    if (stage) {
      stage.style.width = '';
      stage.style.height = '';
    }
  }

  function _resetLightboxFullLayer() {
    var fullImg = $('#lbFullImg');
    if (!fullImg) return;
    fullImg.classList.remove('lb-full-visible');
    fullImg.removeAttribute('src');
    fullImg.style.width = '';
    fullImg.style.height = '';
  }

  function _fadeInLightboxFullImage(fullSrc, token, size, onVisible) {
    var lbImg = $('#lbImg');
    var fullImg = $('#lbFullImg');
    if (!fullImg) {
      if (lbImg && fullSrc) {
        lbImg.src = fullSrc;
        lbImg.classList.remove('lb-preview');
        lbImg.classList.add('lb-ready');
      }
      if (typeof onVisible === 'function') onVisible();
      return;
    }
    if (size && size.width && size.height) _lockLightboxDisplaySize(size);
    fullImg.classList.remove('lb-full-visible');
    fullImg.src = fullSrc;
    requestAnimationFrame(function() {
      requestAnimationFrame(function() {
        if (token !== _lbLoadToken) return;
        fullImg.classList.add('lb-full-visible');
        if (typeof onVisible === 'function') onVisible();
        setTimeout(function() {
          if (token !== _lbLoadToken || !lbImg) return;
          lbImg.src = '';
          lbImg.classList.remove('lb-visible', 'lb-preview', 'lb-ready');
        }, 280);
      });
    });
  }

  function _primeLightboxImage(fullSrc, previewSrc, revealWhenReady, loadFullNow, expectedSize) {
    revealWhenReady = revealWhenReady !== false;
    loadFullNow = loadFullNow !== false;
    var lbImg = $('#lbImg');
    var stage = $('#lbStage');
    if (!lbImg || !stage) return Promise.resolve(null);
    _lbLoadToken += 1;
    var token = _lbLoadToken;
    stage.classList.remove('is-live');
    _resetLightboxFullLayer();
    lbImg.classList.remove('lb-ready');
    lbImg.classList.add('lb-visible', 'lb-preview');
    if (expectedSize) _lockLightboxDisplaySize(expectedSize);
    lbImg.src = previewSrc || fullSrc;
    return new Promise(function(resolve) {
      if (!loadFullNow) {
        requestAnimationFrame(function () {
          if (token !== _lbLoadToken) return resolve(null);
          if (revealWhenReady) stage.classList.add('is-live');
          resolve({
            width: lbImg.naturalWidth || 0,
            height: lbImg.naturalHeight || 0,
          });
        });
        return;
      }
      if (_isLightboxCompareGeneratedSource(fullSrc)) {
        _loadLightboxCompareResource(fullSrc).then(function(resource) {
          if (token !== _lbLoadToken) return resolve(null);
          var size = {
            width: resource.width || 0,
            height: resource.height || 0,
          };
          _fadeInLightboxFullImage(resource.src, token, size, function() {
            if (revealWhenReady) stage.classList.add('is-live');
            resolve(size);
          });
        }).catch(function() {
          if (token !== _lbLoadToken) return resolve(null);
          if (revealWhenReady) stage.classList.add('is-live');
          resolve(null);
        });
        return;
      }
      if (!fullSrc || fullSrc === previewSrc) {
        var settlePreviewImage = function () {
          if (token !== _lbLoadToken) return resolve(null);
          if (revealWhenReady) stage.classList.add('is-live');
          _fadeInLightboxFullImage(fullSrc || previewSrc, token, {
            width: lbImg.naturalWidth || 0,
            height: lbImg.naturalHeight || 0,
          });
          resolve({
            width: lbImg.naturalWidth || 0,
            height: lbImg.naturalHeight || 0,
          });
        };
        if (lbImg.complete && lbImg.naturalWidth) {
          requestAnimationFrame(settlePreviewImage);
        } else {
          lbImg.addEventListener('load', settlePreviewImage, { once: true });
          lbImg.addEventListener('error', function () {
            if (token !== _lbLoadToken) return resolve(null);
            if (revealWhenReady) stage.classList.add('is-live');
            resolve(null);
          }, { once: true });
        }
        return;
      }
      var loader = new Image();
      loader.onload = function () {
        if (token !== _lbLoadToken) return resolve(null);
        var size = {
          width: loader.naturalWidth || loader.width || 0,
          height: loader.naturalHeight || loader.height || 0,
        };
        _fadeInLightboxFullImage(fullSrc, token, size, function () {
          if (revealWhenReady) stage.classList.add('is-live');
          resolve(size);
        });
      };
      loader.onerror = function () {
        if (token !== _lbLoadToken) return resolve(null);
        if (revealWhenReady) stage.classList.add('is-live');
        resolve(null);
      };
      loader.src = fullSrc;
    });
  }

  function _loadLightboxFullImage(fullSrc, previewSrc) {
    var lbImg = $('#lbImg');
    var stage = $('#lbStage');
    if (!lbImg || !stage || !fullSrc || fullSrc === previewSrc) {
      if (lbImg) {
        _fadeInLightboxFullImage(fullSrc || previewSrc, _lbLoadToken, {
          width: lbImg.naturalWidth || 0,
          height: lbImg.naturalHeight || 0,
        });
      }
      return Promise.resolve(null);
    }
    var token = _lbLoadToken;
    if (_isLightboxCompareGeneratedSource(fullSrc)) {
      return _loadLightboxCompareResource(fullSrc).then(function(resource) {
        if (token !== _lbLoadToken) return null;
        var size = {
          width: resource.width || 0,
          height: resource.height || 0,
        };
        _fadeInLightboxFullImage(resource.src, token, size);
        return size;
      }).catch(function() {
        return null;
      });
    }
    return new Promise(function(resolve) {
      var loader = new Image();
      loader.onload = function() {
        if (token !== _lbLoadToken) return resolve(null);
        var size = {
          width: loader.naturalWidth || loader.width || 0,
          height: loader.naturalHeight || loader.height || 0,
        };
        _fadeInLightboxFullImage(fullSrc, token, size, function() {
          resolve(size);
        });
      };
      loader.onerror = function() { resolve(null); };
      loader.src = fullSrc;
    });
  }

  function _lightboxViewportMaxSize() {
    // Match the lightbox's real 16px padding on both sides. A narrower mobile
    // gutter makes the calculated flight target 12px wider than the flex
    // container can render, leaving the animation visibly offset at the end.
    var gutter = 32;
    return {
      width: Math.max(1, window.innerWidth - gutter),
      height: Math.max(1, window.innerHeight - gutter),
    };
  }

  function _finalLightboxImageRect(size) {
    var w = Number(size && size.width || 0);
    var h = Number(size && size.height || 0);
    if (!w || !h) return null;
    var viewport = _lightboxViewportMaxSize();
    var maxW = viewport.width;
    var maxH = viewport.height;
    var scale = Math.min(1, maxW / w, maxH / h);
    var finalW = w * scale;
    var finalH = h * scale;
    return {
      left: (window.innerWidth - finalW) / 2,
      top: (window.innerHeight - finalH) / 2,
      width: finalW,
      height: finalH,
      right: (window.innerWidth + finalW) / 2,
      bottom: (window.innerHeight + finalH) / 2,
    };
  }

  function _finalLightboxImageRectForAspect(size) {
    var w = Number(size && size.width || 0);
    var h = Number(size && size.height || 0);
    if (!w || !h) return null;
    var viewport = _lightboxViewportMaxSize();
    var maxW = viewport.width;
    var maxH = viewport.height;
    var scale = Math.min(maxW / w, maxH / h);
    var finalW = w * scale;
    var finalH = h * scale;
    return {
      left: (window.innerWidth - finalW) / 2,
      top: (window.innerHeight - finalH) / 2,
      width: finalW,
      height: finalH,
      right: (window.innerWidth + finalW) / 2,
      bottom: (window.innerHeight + finalH) / 2,
    };
  }

  function _sourceImageSize(sourceEl) {
    var img = sourceEl && sourceEl.querySelector ? (sourceEl.querySelector('img') || sourceEl) : sourceEl;
    if (!img) return null;
    var width = Number(img.naturalWidth || img.width || 0);
    var height = Number(img.naturalHeight || img.height || 0);
    if (!width || !height) return null;
    return { width: width, height: height };
  }

  function _revealLightboxStage() {
    var overlay = $('#lightbox');
    var stage = $('#lbStage');
    if (stage) {
      stage.classList.add('is-live');
      stage.style.borderRadius = '';
    }
    _positionLightboxActions();
    if (overlay) overlay.classList.remove('lb-has-flight');
    document.querySelectorAll('.lb-flight').forEach(function(el) { el.remove(); });
  }

  function _positionLightboxActions() {
    var overlay = $('#lightbox');
    if (!overlay) return;
    overlay.style.removeProperty('--lb-action-right');
    overlay.style.removeProperty('--lb-action-bottom');
    var stage = $('#lbStage');
    var controls = $('#lbZoomControls');
    if (!stage || !controls || controls.hidden || !stage.getBoundingClientRect) {
      if (controls) {
        controls.style.left = '';
        controls.style.top = '';
        controls.style.width = '';
      }
      return;
    }
    var rect = stage.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    var controlHeight = controls.offsetHeight || 44;
    var top = rect.bottom + 12;
    var maxTop = window.innerHeight - controlHeight - 16;
    var info = $('#lbInfo');
    var infoRect = info && info.getBoundingClientRect ? info.getBoundingClientRect() : null;
    if (infoRect && infoRect.height && String(info.textContent || '').trim()) {
      maxTop = Math.min(maxTop, infoRect.top - controlHeight - 12);
    }
    if (top > maxTop) top = Math.max(16, maxTop);
    var width = Math.min(Math.max(rect.width, 300), window.innerWidth - 160, 460);
    controls.style.left = (rect.left + rect.width / 2) + 'px';
    controls.style.top = top + 'px';
    controls.style.width = Math.max(260, width) + 'px';
  }

  window.addEventListener('resize', function() {
    var overlay = $('#lightbox');
    if (!overlay || !overlay.classList.contains('open')) return;
    var stage = $('#lbStage');
    var img = $('#lbImg');
    var fullImg = $('#lbFullImg');
    var size = {
      width: Number((fullImg && fullImg.naturalWidth) || (img && img.naturalWidth) || (_lbCurrentItem && _lbCurrentItem.width) || 0),
      height: Number((fullImg && fullImg.naturalHeight) || (img && img.naturalHeight) || (_lbCurrentItem && _lbCurrentItem.height) || 0),
    };
    if (stage && !stage.classList.contains('is-video') && !stage.classList.contains('is-audio') && _lbZoomState.scale <= 1.01 && size.width && size.height) {
      _lockLightboxDisplaySize(size);
    }
    _applyLightboxImageZoom();
    _positionLightboxActions();
  }, { passive: true });

  function _imageContentRect(img) {
    if (!img || !img.getBoundingClientRect) return null;
    var rect = img.getBoundingClientRect();
    if (!rect.width || !rect.height) return rect;
    var naturalW = img.naturalWidth || 0;
    var naturalH = img.naturalHeight || 0;
    if (!naturalW || !naturalH) return rect;
    var fit = getComputedStyle(img).objectFit || 'fill';
    if (fit !== 'contain' && fit !== 'scale-down') return rect;
    var scale = Math.min(rect.width / naturalW, rect.height / naturalH);
    var contentW = naturalW * scale;
    var contentH = naturalH * scale;
    return {
      left: rect.left + (rect.width - contentW) / 2,
      top: rect.top + (rect.height - contentH) / 2,
      width: contentW,
      height: contentH,
      right: rect.left + (rect.width + contentW) / 2,
      bottom: rect.top + (rect.height + contentH) / 2,
    };
  }

  function _isLightboxRequestActive(requestToken) {
    var overlay = $('#lightbox');
    return requestToken === _lbLoadToken && !!(overlay && overlay.classList.contains('open'));
  }

  function _animateLightboxFromSource(sourceEl, previewSrc, targetRect, flightSrc, onArrived, requestToken) {
    requestToken = requestToken == null ? _lbLoadToken : requestToken;
    var overlay = $('#lightbox');
    var stage = $('#lbStage');
    if (!_isLightboxRequestActive(requestToken)) return;
    if (!overlay || !stage || !sourceEl || !sourceEl.getBoundingClientRect) {
      if (overlay) overlay.classList.remove('lb-has-flight');
      if (stage) stage.classList.add('is-live');
      if (typeof onArrived === 'function') onArrived();
      return;
    }
    document.querySelectorAll('.lb-flight').forEach(function(el) { el.remove(); });
    overlay.classList.add('lb-has-flight');
    stage.classList.remove('is-live');
    var thumb = sourceEl.querySelector ? (sourceEl.querySelector('img') || sourceEl) : sourceEl;
    var thumbStyle = getComputedStyle(thumb);
    var sourceStyle = sourceEl !== thumb ? getComputedStyle(sourceEl) : thumbStyle;
    var thumbRadius = thumbStyle.borderTopLeftRadius;
    if (!thumbRadius || parseFloat(thumbRadius) <= 0) thumbRadius = sourceStyle.borderTopLeftRadius || '8px';
    var fromRect = _imageContentRect(thumb) || thumb.getBoundingClientRect();
    if (!fromRect.width || !fromRect.height) {
      overlay.classList.remove('lb-has-flight');
      stage.classList.add('is-live');
      if (typeof onArrived === 'function') onArrived();
      return;
    }
    requestAnimationFrame(function () {
      if (!_isLightboxRequestActive(requestToken)) return;
      requestAnimationFrame(function () {
        if (!_isLightboxRequestActive(requestToken)) return;
        var lbImg = $('#lbImg');
        var toRect = targetRect || _imageContentRect(lbImg) || stage.getBoundingClientRect();
        if (!toRect.width || !toRect.height) {
          overlay.classList.remove('lb-has-flight');
          stage.classList.add('is-live');
          if (typeof onArrived === 'function') onArrived();
          return;
        }
        var flight = document.createElement('img');
        flight.className = 'lb-flight';
        flight.src = flightSrc || previewSrc || thumb.currentSrc || thumb.src || '';
        flight.alt = '';
        flight.style.left = toRect.left + 'px';
        flight.style.top = toRect.top + 'px';
        flight.style.width = toRect.width + 'px';
        flight.style.height = toRect.height + 'px';
        flight.style.transformOrigin = '0 0';
        var scaleX = fromRect.width / toRect.width;
        var scaleY = fromRect.height / toRect.height;
        var radiusScale = Math.max(0.01, (Math.abs(scaleX) + Math.abs(scaleY)) / 2);
        var startRadius = parseFloat(thumbRadius) || 8;
        flight.style.borderRadius = (startRadius / radiusScale) + 'px';
        flight.style.transform = 'translate3d(' + (fromRect.left - toRect.left) + 'px,' + (fromRect.top - toRect.top) + 'px,0) scale(' + scaleX + ',' + scaleY + ')';
        overlay.appendChild(flight);
        requestAnimationFrame(function () {
          if (!_isLightboxRequestActive(requestToken)) {
            flight.remove();
            return;
          }
          flight.style.transform = 'translate3d(0,0,0) scale(1,1)';
          flight.style.borderRadius = getComputedStyle(stage).borderTopLeftRadius || '18px';
          flight.style.opacity = '1';
          flight.style.filter = 'blur(5px)';
        });
        setTimeout(function () {
          if (!_isLightboxRequestActive(requestToken)) {
            flight.remove();
            return;
          }
          stage.classList.add('is-live');
          _positionLightboxActions();
          if (typeof onArrived === 'function') onArrived();
          requestAnimationFrame(function () {
            if (!_isLightboxRequestActive(requestToken)) {
              flight.remove();
              return;
            }
            flight.style.opacity = '0';
            flight.style.filter = 'blur(5px)';
            setTimeout(function () {
              if (_isLightboxRequestActive(requestToken)) overlay.classList.remove('lb-has-flight');
              flight.remove();
            }, 180);
          });
        }, 380);
      });
    });
  }

  function _openLightbox(opts) {
    opts = opts || {};
    var overlay = $('#lightbox');
    if (!overlay) return;
    _ensureLightboxImageZoomBound();
    _resetLightboxImageZoom();
    var fullSrc = opts.fullSrc || '';
    var previewSrc = opts.previewSrc || fullSrc;
    var expectedSize = opts.expectedSize || null;
    var mediaType = _mediaType(opts.mediaType, fullSrc);
    if (mediaType === 'audio') {
      var audio = $('#lbAudio');
      var stageAudio = $('#lbStage');
      _resetLightboxVideo();
      _resetLightboxAudio();
      _resetLightboxImageZoom();
      _setLightboxZoomControlsVisible(false);
      _hideLightboxVideoEditor();
      _lbLoadToken += 1;
      _resetLightboxFullLayer();
      var lbImgAudio = $('#lbImg');
      if (lbImgAudio) {
        lbImgAudio.classList.remove('lb-visible', 'lb-preview', 'lb-ready');
        lbImgAudio.removeAttribute('src');
      }
      if (window.CW && CW.setModalOpen) CW.setModalOpen(overlay, true);
      else overlay.classList.add('open');
      overlay.classList.remove('lb-has-flight');
      if (stageAudio) {
        stageAudio.classList.add('is-live', 'is-audio');
        stageAudio.classList.remove('is-video', 'lb-audio-playing');
      }
      if (audio) {
        audio.controls = true;
        audio.playsInline = true;
        audio.onloadedmetadata = _positionLightboxActions;
        audio.onloadeddata = _positionLightboxActions;
        audio.onplay = function() {
          if (stageAudio) stageAudio.classList.add('lb-audio-playing');
        };
        audio.onpause = function() {
          if (stageAudio) stageAudio.classList.remove('lb-audio-playing');
        };
        audio.onended = function() {
          if (stageAudio) stageAudio.classList.remove('lb-audio-playing');
        };
        audio.onerror = function() {
          if (stageAudio) stageAudio.classList.remove('lb-audio-playing');
          if (window.CW && CW.toast) CW.toast('音频加载失败', 'error');
        };
        audio.src = fullSrc;
        audio.classList.add('lb-audio-visible');
        audio.load();
        var audioPlayPromise = audio.play();
        if (audioPlayPromise && audioPlayPromise.catch) {
          audioPlayPromise.catch(function() {});
        }
      }
      document.body.style.overflow = 'hidden';
      _positionLightboxActions();
      return;
    }
    if (mediaType === 'video') {
      var video = $('#lbVideo');
      var stageVideo = $('#lbStage');
      _resetLightboxAudio();
      _resetLightboxImageZoom();
      _setLightboxZoomControlsVisible(false);
      _hideLightboxVideoEditor();
      _lbLoadToken += 1;
      _resetLightboxFullLayer();
      var lbImgVideo = $('#lbImg');
      if (lbImgVideo) {
        lbImgVideo.classList.remove('lb-visible', 'lb-preview', 'lb-ready');
        lbImgVideo.removeAttribute('src');
      }
      if (window.CW && CW.setModalOpen) CW.setModalOpen(overlay, true);
      else overlay.classList.add('open');
      overlay.classList.remove('lb-has-flight');
      if (stageVideo) {
        stageVideo.classList.add('is-live', 'is-video');
        stageVideo.classList.remove('lb-video-playing');
        if (expectedSize) _lockLightboxDisplaySize(expectedSize);
      }
      if (video) {
        video.controls = false;
        video.playsInline = true;
        video.onloadedmetadata = function () {
          _lockLightboxVideoSize(video);
          _prepareLightboxVideoEditor(_lbCurrentItem);
          _positionLightboxActions();
        };
        video.onloadeddata = function () {
          _prepareLightboxVideoEditor(_lbCurrentItem);
          _syncLightboxVideoPlayingState();
        };
        video.ontimeupdate = _syncLightboxVideoTimeline;
        video.onplay = _syncLightboxVideoPlayingState;
        video.onpause = _syncLightboxVideoPlayingState;
        video.onended = _syncLightboxVideoPlayingState;
        video.onclick = function () {
          if (video.paused || video.ended) {
            if (_lbVideoEditorActive) return;
            var clickPlay = video.play();
            if (clickPlay && clickPlay.catch) clickPlay.catch(function() { video.controls = true; });
          } else {
            video.pause();
          }
        };
        video.onerror = function () {
          if (stageVideo) stageVideo.classList.remove('lb-video-playing');
          _clearLightboxDisplaySize();
        };
        video.poster = previewSrc || '';
        video.src = fullSrc;
        video.classList.add('lb-video-visible');
        if (video.readyState >= 1) {
          _lockLightboxVideoSize(video);
          _prepareLightboxVideoEditor(_lbCurrentItem);
        }
        var playPromise = video.play();
        if (playPromise && playPromise.catch) {
          playPromise.catch(function () {
            video.controls = true;
            _syncLightboxVideoPlayingState();
          });
        }
      }
      document.body.style.overflow = 'hidden';
      _positionLightboxActions();
      return;
    }
    _resetLightboxVideo();
    _resetLightboxAudio();
    var stageImage = $('#lbStage');
    if (stageImage) stageImage.classList.remove('is-video', 'is-audio', 'lb-audio-playing');
    _resetLightboxImageZoom();
    _setLightboxZoomControlsVisible(true);
    var hasSourceAnimation = !!(opts.sourceEl && opts.sourceEl.getBoundingClientRect);
    if (hasSourceAnimation) {
      var stage = $('#lbStage');
      overlay.classList.add('lb-has-flight');
      if (stage) stage.classList.remove('is-live');
    }
    if (window.CW && CW.setModalOpen) CW.setModalOpen(overlay, true);
    else overlay.classList.add('open');
    // Resolve the full image dimensions before starting the flight. Otherwise
    // the stage is resized again as the full layer arrives, which looks like a
    // late diagonal drift on both desktop and mobile.
    var ready = _primeLightboxImage(fullSrc, previewSrc, !hasSourceAnimation, true, expectedSize);
    var requestToken = _lbLoadToken;
    if (hasSourceAnimation) {
      ready.then(function(size) {
        if (!_isLightboxRequestActive(requestToken)) return;
        var finalSize = size || expectedSize || _sourceImageSize(opts.sourceEl);
        var targetRect = _lockLightboxDisplaySize(finalSize) || _imageContentRect($('#lbImg'));
        _positionLightboxActions();
        _animateLightboxFromSource(opts.sourceEl, previewSrc, targetRect, null, function() {
          if (!size) _loadLightboxFullImage(fullSrc, previewSrc);
        }, requestToken);
      }).catch(function() {
        if (!_isLightboxRequestActive(requestToken)) return;
        _animateLightboxFromSource(opts.sourceEl, previewSrc, null, null, function() {
          _loadLightboxFullImage(fullSrc, previewSrc);
        }, requestToken);
      });
    } else {
      ready.then(function() {
        if (_isLightboxRequestActive(requestToken)) {
          _positionLightboxActions();
        }
      }).catch(function() {});
    }
    document.body.style.overflow = 'hidden';
  }

function renderLB(sourceEl) {
    if (window.__APP__ && Array.isArray(window.__APP__._lbItems)) lbItems = window.__APP__._lbItems;
    if (lbIdx < 0 || lbIdx >= lbItems.length) return;
    const h = _batchCover(lbItems[lbIdx]);
    _syncLightboxDownload(h.filename, h.media_type || _mediaType(h));
    _syncLightboxActions(h);
    _syncLightboxCompare(h);
    _syncH3PromptInfoButton(h);
    $('#lbInfo').textContent = h.prompt || h.prompt_preview || '—';
    $('#lbPrev').style.display = lbIdx > 0 ? '' : 'none';
    $('#lbNext').style.display = lbIdx < lbItems.length - 1 ? '' : 'none';
    _openLightbox({
      fullSrc: _lightboxImageUrl(h.filename),
      previewSrc: _lightboxPreviewUrl(h),
      mediaType: h.media_type || _mediaType(h),
      sourceEl: sourceEl,
      expectedSize: { width: h.width || 0, height: h.height || 0 },
    });
    if (h && h.__compact && h.id) {
      getHistoryDetail(h).then(function(detail) {
        if (!_lbCurrentItem || String(_lbCurrentItem.id || '') !== String(h.id || '')) return;
        _syncLightboxCompare(detail);
        _syncLightboxActions(detail);
        _syncH3PromptInfoButton(detail);
        var info = $('#lbInfo');
        if (info) info.textContent = detail.prompt || detail.prompt_preview || '—';
      }).catch(function(err) {
        console.warn('[renderLB] detail hydration failed:', err && err.message ? err.message : err);
      });
    }
  }

  function _cleanupClosedLightbox() {
    var overlay = $('#lightbox');
    var stage = $('#lbStage');
    var lbImg = $('#lbImg');
    _hideLBImageExportMenu();
    if (stage) stage.classList.remove('is-live');
    if (stage) stage.classList.remove('is-video');
    if (lbImg) {
      lbImg.classList.remove('lb-visible', 'lb-preview', 'lb-ready');
      lbImg.removeAttribute('src');
    }
    _resetLightboxVideo();
    _resetLightboxAudio();
    _resetLightboxFullLayer();
    _clearLightboxDisplaySize();
    _resetLightboxImageZoom();
    _setLightboxZoomControlsVisible(false);
    if (overlay) {
      overlay.classList.remove('lb-has-flight');
      overlay.style.removeProperty('--lb-action-right');
      overlay.style.removeProperty('--lb-action-bottom');
    }
    document.querySelectorAll('.lb-flight').forEach(function(el) { el.remove(); });
    _syncLightboxDownload('');
    _syncLightboxActions(null);
    _syncLightboxCompare(null);
    lbIdx = -1;
  }

function closeLB() {
    closeLBH3PromptInfo();
    var overlay = $('#lightbox');
    _lbLoadToken += 1;
    if (overlay) overlay.classList.remove('lb-has-flight');
    document.querySelectorAll('.lb-flight').forEach(function(el) { el.remove(); });
    if (window.CW && CW.setModalOpen) CW.setModalOpen(overlay, false, { afterClose: _cleanupClosedLightbox });
    else if (overlay) {
      overlay.classList.remove('open');
      setTimeout(_cleanupClosedLightbox, 280);
    } else {
      _cleanupClosedLightbox();
    }
    document.body.style.overflow = '';
  }

  function _hasNativePhotoSaveBridge() {
    return !!(
      window.webkit &&
      window.webkit.messageHandlers &&
      window.webkit.messageHandlers.ezSaveImage &&
      typeof window.webkit.messageHandlers.ezSaveImage.postMessage === 'function'
    );
  }

  function _blobToDataUrl(blob) {
    return new Promise(function(resolve, reject) {
      var reader = new FileReader();
      reader.onload = function() { resolve(String(reader.result || '')); };
      reader.onerror = function() { reject(reader.error || new Error('read failed')); };
      reader.readAsDataURL(blob);
    });
  }

  function _nativeSaveImage(dataUrl, filename, mediaType) {
    window.webkit.messageHandlers.ezSaveImage.postMessage({
      dataUrl: dataUrl,
      filename: filename || 'image.png',
      mediaType: mediaType || 'image'
    });
    if (window.CW && CW.toast) CW.toast('正在保存到相册...', 'info');
  }

  if (!window.__ezNativeSaveImageResultBound) {
    window.__ezNativeSaveImageResultBound = true;
    window.addEventListener('ezNativeSaveImageResult', function(event) {
      var detail = event && event.detail ? event.detail : {};
      if (window.CW && CW.toast) {
        CW.toast(detail.ok ? '已保存到相册' : (detail.message || '保存到相册失败'), detail.ok ? 'done' : 'error');
      }
    });
  }

async function downloadLB(e) {
    var link = $('#lbDownload');
    if (!link) return;
    var url = link.dataset.url || link.href;
    var imageUrl = link.dataset.imageUrl || url;
    var filename = link.dataset.filename || 'image.png';
    var mediaType = link.dataset.mediaType || _mediaType('', filename);
    var isMobileModal = window.matchMedia && window.matchMedia('(max-width: 765px)').matches;
    if (!isMobileModal && !_hasNativePhotoSaveBridge()) return;
    if (e) e.preventDefault();
    try {
      var resp = await fetch(imageUrl, { credentials: 'same-origin' });
      if (!resp.ok) throw new Error('download failed');
      var blob = await resp.blob();
      if (_hasNativePhotoSaveBridge()) {
        _nativeSaveImage(await _blobToDataUrl(blob), filename, mediaType);
        return false;
      }
      if (navigator.share && window.File) {
        var file = new File([blob], filename, { type: blob.type || 'image/png' });
        if (!navigator.canShare || navigator.canShare({ files: [file] })) {
          await navigator.share({ files: [file], title: filename });
          return false;
        }
      }
      var blobUrl = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = blobUrl;
      a.download = filename;
      a.rel = 'noopener';
      document.body.appendChild(a);
      a.click();
      setTimeout(function() {
        a.remove();
        URL.revokeObjectURL(blobUrl);
      }, 1200);
    } catch (err) {
      window.location.href = url;
    }
    return false;
  }

function openJobLB(filename, label, sourceEl, mediaType, itemId) {
    // Show a single-item lightbox for a job image
    var item = itemId
      ? (historyItems.find(function(entry) { return String(entry && entry.id || '') === String(itemId); }) || (jobs && jobs[itemId]))
      : null;
    if (!item && itemId) {
      item = {
        id: String(itemId),
        filename: filename,
        prompt: label || '',
        prompt_preview: label || '',
        media_type: mediaType || _mediaType('', filename),
        user_id: _currentUserId(),
        is_public: false,
        is_hidden: false,
      };
    }
    _syncLightboxHistoryItems(item ? [item] : []);
    lbIdx = 0;
    _syncLightboxDownload(filename, mediaType || _mediaType('', filename));
    _syncLightboxActions(item);
    _syncLightboxCompare(item);
    _syncH3PromptInfoButton(item);
    _lbCurrentItem = item || null;
    $('#lbInfo').textContent = label || '';
    $('#lbPrev').style.display = 'none';
    $('#lbNext').style.display = 'none';
    _openLightbox({
      fullSrc: _lightboxImageUrl(filename),
      previewSrc: sourceEl && sourceEl.querySelector ? ((sourceEl.querySelector('img') || {}).currentSrc || '') : '',
      mediaType: mediaType || _mediaType('', filename),
      sourceEl: sourceEl,
    });
  }

function openAssetLB(asset, sourceEl) {
    asset = asset || {};
    var mediaUrl = String(asset.contentUrl || '');
    var mediaType = _mediaType(String(asset.kind || ''), String(asset.name || mediaUrl));
    if (!mediaUrl) return;
    var item = {
      filename: String(asset.name || mediaUrl),
      prompt: String(asset.name || ''),
      prompt_preview: String(asset.name || ''),
      media_type: mediaType,
      asset_id: String(asset.assetId || ''),
      __asset_content_url: mediaUrl,
      __asset_library: true,
    };
    _syncLightboxHistoryItems([]);
    lbIdx = 0;
    _syncLightboxDirectDownload(mediaUrl, item.prompt || 'asset', mediaType);
    _syncLightboxActions(item);
    _syncLightboxCompare(null);
    _syncH3PromptInfoButton(null);
    $('#lbInfo').textContent = item.prompt;
    $('#lbPrev').style.display = 'none';
    $('#lbNext').style.display = 'none';
    _openLightbox({
      fullSrc: mediaUrl,
      previewSrc: mediaType === 'image' && sourceEl && sourceEl.querySelector
        ? ((sourceEl.querySelector('img') || {}).currentSrc || '')
        : '',
      mediaType: mediaType,
      sourceEl: mediaType === 'image' ? sourceEl : null,
    });
  }

function openHistoryLB(item, sourceEl, items) {
    var current = item && typeof item === 'object' ? item : null;
    var list = Array.isArray(items) ? items.filter(function(entry) {
      return entry && entry.filename;
    }) : [];
    if (!list.length && current && current.filename) list = [current];
    if (!list.length) return;

    _syncLightboxHistoryItems(list);
    var currentId = String(current && current.id || '');
    var currentFilename = String(current && current.filename || '');
    var foundIdx = currentId
      ? list.findIndex(function(entry) { return String(entry && entry.id || '') === currentId; })
      : -1;
    if (foundIdx < 0 && currentFilename) {
      foundIdx = list.findIndex(function(entry) {
        return String(entry && entry.filename || '') === currentFilename;
      });
    }
    lbIdx = foundIdx >= 0 ? foundIdx : 0;
    renderLB(sourceEl);
  }

function openLB(idx, sourceEl, key) {
    var sourceKey = _lightboxKeyFromSource(sourceEl);
    var keyText = String(sourceKey || key || '');
    _syncLightboxHistoryItems();
    if (keyText) {
      var foundIdx = (lbItems || []).findIndex(function(entry) {
        var cover = _batchCover(entry);
        return _histKey(cover) === keyText || _galleryEntryKey(entry) === keyText;
      });
      lbIdx = foundIdx >= 0 ? foundIdx : idx;
    } else {
      lbIdx = idx;
    }
    renderLB(sourceEl);
  }

function openBatchLB(batchId, sourceEl) {
    var shared = window.__APP__ && window.__APP__._galleryBatchItems ? window.__APP__._galleryBatchItems : {};
    var items = _galleryBatchItems[String(batchId || '')] || shared[String(batchId || '')] || [];
    if (!items.length) return;
    lbItems = items;
    if (window.__APP__) window.__APP__._lbItems = items;
    lbIdx = 0;
    renderLB(sourceEl);
  }

	  function toggleLBFavorite() {
	    if (!_historyActionState(_lbCurrentItem).canFavorite) return;
	    if (!_lbCurrentItem) return;
	    var key = _lbCurrentItem.id || _lbCurrentItem.filename || _lbCurrentItem.original || _lbCurrentItem.prompt;
	    if (!key) return;
	    if (window.CW && CW.auth && typeof CW.auth.toggleHistoryFavorite === 'function' && _lbCurrentItem.id) {
	      var next = CW.auth.toggleHistoryFavorite(_lbCurrentItem.id, _lbCurrentItem);
	      _lbFavorites[key] = !!next;
	      _syncLightboxActions(_lbCurrentItem);
	      return;
	    }
	    _lbFavorites[key] = !_lbFavorites[key];
	    _syncLightboxActions(_lbCurrentItem);
	    if (window.CW && typeof window.CW.renderGallery === 'function') window.CW.renderGallery();
	    if (window.CW && CW.toast) CW.toast(_lbFavorites[key] ? '已收藏' : '已取消收藏', 'done');
	  }

  function showLBOriginalImage(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (!_lbCompareState.originalSrc || _lbCompareState.showingOriginal) return;
    _setLightboxCompareImage(_lbCompareState.originalSrc, true);
  }

  function restoreLBGeneratedImage(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (!_lbCompareState.generatedSrc || !_lbCompareState.showingOriginal) return;
    _setLightboxCompareImage(_lbCompareState.generatedSrc, false);
  }

  function toggleLBCompareImage(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (!_lbCompareState.originalSrc || !_lbCompareState.generatedSrc) return;
    if (_lbCompareState.showingOriginal) {
      restoreLBGeneratedImage(e);
    } else {
      showLBOriginalImage(e);
    }
  }

	  function toggleLBShare() {
	    if (!_historyActionState(_lbCurrentItem).canShare) return;
	    if (!_lbCurrentItem || !_lbCurrentItem.id) {
	      if (window.CW && CW.toast) CW.toast('当前图片暂不支持快速分享', 'info');
      return;
    }
    var auth = window.CW && CW.auth;
    if (!(auth && typeof auth.toggleShare === 'function')) {
      if (window.CW && CW.toast) CW.toast('分享功能暂不可用', 'error');
      return;
    }
    var next = !_lbCurrentItem.is_public;
    var currentId = _lbCurrentItem.id;
    auth.toggleShare(currentId, next).then(function(result) {
      if (!_lbCurrentItem || _lbCurrentItem.id !== currentId) return;
      _lbCurrentItem = Object.assign({}, _lbCurrentItem, { is_public: !!(result && result.is_public) });
	      _syncLightboxActions(_lbCurrentItem);
	    }).catch(function() {});
	  }

  function toggleLBShareHome(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    _hideLBImageExportMenu();
    toggleLBShare();
  }

  function _removeHiddenHistoryItem(id) {
    var removed = false;
    for (var idx = historyItems.length - 1; idx >= 0; idx -= 1) {
      if (String(historyItems[idx] && historyItems[idx].id || '') !== String(id)) continue;
      historyItems.splice(idx, 1);
      removed = true;
    }
    if (!removed) return false;
    _pinnedHistoryIds = _pinnedHistoryIds.filter(function(pinId) { return String(pinId) !== String(id); });
    _historyTotal = Math.max(0, _historyTotal - 1);
    _syncHistoryLoadedAllAfterLocalRemoval();
    _syncDerivedHistoryState();
    return true;
  }

  async function toggleHistoryHidden(id, makeHidden) {
    id = String(id || '');
    if (!id) return false;
    makeHidden = makeHidden !== false;
    var item = historyItems.find(function(h) { return String(h && h.id || '') === id; }) || _lbCurrentItem;
    if (item && !_historyActionState(item).canHide) {
      if (window.CW && CW.toast) CW.toast('只能隐藏自己生成的内容，管理员可隐藏全部历史', 'info');
      return false;
    }
    try {
      var authHeaders = window.CW && CW.auth && CW.auth.getAuthHeaders ? CW.auth.getAuthHeaders() : {};
      var r = await fetch(`${API}/api/history/${encodeURIComponent(id)}/hide`, {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, authHeaders),
        body: JSON.stringify({ is_hidden: !!makeHidden }),
      });
      if (!r.ok) {
        var err = {};
        try { err = await r.json(); } catch (e) {}
        throw new Error(err.detail || '隐藏失败');
      }
      var d = await r.json();
      if (makeHidden) {
        var wasLightboxCurrent = !!(_lbCurrentItem && String(_lbCurrentItem.id || '') === id);
        var preservedLbItems = Array.isArray(lbItems) ? lbItems.slice() : [];
        var hiddenAt = (d && d.hidden_at) || '';
        for (var lbi = 0; lbi < preservedLbItems.length; lbi += 1) {
          if (String(preservedLbItems[lbi] && preservedLbItems[lbi].id || '') === id) {
            preservedLbItems[lbi] = Object.assign({}, preservedLbItems[lbi], { is_hidden: true, hidden_at: hiddenAt });
          }
        }
        _removeHiddenHistoryItem(id);
        _galleryStore.schedule('history:hide', { force: true });
        if (wasLightboxCurrent) {
          lbItems = preservedLbItems;
          if (window.__APP__) window.__APP__._lbItems = preservedLbItems;
          _lbCurrentItem = Object.assign({}, _lbCurrentItem, { is_hidden: true, hidden_at: hiddenAt });
          _syncLightboxActions(_lbCurrentItem);
        }
      } else {
        historyItems.forEach(function(entry) {
          if (String(entry && entry.id || '') === id) {
            entry.is_hidden = false;
            entry.hidden_at = '';
            entry.hidden_by = '';
          }
        });
        if (_lbCurrentItem && String(_lbCurrentItem.id || '') === id) {
          _lbCurrentItem = Object.assign({}, _lbCurrentItem, { is_hidden: false, hidden_at: '', hidden_by: '' });
          _syncLightboxActions(_lbCurrentItem);
        }
        _syncDerivedHistoryState();
        _galleryStore.schedule('history:unhide', { force: true });
      }
      if (window.CW && CW.toast) CW.toast(makeHidden ? '已隐藏，首页不再显示' : '已取消隐藏', 'done');
      if (window.CW && typeof CW.loadWorkflows === 'function') {
        Promise.resolve(CW.loadWorkflows()).catch(function(err) {
          console.warn('refresh workflow previews after hide failed:', err && err.message ? err.message : err);
        });
      }
      return !!(d && d.ok);
    } catch (e) {
      if (window.CW && CW.toast) CW.toast(e.message || '隐藏失败', 'error');
      return false;
    }
  }

  function _applyHistoryProtectionState(id, data) {
    var patch = {
      protection_status: (data && data.protection_status) || 'safe',
      protection_score: data && data.protection_score != null ? data.protection_score : 0,
      protection_reason: (data && data.protection_reason) || '',
      protection_source: (data && data.protection_source) || 'manual-admin',
      protection_checked_at: (data && data.protection_checked_at) || ''
    };
    function applyToList(list) {
      if (!Array.isArray(list)) return;
      for (var i = 0; i < list.length; i += 1) {
        if (String(list[i] && list[i].id || '') === id) {
          list[i] = Object.assign({}, list[i], patch);
        }
      }
    }
    applyToList(historyItems);
    applyToList(lbItems);
    if (_historyDetailCache && _historyDetailCache[id]) {
      _historyDetailCache[id] = Object.assign({}, _historyDetailCache[id], patch);
    }
    if (window.__APP__) window.__APP__._lbItems = lbItems;
    if (_lbCurrentItem && String(_lbCurrentItem.id || '') === id) {
      _lbCurrentItem = Object.assign({}, _lbCurrentItem, patch);
      _syncLightboxActions(_lbCurrentItem);
    }
    _syncDerivedHistoryState();
    _patchHistoryProtectionCard(id, patch);
  }

  async function toggleHistoryProtection(id, makeProtected) {
    id = String(id || '');
    if (!id) return false;
    makeProtected = makeProtected !== false;
    var item = historyItems.find(function(h) { return String(h && h.id || '') === id; }) || _lbCurrentItem;
    if (item && !_historyActionState(item).canProtect) {
      if (window.CW && CW.toast) CW.toast('只有管理员可以修改图片保护标记', 'info');
      return false;
    }
    try {
      var authHeaders = window.CW && CW.auth && CW.auth.getAuthHeaders ? CW.auth.getAuthHeaders() : {};
      var r = await fetch(`${API}/api/history/${encodeURIComponent(id)}/protection`, {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, authHeaders),
        body: JSON.stringify({ protection_status: makeProtected ? 'protected' : 'safe' }),
      });
      if (!r.ok) {
        var err = {};
        try { err = await r.json(); } catch (e) {}
        throw new Error(err.detail || '保护标记更新失败');
      }
      var d = await r.json();
      _applyHistoryProtectionState(id, d);
      if (window.CW && CW.toast) CW.toast(makeProtected ? '已标记为需要保护' : '已取消图片保护', 'done');
      return !!(d && d.ok);
    } catch (e) {
      if (window.CW && CW.toast) CW.toast(e.message || '保护标记更新失败', 'error');
      return false;
    }
  }

  function toggleLBHidden(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    if (!_lbCurrentItem || !_lbCurrentItem.id) return;
    toggleHistoryHidden(_lbCurrentItem.id, !_lbCurrentItem.is_hidden);
  }

  function toggleLBProtection(e) {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    if (!_lbCurrentItem || !_lbCurrentItem.id) return;
    var isProtected = String(_lbCurrentItem.protection_status || '').toLowerCase() === 'protected';
    toggleHistoryProtection(_lbCurrentItem.id, !isProtected);
  }

	  async function deleteCurrentLightboxItem(e) {
	    if (e && e.preventDefault) e.preventDefault();
	    if (e && e.stopPropagation) e.stopPropagation();
	    var btn = $('#lbDeleteBtn');
	    var id = btn && btn.dataset ? String(btn.dataset.historyId || '') : '';
	    if (!id || (btn && btn.disabled)) return;
	    var previousIndex = lbIdx;
	    var result = await delHist(id);
	    if (!(result && result.ok)) return;
	    var deleted = new Set((result.deletedIds || [id]).map(function(deletedId) { return String(deletedId); }));
	    lbItems = (Array.isArray(lbItems) ? lbItems : []).filter(function(item) {
	      return !deleted.has(String(item && item.id || ''));
	    });
	    if (window.__APP__) window.__APP__._lbItems = lbItems;
	    if (!lbItems.length) {
	      closeLB();
	      return;
	    }
	    lbIdx = Math.min(Math.max(previousIndex, 0), lbItems.length - 1);
	    renderLB();
	  }

async function delHist(id, sourceEvent) {
    _clearHistoryDeleteFocus();
    id = String(id || '');
    var items = _historyItemsForDeleteTarget(id, sourceEvent);
    var deletedEntryKeys = _historyEntryKeysForItems(items);
    var deleteIds = items
      .filter(function(h) { return _canDeleteHistoryItem(h); })
      .map(function(h) { return String(h && h.id || ''); })
      .filter(Boolean);
    if (!deleteIds.length) {
      if (window.CW && CW.toast) CW.toast('只能删除自己生成的内容，管理员可删除全部历史', 'info');
      return { ok: false, deletedIds: [] };
    }
    var isBatchDelete = deleteIds.length > 1;
    if (!confirm(isBatchDelete ? `确认将这个批次的 ${deleteIds.length} 张图片移入回收站？` : '确认将这张图片移入回收站？')) return { ok: false, deletedIds: [] };
    _blockGalleryRenderForAtomicDelete(1800);
    _markHistoryIdsDeleted(deleteIds);
    _removeOptimisticHistoryIds(deleteIds);
    // Mark card as deleting immediately
    var eventTarget = sourceEvent && sourceEvent.target;
    var card = eventTarget && eventTarget.closest ? eventTarget.closest('.gi[data-hist-id]') : null;
    if (!card) card = document.querySelector('[data-hist-idx][onclick*="' + id.slice(-6) + '"]') || document.querySelector('[onclick*="' + id.slice(-6) + '"]');
    if (card) { card.classList.add('deleting'); card.style.opacity = '0.4'; card.style.pointerEvents = 'none'; }
    try {
      var authHeaders = window.CW.auth.getAuthHeaders();
      var r = isBatchDelete
        ? await fetch(`${API}/api/history/batch-delete`, {
          method: 'POST',
          headers: Object.assign({ 'Content-Type': 'application/json' }, authHeaders),
          body: JSON.stringify({ ids: deleteIds }),
        })
        : await fetch(`${API}/api/history/${deleteIds[0]}`, { method: 'DELETE', headers: Object.assign({}, authHeaders) });
      if (!r.ok) throw new Error('删除失败');
      var deleted = new Set(deleteIds);
      for (var idx = historyItems.length - 1; idx >= 0; idx -= 1) {
        if (deleted.has(String(historyItems[idx] && historyItems[idx].id || ''))) historyItems.splice(idx, 1);
      }
      _pinnedHistoryIds = _pinnedHistoryIds.filter(function(pinId) { return !deleted.has(String(pinId)); });
      _historyTotal = Math.max(0, _historyTotal - deleted.size);
      _syncHistoryLoadedAllAfterLocalRemoval();
      _syncDerivedHistoryState();
      _renderGalleryAfterHistoryRemoval(deletedEntryKeys);
      if (window.CW && typeof CW.loadWorkflows === 'function') {
        Promise.resolve(CW.loadWorkflows()).catch(function(err) {
          console.warn('refresh workflow previews after delete failed:', err && err.message ? err.message : err);
        });
      }
      _clearHistoryDeleteFocus();
      if (window.CW && CW.toast) CW.toast(isBatchDelete ? `已将 ${deleteIds.length} 张图片移入回收站` : '已移入回收站', 'done');
      return { ok: true, deletedIds: deleteIds };
    } catch (e) {
      console.error('delHist:', e);
      _unmarkHistoryIdsDeleted(deleteIds);
      if (card) { card.classList.remove('deleting'); card.style.opacity = ''; card.style.pointerEvents = ''; }
      return { ok: false, deletedIds: [] };
    }
  }

  function onHistoryUpdate(update) {
    update = update || {};
    var action = String(update.action || '');
    var ids = Array.isArray(update.ids)
      ? update.ids.map(function(itemId) { return String(itemId || ''); }).filter(Boolean)
      : [];
    if (action === 'protection' && ids.length) {
      ids.forEach(function(id) {
        _applyHistoryProtectionState(id, update);
      });
      return;
    }
    var removeFromGallery = action === 'delete' || action === 'permanent_delete' || action === 'hide';
    if (removeFromGallery && ids.length) {
      var deleted = new Set(ids);
      var localItems = historyItems.filter(function(h) {
        return deleted.has(String(h && h.id || ''));
      });
      if (localItems.length) {
        var deletedEntryKeys = _historyEntryKeysForItems(localItems);
        _markHistoryIdsDeleted(ids);
        for (var idx = historyItems.length - 1; idx >= 0; idx -= 1) {
          if (deleted.has(String(historyItems[idx] && historyItems[idx].id || ''))) historyItems.splice(idx, 1);
        }
        _pinnedHistoryIds = _pinnedHistoryIds.filter(function(pinId) { return !deleted.has(String(pinId)); });
        _historyTotal = Math.max(0, _historyTotal - localItems.length);
        _syncHistoryLoadedAllAfterLocalRemoval();
        _syncDerivedHistoryState();
        _renderGalleryAfterHistoryRemoval(deletedEntryKeys);
        if (_lbCurrentItem && deleted.has(String(_lbCurrentItem.id || ''))) closeLB();
      }
    }
    Promise.resolve(loadHistory()).catch(function(err) {
      console.warn('refresh history after update failed:', err && err.message ? err.message : err);
    });
    if (window.CW && typeof CW.loadWorkflows === 'function') {
      Promise.resolve(CW.loadWorkflows()).catch(function(err) {
        console.warn('refresh workflow previews after history update failed:', err && err.message ? err.message : err);
      });
    }
  }

async function _fetchHistoryPage(offset, limit, afterId) {
    var authHeaders = window.CW.auth.getAuthHeaders();
    var scope = _currentHistoryScope();
    var params = new URLSearchParams({
      scope: scope,
      limit: String(limit || HISTORY_PAGE_SIZE),
      compact: '1',
    });
    if (_galleryFilters.type) params.set('workflow_type', _galleryFilters.type);
    if (afterId) params.set('after_id', String(afterId || ''));
    else params.set('offset', String(offset || 0));
    var url = `${API}/api/history?${params.toString()}`;
    const r = await fetch(url, { headers: Object.assign({}, authHeaders) });
    const d = await _historyJsonOrThrow(r, '加载历史');
    var items = _filterDeletedHistoryItems(d.data || []);
    return {
      scope: scope,
      total: _historyTotalAfterTombstones(d.total),
      items: _sortHistoryItems(items),
      raw_count: Array.isArray(d.data) ? d.data.length : items.length,
    };
  }

  async function _reloadHistoryWindow(renderAfter, filterToken) {
    var limit = _galleryFilters.type
      ? HISTORY_PAGE_SIZE
      : Math.min(
        Math.max(_historyNextOffset || 0, _lastRenderedHistCount || 0, HISTORY_PAGE_SIZE),
        _historyRefreshWindowLimit()
      );
    var page = await _fetchHistoryPage(0, limit);
    if (filterToken != null && filterToken !== _historyFilterToken) return false;
    var nextItems = page.items;
    _historyScope = page.scope;
    _historyWindowType = _galleryFilters.type || '';
    _historyTotal = page.total;
    _historyNextOffset = page.raw_count || nextItems.length;
    _historyLoadedAll = _historyNextOffset >= _historyTotal;
    _historyDataSignature = _historySignature(nextItems, _historyTotal);
    var serverIds = new Set(nextItems.map(function(item) { return String(item && item.id || ''); }));
    _pinnedHistoryIds = _pinnedHistoryIds.filter(function(id) { return !serverIds.has(String(id)); });
    historyItems.length = 0;
    Array.prototype.push.apply(historyItems, _applyPinnedHistoryOrder(nextItems));
    _populateFilterOptions();
    _syncOwnerFilterButtons();
    _syncTypeFilterButtons();
    _filteredHistory = _applyPinnedHistoryOrder(_filterHistory(historyItems));
    var visibleLen = _groupHistoryForGallery(_hasActiveGalleryFilters() ? _filteredHistory : historyItems).length;
    _histVisibleCount = _clampHistoryVisibleCount(Math.max(_histVisibleCount || 0, _batchSize()), visibleLen);
    _lastGalleryHash = '';
    if (renderAfter) renderGallery();
    return true;
  }

  async function _loadMoreHistory(manual) {
    if (_historyLoadingMore || _historyLoadedAll) return;
    var filterToken = _historyFilterToken;
    if (!manual && _isAtomicDeleteRenderBlocked()) {
      _scheduleSentinelRearmAfterAtomicDelete();
      return;
    }
    if (!manual && !_canAutoLoadMoreHistory()) return;
    _historyLoadingMore = true;
    _historyLoadError = '';
    if (!manual && _activeHistoryFilterHasNoMatches()) {
      _historyFilterAutoLoads += 1;
    }
    _syncHistorySentinelState();
    try {
      var page = await _fetchHistoryPage(_nextHistoryFetchOffset(), HISTORY_PAGE_SIZE, _lastLoadedHistoryCursorId());
      if (filterToken !== _historyFilterToken) return;
      if (page.scope !== _historyScope) {
        _historyLoadingMore = false;
        _lastGalleryHash = '';
        renderGallery();
        return;
      }
      var seen = new Set(historyItems.map(function(item) { return String(item && item.id || ''); }));
      page.items.forEach(function(item) {
        var id = String(item && item.id || '');
        if (!id || seen.has(id)) return;
        seen.add(id);
        historyItems.push(item);
      });
      historyItems.splice(0, historyItems.length, ..._applyPinnedHistoryOrder(_sortHistoryItems(historyItems)));
      _historyWindowType = _galleryFilters.type || '';
      _historyTotal = page.total;
      _historyNextOffset += page.raw_count || page.items.length;
      _historyLoadedAll = _historyNextOffset >= _historyTotal || (page.raw_count || page.items.length) === 0;
      _historyDataSignature = _historySignature(historyItems, _historyTotal);
      _populateFilterOptions();
      _syncOwnerFilterButtons();
      _syncTypeFilterButtons();
      _filteredHistory = _applyPinnedHistoryOrder(_filterHistory(historyItems));
      var visibleLen = _groupHistoryForGallery(_hasActiveGalleryFilters() ? _filteredHistory : historyItems).length;
      if (visibleLen > 0 || !_hasActiveGalleryFilters()) _historyFilterAutoLoads = 0;
      _histVisibleCount = Math.min(Math.max(_histVisibleCount + _batchSize(), _batchSize()), visibleLen);
      _histVisibleCount = _clampHistoryVisibleCount(_histVisibleCount, visibleLen);
      _historyLoadingMore = false;
      _lastGalleryHash = '';
      _appendNewHistoryCards();
      _syncHistoryCountText();
      _syncHistorySentinelState();
    } catch (e) {
      console.error('loadMoreHistory:', e);
      _historyLoadingMore = false;
      _historyLoadError = e && e.message ? e.message : '加载失败';
      if (window.CW && CW.toast) CW.toast('历史加载失败，可稍后重试', 'error');
      _syncHistorySentinelState();
    } finally {
      _historyLoadingMore = false;
    }
  }

async function loadHistory() {
    if (_loadHistoryPromise) return _loadHistoryPromise;
    _historyInitialLoading = true;
    _historyLoadError = '';
    _lastGalleryHash = '';
    renderGallery();
    _loadHistoryPromise = (async function() {
    try {
      var prevVisibleCount = _histVisibleCount || _lastRenderedHistCount || 0;
      var page = await _fetchHistoryPage(0, HISTORY_PAGE_SIZE);
      var nextItems = page.items;
      _historyScope = page.scope;
      _historyWindowType = _galleryFilters.type || '';
      _historyTotal = page.total;
      _historyNextOffset = page.raw_count || nextItems.length;
      _historyLoadedAll = _historyNextOffset >= _historyTotal;
      _historyFilterAutoLoads = 0;
      _historyDataSignature = _historySignature(nextItems, _historyTotal);
      var serverIds = new Set(nextItems.map(function(item) { return String(item && item.id || ''); }));
      _pinnedHistoryIds = _pinnedHistoryIds.filter(function(id) {
        if (serverIds.has(String(id))) return false;
        if (_optimisticHistoryById[id]) {
          nextItems.unshift(_optimisticHistoryById[id]);
          return true;
        }
        return false;
      });
      historyItems.length = 0;
      Array.prototype.push.apply(historyItems, _applyPinnedHistoryOrder(nextItems));
      _lastGalleryHash = '';
      _populateFilterOptions();
      _syncOwnerFilterButtons();
      _syncTypeFilterButtons();
      var el;
      el = document.getElementById("gfStyle");
      _galleryFilters.style = el ? el.value.toLowerCase() : "";
      _filteredHistory = _applyPinnedHistoryOrder(_filterHistory(historyItems));
      var filteredArr = _hasActiveGalleryFilters() ? _filteredHistory : historyItems;
      _histVisibleCount = prevVisibleCount > 0
        ? _clampHistoryVisibleCount(Math.max(prevVisibleCount, _lastRenderedHistCount || 0), filteredArr.length)
        : 0;
      _historyInitialLoading = false;
      renderGallery();
    } catch (e) {
      console.error('loadHistory:', e);
      _historyInitialLoading = false;
      _historyLoadError = e && e.message ? e.message : '加载失败';
      if (window.CW && CW.toast) CW.toast('历史加载失败，可稍后重试', 'error');
      _lastGalleryHash = '';
      renderGallery();
    }
    })();
    return _loadHistoryPromise.finally(function() {
      _loadHistoryPromise = null;
    });
  }


function applyFilters() {
    var filterToken = _bumpHistoryFilterToken();
    _syncOwnerFilterButtons();
    _syncTypeFilterButtons();
    var el;
    el = document.getElementById("gfStyle");
    _galleryFilters.style = el ? el.value.toLowerCase() : "";
    var mustReloadWindow = !!_galleryFilters.type || !!_historyWindowType;
    _resetHistoryPagingForFilter();
    _filteredHistory = _applyPinnedHistoryOrder(_filterHistory(historyItems));
    if (mustReloadWindow) {
      _historyInitialLoading = true;
      renderGallery();
      _reloadHistoryWindow(false, filterToken).then(function(applied) {
        if (!applied || filterToken !== _historyFilterToken) return;
        _historyInitialLoading = false;
        _lastGalleryHash = '';
        renderGallery();
      }).catch(function(e) {
        if (filterToken !== _historyFilterToken) return;
        console.error('applyFilters:', e);
        _historyInitialLoading = false;
        _historyLoadError = e && e.message ? e.message : '加载失败';
        renderGallery();
      });
      return;
    }
    _historyInitialLoading = false;
    renderGallery();
  }

function clearFilters() {
    var filterToken = _bumpHistoryFilterToken();
    _galleryFilters = { owner: "all", type: "", style: "" };
    _syncOwnerFilterButtons();
    _syncTypeFilterButtons();
    var el;
    el = document.getElementById("gfStyle");
    if (el) el.value = "";
    _resetHistoryPagingForFilter();
    _historyInitialLoading = true;
    renderGallery();
    _reloadHistoryWindow(false, filterToken).then(function(applied) {
      if (!applied || filterToken !== _historyFilterToken) return;
      _historyInitialLoading = false;
      _lastGalleryHash = '';
      renderGallery();
    }).catch(function(e) {
      if (filterToken !== _historyFilterToken) return;
      console.error('clearFilters:', e);
      _historyInitialLoading = false;
      _historyLoadError = e && e.message ? e.message : '加载失败';
      renderGallery();
    });
  }

function renderGallery() {
    _galleryStore.schedule('renderGallery');
  }

  if (!window.CW) window.CW = {};
  window.CW.applyFilters = applyFilters;
  window.CW.clearFilters = clearFilters;
  window.CW.setHistoryOwnerFilter = setHistoryOwnerFilter;
  window.CW.setHistoryTypeFilter = setHistoryTypeFilter;
  window.CW.closeHistoryTypeMenus = _closeHistoryTypeMenus;
  window.CW.toggleHistoryTypeMenu = _toggleHistoryTypeMenu;
  window.CW.refreshHistoryTypeFilters = function() {
    _syncTypeFilterButtons();
    applyFilters();
  };
  window.CW.delHist = delHist;
  window.CW.openLB = openLB;
  window.CW.openBatchLB = openBatchLB;
  window.CW.openJobLB = openJobLB;
  window.CW.openAssetLB = openAssetLB;
  window.CW.openHistoryLB = openHistoryLB;
  window.CW.toggleAudioCardPreview = toggleAudioCardPreview;
  window.CW.closeLB = closeLB;
  window.CW.downloadLB = downloadLB;
  window.CW.copyLBPrompt = copyLBPrompt;
  window.CW.openLBH3PromptInfo = openLBH3PromptInfo;
  window.CW.closeLBH3PromptInfo = closeLBH3PromptInfo;
  window.CW.copyLBH3Prompt = copyLBH3Prompt;
  window.CW.copyLBAudioLink = copyLBAudioLink;
  window.CW.copyLBMediaUrl = copyLBMediaUrl;
  window.CW.setLBImageZoom = setLBImageZoom;
  window.CW.adjustLBImageZoom = adjustLBImageZoom;
  window.CW.resetLBImageZoom = resetLBImageZoom;
  window.CW.lbNav = lbNav;
  window.CW.enableLBVideoEditor = enableLBVideoEditor;
  window.CW.toggleLBImageExportMenu = toggleLBImageExportMenu;
  window.CW.toggleLBVideoExportMenu = toggleLBVideoExportMenu;
  window.CW.setLBVideoCover = setLBVideoCover;
  window.CW.importLBImage = importLBImage;
  window.CW.importLBVideoFrame = importLBVideoFrame;
  window.CW.saveLBMediaToAssetLibrary = saveLBMediaToAssetLibrary;
  window.CW.toggleLBFavorite = toggleLBFavorite;
  window.CW.showLBOriginalImage = showLBOriginalImage;
  window.CW.restoreLBGeneratedImage = restoreLBGeneratedImage;
	  window.CW.toggleLBCompareImage = toggleLBCompareImage;
	  window.CW.toggleLBShare = toggleLBShare;
	  window.CW.toggleLBShareHome = toggleLBShareHome;
	  window.CW.toggleLBHidden = toggleLBHidden;
	  window.CW.toggleHistoryHidden = toggleHistoryHidden;
	  window.CW.toggleLBProtection = toggleLBProtection;
	  window.CW.toggleHistoryProtection = toggleHistoryProtection;
	  window.CW.deleteCurrentLightboxItem = deleteCurrentLightboxItem;
	  window.CW.getHistoryDetail = getHistoryDetail;
	  window.CW.loadHistory = loadHistory;
  window.CW.onHistoryUpdate = onHistoryUpdate;
  window.CW.scrollHistoryToTop = scrollHistoryToTop;
  // Data-only refresh (no gallery re-render)
  async function loadHistoryNoRender() {
    try {
      var authHeaders = window.CW.auth.getAuthHeaders();
      var scope = _currentHistoryScope();
      var summaryLimit = Math.min(Math.max(_historyNextOffset || 0, HISTORY_PAGE_SIZE), _historyRefreshWindowLimit());
      var params = new URLSearchParams({
        scope: scope,
        limit: String(summaryLimit),
      });
      if (_galleryFilters.type) params.set('workflow_type', _galleryFilters.type);
      const summaryResp = await fetch(`${API}/api/history/summary?${params.toString()}`, { headers: Object.assign({}, authHeaders) });
      const summary = await _historyJsonOrThrow(summaryResp, '检查历史');
      if (summary.signature === _historyDataSignature && Number(summary.total || 0) === _historyTotal) return false;
      await _reloadHistoryWindow(false);
      return true;
    } catch (e) { console.error("loadHistoryNoRender:", e); }
    return false;
  }
	  window.CW.loadHistoryNoRender = loadHistoryNoRender;
	  window.CW.loadMoreHistory = _loadMoreHistory;
	  window.CW.renderGallery = renderGallery;
	  window.CW.forceGalleryRerender = function() {
	    _galleryStore.schedule('forceGalleryRerender', { force: true });
  };
  window.CW.galleryStore = _galleryStore;
  window.CW._renderJobCard = _renderJobCard;
  window.CW._patchJobCard = _patchJobCard;
  window.CW._onJobDone = _onJobDone;
  window.CW._onJobError = _onJobError;

  function _focusNativePushCard(jobId) {
    renderGallery(true);
    var cards = document.querySelectorAll('[data-job-id]');
    for (var i = 0; i < cards.length; i++) {
      if (String(cards[i].getAttribute('data-job-id') || '') !== jobId) continue;
      cards[i].scrollIntoView({ behavior: 'smooth', block: 'center' });
      cards[i].classList.add('active-filter-card');
      setTimeout(function(card) { card.classList.remove('active-filter-card'); }, 2400, cards[i]);
      break;
    }
  }

  function openNativePushTarget(detail) {
    detail = detail || {};
    if (String(detail.ez_push || '') !== 'job' || !detail.job_id) return;
    if (!(window.CW && CW.auth && CW.auth.getCurrentUser && CW.auth.getCurrentUser())) {
      window.__EZ_PENDING_PUSH__ = detail;
      return;
    }
    var jobId = String(detail.job_id);
    var item = (historyItems || []).find(function(entry) {
      return String(entry && entry.id || '') === jobId || String(entry && entry.batch_id || '') === jobId;
    });
    var target = item && item.filename ? Promise.resolve(item) : getHistoryDetail(jobId);
    Promise.resolve(target).then(function(resolvedItem) {
      item = resolvedItem || item;
      if (item && item.filename) {
        var lightboxItems = (historyItems || []).some(function(entry) {
          return String(entry && entry.id || '') === String(item.id || '');
        }) ? historyItems : [item];
        openHistoryLB(item, null, lightboxItems);
        return;
      }
      _focusNativePushCard(jobId);
    }).catch(function(err) {
      console.warn('open native push target failed:', err && err.message ? err.message : err);
      _focusNativePushCard(jobId);
    });
  }

  window.CW.openNativePushTarget = openNativePushTarget;
  window.addEventListener('ezNativePushOpened', function(event) {
    openNativePushTarget(event && event.detail);
  });
  if (window.__EZ_PENDING_PUSH__ && window.CW.auth && window.CW.auth.getCurrentUser && window.CW.auth.getCurrentUser()) {
    openNativePushTarget(window.__EZ_PENDING_PUSH__);
    delete window.__EZ_PENDING_PUSH__;
  }
  _bindHistoryBackTopButton();

  // 如果页面已登录但历史还没进来，兜底再拉一次
  setTimeout(function() {
    if (window.CW.auth && window.CW.auth.getCurrentUser && window.CW.auth.getCurrentUser() && historyItems.length === 0) {
      loadHistory();
    }
  }, 1500);

})();
