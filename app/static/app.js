async function api(url, options = {}) {
  const response = await fetch(url, {headers:{'Content-Type':'application/json',...(options.headers||{})}, ...options});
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
function formatDate(value) { return value ? new Date(value).toLocaleString('zh-CN',{hour12:false}) : '-'; }
function empty(text) { return `<div class="empty">${escapeHtml(text)}</div>`; }
function levelName(level) { return ({potential:'潜力',viral:'爆款',strong:'强爆款',normal:'普通'})[level]||level||'-'; }
function toast(text) { const el=document.querySelector('#toast'); el.textContent=text; el.classList.add('show'); setTimeout(()=>el.classList.remove('show'),2500); }
function showError(error) { console.error(error); toast(error.message||String(error)); }
function videoTable(rows) { return rows.length ? `<div class="table-wrap"><table><thead><tr><th>视频</th><th>账号</th><th>发布时间</th><th>播放</th><th>互动</th><th>表现</th></tr></thead><tbody>${rows.map(v=>`<tr>
  <td><a href="/video/${v.bvid}"><strong>${escapeHtml(v.title)}</strong></a><small>${v.bvid}</small></td><td>${escapeHtml(v.account_name||'-')}</td>
  <td>${formatDate(v.published_at)}</td><td>${formatNumber(v.views)}</td><td>赞 ${formatNumber(v.likes)} · 藏 ${formatNumber(v.favorites)}</td>
  <td><span class="badge ${v.viral_level||''}">${levelName(v.viral_level)}</span>${v.baseline_multiple?` ${v.baseline_multiple.toFixed(2)}×`:''}</td></tr>`).join('')}</tbody></table></div>` : empty('没有符合条件的视频'); }
function insightCards(data) { const list=(v)=>Array.isArray(v)?v.map(x=>`<li>${escapeHtml(x)}</li>`).join(''):''; return `<div class="insight-grid">
  <div><h3>选题</h3><p>${escapeHtml(data.topic_category||'-')}</p><p>${(data.keywords||[]).map(x=>`<span class="tag">${escapeHtml(x)}</span>`).join('')}</p></div>
  <div><h3>目标受众</h3><p>${escapeHtml(data.target_audience||'-')}</p></div><div><h3>标题结构</h3><p>${escapeHtml(data.title_pattern||'-')}</p></div>
  <div><h3>封面</h3><p>${escapeHtml(data.cover_analysis||'-')}</p></div><div class="wide"><h3>内容摘要</h3><p>${escapeHtml(data.content_summary||'-')}</p></div>
  <div><h3>用户需求</h3><ul>${list(data.audience_needs)}</ul></div><div><h3>可复用方向</h3><ul>${list(data.reusable_angles)}</ul></div></div>`; }
api('/api/health').then(()=>{const e=document.querySelector('#health');e.textContent='服务正常';e.classList.add('ok')}).catch(()=>{document.querySelector('#health').textContent='服务异常'});

