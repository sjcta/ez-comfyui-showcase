// nodes.js — 节点管理模块
// 用于管理 ComfyUI 运行节点（本地/SSH/HTTP）

(function () {
  'use strict';
  var A = window.__APP__ || {};
  var $ = A.$, $$ = A.$$, escH = A.escH, escA = A.escA;
  var API = A.API;

  function authFetch(url, opts) {
    if (window.CW && CW.auth && typeof CW.auth.apiFetch === 'function') {
      return CW.auth.apiFetch(url, opts);
    }
    return fetch(url, opts);
  }

  // ─── 模块级常量 ───
  var STATUS_LABELS = { running: '忙碌中', idle: '待机中', dead: '宕机', offline: '未启动' };
  var DOT_COLORS = { running: 'dot-orange', idle: 'dot-green', dead: 'dot-red', offline: 'dot-gray' };
  var QUEUE_VAL = function(inst) { return (inst.status === 'offline' || inst.status === 'dead') ? '-' : (inst.queue || 0); };
  // A/B/H3 are internal routing names. The product-level status indicator uses
  // resource zones P/V, so device management should expose the matching labels
  // without changing the internal names used by start/stop/retry APIs.
  var PRODUCT_INSTANCE_NAMES = { A: 'P1', B: 'P2', H3: 'V' };
  function _instanceDisplayName(inst) {
    inst = inst || {};
    if (inst.display_name) return String(inst.display_name);
    var internalName = String(inst.name || inst.id || '').trim();
    return PRODUCT_INSTANCE_NAMES[internalName.toUpperCase()] || internalName;
  }
  var _accessPointTab = 'all';

  // ─── 共享工具函数 ───
  async function _fetchNodeStatus(nid) {
    var r = await authFetch(API + '/api/nodes');
    var d = await r.json();
    if (!d.ok) return null;
    for (var ni = 0; ni < (d.data || []).length; ni++) {
      if (d.data[ni].id === nid) return d.data[ni];
    }
    return null;
  }

  function _buildInstanceActions(inst, nid, iid, instUrl) {
    var html = '';
    if (inst.status !== 'offline' && inst.http_up) {
      html += '<a class="wf-mgr-btn btn-open" href="' + escA(instUrl) + '" target="_blank">' + CW.icon('send') + ' 打开</a>';
    }
    if (inst.status === 'running' || inst.status === 'idle') {
      html += '<button class="wf-mgr-btn btn-stop" onclick="CW.stopInstance(\'' + escA(nid) + '\',\'' + escA(iid) + '\')">■ 停止</button>';
    } else {
      var isDead = inst.status === 'dead';
      var fnName = isDead ? 'forceRestartInstance' : 'startInstance';
      var btnText = isDead ? '强制重启' : '启动';
      html += '<button class="wf-mgr-btn btn-start" onclick="CW.' + fnName + '(\'' + escA(nid) + '\',\'' + escA(iid) + '\')">' + btnText + '</button>';
    }
    return html;
  }

  function _buildInstanceRow(inst, nid, instUrl) {
    var qVal = QUEUE_VAL(inst);
    return '<div class="device-instance-row" data-iid="' + escA(inst.id) + '">'
      + '<span class="dih-col dih-name"><span class="node-status-dot ' + DOT_COLORS[inst.status] + '"></span>' + escH(_instanceDisplayName(inst)) + '</span>'
      + '<span class="dih-col dih-port">' + inst.port + '</span>'
      + '<span class="dih-col dih-status">' + STATUS_LABELS[inst.status] + '</span>'
      + '<span class="dih-col dih-queue">' + qVal + '</span>'
      + '<span class="dih-col dih-actions">' + _buildInstanceActions(inst, nid, inst.id, instUrl) + '</span></div>';
  }

  // ─── 加载节点列表 ───
  async function loadNodes() {
    var cont = $('#deviceListContainer');
    if (!cont) return;
    cont.innerHTML = '<div class="dim-tag">加载中...</div>';
    try {
      var r = await authFetch(API + '/api/nodes');
      if (r.status === 401) {
        cont.innerHTML = '<div class="dim-tag">请先登录后查看设备</div>';
        return;
      }
      var d = await r.json();
      if (!d.ok) throw new Error(d.error || '加载失败');
      renderNodes(d.data);
    } catch (e) {
      cont.innerHTML = '<span class="wf-err-tag">加载失败: ' + escH(e.message) + '</span>';
    }
  }

  function renderNodes(nodes) {
    var cont = $('#deviceListContainer');
    if (!cont) return;
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    var isAdmin = !!(currentUser && currentUser.role === 'admin');
    if (!nodes || !nodes.length) {
      cont.innerHTML = '<div class="dim-tag">暂无设备，点击上方“添加设备”开始</div>';
      return;
    }
    var html = '';
    for (var n of nodes) {
      var connLabel = { local: '本机', 'remote-ssh': '本地网络', 'remote-http': '远端' }[n.connection] || n.connection;
      var connColor = { local: 'conn-local', 'remote-ssh': 'conn-ssh', 'remote-http': 'conn-http' }[n.connection] || '';
      html += '<div class="device-card" data-nid="' + escA(n.id) + '">';
      // Header
      var connected = (n.connected !== false);
      html += '<div class="device-card-header">';
      html += '<span class="device-card-title"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="2" y="3" width="20" height="14" rx="2" ry="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg> ' + escH(n.name) + ' <span class="node-conn-tag ' + connColor + '">' + escH(connLabel) + '</span></span>';
      html += '<button class="wf-mgr-btn device-status-toggle' + (connected ? ' btn-start' : ' btn-stop') + '" onclick="CW.toggleDeviceConnection(\'' + n.id + '\',' + connected + ')">' + (connected ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--green)" stroke-width="2" stroke-linecap="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg> 已连接' : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--red)" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg> 已断开') + '</button>';
      html += '</div>';
      // Address + SSH info
      html += '<div class="device-card-meta">';
      html += '<span class="device-card-addr">' + escH(n.host || '') + (n.instances ? ' · ' + n.instances.length + ' 个实例' : '') + '</span>';
      if (isAdmin || n.shared) {
        html += '<span class="device-card-addr">' + (n.shared ? '共享设备' : '私有设备') + '</span>';
      }
      if (n.connection === 'remote-ssh') {
      // SSH moved to footer
      }
      html += '</div>';
      // Instances table
      if (n.instances && n.instances.length) {
        html += '<div class="device-instance-header">';
        html += '<span class="dih-col dih-name">实例</span>';
        html += '<span class="dih-col dih-port">端口</span>';
        html += '<span class="dih-col dih-status">状态</span>';
        html += '<span class="dih-col dih-queue">队列</span>';
        html += '<span class="dih-col dih-actions">操作</span>';
        html += '</div>';
        for (var inst of n.instances) {
          if (!inst.enabled && inst.enabled !== undefined) continue;
          var instUrl = (n.access && n.access.url || 'http://' + n.host + ':{port}').replace('{port}', inst.port);
          html += _buildInstanceRow(inst, n.id, instUrl);
        }
      }
      // Footer actions
      html += '<div class="device-card-footer">';
      if (isAdmin && n.connection === 'remote-ssh') {
        html += "<button class=\"wf-mgr-btn\" onclick='CW.showSshInfo(\"" + n.id + "\")' title=\"SSH 连接信息\">" + CW.icon('settings') + ' SSH</button>';
      }
      if (n.connection === 'remote-ssh') {
      // SSH moved to footer
      }
      if (isAdmin) {
        html += '<button class="wf-mgr-btn" onclick="CW.testNode(\'' + n.id + '\')">' + CW.icon('search') + ' 连通测试</button>';
      }

      if (n.can_manage) {
        html += '<button class="wf-mgr-btn" onclick="CW.openDeviceEditor(\'' + n.id + '\')">' + CW.icon('pencil') + ' 编辑</button>';
        html += '<button class="wf-mgr-btn danger" onclick="CW.deleteNode(\'' + n.id + '\')">' + CW.icon('trash-2') + ' 删除</button>';
      }
      html += '</div></div>';
    }
    cont.innerHTML = html;
  }

  function _providerStatusLabel(status) {
    return {
      available: '可用',
      unverified: '未验证',
      needs_attention: '需要处理',
    }[status] || status || '未知';
  }

  function _providerStatusClass(status) {
    return status === 'available' ? 'provider-ok' : (status === 'needs_attention' ? 'provider-error' : 'provider-pending');
  }

  function _providerAuthLabel(mode) {
    return {token_plan: 'Token Plan（原 Coding Plan）', payg: '普通 API / 按量', dual: '普通 API + Token Plan', unknown: 'Key 类型待识别'}[mode] || 'Key 类型待识别';
  }

  function _providerRegionLabel(region) {
    return {cn: '国内接口', global: '海外接口'}[region] || '接口地址自动探测';
  }

  var PROVIDER_CAPABILITIES = [
    {model: 'MiniMax-H3', capability: 'multimodal_video', name: 'MiniMax H3 · 多模态视频', summary: '文生 / 首尾帧 / 图视频音频参考 · 4–15 秒 · 768P/2K · 仅普通 API', icon: 'video', authModes: ['payg']},
    {model: 'MiniMax-Hailuo-2.3', capability: 'image_to_video', name: 'Hailuo 2.3 · 图生视频', summary: '1 张参考图 · 6/10 秒 · 768P/1080P · Token Plan 需视频权益', icon: 'video', authModes: ['token_plan', 'payg'], tokenPlanQuotaModel: 'video'},
    {model: 'image-01', capability: 'text_to_image', name: 'Image 01 · 图片生成', summary: '文生图 · 可选人物参考 · 8 种比例', icon: 'image', authModes: ['token_plan', 'payg']},
    {model: 'speech-2.8-hd', capability: 'text_to_speech', name: 'Speech 2.8 HD · 语音合成', summary: '文字转语音 · 情绪与语速控制 · MP3', icon: 'mic', authModes: ['token_plan', 'payg']},
    {model: 'music-3.0', capability: 'text_to_music', name: 'Music 3.0 · 音乐生成', summary: '仅限 2026-08-20 前已有付费 API 权限的账号 · MP3', icon: 'audio-wave', authModes: ['token_plan', 'payg']}
  ];

  function _providerConfiguredModes(conn) {
    var modes = conn && Array.isArray(conn.auth_modes) ? conn.auth_modes.slice() : [];
    if (!modes.length && conn && conn.auth_mode === 'dual') modes = ['payg', 'token_plan'];
    if (!modes.length && conn && ['payg', 'token_plan'].indexOf(conn.auth_mode) >= 0) modes = [conn.auth_mode];
    return modes;
  }

  function _providerCapabilityDenial(conn, cap) {
    var statuses = conn && conn.capability_status;
    var state = statuses && statuses[cap.capability];
    return state && state.available === false ? state : null;
  }

  function _providerCapabilityDenialReason(denial, cap) {
    if (cap.capability === 'text_to_music' && denial.code === 'capability_unavailable') {
      return '当前账号未获 Music API 权限';
    }
    return denial.message || '当前账号未获该 API 能力';
  }

  function _providerTokenPlanEntitlement(conn, cap, usageMap) {
    if (!cap.tokenPlanQuotaModel) return true;
    var usage = (usageMap || {})[conn.id] || {};
    var remote = (usage.remote_by_auth_mode || {}).token_plan || usage.remote || {};
    if (remote.status !== 'available') return null;
    var item = (remote.items || []).find(function(entry) {
      return entry && entry.model === cap.tokenPlanQuotaModel;
    });
    if (!item) return false;
    return Math.max(Number(item.total || 0), Number(item.weekly_total || 0), Number(item.remaining || 0)) > 0;
  }

  function _providerSupportsMode(conn, cap, mode, usageMap) {
    if (_providerConfiguredModes(conn).indexOf(mode) < 0) return false;
    if (_providerCapabilityDenial(conn, cap)) return false;
    if (mode === 'token_plan' && _providerTokenPlanEntitlement(conn, cap, usageMap) === false) return false;
    return true;
  }

  function _providerCapabilityState(connections, conn, cap, cards, usageMap) {
    var denial = _providerCapabilityDenial(conn, cap);
    if (denial) return {disabled: true, reason: _providerCapabilityDenialReason(denial, cap)};
    var modes = _providerConfiguredModes(conn);
    var selectedMode = cap.authModes.find(function(mode) { return _providerSupportsMode(conn, cap, mode, usageMap); });
    if (!selectedMode) {
      if (modes.indexOf('token_plan') >= 0 && cap.tokenPlanQuotaModel && _providerTokenPlanEntitlement(conn, cap, usageMap) === false) {
        return {disabled: true, reason: '当前 Token Plan 未返回视频权益'};
      }
      return {disabled: true, reason: cap.authModes[0] === 'payg' ? '需要普通 API Key' : '需要 Token Plan 或普通 API Key'};
    }
    var preferredMode = cap.authModes[0];
    var preferredAvailable = connections.some(function(item) {
      return _providerSupportsMode(item, cap, preferredMode, usageMap);
    });
    if (preferredAvailable && selectedMode !== preferredMode) {
      return {disabled: true, reason: '已有 Token Plan 接入点'};
    }
    var cardHere = cards.find(function(card) {
      return card.connection_id === conn.id && card.model === cap.model;
    });
    if (cardHere && cardHere.available === false) {
      return {disabled: true, reason: cardHere.availability_reason || '当前卡片不可用'};
    }
    if (cardHere && cardHere.enabled !== false && cardHere.available !== false) {
      return {enabled: true, mode: selectedMode, card: cardHere};
    }
    var enabledElsewhere = cards.some(function(card) {
      return card.model === cap.model && card.enabled !== false && card.available !== false && card.connection_id !== conn.id;
    });
    if (enabledElsewhere) return {disabled: true, reason: '该模型已在其他接入点启用'};
    if (cardHere) return {stopped: true, mode: selectedMode, card: cardHere};
    return {mode: selectedMode};
  }

  async function loadProviderConnections() {
    var cont = $('#providerListContainer');
    if (!cont) return;
    cont.innerHTML = '<div class="dim-tag">加载 API 服务中...</div>';
    try {
      var results = await Promise.all([
        authFetch(API + '/api/me/provider-connections'),
        authFetch(API + '/api/me/generation-cards')
      ]);
      if (results[0].status === 401) {
        cont.innerHTML = '<div class="dim-tag">请先登录后管理 API 服务</div>';
        return;
      }
      var connections = await results[0].json();
      var cards = await results[1].json();
      var usagePairs = await Promise.all((connections.items || []).map(async function(conn) {
        try {
          var response = await authFetch(API + '/api/me/provider-connections/' + encodeURIComponent(conn.id) + '/usage');
          return [conn.id, response.ok ? await response.json() : null];
        } catch (_) { return [conn.id, null]; }
      }));
      var usageMap = {};
      usagePairs.forEach(function(pair) { usageMap[pair[0]] = pair[1]; });
      renderProviderConnections(connections.items || [], cards.items || [], usageMap);
    } catch (e) {
      cont.innerHTML = '<span class="wf-err-tag">API 服务加载失败: ' + escH(e.message || '未知错误') + '</span>';
    }
  }

  function renderProviderConnections(connections, cards, usageMap) {
    var cont = $('#providerListContainer');
    if (!cont) return;
    if (!connections.length) {
      cont.innerHTML = '<div class="provider-empty"><div class="provider-empty-icon">' + CW.icon('lock') + '</div><strong>还没有 API 接入点</strong><span>添加自己的 MiniMax API Key 后，启用云端生成卡片。</span><button class="wf-mgr-gold-btn" onclick="CW.openProviderConnectionEditor()">添加 MiniMax API</button></div>';
      return;
    }
    var html = '';
    connections.forEach(function(conn) {
      var connCards = cards.filter(function(card) { return card.connection_id === conn.id; });
      var usage = (usageMap || {})[conn.id] || {};
      var local = usage.local || {};
      var remote = usage.remote || {};
      var quotaSummary = (remote.items || []).filter(function(item) { return Number(item.total || 0) > 0; }).map(function(item) {
        var name = {general: '文本', video: '视频', image: '图片', speech: '语音', music: '音乐'}[item.model] || item.model;
        return name + ' ' + Number(item.remaining || 0) + '/' + Number(item.total || 0);
      }).join(' · ');
      html += '<article class="provider-card" data-provider-id="' + escA(conn.id) + '">';
      html += '<div class="provider-card-head"><div><div class="provider-card-title">' + CW.icon('lock') + ' ' + escH(conn.display_name) + '</div><div class="provider-card-subtitle">MiniMax · ' + escH(conn.secret_hint || 'Key 已加密') + '</div></div>';
      html += '<span class="provider-status ' + _providerStatusClass(conn.status) + '">' + escH(_providerStatusLabel(conn.status)) + '</span></div>';
      if (conn.last_error_message) html += '<div class="provider-error-note">' + escH(conn.last_error_message) + '</div>';
      var configuredModes = _providerConfiguredModes(conn);
      var keyMeta = configuredModes.length ? configuredModes.map(_providerAuthLabel).join(' + ') : '未配置 Key';
      var enabledNames = PROVIDER_CAPABILITIES.filter(function(cap) {
        return _providerCapabilityState(connections, conn, cap, cards, usageMap).enabled;
      }).map(function(cap) { return cap.name.split(' · ')[0]; });
      html += '<div class="provider-card-meta"><span>' + escH(enabledNames.length ? enabledNames.join(' · ') : '尚未启用模型') + '</span><span>' + escH(keyMeta) + '</span><span>' + escH(_providerRegionLabel(conn.region)) + '</span></div>';
      html += '<div class="provider-usage-strip"><div><strong>' + Number(local.total || 0) + '</strong><small>EZ 提交</small></div><div><strong>' + Number(local.done || 0) + '</strong><small>已完成</small></div><div><strong>' + Number(local.active || 0) + '</strong><small>处理中</small></div><div><strong>' + Number(local.error || 0) + '</strong><small>失败</small></div></div>';
      html += '<div class="provider-quota-note ' + (remote.status === 'available' ? 'is-live' : '') + '">' + CW.icon(remote.status === 'available' ? 'check-circle' : 'info') + '<span><strong>' + (remote.status === 'available' ? '官方 Token Plan 额度已读取' : (conn.auth_mode === 'payg' ? '按量余额请在 MiniMax 控制台查看' : '官方额度暂不可读')) + '</strong><small>' + escH(quotaSummary || remote.message || '查询失败不会阻止任务提交') + '</small></span></div>';
      html += '<div class="provider-capability-list">';
      PROVIDER_CAPABILITIES.forEach(function(cap) {
        var availability = _providerCapabilityState(connections, conn, cap, cards, usageMap);
        var modeLabel = availability.mode ? (' · ' + _providerAuthLabel(availability.mode)) : '';
        html += '<div class="provider-capability-row' + (availability.disabled || availability.stopped ? ' is-disabled' : '') + '"><div class="provider-capability-copy"><span class="provider-capability-icon">' + CW.icon(cap.icon) + '</span><span><strong>' + escH(cap.name) + '</strong><small>' + escH(cap.summary + modeLabel) + '</small></span></div>';
        if (availability.disabled) {
          html += '<span class="provider-disabled-badge">' + escH(availability.reason) + '</span>';
        } else if (availability.card) {
          var enabled = !!availability.enabled;
          html += '<button type="button" class="provider-capability-toggle ' + (enabled ? 'is-on' : 'is-off') + '" aria-pressed="' + (enabled ? 'true' : 'false') + '" aria-label="' + escA((enabled ? '停用 ' : '启用 ') + cap.name) + '" title="' + escA(enabled ? '当前已启用，点击停用；不会删除连接或历史任务' : '当前已停用，点击重新启用') + '" onclick="CW.setProviderCardEnabled(\'' + escA(availability.card.id) + '\',' + (!enabled) + ',this)"><span class="provider-toggle-dot"></span>' + (enabled ? '停用' : '启用') + '</button>';
        } else html += '<button class="wf-mgr-btn btn-start" onclick="CW.enableProviderCard(\'' + escA(conn.id) + '\',\'' + escA(cap.model) + '\')">启用</button>';
        html += '</div>';
      });
      html += '</div><div class="provider-card-footer">';
      if (usage.billing_url) html += '<a class="wf-mgr-btn" href="' + escA(usage.billing_url) + '" target="_blank" rel="noopener">MiniMax 控制台</a>';
      html += '<button class="wf-mgr-btn" onclick="CW.openProviderConnectionEditor(\'' + escA(conn.id) + '\')">' + CW.icon('pencil') + ' 管理 Key</button>';
      html += '<button class="wf-mgr-btn" onclick="CW.testProviderConnection(\'' + escA(conn.id) + '\')">' + CW.icon('refresh-cw') + ' 刷新连接/额度</button>';
      html += '<button class="wf-mgr-btn danger" onclick="CW.deleteProviderConnection(\'' + escA(conn.id) + '\')">' + CW.icon('trash-2') + ' 删除</button>';
      html += '</div></article>';
    });
    cont.innerHTML = html;
  }

  function _providerTestMessage(data) {
    var test = data && data.test;
    var keys = test && test.keys;
    if (keys && typeof keys === 'object') {
      var labels = {payg: '普通 API', token_plan: 'Token Plan'};
      var parts = Object.keys(keys).map(function(mode) {
        var item = keys[mode] || {};
        var status = item.status === 'available' ? '可用' : (item.status === 'needs_attention' ? '需处理' : '未验证');
        return (labels[mode] || mode) + '：' + status;
      });
      if (parts.length) return '已保存并完成探测：' + parts.join(' · ') + '。额度查询仅作提示，仍可提交任务。';
    }
    if (test && test.auth_mode) return '已识别为 ' + _providerAuthLabel(test.auth_mode) + '，连接已保存；额度查询仅作提示，仍可提交任务。';
    return test && test.error_message ? test.error_message : '连接已保存；额度查询仅作提示，仍可提交任务。';
  }

  function previewProviderKeyKind(value) {
    var hint = $('#providerKeyDetection');
    if (!hint) return;
    var key = String(value || '').trim().toLowerCase();
    if (key.indexOf('sk-cp') === 0) {
      hint.textContent = '已识别：Token Plan API。保存后仍会通过官方模型列表接口验证。';
      hint.className = 'provider-key-detection is-token-plan';
    } else if (key.indexOf('sk-api') === 0) {
      hint.textContent = '已识别：普通 API / 按量计费。保存后仍会通过官方模型列表接口验证。';
      hint.className = 'provider-key-detection is-payg';
    } else if (key) {
      hint.textContent = 'Key 类型暂未识别，保存后由服务器验证；不符合公开前缀的 Key 可能无法自动匹配任务。';
      hint.className = 'provider-key-detection is-attention';
    } else {
      hint.textContent = '保存后会自动识别 Key 类型，并探测国内/海外连接地址。';
      hint.className = 'provider-key-detection';
    }
  }

  async function openProviderConnectionEditor(connectionId) {
    var modal = $('#providerConnectionModal');
    var form = $('#providerConnectionForm');
    if (form) form.reset();
    if (form) form.dataset.connectionId = connectionId || '';
    var title = $('#providerConnectionModalTitle');
    if (title) title.textContent = connectionId ? '管理 MiniMax API' : '添加 MiniMax API';
    if (form && form.elements.api_key) form.elements.api_key.required = !connectionId;
    previewProviderKeyKind('');
    var message = $('#providerConnectionFormMessage');
    if (message) message.textContent = '';
    if (modal) modal.classList.add('open');
    if (connectionId) {
      try {
        var response = await authFetch(API + '/api/me/provider-connections/' + encodeURIComponent(connectionId));
        var data = await response.json();
        if (!response.ok) throw new Error(data.detail || '加载连接失败');
        var connection = data.connection || {};
        if (form.elements.display_name) form.elements.display_name.value = connection.display_name || '';
        if (form.elements.asset_consent) form.elements.asset_consent.checked = !!connection.asset_consent;
        var modes = _providerConfiguredModes(connection);
        var status = connection.status === 'available' ? '可用' : (connection.status === 'needs_attention' ? '需要处理' : '未验证');
        var hint = $('#providerKeyDetection');
        if (hint) {
          hint.textContent = modes.length ? ('当前接入点：' + modes.map(function(mode) { return _providerAuthLabel(mode); }).join(' + ') + ' · ' + status + (modes.length > 1 ? '。这是旧版双 Key 连接；输入新 Key 并保存后将恢复为单 Key 卡片。' : '。输入新 Key 可替换当前凭证。')) : '当前未配置可用 Key。';
          hint.className = 'provider-key-detection' + (connection.status === 'needs_attention' ? ' is-attention' : '');
        }
      } catch (e) {
        if (message) message.textContent = e.message || '加载连接失败';
      }
    }
  }

  function closeProviderConnectionEditor() {
    var modal = $('#providerConnectionModal');
    if (modal) modal.classList.remove('open');
  }

  async function saveProviderConnection() {
    var form = $('#providerConnectionForm');
    if (!form) return;
    var name = form.elements.display_name && form.elements.display_name.value.trim();
    var connectionId = form.dataset.connectionId || '';
    var apiKey = form.elements.api_key && form.elements.api_key.value.trim();
    var message = $('#providerConnectionFormMessage');
    if (!name || (!connectionId && !apiKey)) {
      if (message) message.textContent = connectionId ? '请填写连接名称；如需替换 Key，请粘贴新的 API Key' : '请填写连接名称和 API Key';
      return;
    }
    var buttons = form.closest('.v4-card') ? form.closest('.v4-card').querySelectorAll('button') : [];
    buttons.forEach(function(btn) { btn.disabled = true; });
    if (message) message.textContent = '正在保存并测试连接...';
    try {
      var response = await authFetch(connectionId ? API + '/api/me/provider-connections/' + encodeURIComponent(connectionId) : API + '/api/me/provider-connections', {
        method: connectionId ? 'PATCH' : 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({provider: 'minimax', display_name: name, api_key: apiKey || undefined, replace_credentials: !!(connectionId && apiKey), asset_consent: !!(form.elements.asset_consent && form.elements.asset_consent.checked)})
      });
      var data = await response.json();
      if (!response.ok) throw new Error(data.detail || data.error || '保存失败');
      if (message) message.textContent = _providerTestMessage(data);
      if (form.elements.api_key) form.elements.api_key.value = '';
      await loadProviderConnections();
      switchAccessPointTab('api');
      setTimeout(closeProviderConnectionEditor, 800);
    } catch (e) {
      if (message) message.textContent = e.message || '保存失败';
    } finally {
      buttons.forEach(function(btn) { btn.disabled = false; });
    }
  }

  async function testProviderConnection(connectionId) {
    try {
      var response = await authFetch(API + '/api/me/provider-connections/' + encodeURIComponent(connectionId) + '/test', {method: 'POST'});
      var data = await response.json();
      if (!response.ok) throw new Error(data.detail || '测试失败');
      await loadProviderConnections();
      if (window.CW && CW.toast) CW.toast((data.test && data.test.error_message) || '连接测试完成', data.test && data.test.error_code ? 'warn' : 'success');
    } catch (e) { if (window.CW && CW.toast) CW.toast(e.message || '测试失败', 'error'); }
  }

  async function enableProviderCard(connectionId, model) {
    try {
      var response = await authFetch(API + '/api/me/generation-cards', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({connection_id: connectionId, model: model || 'MiniMax-Hailuo-2.3'})
      });
      var data = await response.json();
      if (!response.ok) throw new Error(data.detail || '启用卡片失败');
      await loadProviderConnections();
      if (window.CW && CW.loadWorkflows) CW.loadWorkflows();
      if (window.CW && CW.toast) CW.toast('云端生成卡片已启用', 'success');
    } catch (e) { if (window.CW && CW.toast) CW.toast(e.message || '启用失败', 'error'); }
  }

  async function setProviderCardEnabled(cardId, enabled, button) {
    if (button) button.disabled = true;
    try {
      var response = await authFetch(API + '/api/me/generation-cards/' + encodeURIComponent(cardId), {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({enabled: !!enabled})
      });
      var data = await response.json();
      if (!response.ok) throw new Error(data.detail || (enabled ? '启用失败' : '停用失败'));
      await loadProviderConnections();
      if (window.CW && CW.loadWorkflows) await CW.loadWorkflows();
      if (window.CW && CW.toast) CW.toast(enabled ? '云端生成卡片已启用' : '云端生成卡片已停用；连接与历史任务保持不变', 'success');
    } catch (e) {
      if (button) button.disabled = false;
      if (window.CW && CW.toast) CW.toast(e.message || (enabled ? '启用失败' : '停用失败'), 'error');
    }
  }

  async function deleteProviderConnection(connectionId) {
    if (!window.confirm('删除后将无法继续使用此 API 连接，历史任务仍会保留。确定删除吗？')) return;
    try {
      var response = await authFetch(API + '/api/me/provider-connections/' + encodeURIComponent(connectionId), {method: 'DELETE'});
      var data = await response.json();
      if (!response.ok) throw new Error(data.detail || '删除失败');
      await loadProviderConnections();
      if (window.CW && CW.loadWorkflows) CW.loadWorkflows();
    } catch (e) { if (window.CW && CW.toast) CW.toast(e.message || '删除失败', 'error'); }
  }

  // ─── 设备编辑器 ───
  function openDeviceEditor(nid) {
    var modal = $('#deviceEditModal');
    var title = document.getElementById('v4DeviceEditTitle');
    var form = document.getElementById('v4DeviceEditForm');
    if (!modal || !form) return;
    title.textContent = nid ? '编辑设备' : '添加设备';
    form.dataset.nid = nid || '';
    form.reset();
    if (nid) {
      authFetch(API + '/api/nodes/' + encodeURIComponent(nid))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (!d.ok) throw new Error(d.error);
          fillDeviceForm(d.data);
        })
        .catch(function (e) { alert('加载设备失败: ' + e.message); });
    }
    // Auto-fill access_url when host changes
    if (!nid) {
      var hostEl = form.elements['host'];
      var urlEl = form.elements['access_url'];
      if (hostEl && urlEl) {
        hostEl.oninput = function() {
          var h = hostEl.value.trim();
          urlEl.value = h ? 'http://' + h + ':{port}' : 'http://{host}:{port}';
        };
      }
    }
    onDevConnChange();
    modal.classList.add('open');
  }

  function fillDeviceForm(data) {
    var f = document.getElementById('v4DeviceEditForm');
    if (!f) return;
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    var isAdmin = !!(currentUser && currentUser.role === 'admin');
    setFormVal(f, 'name', data.name || '');
    setFormVal(f, 'host', data.host || '');
    setFormVal(f, 'connection', data.connection || 'remote-ssh');
    setFormVal(f, 'labels', (data.labels || []).join(','));
    setFormVal(f, 'access_url', (data.access && data.access.url) || ('http://' + (data.host || '{host}') + ':{port}'));
    var ssh = data.ssh_config || {};
    setFormVal(f, 'ssh_user', ssh.user || 'root');
    setFormVal(f, 'ssh_port', ssh.port || 22);
    setFormVal(f, 'ssh_auth', ssh.auth || 'password');
    setFormVal(f, 'ssh_password', ssh.password || '');
    setFormVal(f, 'ssh_key_path', ssh.key_path || '');
    var scanRange = data.scan_ports && data.scan_ports.range;
    setFormVal(f, 'preset_ports', scanRange || '8190,8189');
    setFormVal(f, 'preset_wf_dirs', (data.workflow_dirs || []).join(','));
    setFormVal(f, 'shared', !!data.shared);
    if (f.elements.shared) f.elements.shared.disabled = !isAdmin;
    var instList = document.getElementById('deviceEditInstances');
    var instSection = document.getElementById('devInstSection');
    if (instSection && data.instances && data.instances.length) {
      instSection.style.display = '';
      if (instList) {
        instList.innerHTML = '';
        for (var inst of data.instances) {
          var tag = document.createElement('span');
          tag.className = 'de-inst-tag';
          tag.textContent = _instanceDisplayName(inst) + ':' + inst.port;
          instList.appendChild(tag);
        }
      }
    } else if (instSection) {
      instSection.style.display = 'none';
    }
    onDevConnChange();
    onDevSshAuthChange();
  }

  function setFormVal(form, name, val) {
    var el = form.elements[name];
    if (!el) return;
    if (el.type === 'checkbox') el.checked = !!val;
    else el.value = val != null ? val : '';
  }

  function onDevConnChange() {
    var f = document.getElementById('v4DeviceEditForm');
    if (!f) return;
    var conn = f.elements['connection'] && f.elements['connection'].value;
    var sshSec = $('#devSshSection');
    if (sshSec) sshSec.style.display = (conn === 'remote-ssh') ? '' : 'none';
  }

  function onDevSshAuthChange() {
    var f = document.getElementById('v4DeviceEditForm');
    if (!f) return;
    var auth = f.elements['ssh_auth'] && f.elements['ssh_auth'].value;
    var pwRow = $('#devSshPwRow');
    var keyRow = $('#devSshKeyRow');
    if (pwRow) pwRow.style.display = (auth === 'password') ? '' : 'none';
    if (keyRow) keyRow.style.display = (auth === 'key') ? '' : 'none';
  }

  async function saveDevice() {
    var modal = $('#deviceEditModal');
    var form = document.getElementById('v4DeviceEditForm');
    if (!form) return;
    var nid = form.dataset.nid || '';
    var data = {};
    for (var el of form.elements) {
      if (!el.name || el.disabled) continue;
      if (el.type === 'checkbox') data[el.name] = el.checked;
      else if (el.type === 'number') data[el.name] = parseFloat(el.value) || 0;
      else data[el.name] = el.value;
    }
    if (typeof data.labels === 'string') data.labels = data.labels.split(',').map(function (s) { return s.trim(); }).filter(Boolean);
    if (data.preset_ports) {
      var ports = data.preset_ports.split(',').map(function(s) { return parseInt(s.trim()); }).filter(Number);
      if (ports.length >= 2) {
        var min = Math.min.apply(null, ports), max = Math.max.apply(null, ports);
        data.scan_ports = { range: min + '-' + max, extra: [] };
      } else if (ports.length === 1) {
        data.scan_ports = { range: ports[0] + '-' + (ports[0] + 10), extra: [] };
      }
      // Create instances from preset ports (only when adding new device)
      if (!data.instances || !data.instances.length) {
        data.instances = [];
        var names = ['A','B','C','D','E','F','G','H'];
        for (var pi = 0; pi < ports.length && pi < names.length; pi++) {
          data.instances.push({
            id: 'inst-' + names[pi].toLowerCase(),
            name: names[pi],
            port: ports[pi],
            service: 'comfyui-' + names[pi].toLowerCase(),
            enabled: true,
            max_concurrent: 1,
            sort_order: pi + 1
          });
        }
      }
    }
    delete data.preset_ports;
    if (data.connection === 'remote-ssh') {
      data.ssh_config = {
        user: data.ssh_user || '',
        port: parseInt(data.ssh_port) || 22,
        auth: data.ssh_auth || 'password',
      };
      if (data.ssh_auth === 'password') data.ssh_config.password = data.ssh_password || '';
      else data.ssh_config.key_path = data.ssh_key_path || '';
    }
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    if (!(currentUser && currentUser.role === 'admin')) delete data.shared;
    // Parse workflow_dirs from comma-separated field
    if (data.preset_wf_dirs) {
      data.workflow_dirs = data.preset_wf_dirs.split(',').map(function(s) { return s.trim(); }).filter(Boolean);
      if (data.workflow_dirs.length === 0) delete data.workflow_dirs;
    }
    data.access = { url: data.access_url || ('http://' + (data.host || '{host}') + ':{port}'), type: 'direct' };
    for (var k of ['ssh_user','ssh_port','ssh_auth','ssh_password','ssh_key_path','access_url','preset_wf_dirs']) delete data[k];
    if (!data.labels || !data.labels.length) delete data.labels;
    if (!data.instances) data.instances = [];
    if (!data.sort_order) data.sort_order = 99;
    try {
      var url = API + '/api/nodes' + (nid ? '/' + encodeURIComponent(nid) : '');
      var r = await authFetch(url, { method: nid ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
      var d = await r.json();
      if (!d.ok) throw new Error(d.error || '保存失败');
      modal.classList.remove('open');
      loadNodes();
    } catch (e) { alert('保存失败: ' + e.message); }
  }

  function closeDeviceEditor() {
    var modal = $('#deviceEditModal');
    if (modal) modal.classList.remove('open');
  }

  // ─── 操作 ───
  function _showToast(msg, duration) {
    if (window.CW && typeof window.CW.toast === 'function') {
      window.CW.toast(msg, 'info');
      return;
    }
    alert(msg);
  }

  function renderStatusBadge(ok, okLabel, failLabel) {
    return '<span class="result-badge ' + (ok ? 'success' : 'danger') + '">' + escH(ok ? okLabel : failLabel) + '</span>';
  }


  async function testNode(nid) {
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    if (!(currentUser && currentUser.role === 'admin')) {
      if (window.CW && typeof CW.toast === 'function') CW.toast('只有管理员可以执行连通测试', 'warn');
      return;
    }
    try {
      var r = await authFetch(API + '/api/nodes/' + encodeURIComponent(nid) + '/test', { method: 'POST' });
      var d = await r.json();
      // Build rich HTML for the test result modal
      var contentEl = $('#testResultContent');
      var modalEl = $('#testResultModal');
      if (!contentEl || !modalEl) {
        _showToast('测试结果弹窗未找到');
        return;
      }
      if (!d.ok) {
        contentEl.innerHTML = '<div class="result-panel"><div class="result-banner danger">测试失败</div><div class="result-detail-block">' + escH(d.error || '未知错误') + '</div></div>';
        modalEl.style.display = ''; modalEl.classList.add('open');
        return;
      }
      var data = d.data || {};
      var html = '<div class="result-panel">';
      var allOk = data.http && data.ssh && data.systemd;
      html += '<div class="result-banner ' + (allOk ? 'success' : 'danger') + '">' + escH(allOk ? '全部服务正常' : '部分服务异常') + '</div>';
      html += '<div class="result-grid">';
      var checks = [
        { label: 'HTTP 服务', ok: data.http, detail: data.http_detail || '' },
        { label: 'SSH 连接', ok: data.ssh, detail: data.ssh_detail || '' },
        { label: 'systemd', ok: data.systemd, detail: data.systemd_detail || '' },
      ];
      for (var ci = 0; ci < checks.length; ci++) {
        var c = checks[ci];
        html += '<div class="result-check-card">';
        html += '<div class="result-check-head"><strong>' + escH(c.label) + '</strong>' + renderStatusBadge(!!c.ok, '正常', '异常') + '</div>';
        if (c.detail) html += '<div class="result-check-note">' + escH(c.detail) + '</div>';
        html += '</div>';
      }
      html += '</div>';
      if (data.instances && data.instances.length) {
        html += '<div class="result-section-caption">实例状态</div>';
        html += '<div class="result-list-stack">';
        for (var _ii = 0; _ii < data.instances.length; _ii++) {
          var inst = data.instances[_ii];
          var instOk = inst.status === 'running' || inst.status === 'idle';
          html += '<div class="result-list-item">';
          html += '<div class="result-list-main"><strong>' + escH(_instanceDisplayName(inst)) + '</strong><span>端口 ' + escH(String(inst.port)) + '</span></div>';
          html += '<div class="result-list-side">' + renderStatusBadge(instOk, inst.status || 'ok', inst.status || '?');
          if (inst.queue != null) html += '<span class="result-meta-inline">队列 ' + escH(String(inst.queue)) + '</span>';
          html += '</div></div>';
        }
        html += '</div>';
      }
      html += '</div>';
      contentEl.innerHTML = html;
      modalEl.style.display = ''; modalEl.classList.add('open');
    } catch (e) {
      var contentEl2 = $('#testResultContent');
      var modalEl2 = $('#testResultModal');
      if (contentEl2 && modalEl2) {
        contentEl2.innerHTML = '<div class="result-panel"><div class="result-banner danger">测试失败</div><div class="result-detail-block">' + escH(e.message) + '</div></div>';
        modalEl2.classList.add('open');
      } else {
        alert('测试失败: ' + e.message);
      }
    }
  }

  function closeTestResult() {
    var modal = $('#testResultModal');
    if (modal) modal.classList.remove('open');
  }

  async function deleteNode(nid) {
    if (!confirm('确定删除此节点吗？')) return;
    try {
      var r = await authFetch(API + '/api/nodes/' + encodeURIComponent(nid), { method: 'DELETE' });
      var d = await r.json();
      if (!d.ok) throw new Error(d.error || '删除失败');
      loadNodes();
    } catch (e) { alert('删除失败: ' + e.message); }
  }

  async function scanNode(nid) {
    try {
      var r = await authFetch(API + '/api/nodes/' + encodeURIComponent(nid) + '/discover', { method: 'POST' });
      var d = await r.json();
      if (!d.ok) throw new Error(d.error || '扫描失败');
      // Show scan results
      var list = d.data && d.data.detected;
      if (!list || !list.length) {
        alert('未发现 ComfyUI 实例');
        return;
      }
      var modal = $('#scanResultModal');
      var cont = $('#scanResultList');
      if (!modal || !cont) return;
      cont.innerHTML = '';
      for (var item of list) {
        var row = document.createElement('label');
        row.className = 'result-choice-card scan-result-row';
        row.innerHTML = '<input type="checkbox" data-port="' + item.port + '" checked>' +
          '<span class="result-choice-main"><strong>端口 ' + item.port + '</strong><small>' + (item.comfyui ? '检测到 ComfyUI 服务' : '端口在线但未明确识别为 ComfyUI') + '</small></span>' +
          '<span class="result-choice-side">' + (item.queue > 0 ? '队列 ' + item.queue : '空闲') + '</span>';
        cont.appendChild(row);
      }
      modal.dataset.nid = nid;
      modal.classList.add('open');
    } catch (e) { alert('扫描失败: ' + e.message); }
  }

  async function applyScanResults() {
    var modal = $('#scanResultModal');
    var nid = modal.dataset.nid;
    var rows = $$('#scanResultList input[type=checkbox]:checked');
    var ports = [];
    for (var cb of rows) ports.push(parseInt(cb.dataset.port));
    try {
      var r = await authFetch(API + '/api/nodes/' + encodeURIComponent(nid) + '/apply-scan', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ selected: ports.map(function(p) { return {port: p}; }) })
      });
      var d = await r.json();
      if (!d.ok) throw new Error(d.error || '应用失败');
      modal.classList.remove('open');
      loadNodes();
    } catch (e) { alert('应用失败: ' + e.message); }
  }

  function closeScanModal() {
    $('#scanResultModal').classList.remove('open');
  }

  async function _instAction(nid, iid, action) {
    try {
      var r = await authFetch(API + '/api/nodes/' + encodeURIComponent(nid) + '/instances/' + encodeURIComponent(iid) + '/' + action, { method: 'POST' });
      var d = await r.json();
      if (!d.ok) throw new Error(d.error || action + '失败');

      // 乐观更新 DOM（按设备卡片 + 实例行定位）
      var row = document.querySelector('.device-card[data-nid="' + escA(nid) + '"] .device-instance-row[data-iid="' + escA(iid) + '"]');
      if (row) {
        var isStart = action === 'start';
        row.querySelector('.node-status-dot').className = 'node-status-dot' + (isStart ? ' dot-green dot-blink' : ' dot-red dot-blink');
        row.querySelector('.dih-status').textContent = isStart ? '启动中' : '停止中';
        var actionBtns = row.querySelector('.dih-actions');
        if (actionBtns) actionBtns.innerHTML = '<span class="dim-tag">处理中...</span>';
      }

      // 延迟后立即轮询真实状态（每5秒检测一次）
      var done = false;
      for (var retry = 0; retry < 12 && !done; retry++) {
        await new Promise(function(resolve) { setTimeout(resolve, 5000); });
        try {
          var foundNode = await _fetchNodeStatus(nid);
          if (foundNode) {
            var found = null;
            if (foundNode.instances) {
              for (var si = 0; si < foundNode.instances.length; si++) {
                if (foundNode.instances[si].id === iid) { found = foundNode.instances[si]; break; }
              }
            }
            if (found) {
              if (found.status === 'idle' || found.status === 'running') {
                await updateInstanceRow(nid, iid);
                done = true;
              } else if (action === 'stop' && (found.status === 'dead' || found.status === 'offline')) {
                // 停止时 dead 或 offline 都是预期结果
                await updateInstanceRow(nid, iid);
                done = true;
              }
            }
          }
        } catch (_) {}
      }
      // 如果轮询完仍未完成，保持乐观状态不变（不覆盖为灰色）
    } catch (e) { alert(action + '失败: ' + e.message); }
  }

  // ─── 局部更新实例行（避免全屏闪烁）───
  async function updateInstanceRow(nid, iid) {
    try {
      var nodeData = await _fetchNodeStatus(nid);
      if (!nodeData) { loadNodes(); return; }
      var inst = null;
      if (nodeData.instances) {
        for (var _i = 0; _i < nodeData.instances.length; _i++) {
          if (nodeData.instances[_i].id === iid) { inst = nodeData.instances[_i]; break; }
        }
      }
      if (!inst) { loadNodes(); return; }
      // Locate the device card by data-nid
      var card = document.querySelector('.device-card[data-nid="' + escA(nid) + '"]');
      if (!card) { loadNodes(); return; }
      // Locate the instance row by data-iid
      var row = card.querySelector('.device-instance-row[data-iid="' + escA(iid) + '"]');
      if (!row) { loadNodes(); return; }
      // Update status dot
      var dot = row.querySelector('.node-status-dot');
      if (dot) {
        dot.className = 'node-status-dot ' + (DOT_COLORS[inst.status] || 'dot-gray');
      }
      // Update status text (the dih-status span)
      var statusCell = row.querySelector('.dih-status');
      if (statusCell) {
        statusCell.textContent = STATUS_LABELS[inst.status] || inst.status;
      }
      // Update queue display
      var queueCell = row.querySelector('.dih-queue');
      if (queueCell) {
        queueCell.textContent = QUEUE_VAL(inst);
      }
      // Update action buttons: rebuild only the dih-actions span
      var actionsCell = row.querySelector('.dih-actions');
      if (actionsCell) {
        var instUrl = (nodeData.access && nodeData.access.url || 'http://' + nodeData.host + ':{port}').replace('{port}', inst.port);
        actionsCell.innerHTML = _buildInstanceActions(inst, nid, iid, instUrl);
      }
    } catch (e) {
      // Fall back to full refresh on error
      loadNodes();
    }
  }

  function startInstance(nid, iid) { return _instAction(nid, iid, 'start'); }
  function stopInstance(nid, iid) { return _instAction(nid, iid, 'stop'); }
  function restartInstance(nid, iid) { return _instAction(nid, iid, 'restart'); }
  function forceRestartInstance(nid, iid) { return _instAction(nid, iid, 'force-restart'); }

  // ─── Tab切换 ───
  function openDeviceMgr() {
    var overlay = $('#deviceMgr');
    if (overlay) overlay.classList.add('open');
    // Set SVG icon for toolbar button and overlay title
    var tbBtn = $('#tbDeviceBtn');
    if (tbBtn) tbBtn.innerHTML = CW.icon('monitor-cog') + ' 设备管理';
    var title = $('#deviceMgrTitle');
    if (title) title.innerHTML = CW.icon('monitor-cog') + ' 设备管理';
    loadNodes();
    switchAccessPointTab(_accessPointTab);
  }

  function switchAccessPointTab(tab) {
    _accessPointTab = tab || 'all';
    var devicePane = $('#devicePane');
    var deviceSection = $('#deviceAccessPointSection');
    var providerSection = $('#providerAccessPointSection');
    if (devicePane) devicePane.dataset.accessPointTab = _accessPointTab;
    if (deviceSection) {
      deviceSection.hidden = _accessPointTab === 'api';
    }
    if (providerSection) {
      providerSection.hidden = _accessPointTab === 'device';
    }
    ['All', 'Device', 'Api'].forEach(function(name) {
      var button = $('#deviceMgrTab' + name);
      if (button) button.classList.toggle('active', name.toLowerCase() === _accessPointTab || (_accessPointTab === 'all' && name === 'All'));
    });
    var addDevice = document.querySelector('.device-mgr-toolbar .wf-mgr-gold-btn:not(.api-add-point-btn)');
    var addApi = $('.api-add-point-btn');
    if (addDevice) addDevice.hidden = _accessPointTab === 'api';
    if (addApi) addApi.hidden = _accessPointTab === 'device';
    if (_accessPointTab === 'api' || _accessPointTab === 'all') loadProviderConnections();
  }

  function closeDeviceMgr() {
    var overlay = $('#deviceMgr');
    if (overlay) overlay.classList.remove('open');
  }

  async function toggleDeviceConnection(nid, wasConnected) {
    var action = wasConnected ? 'disconnect' : 'connect';
    try {
      var r = await authFetch(API + '/api/nodes/' + encodeURIComponent(nid) + '/' + action, { method: 'POST' });
      var d = await r.json();
      if (!d.ok) throw new Error(d.error || '操作失败');
      // Local DOM update instead of full refresh
      var card = document.querySelector('.device-card[data-nid="' + escA(nid) + '"]');
      if (!card) { loadNodes(); return; }
      var statusTag = card.querySelector('.device-status-tag');
      if (statusTag) {
        statusTag.innerHTML = wasConnected ? '已断开' : '在线';
      }
      var toggleBtn = card.querySelector('.device-card-header button');
      if (toggleBtn) {
        var isNowConnected = !wasConnected;
        toggleBtn.innerHTML = isNowConnected
          ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--green)" stroke-width="2" stroke-linecap="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg> 已连接'
          : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--red)" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg> 已断开';
        toggleBtn.className = 'wf-mgr-btn device-status-toggle' + (isNowConnected ? ' btn-start' : ' btn-stop');
      }
    } catch (e) { alert('操作失败: ' + e.message); }
  }

  function refreshAllDevices() {
    loadNodes();
  }

  function showSshInfo(nid) {
    var currentUser = window.CW && CW.auth && CW.auth.getCurrentUser ? CW.auth.getCurrentUser() : null;
    if (!(currentUser && currentUser.role === 'admin')) {
      if (window.CW && typeof CW.toast === 'function') CW.toast('只有管理员可以查看 SSH 信息', 'warn');
      return;
    }
    var contentEl = $('#sshInfoContent');
    var modalEl = $('#sshInfoModal');
    if (!contentEl || !modalEl) { _showToast('SSH 信息弹窗未找到'); return; }
    contentEl.innerHTML = '<div class="result-panel"><div class="result-detail-block centered">加载中...</div></div>';
    modalEl.style.display = ''; modalEl.classList.add('open');
    authFetch(API + '/api/nodes/' + encodeURIComponent(nid))
      .then(function(r) { return r.json(); })
      .then(function(d) {
        if (!d.ok) { contentEl.innerHTML = '<div class="result-panel"><div class="result-banner danger">获取失败</div><div class="result-detail-block">' + escH(d.error || '未知错误') + '</div></div>'; return; }
        var n = d.data;
        var ssh = n.ssh_config || {};
        var user = ssh.user || 'root';
        var host = n.host || '?';
        var port = ssh.port || 22;
        var auth = ssh.auth || 'password';
        var cmd = 'ssh -p ' + port + ' ' + user + '@' + host;
        contentEl.innerHTML = '<div class="result-panel">'
          + '<div class="result-section-caption">连接摘要</div>'
          + '<div class="result-list-stack">'
          + '<div class="result-list-item"><div class="result-list-main"><strong>主机</strong><span>' + escH(host + ':' + port) + '</span></div></div>'
          + '<div class="result-list-item"><div class="result-list-main"><strong>用户</strong><span>' + escH(user) + '</span></div></div>'
          + '<div class="result-list-item"><div class="result-list-main"><strong>认证方式</strong><span>' + escH(auth) + '</span></div></div>'
          + '</div>'
          + '<div class="result-section-caption">可复制命令</div>'
          + '<button type="button" class="result-command" onclick="var r=document.createRange();r.selectNode(this);getSelection().removeAllRanges();getSelection().addRange(r)">' + escH(cmd) + '</button>'
          + '</div>';
      })
      .catch(function(e) { contentEl.innerHTML = '<div class="result-panel"><div class="result-banner danger">获取失败</div><div class="result-detail-block">' + escH(e.message) + '</div></div>'; });
  }

  function closeSshInfo() {
    var modalEl = $('#sshInfoModal');
    if (modalEl) modalEl.classList.remove('open');
  }

  function showNodeTab() {
    var nodePane = $('#nodePane');
    var wfPane = $('#wfOverlay');
    if (nodePane) nodePane.style.display = '';
    if (wfPane) wfPane.style.display = 'none';
    var tabs = $$('.wf-overlay-header .tab-btn');
    for (var t of tabs) t.classList.remove('active');
    var btn = $('#nodeOverlayTabBtn');
    if (btn) btn.classList.add('active');
    var tbBtn = $('#nodeTabBtn');
    if (tbBtn) tbBtn.classList.add('active');
    loadNodes();
  }

  function showWfTab() {
    var nodePane = $('#nodePane');
    var wfPane = $('#wfOverlay');
    if (nodePane) nodePane.style.display = 'none';
    if (wfPane) wfPane.style.display = '';
    var tabs = $$('.wf-overlay-header .tab-btn');
    for (var t of tabs) t.classList.remove('active');
    var btn = $('#wfTabBtn');
    if (btn) btn.classList.add('active');
    if (window.CW && CW.loadWfMeta) CW.loadWfMeta();
    if (window.CW && CW.loadWfDirs) CW.loadWfDirs();
    var sel = $('#wfMgrSortBy');
    var sortBy = (window.CW && CW.getMgrSortBy) ? CW.getMgrSortBy() : 'manual';
    if (sel) sel.value = sortBy;
    if (sel) sel.onchange = function() { if (window.CW && CW.setMgrSortBy) CW.setMgrSortBy(this.value); if (window.CW && CW.renderWfGrid) CW.renderWfGrid(); };
  }

  // ─── 导出 ───
  if (!window.CW) window.CW = {};
  var exports = {
    loadNodes: loadNodes,
    openDeviceEditor: openDeviceEditor,

    saveDevice: saveDevice,
    closeDeviceEditor: closeDeviceEditor,
    testNode: testNode,
    closeTestResult: closeTestResult,
    deleteNode: deleteNode,
    scanNode: scanNode,
    applyScanResults: applyScanResults,
    closeScanModal: closeScanModal,
    startInstance: startInstance,
    stopInstance: stopInstance,
    restartInstance: restartInstance,
    forceRestartInstance: forceRestartInstance,
    updateInstanceRow: updateInstanceRow,
    openDeviceMgr: openDeviceMgr,
    closeDeviceMgr: closeDeviceMgr,
    refreshAllDevices: refreshAllDevices,
    switchAccessPointTab: switchAccessPointTab,
    loadProviderConnections: loadProviderConnections,
    openProviderConnectionEditor: openProviderConnectionEditor,
    previewProviderKeyKind: previewProviderKeyKind,
    closeProviderConnectionEditor: closeProviderConnectionEditor,
    saveProviderConnection: saveProviderConnection,
    testProviderConnection: testProviderConnection,
    enableProviderCard: enableProviderCard,
    setProviderCardEnabled: setProviderCardEnabled,
    deleteProviderConnection: deleteProviderConnection,
    showSshInfo: showSshInfo,
    closeSshInfo: closeSshInfo,
    toggleDeviceConnection: toggleDeviceConnection,
    showNodeTab: showNodeTab,
    showWfTab: showWfTab,
    onDevConnChange: onDevConnChange,
    onDevSshAuthChange: onDevSshAuthChange,
  };
  for (var k in exports) window.CW[k] = exports[k];
})();
