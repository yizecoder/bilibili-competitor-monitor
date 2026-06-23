async function api(url, options = {}) {
  const requestOptions = {...options, headers:{'Content-Type':'application/json',...(options.headers||{})}};
  if ((requestOptions.method || 'GET').toUpperCase() === 'GET') requestOptions.cache = 'no-store';
  const response = await fetch(url, requestOptions);
  if (!response.ok) {
    let message = `请求失败 ${response.status}`;
    try { const body = await response.json(); message = body.detail || message; } catch (_) {}
    throw new Error(message);
  }
  if (response.status === 204) return null;
  return response.json();
}
function escapeHtml(value) { const div=document.createElement('div'); div.textContent=value??''; return div.innerHTML; }
function formatNumber(value) { return new Intl.NumberFormat('zh-CN',{notation:Number(value)>=10000?'compact':'standard',maximumFractionDigits:1}).format(value||0); }
function formatDate(value) {
  if (!value) return '-';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '-';
  return date.toLocaleString('zh-CN',{hour12:false,timeZone:window.APP_TIMEZONE||'Asia/Shanghai'});
}
function empty(text) { return `<div class="empty">${escapeHtml(text)}</div>`; }
function levelName(level) { return ({potential:'潜力',viral:'爆款',strong:'强爆款',normal:'普通'})[level]||level||'-'; }
function checkpointMeta(code) {
  const known = {
    backfill: ['历史回溯', '首次导入账号历史视频时采集的当前累计值，不代表发布后固定时间点。'],
    discovered: ['首次发现', '系统检测到新投稿时立即采集。'],
    acceptance: ['验收采集', '系统安装或功能验收时手动采集的快照。'],
    manual: ['手动采集', '用户手动触发检查时采集的快照。'],
    '1h': ['发布后1小时', '计划在视频发布时间后1小时采集。'],
    '6h': ['发布后6小时', '计划在视频发布时间后6小时采集。'],
    '24h': ['发布后24小时', '计划在视频发布时间后24小时采集。'],
    '3d': ['发布后3天', '计划在视频发布时间后第3天采集。'],
    '7d': ['发布后7天', '计划在视频发布时间后第7天采集。']
  };
  if (known[code]) return {label:known[code][0],shortLabel:known[code][0],description:known[code][1]};
  const daily = /^day_(\d+)$/.exec(code || '');
  if (daily) return {label:`发布后第${daily[1]}天`,shortLabel:`第${daily[1]}天`,description:`计划在视频发布时间后第${daily[1]}天采集。`};
  return {label:code||'未知节点',shortLabel:code||'未知',description:'系统记录的数据采集节点。'};
}
function checkpointDisplay(code, delayed) {
  const meta=checkpointMeta(code), delay=delayed?' 本次因电脑离线、任务拥堵或接口失败而晚于计划时间补采。':'';
  return `<span class="checkpoint-help" tabindex="0" title="${escapeHtml(meta.description+delay)}">${escapeHtml(meta.label)} <small>(${escapeHtml(code)})</small> ⓘ${delayed?' ⚠':''}</span>`;
}
function toast(text) { const el=document.querySelector('#toast'); el.textContent=text; el.classList.add('show'); setTimeout(()=>el.classList.remove('show'),2500); }
function showError(error) { console.error(error); toast(error.message||String(error)); }
function noteSummary(note) {
  const normalized=(note||'').replace(/\s+/g,' ').trim();
  return normalized.length>40?normalized.slice(0,40)+'…':normalized;
}
function videoTable(rows, options={}) {
  if (!rows.length) return empty('没有符合条件的视频');
  const noteHeader=options.showNotes?'<th>个人备注</th>':'';
  return `<div class="table-wrap"><table><thead><tr><th>视频</th><th>账号</th><th>发布时间（北京时间）</th><th>播放</th><th>互动</th><th>表现</th>${noteHeader}</tr></thead><tbody>${rows.map(v=>{
    const noteCell=options.showNotes?`<td><button class="note-button" onclick="openVideoNote('${v.bvid}')">${escapeHtml(noteSummary(v.note)||'添加备注')}</button></td>`:'';
    return `<tr><td><a href="/video/${v.bvid}"><strong>${escapeHtml(v.title)}</strong></a><small>${v.bvid}</small></td><td>${escapeHtml(v.account_name||'-')}</td>
    <td>${formatDate(v.published_at)}</td><td>${formatNumber(v.views)}</td><td>赞 ${formatNumber(v.likes)} · 藏 ${formatNumber(v.favorites)}</td>
    <td><span class="badge ${v.viral_level||''}">${levelName(v.viral_level)}</span>${v.baseline_multiple?` ${v.baseline_multiple.toFixed(2)}×`:''}</td>${noteCell}</tr>`;
  }).join('')}</tbody></table></div>`;
}
function insightCards(data) { const list=(v)=>Array.isArray(v)?v.map(x=>`<li>${escapeHtml(x)}</li>`).join(''):''; return `<div class="insight-grid">
  <div><h3>选题</h3><p>${escapeHtml(data.topic_category||'-')}</p><p>${(data.keywords||[]).map(x=>`<span class="tag">${escapeHtml(x)}</span>`).join('')}</p></div>
  <div><h3>目标受众</h3><p>${escapeHtml(data.target_audience||'-')}</p></div><div><h3>标题结构</h3><p>${escapeHtml(data.title_pattern||'-')}</p></div>
  <div><h3>封面</h3><p>${escapeHtml(data.cover_analysis||'-')}</p></div><div class="wide"><h3>内容摘要</h3><p>${escapeHtml(data.content_summary||'-')}</p></div>
  <div><h3>用户需求</h3><ul>${list(data.audience_needs)}</ul></div><div><h3>可复用方向</h3><ul>${list(data.reusable_angles)}</ul></div></div>`; }
api('/api/health').then(()=>{const e=document.querySelector('#health');e.textContent='服务正常';e.classList.add('ok')}).catch(()=>{document.querySelector('#health').textContent='服务异常'});

