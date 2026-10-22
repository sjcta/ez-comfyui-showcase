(() => {
  'use strict';

  let report = { rows: [], summary: {} };
  const $ = id => document.getElementById(id);
  const number = value => value == null ? '—' : Number(value).toFixed(1);
  const escapeHtml = value => String(value ?? '').replace(/[&<>'"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' })[char]);
  const appBase = location.pathname.startsWith('/comfy/') ? '/comfy' : '';
  const withBase = value => value && value.startsWith('/') ? `${appBase}${value}` : value;
  const branchColor = row => ({ EZ: '#6aa8ff', T8: '#ffad0a', VSA: '#c993ff', '官方': '#ff6678' })[row.branch] || '#8c93a3';
  const completedRows = () => report.rows.filter(row => row.status === 'done' && row.output && row.analysis?.visual_metrics);
  const metricsFor = row => {
    const visual = row?.analysis?.visual_metrics || {};
    const audio = row?.analysis?.audio_metrics || {};
    const review = row?.analysis?.vlm_review || {};
    return {
      total: row?.total_sec,
      execution: row?.execution_sec,
      sharpness: visual.sharpness_laplacian?.mean,
      detail: review.detail_score,
      face: review.face_consistency,
      hand: review.hand_object_integrity,
      continuity: review.motion_continuity,
      jitter: review.jitter_severity,
      cer: audio.asr?.character_error_rate,
      lufs: audio.integrated_lufs,
      peak: audio.true_peak_dbfs,
      range: row?.cross_seed?.sharpness_range,
      samples: row?.cross_seed?.sample_count || 0,
    };
  };
  const shortLabel = row => `${row.branch === 'VSA' ? 'VSA' : row.branch}·${row.family === 'Hybrid' ? 'H' : row.family === 'FL2VA/Ref2VA' ? 'F' : 'O'}·${row.acceleration.replace('LoRA ', 'L').replace('ESS ', 'E').replace('FastH3 ', 'F')}`;
  const scale = (value, min, max, inverse = false) => {
    if (value == null || !Number.isFinite(Number(value))) return 0;
    const span = max - min || 1;
    const normalized = Math.max(0, Math.min(1, (Number(value) - min) / span));
    return (inverse ? 1 - normalized : normalized) * 100;
  };

  function renderInsights() {
    const rows = completedRows();
    if (!rows.length) { $('insights').innerHTML = ''; return; }
    const fastest = [...rows].sort((a, b) => a.total_sec - b.total_sec)[0];
    const clearest = [...rows].filter(row => metricsFor(row).detail != null).sort((a, b) => metricsFor(b).detail - metricsFor(a).detail)[0];
    const stable = [...rows].filter(row => metricsFor(row).samples > 1 && metricsFor(row).range != null).sort((a, b) => metricsFor(a).range - metricsFor(b).range)[0];
    const cleanVoice = rows.filter(row => metricsFor(row).cer === 0 && (metricsFor(row).peak ?? 99) <= 0).sort((a, b) => Math.abs((metricsFor(a).lufs ?? -20) + 9) - Math.abs((metricsFor(b).lufs ?? -20) + 9))[0];
    const cards = [
      ['最快', fastest, `${number(fastest.total_sec)}s`],
      ['视觉细节最高', clearest, clearest ? `${number(metricsFor(clearest).detail)}/100` : '—'],
      ['跨种子最稳', stable, stable ? `波动 ${number(metricsFor(stable).range)}` : '样本不足'],
      ['语音/响度均衡', cleanVoice, cleanVoice ? `${number(metricsFor(cleanVoice).lufs)} LUFS` : '—'],
    ];
    $('insights').innerHTML = cards.map(([title, row, value], index) => `<article class="insight-card" style="--delay:${index * 55}ms;--branch:${row ? branchColor(row) : '#8c93a3'}"><small>${escapeHtml(title)}</small><strong>${escapeHtml(value)}</strong><span>${escapeHtml(row?.label || '暂无足够数据')}</span></article>`).join('');
  }

  function renderScatter() {
    const rows = completedRows().filter(row => metricsFor(row).total != null && metricsFor(row).detail != null);
    if (!rows.length) { $('scatterChart').innerHTML = '<div class="chart-empty">当前样本缺少视觉评分</div>'; return; }
    const W = 820, H = 380, pad = { l: 54, r: 24, t: 22, b: 50 };
    const times = rows.map(row => metricsFor(row).total);
    const details = rows.map(row => metricsFor(row).detail);
    const minT = Math.floor(Math.min(...times) / 20) * 20;
    const maxT = Math.ceil(Math.max(...times) / 20) * 20;
    const minQ = Math.max(0, Math.floor((Math.min(...details) - 5) / 10) * 10);
    const maxQ = 100;
    const x = value => pad.l + (value - minT) / (maxT - minT || 1) * (W - pad.l - pad.r);
    const y = value => H - pad.b - (value - minQ) / (maxQ - minQ || 1) * (H - pad.t - pad.b);
    const gridX = Array.from({ length: 5 }, (_, i) => minT + (maxT - minT) * i / 4);
    const gridY = Array.from({ length: 5 }, (_, i) => minQ + (maxQ - minQ) * i / 4);
    const fastestQuartile = minT + (maxT - minT) * .35;
    const qualityLine = 82;
    $('scatterChart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="总耗时越低、视觉细节越高越好">
      <rect x="${pad.l}" y="${y(maxQ)}" width="${x(fastestQuartile) - pad.l}" height="${y(qualityLine) - y(maxQ)}" class="advantage-zone" rx="8" />
      <text x="${pad.l + 10}" y="${y(maxQ) + 18}" class="zone-label">优势区</text>
      ${gridX.map(value => `<line x1="${x(value)}" y1="${pad.t}" x2="${x(value)}" y2="${H - pad.b}" class="grid-line"/><text x="${x(value)}" y="${H - 24}" class="axis-label" text-anchor="middle">${Math.round(value)}s</text>`).join('')}
      ${gridY.map(value => `<line x1="${pad.l}" y1="${y(value)}" x2="${W - pad.r}" y2="${y(value)}" class="grid-line"/><text x="${pad.l - 9}" y="${y(value) + 4}" class="axis-label" text-anchor="end">${Math.round(value)}</text>`).join('')}
      <text x="${W / 2}" y="${H - 4}" class="axis-title" text-anchor="middle">总耗时（秒，越左越快）</text>
      <text x="15" y="${H / 2}" class="axis-title" text-anchor="middle" transform="rotate(-90 15 ${H / 2})">AI 抽帧细节评分</text>
      ${rows.map(row => { const m = metricsFor(row); return `<g class="scatter-point" tabindex="0"><circle cx="${x(m.total)}" cy="${y(m.detail)}" r="8" fill="${branchColor(row)}"><title>${escapeHtml(row.label)}：${number(m.total)}s / 细节 ${number(m.detail)}</title></circle><text x="${x(m.total) + 11}" y="${y(m.detail) + 4}" class="point-label">${escapeHtml(shortLabel(row))}</text></g>`; }).join('')}
    </svg>`;
  }

  function radarScores(row, rows) {
    const m = metricsFor(row);
    const times = rows.map(item => metricsFor(item).total).filter(Number.isFinite);
    const audioScore = m.peak == null || m.lufs == null ? 0 : Math.max(0, 100 - Math.max(0, m.peak) * 35 - Math.abs(m.lufs + 9) * 5);
    return [
      ['速度', scale(m.total, Math.min(...times), Math.max(...times), true)],
      ['细节', m.detail || 0], ['脸部', m.face || 0], ['手/物', m.hand || 0],
      ['连续性', m.continuity || 0], ['语音', m.cer == null ? 0 : 100 - m.cer * 100], ['音频', audioScore],
    ];
  }

  function renderRadar() {
    const rows = completedRows();
    const a = report.rows.find(row => row.slug === $('selectA').value && row.video_url);
    const b = report.rows.find(row => row.slug === $('selectB').value && row.video_url);
    if (!a || !b || !rows.length) { $('radarChart').innerHTML = '<div class="chart-empty">选择两个已完成版本后显示</div>'; return; }
    const W = 520, H = 390, cx = 260, cy = 188, radius = 132;
    const axes = radarScores(a, rows);
    const angle = index => -Math.PI / 2 + index * Math.PI * 2 / axes.length;
    const point = (index, pct) => [cx + Math.cos(angle(index)) * radius * pct / 100, cy + Math.sin(angle(index)) * radius * pct / 100];
    const polygon = scores => scores.map(([, value], index) => point(index, value).join(',')).join(' ');
    const ring = pct => axes.map((_, index) => point(index, pct).join(',')).join(' ');
    const scoresA = radarScores(a, rows), scoresB = radarScores(b, rows);
    $('radarChart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="A/B 多维雷达图">
      ${[25, 50, 75, 100].map(pct => `<polygon points="${ring(pct)}" class="radar-ring"/>`).join('')}
      ${axes.map((item, index) => { const [px, py] = point(index, 100); const [lx, ly] = point(index, 119); return `<line x1="${cx}" y1="${cy}" x2="${px}" y2="${py}" class="radar-axis"/><text x="${lx}" y="${ly}" text-anchor="middle" class="radar-label">${item[0]}</text>`; }).join('')}
      <polygon points="${polygon(scoresA)}" fill="${branchColor(a)}" stroke="${branchColor(a)}" class="radar-shape a"/>
      <polygon points="${polygon(scoresB)}" fill="${branchColor(b)}" stroke="${branchColor(b)}" class="radar-shape b"/>
    </svg><div class="radar-legend"><span style="--series:${branchColor(a)}">A · ${escapeHtml(shortLabel(a))}</span><span style="--series:${branchColor(b)}">B · ${escapeHtml(shortLabel(b))}</span></div>`;
  }

  function renderTimeBars() {
    const rows = completedRows().filter(row => row.total_sec != null).sort((a, b) => a.total_sec - b.total_sec);
    const max = Math.max(...rows.map(row => row.total_sec), 1);
    $('timeBars').innerHTML = rows.map((row, index) => `<div class="rank-row"><b>${index + 1}</b><span class="rank-name" title="${escapeHtml(row.label)}">${escapeHtml(shortLabel(row))}</span><div class="rank-track"><i style="width:${Math.max(4, row.total_sec / max * 100)}%;--bar:${branchColor(row)}"></i></div><strong>${number(row.total_sec)}s</strong></div>`).join('');
  }

  function heatStyle(value, values, inverse = false, target = null) {
    if (value == null || !Number.isFinite(Number(value))) return '';
    let score;
    if (target != null) {
      const distances = values.filter(Number.isFinite).map(item => Math.abs(item - target));
      score = scale(Math.abs(value - target), Math.min(...distances), Math.max(...distances), true);
    } else {
      const valid = values.filter(Number.isFinite);
      score = scale(value, Math.min(...valid), Math.max(...valid), inverse);
    }
    const hue = 6 + score * 1.32;
    return `background:hsla(${hue},70%,48%,.18);box-shadow:inset 0 -2px 0 hsla(${hue},78%,55%,.48)`;
  }

  function renderMatrix() {
    const filter = $('branchFilter').value;
    const sortKey = $('sortMetric').value;
    let rows = report.rows.filter(row => filter === 'all' || row.branch === filter);
    const direction = sortKey === 'total' || sortKey === 'cer' || sortKey === 'stability' ? 1 : -1;
    const field = { total: 'total', detail: 'detail', sharpness: 'sharpness', stability: 'range', cer: 'cer' }[sortKey];
    rows = [...rows].sort((a, b) => {
      const av = metricsFor(a)[field], bv = metricsFor(b)[field];
      if (av == null) return 1;
      if (bv == null) return -1;
      return (av - bv) * direction;
    });
    const all = report.rows.map(metricsFor);
    const values = key => all.map(item => Number(item[key])).filter(Number.isFinite);
    const columns = [
      ['total', '总耗时', 's', true], ['execution', '执行', 's', true], ['sharpness', '锐度', '', false],
      ['detail', '细节', '/100', false], ['face', '脸部', '/100', false], ['hand', '手/物', '/100', false],
      ['continuity', '连续性', '/100', false], ['jitter', '抖动', '/100', true], ['cer', 'CER', '%', true],
      ['lufs', 'LUFS', '', false, -9], ['peak', 'dBTP', '', true], ['range', '锐度波动', '', true], ['samples', '种子数', '', false],
    ];
    $('metricMatrix').innerHTML = `<thead><tr><th class="sticky-col">工作流</th>${columns.map(([, label]) => `<th>${label}</th>`).join('')}<th>结论</th></tr></thead><tbody>${rows.map(row => { const m = metricsFor(row); return `<tr><th class="sticky-col"><i style="--branch:${branchColor(row)}"></i><span>${escapeHtml(row.label)}</span><small>${escapeHtml(row.family)} · ${escapeHtml(row.acceleration)}</small></th>${columns.map(([key, , suffix, inverse, target]) => { const value = m[key]; const display = value == null ? '—' : key === 'cer' ? `${(value * 100).toFixed(0)}%` : key === 'samples' ? value : `${number(value)}${suffix}`; const heatValue = key === 'cer' && value != null ? value * 100 : value; const heatValues = key === 'cer' ? values(key).map(item => item * 100) : values(key); return `<td style="${heatStyle(heatValue, heatValues, inverse, target)}">${escapeHtml(display)}</td>`; }).join('')}<td class="verdict ${escapeHtml(row.quality_status)}">${escapeHtml(statusLabel(row))}</td></tr>`; }).join('')}</tbody>`;
  }

  function renderAnalytics() {
    renderInsights();
    renderScatter();
    renderRadar();
    renderTimeBars();
    renderMatrix();
  }

  function statusLabel(row) {
    if (row.status === 'done' && row.output && row.quality_status === 'failed') return '链路通过，内容失败';
    if (row.status === 'done' && row.output && row.quality_status === 'warning') return '链路通过，内容警告';
    if (row.status === 'done' && row.output) return '标准链路通过';
    if (row.status === 'blocked') return '已阻塞';
    if (row.status === 'failed' || row.status === 'error') return '失败，待修复';
    return '待测试';
  }

  function renderSummary() {
    const summary = report.summary || {};
    $('summary').innerHTML = [
      ['完成', summary.completed || 0],
      ['待测 / 阻塞', summary.pending || 0],
      ['内容失败', summary.quality_failed || 0],
      ['总版本', summary.total || 0],
    ].map(([label, value]) => `<div class="summary-card"><strong>${value}</strong><span>${label}</span></div>`).join('');
    $('acceptance').textContent = report.acceptance || '';
  }

  function renderResults() {
    $('results').innerHTML = report.rows.map(row => {
      const analysis = row.analysis || {};
      const audio = analysis.audio_metrics || {};
      const asr = audio.asr || {};
      const vlm = analysis.vlm_review || {};
      const reason = row.disabled_reason || row.quality_reason || vlm.summary || '';
      const statusClass = row.quality_status === 'failed' ? 'quality-failed' : row.quality_status === 'warning' ? 'quality-warning' : row.status;
      const cross = row.cross_seed || {};
      return `<article class="result-row">
        <i class="status ${escapeHtml(statusClass)}"></i>
        <div class="result-name"><strong>${escapeHtml(row.label)}</strong><small>${escapeHtml(statusLabel(row))}${reason ? ` · ${escapeHtml(reason)}` : ''}</small></div>
        <div class="result-cell"><small>总耗时</small><strong>${number(row.total_sec)} 秒</strong></div>
        <div class="result-cell"><small>执行</small><strong>${number(row.execution_sec)} 秒</strong></div>
        <div class="result-cell"><small>两轮锐度波动</small><strong>${number(cross.sharpness_range)}</strong></div>
        <button class="open-result" data-slug="${escapeHtml(row.slug)}" ${row.video_url ? '' : 'disabled'}>加入对比</button>
      </article>`;
    }).join('');
    document.querySelectorAll('.open-result[data-slug]').forEach(button => button.addEventListener('click', () => {
      const row = report.rows.find(item => item.slug === button.dataset.slug);
      if (!row) return;
      const select = $('selectA').value === row.slug ? $('selectB') : $('selectA');
      select.value = row.slug;
      renderPlayer(select === $('selectA') ? 'A' : 'B');
      document.querySelector('.compare-panel').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
  }

  function optionMarkup() {
    return report.rows.map(row => `<option value="${escapeHtml(row.slug)}">${escapeHtml(row.label)} · ${statusLabel(row)}</option>`).join('');
  }

  function renderPlayer(side) {
    const row = report.rows.find(item => item.slug === $(`select${side}`).value);
    const slot = $(`player${side}`);
    const metrics = $(`metrics${side}`);
    if (!row || !row.video_url) {
      slot.innerHTML = $('emptyPlayerTemplate').innerHTML;
      metrics.innerHTML = row?.disabled_reason ? `<div class="metric wide"><span>当前状态</span><strong>${escapeHtml(row.disabled_reason)}</strong></div>` : '';
      return;
    }
    slot.innerHTML = `<video controls playsinline preload="metadata" poster="${escapeHtml(withBase(row.thumbnail_url))}"><source src="${escapeHtml(withBase(row.video_url))}" type="video/mp4"></video>`;
    const analysis = row.analysis || {};
    const visual = analysis.visual_metrics || {};
    const audio = analysis.audio_metrics || {};
    const asr = audio.asr || {};
    const vlm = analysis.vlm_review || {};
    metrics.innerHTML = [
      ['总耗时', `${number(row.total_sec)}s`],
      ['执行耗时', `${number(row.execution_sec)}s`],
      ['平均清晰度', number(visual.sharpness_laplacian?.mean)],
      ['音量', audio.integrated_lufs == null ? '—' : `${audio.integrated_lufs} LUFS`],
      ['台词 CER', asr.character_error_rate == null ? '—' : `${(asr.character_error_rate * 100).toFixed(0)}%`],
      ['VLM 细节', vlm.detail_score == null ? '—' : `${vlm.detail_score}/100`],
    ].map(([label, value]) => `<div class="metric"><span>${label}</span><strong>${escapeHtml(value)}</strong></div>`).join('') +
      `<div class="metric wide"><span>自动视觉检查</span><strong>${escapeHtml(vlm.summary || '等待视觉模型分析')}</strong></div>`;
  }

  function renderSelectors() {
    $('selectA').innerHTML = optionMarkup();
    $('selectB').innerHTML = optionMarkup();
    const completed = report.rows.filter(row => row.video_url);
    $('selectA').value = completed[0]?.slug || report.rows[0]?.slug || '';
    $('selectB').value = completed[1]?.slug || completed[0]?.slug || report.rows[1]?.slug || '';
    renderPlayer('A');
    renderPlayer('B');
  }

  async function load() {
    $('refreshButton').disabled = true;
    try {
      const seed = $('seedSelect').value;
      const response = await fetch(`${appBase}/api/h3-benchmark?seed=${encodeURIComponent(seed)}`, { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) throw new Error(response.status === 401 ? '请先返回 EZ ComfyUI 登录管理员账号' : `加载失败 (${response.status})`);
      report = await response.json();
      renderSummary();
      renderResults();
      renderSelectors();
      renderAnalytics();
    } catch (error) {
      $('results').innerHTML = `<div class="empty-player"><span>${escapeHtml(error.message)}</span></div>`;
    } finally {
      $('refreshButton').disabled = false;
    }
  }

  $('selectA').addEventListener('change', () => { renderPlayer('A'); renderRadar(); });
  $('selectB').addEventListener('change', () => { renderPlayer('B'); renderRadar(); });
  $('refreshButton').addEventListener('click', load);
  $('seedSelect').addEventListener('change', load);
  $('branchFilter').addEventListener('change', renderMatrix);
  $('sortMetric').addEventListener('change', renderMatrix);
  load();
})();
