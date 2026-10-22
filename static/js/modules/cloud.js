/**
 * MiniMax multimodal cloud-card flow. Secrets stay in the backend; the browser
 * only sends card parameters and an optional EZ asset id.
 */
(function () {
  'use strict';
  var A = window.__APP__ || {};
  var $ = A.$;
  var API = A.API || '';
  var currentCard = null;
  var referenceAssetId = '';
  var h3AssetIds = {};
  var pollTimer = null;

  function authFetch(url, opts) {
    opts = opts || {};
    opts.headers = Object.assign({}, opts.headers || {});
    if (window.CW && CW.auth && typeof CW.auth.apiFetch === 'function') return CW.auth.apiFetch(url, opts);
    if (!opts.credentials) opts.credentials = 'include';
    return fetch(url, opts);
  }

  function setMessage(text, kind) {
    var el = $('#cloudGenerationMessage');
    if (!el) return;
    el.textContent = text || '';
    el.className = 'provider-form-message' + (kind ? ' ' + kind : '');
  }

  function setButtonBusy(busy, label) {
    var btn = $('#cloudGenerationSubmit');
    if (!btn) return;
    btn.disabled = !!busy;
    if (label) btn.textContent = label;
  }

  function capability() {
    return currentCard && currentCard.capability || 'image_to_video';
  }

  function mediaLabel() {
    return {image_to_video: '视频', multimodal_video: '视频', text_to_image: '图片', text_to_speech: '语音', text_to_music: '音乐'}[capability()] || '内容';
  }

  var h3StatusDefaults = {
    first_frame: 'JPG / PNG / WebP，≤30MB', last_frame: '与首帧成对使用',
    reference_image: '角色 / 场景参考，≤30MB', reference_video: 'MP4 / MOV，本地直传≤45MB',
    reference_audio: 'WAV / MP3，≤15MB'
  };
  var h3Fields = {
    first_frame: ['cloudH3FirstFrame', 'cloudH3FirstFrameStatus'],
    last_frame: ['cloudH3LastFrame', 'cloudH3LastFrameStatus'],
    reference_image: ['cloudH3ReferenceImage', 'cloudH3ReferenceImageStatus'],
    reference_video: ['cloudH3ReferenceVideo', 'cloudH3ReferenceVideoStatus'],
    reference_audio: ['cloudH3ReferenceAudio', 'cloudH3ReferenceAudioStatus']
  };

  function clearH3Assets() {
    h3AssetIds = {};
    Object.keys(h3Fields).forEach(function(role) {
      var input = $('#' + h3Fields[role][0]);
      var status = $('#' + h3Fields[role][1]);
      if (input) input.value = '';
      if (status) status.textContent = h3StatusDefaults[role];
    });
  }

  function resetCloudForm() {
    var form = $('#cloudGenerationForm');
    if (form) form.reset();
    referenceAssetId = '';
    clearH3Assets();
    var preview = $('#cloudImagePreview');
    if (preview) preview.innerHTML = '<svg class="cw-icon" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><use href="#icon-upload"/></svg>';
    var status = $('#cloudImageStatus');
    if (status) status.textContent = '支持 PNG / JPG / WebP，最大 20MB';
    var estimate = $('#cloudEstimate');
    if (estimate) estimate.textContent = '费用/积分仅作提示；查询失败或额度为 0 仍可提交，最终以 MiniMax 返回为准。';
    var speedValue = $('#cloudSpeedValue');
    if (speedValue) speedValue.textContent = '1.0×';
    setMessage('');
    setButtonBusy(false, '提交云端任务');
  }

  function configureCard() {
    var cap = capability();
    var isH3 = cap === 'multimodal_video';
    var isVideo = cap === 'image_to_video' || isH3;
    var isImage = cap === 'text_to_image';
    var isSpeech = cap === 'text_to_speech';
    var isMusic = cap === 'text_to_music';
    var reference = $('#cloudReferenceSection');
    var singleReference = $('#cloudSingleReference');
    var h3References = $('#cloudH3References');
    var videoParams = $('#cloudVideoParams');
    var imageParams = $('#cloudImageParams');
    var speechParams = $('#cloudSpeechParams');
    var musicParams = $('#cloudMusicParams');
    if (reference) reference.hidden = isSpeech || isMusic || isH3;
    if (singleReference) singleReference.hidden = isH3;
    if (h3References) h3References.hidden = !isH3;
    if (videoParams) videoParams.hidden = !isVideo;
    if (imageParams) imageParams.hidden = !isImage;
    if (speechParams) speechParams.hidden = !isSpeech;
    if (musicParams) musicParams.hidden = !isMusic;
    var modeBlock = $('#cloudVideoModeBlock');
    var ratioBlock = $('#cloudRatioBlock');
    if (modeBlock) modeBlock.hidden = !isH3;
    if (ratioBlock) ratioBlock.hidden = !isH3;
    var duration = $('#cloudDuration');
    var resolution = $('#cloudResolution');
    if (duration) duration.innerHTML = isH3
      ? Array.from({length: 12}, function(_, i) { var n = i + 4; return '<option value="' + n + '"' + (n === 5 ? ' selected' : '') + '>' + n + ' 秒</option>'; }).join('')
      : '<option value="6">6 秒</option><option value="10">10 秒</option>';
    if (resolution) resolution.innerHTML = isH3
      ? '<option value="768P">768P</option><option value="2K">2K</option>'
      : '<option value="768P">768P</option><option value="1080P">1080P</option>';
    var refTitle = $('#cloudReferenceTitle');
    if (refTitle) refTitle.textContent = isImage ? '选择人物参考图（可选）' : '选择 1 张参考图（必填）';
    var prompt = $('#cloudPrompt');
    var promptLabel = $('#cloudPromptLabel');
    if (prompt) {
      prompt.maxLength = isSpeech ? 9999 : (isH3 ? 7000 : (isImage ? 1500 : 2000));
      prompt.placeholder = isSpeech ? '输入要朗读的文字' : (isMusic ? '描述曲风、情绪、节奏、乐器与使用场景' : (isImage ? '描述主体、场景、构图与风格' : '描述画面中的动作、镜头和氛围'));
    }
    if (promptLabel) promptLabel.textContent = isSpeech ? '朗读文本' : (isMusic ? '音乐描述' : (isImage ? '图片提示词' : '视频提示词'));
    var subtitle = $('#cloudGenerationSubtitle');
    if (subtitle) subtitle.textContent = isSpeech
      ? '文字由独立 Worker 合成为 MP3，完成后进入任务列表。'
      : (isMusic ? '可填写歌词、自动作词或生成纯音乐，完成后以 MP3 进入任务列表。'
        : (isH3 ? '支持文生、首帧、首尾帧，以及图片 / 视频 / 音频多模态参考。'
          : (isImage ? '参考图可选；选择后先保存到 EZ 素材库，再提交到 MiniMax。' : '参考图先保存到 EZ 素材库，再由独立 Worker 提交并轮询结果。')));
    if (isH3) updateH3Mode(false);
    if (isMusic) updateMusicMode();
  }

  function updateH3Mode(clearAssets) {
    if (capability() !== 'multimodal_video') return;
    if (clearAssets !== false) clearH3Assets();
    var mode = ($('#cloudVideoMode') || {}).value || 'text';
    var visibleRoles = mode === 'first_frame' ? ['first_frame'] : (mode === 'first_last' ? ['first_frame', 'last_frame'] : (mode === 'reference' ? ['reference_image', 'reference_video', 'reference_audio'] : []));
    document.querySelectorAll('#cloudH3References [data-h3-role]').forEach(function(row) {
      row.hidden = visibleRoles.indexOf(row.getAttribute('data-h3-role')) < 0;
    });
    var reference = $('#cloudReferenceSection');
    if (reference) reference.hidden = mode === 'text';
    var ratio = $('#cloudRatio');
    if (ratio) {
      ratio.disabled = mode === 'first_frame' || mode === 'first_last';
      if (ratio.disabled || mode === 'reference') ratio.value = 'adaptive';
      if (mode === 'text' && ratio.value === 'adaptive') ratio.value = '16:9';
    }
  }

  function updateMusicMode() {
    var instrumental = !!(($('#cloudInstrumental') || {}).checked);
    var lyrics = $('#cloudLyrics');
    var optimizer = $('#cloudLyricsOptimizer');
    if (lyrics) {
      lyrics.disabled = instrumental;
      lyrics.placeholder = instrumental ? '纯音乐模式不需要歌词' : '支持 [Verse]、[Chorus] 等段落标签；留空时可自动作词';
    }
    if (optimizer) optimizer.disabled = instrumental;
  }

  async function selectCloudCard(cardId) {
    try {
      var response = await authFetch(API + '/api/me/generation-cards');
      var payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || '无法读取云端卡片');
      currentCard = (payload.items || []).find(function (item) { return String(item.id) === String(cardId); });
      if (!currentCard) throw new Error('云端卡片不存在或已停用');
      resetCloudForm();
      configureCard();
      var title = $('#cloudGenerationTitle');
      if (title) title.textContent = currentCard.display_name || 'MiniMax 云端生成';
      var modal = $('#cloudGenerationModal');
      if (modal) modal.classList.add('open');
    } catch (error) {
      if (window.CW && CW.toast) CW.toast(error.message || '无法打开云端卡片', 'error');
    }
  }

  function closeCloudGeneration() {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = null;
    var modal = $('#cloudGenerationModal');
    if (modal) modal.classList.remove('open');
  }

  async function uploadReference(file) {
    if (!file) return;
    if (!/^image\//i.test(file.type || '')) throw new Error('请选择图片文件');
    if (file.size > 20 * 1024 * 1024) throw new Error('图片不能超过 20MB');
    var status = $('#cloudImageStatus');
    if (status) status.textContent = '正在保存到素材库...';
    var fd = new FormData();
    fd.append('file', file, file.name || 'reference-image');
    var response = await authFetch(API + '/api/upload-image', {method: 'POST', body: fd});
    var payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || payload.error || '图片上传失败');
    referenceAssetId = payload.asset_id || '';
    if (!referenceAssetId) throw new Error('图片上传成功但未返回 asset_id');
    if (status) status.textContent = '已保存，等待提交';
    var preview = $('#cloudImagePreview');
    if (preview) {
      var reader = new FileReader();
      reader.onload = function () { preview.innerHTML = '<img src="' + String(reader.result).replace(/"/g, '&quot;') + '" alt="参考图">'; };
      reader.readAsDataURL(file);
    }
  }

  async function uploadH3Reference(role, file) {
    if (!file) return;
    var kind = role === 'reference_video' ? 'video' : (role === 'reference_audio' ? 'audio' : 'image');
    var max = kind === 'video' ? 45 : (kind === 'audio' ? 15 : 30);
    if (file.size > max * 1024 * 1024) throw new Error('该' + (kind === 'video' ? '视频' : (kind === 'audio' ? '音频' : '图片')) + '不能超过 ' + max + 'MB');
    var status = $('#' + h3Fields[role][1]);
    if (status) status.textContent = '正在保存到素材库...';
    var fd = new FormData();
    fd.append('file', file, file.name || ('h3-' + role));
    var response = await authFetch(API + '/api/upload-' + kind, {method: 'POST', body: fd});
    var payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || payload.error || '参考素材上传失败');
    if (!payload.asset_id) throw new Error('素材上传成功但未返回 asset_id');
    h3AssetIds[role] = payload.asset_id;
    if (status) status.textContent = '已保存：' + (file.name || '参考素材');
  }

  function requestInputs() {
    return {
      prompt: ($('#cloudPrompt') || {}).value || '', reference_asset_id: referenceAssetId,
      reference_assets: Object.assign({}, h3AssetIds), video_mode: ($('#cloudVideoMode') || {}).value || 'text',
      model: currentCard.model, duration: Number(($('#cloudDuration') || {}).value || 6),
      resolution: ($('#cloudResolution') || {}).value || '768P', ratio: ($('#cloudRatio') || {}).value || '16:9',
      aspect_ratio: ($('#cloudAspectRatio') || {}).value || '1:1',
      voice_id: ($('#cloudVoiceId') || {}).value || 'male-qn-qingse',
      emotion: ($('#cloudEmotion') || {}).value || 'neutral', speed: Number(($('#cloudSpeed') || {}).value || 1),
      lyrics: ($('#cloudLyrics') || {}).value || '', lyrics_optimizer: !!(($('#cloudLyricsOptimizer') || {}).checked),
      is_instrumental: !!(($('#cloudInstrumental') || {}).checked)
    };
  }

  async function estimate() {
    if (!currentCard) return;
    try {
      var response = await authFetch(API + '/api/me/generation-cards/' + encodeURIComponent(currentCard.id) + '/estimate', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(requestInputs())
      });
      var data = await response.json();
      var note = $('#cloudEstimate');
      if (note && data.estimate) note.textContent = data.estimate.message || '额度查询仅作提示，仍可提交任务';
    } catch (_) {
      var fallback = $('#cloudEstimate');
      if (fallback) fallback.textContent = '额度暂时无法查询，仍可提交；最终以 MiniMax 返回为准。';
    }
  }

  async function submitCloudGeneration() {
    if (!currentCard) return setMessage('请先选择云端卡片', 'error');
    var inputs = requestInputs();
    inputs.prompt = String(inputs.prompt || '').trim();
    if (!inputs.prompt) return setMessage(capability() === 'text_to_speech' ? '请输入朗读文本' : '请输入提示词', 'error');
    if (capability() === 'image_to_video' && !referenceAssetId) return setMessage('请先选择 1 张参考图片', 'error');
    if (capability() === 'multimodal_video') {
      if (inputs.video_mode === 'first_frame' && !h3AssetIds.first_frame) return setMessage('请先选择首帧图片', 'error');
      if (inputs.video_mode === 'first_last' && (!h3AssetIds.first_frame || !h3AssetIds.last_frame)) return setMessage('请同时选择首帧和尾帧图片', 'error');
      if (inputs.video_mode === 'reference' && !Object.keys(h3AssetIds).length) return setMessage('请至少选择一种多模态参考素材', 'error');
    }
    if (capability() === 'text_to_music' && !inputs.is_instrumental && !String(inputs.lyrics || '').trim() && !inputs.lyrics_optimizer) return setMessage('请填写歌词，或启用自动作词', 'error');
    setButtonBusy(true, '正在提交...');
    setMessage('正在创建云端任务，额度查询不会阻止提交...');
    try {
      await estimate();
      var requestId = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : ('cloud-' + Date.now() + '-' + Math.random().toString(16).slice(2));
      var response = await authFetch(API + '/api/generations', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({card_id: currentCard.id, client_request_id: requestId, inputs: inputs})
      });
      var payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || payload.error || '云端任务提交失败');
      setMessage('已提交，独立 Worker 会继续处理；可以关闭窗口。', 'success');
      setButtonBusy(false, '已提交');
      if (window.CW && CW.loadHistory) CW.loadHistory();
      pollCloudJob(payload.job && payload.job.id);
    } catch (error) {
      setButtonBusy(false, '重新提交');
      setMessage(error.message || '云端任务提交失败', 'error');
    }
  }

  function pollCloudJob(jobId) {
    if (!jobId) return;
    if (pollTimer) clearTimeout(pollTimer);
    var tick = async function () {
      try {
        var response = await authFetch(API + '/api/me/cloud-jobs/' + encodeURIComponent(jobId));
        var payload = await response.json();
        if (!response.ok) throw new Error(payload.detail || '云端任务查询失败');
        var job = payload.job || {};
        if (job.state === 'done' || job.status === 'done') {
          setMessage('云端' + mediaLabel() + '已完成，已加入任务列表。', 'success');
          if (window.CW && CW.loadHistory) CW.loadHistory();
          if (window.CW && CW.toast) CW.toast('云端' + mediaLabel() + '已完成', 'success');
          return;
        }
        if (job.state === 'error' || job.status === 'error') {
          setMessage(job.message || 'MiniMax 返回任务失败', 'error');
          if (window.CW && CW.toast) CW.toast(job.message || '云端任务失败', 'error');
          return;
        }
        setMessage(job.message || '云端任务执行中...');
        pollTimer = setTimeout(tick, 3000);
      } catch (error) { setMessage(error.message || '云端任务查询失败', 'error'); }
    };
    tick();
  }

  var input = $('#cloudReferenceImage');
  if (input) input.addEventListener('change', function () { uploadReference(input.files && input.files[0]).catch(function (error) { referenceAssetId = ''; setMessage(error.message || '图片上传失败', 'error'); }); });
  var prompt = $('#cloudPrompt');
  if (prompt) prompt.addEventListener('blur', estimate);
  Object.keys(h3Fields).forEach(function(role) {
    var el = $('#' + h3Fields[role][0]);
    if (el) el.addEventListener('change', function() { uploadH3Reference(role, el.files && el.files[0]).catch(function(error) { delete h3AssetIds[role]; setMessage(error.message || '参考素材上传失败', 'error'); }); });
  });
  var videoMode = $('#cloudVideoMode');
  if (videoMode) videoMode.addEventListener('change', function() { updateH3Mode(true); estimate(); });
  ['cloudDuration', 'cloudResolution', 'cloudRatio', 'cloudAspectRatio', 'cloudVoiceId', 'cloudEmotion', 'cloudLyricsOptimizer'].forEach(function(id) {
    var el = $('#' + id); if (el) el.addEventListener('change', estimate);
  });
  var instrumental = $('#cloudInstrumental');
  if (instrumental) instrumental.addEventListener('change', function() { updateMusicMode(); estimate(); });
  var speed = $('#cloudSpeed');
  if (speed) speed.addEventListener('input', function() { var value = $('#cloudSpeedValue'); if (value) value.textContent = Number(speed.value).toFixed(1) + '×'; });

  window.CW.selectCloudCard = selectCloudCard;
  window.CW.closeCloudGeneration = closeCloudGeneration;
  window.CW.submitCloudGeneration = submitCloudGeneration;
})();
