const $ = id => document.getElementById(id);
const esc = s => String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ENGINE_LABELS = { renpy: "Ren'Py", rpgmaker: "RPG Maker MV/MZ", tyrano: "TyranoScript", unity: "Unity (BepInEx)", generic: "通用游戏" };

let projects = [], curId = '', curView = 'library', curSubTab = 'pipe';
let activeTask = '', settings = {}, curGlossary = [];
let dictState = { q: '', filter: 'all', page: 1 };
let libTagFilter = '', showTagBar = false;

function toast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(el._t);
  el._t = setTimeout(() => el.style.display = 'none', 3200);
}

function log(msg) {
  const el = $('log');
  if (!el) return;
  el.textContent = `[${new Date().toLocaleTimeString()}] ${msg}\n` + el.textContent;
}

function fmtTime(ts) {
  if (!ts) return '尚未启动';
  const d = new Date(ts * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function fmtMonth(p) {
  const ts = p.last_launched_at || p.updated_at || p.created_at;
  if (!ts) return '未分组';
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

const NT_TOKEN = (() => {
  const fromMeta = (document.querySelector('meta[name="nt-token"]')?.content || '').trim();
  if (fromMeta) return fromMeta;
  const u = new URLSearchParams(location.search);
  const fromQs = (u.get('token') || '').trim();
  if (fromQs) {
    try { sessionStorage.setItem('nt_token', fromQs); } catch (_) {}
    try { history.replaceState(null, '', location.pathname + location.hash); } catch (_) {}
    return fromQs;
  }
  try { return (sessionStorage.getItem('nt_token') || '').trim(); } catch (_) { return ''; }
})();

async function api(url, body) {
  const headers = {};
  if (NT_TOKEN) headers['X-NT-Token'] = NT_TOKEN;
  const opt = body !== undefined
    ? { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
    : { headers };
  const r = await fetch(url, opt);
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}

const curProj = () => projects.find(p => p.id === curId);
const getProj = id => projects.find(p => p.id === id);

/* 弹窗工具 */
function openModal(title, bodyHtml, footerHtml) {
  $('modalTitle').textContent = title;
  $('modalBody').innerHTML = bodyHtml;
  $('modalFooter').innerHTML = footerHtml || '<button class="sec" onclick="closeModal()">关闭</button>';
  $('modalMask').classList.add('open');
}
function closeModal() { $('modalMask').classList.remove('open'); }

/* 初始化与主视图切换 */
function applyTheme(name) {
  const t = ['ocean', 'sky', 'violet', 'light'].includes(name) ? name : 'ocean';
  document.documentElement.setAttribute('data-theme', t);
  localStorage.setItem('nexttrans_theme', t);
  document.querySelectorAll('.theme-dot').forEach(b => b.classList.toggle('active', b.dataset.theme === t));
}

async function init() {
  fetch('/api/ping').catch(() => {});
  setInterval(() => fetch('/api/ping').catch(() => {}), 3000);
  applyTheme(localStorage.getItem('nexttrans_theme') || 'ocean');
  settings = (await api('/api/settings')).settings || {};
  syncControlsFromSettings();
  bindDropzone();
  await loadProjects();
  initUpdater();
}
function bindDropzone() {
  const dz = $('dropZone');
  if (!dz) return;
  ['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => {
    e.preventDefault(); dz.classList.add('dragover');
  }));
  ['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => {
    e.preventDefault(); dz.classList.remove('dragover');
  }));
  dz.addEventListener('drop', e => {
    const txt = (e.dataTransfer.getData('text/plain') || '').trim();
    if (txt) { $('manualDir').value = txt; openDir(txt); return; }
    const f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (f && f.path) { $('manualDir').value = f.path; openDir(f.path); return; }
    toast('浏览器安全限制无法读取拖放文件的完整路径，请点击「选择 Game.exe」或「选择游戏目录」');
  });
}

function syncControlsFromSettings() {
  $('optAutoMount').checked = settings.auto_mount_on_launch !== false;
  $('optAutoBackup').checked = !!settings.auto_backup_on_launch;
  $('optCaptureMissed').checked = settings.capture_missed !== false;
  $('optAutoFont').checked = settings.auto_font !== false;
  const fam = settings.font_family || 'Microsoft YaHei';
  const sel = $('fontSelect');
  if (![...sel.options].some(o => o.value === fam)) {
    const opt = document.createElement('option');
    opt.value = fam; opt.textContent = fam;
    sel.appendChild(opt);
  }
  sel.value = fam;
  $('fontSizeInput').value = settings.font_size || 0;
  updateFontPreview();
}

function updateFontPreview() {
  const fam = $('fontSelect').value || 'Microsoft YaHei';
  const sz = Number($('fontSizeInput').value) || 0;
  const pv = $('fontPreview');
  pv.style.fontFamily = fam;
  pv.style.fontSize = sz > 0 ? `${Math.min(28, Math.max(11, sz))}px` : '14px';
}

async function saveQuickOpts() {
  settings = (await api('/api/settings', {
    auto_mount_on_launch: $('optAutoMount').checked,
    auto_backup_on_launch: $('optAutoBackup').checked,
    capture_missed: $('optCaptureMissed').checked,
    auto_font: $('optAutoFont').checked,
  })).settings;
  toast('启动与挂载选项已保存');
}

async function saveFontOpts() {
  updateFontPreview();
  settings = (await api('/api/settings', {
    font_family: $('fontSelect').value,
    font_size: Number($('fontSizeInput').value) || 0,
  })).settings;
  toast('字体设置已保存');
}

function switchView(v) {
  curView = v;
  document.querySelectorAll('.nav-tab').forEach(b => b.classList.toggle('active', b.dataset.view === v));
  ['library', 'current', 'tasks', 'saves', 'settings', 'prefs'].forEach(k => {
    const el = $('view_' + k);
    if (el) el.classList.toggle('active', k === v);
  });
  if (v === 'library') renderLibrary();
  else if (v === 'tasks' && typeof renderTasksView === 'function') renderTasksView();
  else if (v === 'saves') renderSaves();
  else if (v === 'settings') renderSettings();
  else if (v === 'prefs') renderPrefs();
  else renderCurrentGame();
}

async function loadProjects() {
  projects = (await api('/api/projects')).projects || [];
  $('libCount').textContent = projects.length;
  if (!curId) {
    const lastId = settings.last_project_id;
    if (lastId && projects.some(p => p.id === lastId)) curId = lastId;
    else if (projects.length) curId = projects[0].id;
  }
  if (curId && !projects.some(p => p.id === curId)) curId = projects[0]?.id || '';
  renderCurrentGame();
  refreshSaveCount();
  if (curView === 'library') renderLibrary();
  if (curView === 'saves') renderSaves();
}
let workspaceOpen = false;

function openWorkspaceCurrent() {
  if (!curProj()) return;
  workspaceOpen = true;
  renderCurrentGame();
}

function backToLauncher() {
  workspaceOpen = false;
  renderCurrentGame();
}

/* ==================== 视图 1：当前游戏 ==================== */
function renderCurrentGame() {
  const p = curProj();
  $('topStatus').textContent = p
    ? `当前游戏：${p.name}（${ENGINE_LABELS[p.engine] || p.engine}）`
    : '正在等待选择游戏...';

  const hasLast = !!(settings.last_project_id && getProj(settings.last_project_id)) || projects.length > 0;
  $('btnLaunchLast').disabled = !hasLast;
  ['btnLaunchCur', 'btnMountCur', 'btnUnmountCur', 'btnOpenDirCur', 'btnQuickBackup', 'btnOpenWs'].forEach(id => {
    if ($(id)) $(id).disabled = !p;
  });
  if (!p) {
    workspaceOpen = false;
    $('engineSelect').value = '';
    $('launcherPane').style.display = 'block';
    $('workspace').style.display = 'none';
    return;
  }

  $('engineSelect').value = p.engine || '';
  if (!workspaceOpen) {
    $('launcherPane').style.display = 'block';
    $('workspace').style.display = 'none';
    return;
  }

  $('launcherPane').style.display = 'none';
  $('workspace').style.display = 'block';
  const hbg = $('heroBg'), hcov = $('heroCover');
  if (hbg) hbg.style.backgroundImage = p.has_cover ? `url("${p.cover_url}")` : 'none';
  if (hcov) {
    hcov.innerHTML = p.has_cover
      ? `<img src="${esc(p.cover_url)}" alt="${esc(p.name)}" />`
      : `<div style="text-align:center;color:var(--pri)"><div style="font-size:26px">✦</div><div class="meta">${esc(ENGINE_LABELS[p.engine] || p.engine)}</div></div>`;
  }
  $('pTitle').textContent = p.name;
  $('pEng').textContent = ENGINE_LABELS[p.engine] || p.engine;
  $('pHook').textContent = p.hook_installed ? '已挂载' : '未挂载';
  $('pHook').className = 'badge' + (p.hook_installed ? ' on' : '');
  $('kTotal').textContent = p.total_unique.toLocaleString();
  $('pPath').textContent = p.exe_path ? `${p.game_dir}  (主程序: ${p.exe_path})` : p.game_dir;
  $('kDone').textContent = `${p.translated.toLocaleString()} (${p.coverage_pct}%)`;
  $('kMiss').textContent = p.missing.toLocaleString();
  $('kWarn').textContent = `${p.google_fallback} / ${p.failed}`;
  renderActiveSubTab();
}

async function onEngineChange(eng) {
  const p = curProj();
  if (!p || !eng) return;
  try {
    await api(`/api/projects/${p.id}/update-meta`, { engine: eng });
    toast(`已切换引擎为 ${ENGINE_LABELS[eng] || eng}`);
    await loadProjects();
  } catch (e) { toast('切换失败：' + e.message); }
}

async function pickGameExe() {
  const d = await api('/api/browse-exe', {});
  if (d.path) { $('manualDir').value = d.path; openDir(d.path); }
}

async function pickGameFolder() {
  const d = await api('/api/browse-folder', {});
  if (d.path) { $('manualDir').value = d.path; openDir(d.path); }
}

async function openDir(rawPath, extra = {}) {
  const path = (rawPath || '').trim();
  if (!path) { toast('请先选择或输入游戏目录 / .exe 路径'); return; }
  try {
    const forced = !curProj() ? $('engineSelect').value : '';
    const d = await api('/api/projects/open', { game_dir: path, engine: forced, ...extra });
    if (d.need_confirm && d.matched_project) {
      const mp = d.matched_project;
      const targetPath = d.new_exe_path || d.new_game_dir;
      openModal('检测到同一款游戏的新目录', `
        <div style="font-size:13px;line-height:1.7;margin-bottom:10px">
          通过引擎内部指纹（<code>${esc(d.fingerprint)}</code>）识别出该目录与游戏库中已有的 <strong>《${esc(mp.name)}》</strong> 为同一款游戏！
        </div>
        <div class="entry" style="font-size:12px">
          <div><strong>已有项目：</strong>${esc(mp.name)}（缓存 ${mp.cache_size} 条 · 覆盖率 ${mp.coverage_pct}%）</div>
          <div class="meta">旧目录：${esc(mp.game_dir)}</div>
          <div class="meta" style="color:#7dd3fc">新目录：${esc(d.new_game_dir)}</div>
        </div>
        <div class="meta">推荐选择「升级并继承」：原地保留全部词库、人设卡、术语表、封面与标签，只需对新版本增量翻译。</div>
      `, `
        <button class="sec" onclick="closeModal()">取消</button>
        <button class="sec" onclick="closeModal();openDir(decodeURIComponent('${encodeURIComponent(targetPath)}'),{force_new:true})">作为独立新游戏</button>
        <button class="ok" onclick="closeModal();openDir(decodeURIComponent('${encodeURIComponent(targetPath)}'),{relocate_project_id:'${esc(mp.id)}'})">升级并继承词库</button>
      `);
      return;
    }
    curId = d.project.id;
    settings.last_project_id = curId;
    toast(d.relocated
      ? `已升级《${d.project.name}》到新目录并保留全部词库与人设`
      : `已加载：${d.project.name} (${ENGINE_LABELS[d.project.engine] || d.project.engine})`);
    await loadProjects();
    if (curView !== 'current') switchView('current');
  } catch (e) { toast('检测失败：' + e.message); log(e.message); }
}

async function relocateGameDialog(id) {
  const p = getProj(id); if (!p) return;
  openModal(`为「${p.name}」更换新版本目录`, `
    <div class="meta" style="margin-bottom:10px">换新版目录后，会完整保留原有翻译词库（${p.cache_size} 条）、人设卡、术语表、封面与标签，仅把路径指向新版目录。</div>
    <div class="meta" style="margin-bottom:10px">当前目录：${esc(p.game_dir)}</div>
    <div class="row">
      <button onclick="doRelocatePick('${esc(id)}','exe')">选择新版 Game.exe</button>
      <button class="sec" onclick="doRelocatePick('${esc(id)}','folder')">选择新版游戏目录</button>
    </div>
  `);
}

async function doRelocatePick(id, kind) {
  try {
    const f = await api(kind === 'exe' ? '/api/browse-exe' : '/api/browse-folder', {});
    if (!f.path) return;
    const d = await api(`/api/projects/${id}/relocate`, { path: f.path });
    closeModal();
    toast(`已切换到新版本目录：${d.result.relocated_to}`);
    await loadProjects();
  } catch (e) { toast('切换失败：' + e.message); }
}

function openMergeModal() {
  const others = projects.filter(p => p.id !== curId);
  if (!others.length) { toast('游戏库中暂无其他可合并的游戏'); return; }
  openModal('从其他游戏继承词库 / 人设 / 术语', `
    <div class="meta" style="margin-bottom:8px">把旧版本或同名项目的已译词库、角色人设卡和术语表合并到当前游戏（默认只补缺失，不覆盖已有精校译文）：</div>
    <select id="mgSrcSel" style="width:100%;margin-bottom:10px">
      ${others.map(p => `<option value="${esc(p.id)}">${esc(p.name)}（缓存 ${p.cache_size} 条 · ${ENGINE_LABELS[p.engine] || p.engine}）</option>`).join('')}
    </select>
    <label class="chk"><input type="checkbox" id="mgOverwrite" /> 覆盖当前游戏已存在的同原文译文</label>
  `, `
    <button class="sec" onclick="closeModal()">取消</button>
    <button class="ok" onclick="confirmMerge()">开始合并</button>
  `);
}

async function confirmMerge() {
  try {
    const d = await api(`/api/projects/${curId}/merge-from`, {
      source_project_id: $('mgSrcSel').value,
      overwrite: $('mgOverwrite').checked,
    });
    closeModal();
    const r = d.result;
    toast(`合并完成：词库 +${r.merged_cache}，术语 +${r.merged_terms}，人设 +${r.merged_glossary}`);
    await loadProjects();
  } catch (e) { toast('合并失败：' + e.message); }
}

async function launchLastGame() {
  const targetId = (settings.last_project_id && getProj(settings.last_project_id))
    ? settings.last_project_id
    : (projects[0]?.id || '');
  if (!targetId) { toast('还没有游玩记录'); return; }
  await launchProject(targetId);
}

async function launchProject(id) {
  try {
    const d = await api(`/api/projects/${id}/launch`, {
      auto_mount: $('optAutoMount').checked,
      capture_missed: $('optCaptureMissed').checked,
      auto_font: $('optAutoFont').checked,
    });
    curId = id;
    settings.last_project_id = id;
    workspaceOpen = true;
    toast(d.result.auto_mounted ? '已自动挂载并启动游戏' : '已启动游戏');
    log(`启动游戏：${d.result.launched}`);
    await loadProjects();
    if (curView !== 'current') switchView('current');
  } catch (e) { toast('启动失败：' + e.message); log('启动失败：' + e.message); }
}

function switchSubTab(t) {
  curSubTab = t;
  document.querySelectorAll('.sub-tab').forEach(b => b.classList.toggle('active', b.dataset.t === t));
  ['pipe', 'dict', 'meta', 'images', 'tools'].forEach(k => {
    const el = $('tab_' + k);
    if (el) el.style.display = k === t ? 'block' : 'none';
  });
  renderActiveSubTab();
}

function renderActiveSubTab() {
  if (curSubTab === 'pipe') renderPipe();
  else if (curSubTab === 'dict') renderDict();
  else if (curSubTab === 'meta') renderMeta();
  else if (curSubTab === 'images') renderImagesTab(true);
  else if (curSubTab === 'tools') renderTools();
}

function renderPipe() {
  const p = curProj(); if (!p) return;
  $('tab_pipe').innerHTML = `
    <div class="pipe-hero">
      <button class="pipe-action primary" onclick="pAct('auto-pipeline',{engine:settings.engine||'llm'})">
        <span class="pipe-action-title">⚡ 一键全自动汉化</span>
        <span class="pipe-action-sub">自动串联提取 → 人设 → 术语 → 上下文精翻 → 一键挂载</span>
      </button>
      <button class="pipe-action" onclick="openUpgradeVersionModal()">
        <span class="pipe-action-title">🚀 新版本一键升级</span>
        <span class="pipe-action-sub">100% 继承词库/锁定译文/人设，迁存档并仅翻新增句</span>
      </button>
      <button class="pipe-action" onclick="openLiveEditModal()">
        <span class="pipe-action-title">✏️ 局内边玩边改</span>
        <span class="pipe-action-sub">实时改译文或让 AI 按意见重翻单句，免重启热生效</span>
      </button>
    </div>
    ${(p.failed > 0 || p.google_fallback > 0) ? `
    <div class="row" style="margin-bottom:10px">
      ${p.failed > 0 ? `<button class="err sm" onclick="pAct('retranslate',{source:'failed'})">🔁 重试失败项 (${p.failed})</button>` : ''}
      ${p.google_fallback > 0 ? `<button class="warn sm" onclick="pAct('retranslate',{source:'google'})">✨ AI 精翻兜底 (${p.google_fallback})</button>` : ''}
    </div>` : ''}
    <div id="estBox" class="entry" style="margin-bottom:10px;font-size:12px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px">
      <span class="meta">正在估算本次增量翻译 Token 与参考费用...</span>
    </div>
    <div class="bar" style="height:8px;margin-bottom:12px"><i style="width:${p.coverage_pct}%"></i></div>
    <div class="row between" style="margin-bottom:10px">
      <span class="meta">场景 ${p.scenes} · UI/数据库 ${p.ui_items} · 词库 ${p.cache_size} 条 · 中文字体修复：${settings.auto_font !== false ? '开' : '关'}</span>
    </div>
    <details class="adv-fold">
      <summary>分步手动控制（提取 / 人设 / 增量翻 / 全量润色 / 挂载 / 质检）</summary>
      <div class="adv-fold-body">
        <div class="row">
          <button class="sec sm" onclick="pAct('extract')">1. 提取原文</button>
          <button class="sec sm" onclick="pAct('profiles')">1.5 AI 生成人设卡</button>
          <button class="sm" onclick="pAct('translate',{engine:settings.engine||'llm'})">2. 增量翻译（${settings.engine === 'google' ? 'Google' : '大模型'}）</button>
          <button class="sec sm" onclick="openPolishAllModal()">✨ 全量精翻重译</button>
          <button class="sec sm" onclick="pAct('mount')">3. 一键挂载</button>
          <button class="sec sm" onclick="pAct('qa')">4. 译后质检</button>
        </div>
      </div>
    </details>`;
  loadEstimate(p.id);
}

async function loadEstimate(pid) {
  try {
    const e = await api(`/api/projects/${pid}/estimate`);
    const el = $('estBox');
    if (!el || curId !== pid) return;
    const p = getProj(pid);
    if (!e.missing_lines) {
      if (!p || !p.total_unique) {
        el.innerHTML = `<span class="badge qa">等待原文</span><span class="meta">尚未提取到静态源码（若游戏已打包为 .rpa/.rpyc，请先点「3. 一键挂载」并启动游戏，运行期会自动捕获文本）</span>`;
      } else {
        el.innerHTML = `<span class="badge on">已全部译完</span><span class="meta">当前无剩余待译原文，可直接一键挂载游玩</span>`;
      }
      return;
    }
    const tokK = (e.est_total_tokens / 1000).toFixed(1);
    const costTxt = e.est_cost_cny <= 0 ? '免费（¥0）' : `约 ¥${e.est_cost_cny.toFixed(2)}（${esc(e.price_label)}）`;
    el.innerHTML = `
      <span>💰 <strong>增量翻译估算：</strong>待译 <strong>${e.missing_lines.toLocaleString()}</strong> 句（预计 ${e.est_batches} 批 · ~${tokK}K tokens）</span>
      <span class="badge on">${costTxt}</span>`;
  } catch (_) {}
}

async function renderDict() {
  const p = curProj(); if (!p) return;
  const url = `/api/projects/${p.id}/entries?q=${encodeURIComponent(dictState.q)}&filter=${dictState.filter}&page=${dictState.page}&size=30`;
  const d = await api(url);
  const totalPages = Math.max(1, Math.ceil(d.total / d.size));
  $('tab_dict').innerHTML = `
    <div class="row" style="margin-bottom:10px">
      <input id="dQuery" class="grow" value="${esc(dictState.q)}" placeholder="搜索原文或译文关键词..." onkeydown="if(event.key==='Enter'){dictState.q=this.value;dictState.page=1;renderDict();}" />
      <select onchange="dictState.filter=this.value;dictState.page=1;renderDict()">
        ${[['all', '全部'], ['untranslated', '未译'], ['translated', '已译'], ['failed', '翻译失败'], ['google', 'Google兜底'], ['qa', '质检异常']].map(([v, l]) => `<option value="${v}" ${dictState.filter === v ? 'selected' : ''}>${l}</option>`).join('')}
      </select>
      <button class="sec" onclick="dictState.q=$('dQuery').value;dictState.page=1;renderDict()">搜索</button>
      <button class="warn sm" onclick="pAct('retranslate',{source:dictState.filter==='failed'?'failed':(dictState.filter==='google'?'google':'qa')})">🔁 AI 重试当前异常/失败/兜底</button>
    </div>
    <div class="meta" style="margin-bottom:8px">命中 ${d.total} 条 · 第 ${d.page} / ${totalPages} 页</div>
    ${d.items.map((it, i) => `
      <div class="entry">
        <div class="meta"><span class="badge ${it.tag}">${it.tag}</span> ${esc(it.note)}</div>
        <div style="font-size:13px;margin:5px 0;color:#cbd5e1;white-space:pre-wrap">${esc(it.src)}</div>
        <div class="row">
          <input id="ed_${i}" class="grow" value="${esc(it.dst)}" placeholder="输入译文..." />
          <button class="ok sm" onclick="saveEntry(${i}, decodeURIComponent('${encodeURIComponent(it.src)}'))">保存</button>
        </div>
      </div>`).join('') || '<div class="meta">没有匹配的词条。</div>'}
    <div class="row" style="justify-content:center;margin-top:10px">
      <button class="sec sm" ${d.page <= 1 ? 'disabled' : ''} onclick="dictState.page--;renderDict()">上一页</button>
      <span class="meta">${d.page} / ${totalPages}</span>
      <button class="sec sm" ${d.page >= totalPages ? 'disabled' : ''} onclick="dictState.page++;renderDict()">下一页</button>
    </div>`;
}

async function saveEntry(i, src) {
  try {
    await api(`/api/projects/${curId}/cache-update`, { src, dst: $('ed_' + i).value });
    toast('已校验并保存');
    loadProjects();
  } catch (e) { toast('保存失败：' + e.message); log('校验拦截：' + e.message); }
}

async function renderMeta() {
  const p = curProj(); if (!p) return;
  const [g, t] = await Promise.all([api(`/api/projects/${p.id}/glossary`), api(`/api/projects/${p.id}/terms`)]);
  curGlossary = g.glossary || [];
  const tTxt = Object.entries(t.terms || {}).map(([k, v]) => `${k} = ${v}`).join('\n');
  $('tab_meta').innerHTML = `
    <div class="row between" style="margin-bottom:8px">
      <strong>固定术语表（原文 = 中文）</strong>
      <div class="row">
        <button class="sec sm" onclick="openRulesModal()">三层规则（译前/禁翻/译后）</button>
        <button class="sec sm" onclick="pAct('extract-terms')">AI 自动抽取术语</button>
        <button class="sm" onclick="saveTerms()">保存术语表</button>
      </div>
    </div>
    <textarea id="termsBox" style="width:100%;height:110px;margin-bottom:14px">${esc(tTxt)}</textarea>
    <div class="row between" style="margin-bottom:8px">
      <strong>角色人设卡（${curGlossary.length} 人）</strong>
      <div class="row"><button class="sec sm" onclick="pAct('profiles')">AI 抽样生成</button><button class="sm" onclick="pAct('glossary',{glossary:curGlossary})">保存人设卡</button></div>
    </div>
    ${curGlossary.slice(0, 60).map((c, i) => `
      <div class="entry">
        <div class="meta"><strong>${esc(c.name)}</strong> [${esc(c.var)}] ${esc(c.note)}</div>
        <div class="row" style="margin-top:6px">
          <input value="${esc(c.zh)}" placeholder="固定中文名" onchange="curGlossary[${i}].zh=this.value" style="max-width:140px" />
          <input class="grow" value="${esc(c.style)}" placeholder="语气/性格" onchange="curGlossary[${i}].style=this.value" />
          <input class="grow" value="${esc(c.relations)}" placeholder="称谓/人称" onchange="curGlossary[${i}].relations=this.value" />
        </div>
      </div>`).join('') || '<div class="meta">暂无角色，请先点击“1. 提取原文”。</div>'}`;
}

async function saveTerms() {
  const terms = {};
  $('termsBox').value.split(/\r?\n/).forEach(l => {
    const i = l.indexOf('=');
    if (i > 0) { const k = l.slice(0, i).trim(), v = l.slice(i + 1).trim(); if (k && v) terms[k] = v; }
  });
  await pAct('terms', { terms });
}

async function openRulesModal() {
  if (!curId) return;
  try {
    const d = await api(`/api/projects/${curId}/rules`);
    const r = d.rules || { pre_replace: [], post_replace: [], dnt: [] };
    const preTxt = (r.pre_replace || []).map(x => `${x.src} => ${x.dst}`).join('\n');
    const postTxt = (r.post_replace || []).map(x => `${x.src} => ${x.dst}`).join('\n');
    const dntTxt = (r.dnt || []).join('\n');
    openModal('三层字典规则（译前替换 / 禁翻表 / 译后替换）', `
      <div class="meta" style="margin-bottom:8px">替换规则每行一条，格式：<code>原文本 =&gt; 目标文本</code>；禁翻表每行一个原样保留词。</div>
      <div style="margin-bottom:8px"><strong>译前替换（送给 AI 前）</strong></div>
      <textarea id="rPreBox" style="width:100%;height:72px;margin-bottom:10px" placeholder="OldName => NewName">${esc(preTxt)}</textarea>
      <div style="margin-bottom:8px"><strong>禁翻表（自动占位保护并原样还原）</strong></div>
      <textarea id="rDntBox" style="width:100%;height:64px;margin-bottom:10px" placeholder="HP&#10;MP&#10;EXP">${esc(dntTxt)}</textarea>
      <div style="margin-bottom:8px"><strong>译后替换（润色与统一标点）</strong></div>
      <textarea id="rPostBox" style="width:100%;height:72px" placeholder="，。 => 。">${esc(postTxt)}</textarea>
    `, `<button class="sec" onclick="closeModal()">取消</button><button class="ok" onclick="saveRulesFromModal()">保存规则</button>`);
  } catch (e) { toast('读取规则失败：' + e.message); }
}

async function saveRulesFromModal() {
  const parsePairs = (txt) => txt.split(/\r?\n/).map(l => {
    const i = l.indexOf('=>');
    if (i <= 0) return null;
    const src = l.slice(0, i).trim(), dst = l.slice(i + 2).trim();
    return src ? { src, dst, regex: false } : null;
  }).filter(Boolean);
  const rules = {
    pre_replace: parsePairs($('rPreBox').value),
    post_replace: parsePairs($('rPostBox').value),
    dnt: $('rDntBox').value.split(/\r?\n/).map(s => s.trim()).filter(Boolean),
  };
  await pAct('rules', { rules });
  closeModal();
}

function openUpgradeVersionModal() {
  const p = curProj(); if (!p) return;
  openModal('🚀 新版本一键升级一条龙', `
    <div class="meta" style="margin-bottom:10px">将当前项目「<strong>${esc(p.name)}</strong>」原地升级到新版本目录：100% 保留旧词库、锁定译文、人设卡与三层规则，自动迁移存档并仅增量精翻新增剧情。</div>
    <div class="row" style="margin-bottom:10px">
      <input id="upgDir" class="grow" placeholder="选择新版本游戏目录（例如 Game_v0.9）" />
      <button class="sec sm" onclick="pickUpgradeDir()">浏览...</button>
    </div>
    <label class="chk" style="margin-bottom:6px"><input id="upgSaves" type="checkbox" checked /> 自动备份老版本存档并迁移到新版本</label>
    <label class="chk" style="margin-bottom:6px"><input id="upgTrans" type="checkbox" checked /> 自动重新提取并仅增量精翻新增句</label>
    <label class="chk"><input id="upgMount" type="checkbox" checked /> 完成后自动一键挂载</label>
  `, `<button class="sec" onclick="closeModal()">取消</button><button class="ok" onclick="runUpgradeVersion()">开始一键升级</button>`);
}

async function pickUpgradeDir() {
  try {
    const r = await api('/api/browse-folder', {});
    if (r.path && $('upgDir')) $('upgDir').value = r.path;
  } catch (e) { toast(e.message); }
}

async function runUpgradeVersion() {
  const newDir = ($('upgDir')?.value || '').trim();
  if (!newDir) return toast('请先选择新版本游戏目录');
  const migrate_saves = !!$('upgSaves')?.checked;
  const auto_translate = !!$('upgTrans')?.checked;
  const auto_mount = !!$('upgMount')?.checked;
  closeModal();
  await pAct('upgrade-version', { new_game_dir: newDir, migrate_saves, auto_translate, auto_mount, engine: settings.engine || 'llm' });
}

let liveEditTimer = null;
function openLiveEditModal() {
  const p = curProj(); if (!p) return;
  openModal('✏️ 局内边玩边改（热生效，免重启游戏）', `
    <div class="row between" style="margin-bottom:8px">
      <span class="meta">显示游戏最近渲染的对白；修改保存后自动锁定并热推回游戏（Ren'Py 2秒内自动刷新）。</span>
      <button class="sec sm" onclick="refreshLiveRecent()">刷新</button>
    </div>
    <div id="liveRecentList" style="max-height:55vh;overflow:auto"><div class="meta">正在拉取局内对白流...</div></div>
  `, `<button class="sec" onclick="closeLiveEditModal()">关闭</button>`);
  refreshLiveRecent();
  if (liveEditTimer) clearInterval(liveEditTimer);
  liveEditTimer = setInterval(refreshLiveRecent, 3000);
}

function closeLiveEditModal() {
  if (liveEditTimer) { clearInterval(liveEditTimer); liveEditTimer = null; }
  closeModal();
}

let curLiveItems = [];
async function refreshLiveRecent() {
  const el = $('liveRecentList');
  if (!el || !curId) { if (liveEditTimer) { clearInterval(liveEditTimer); liveEditTimer = null; } return; }
  try {
    const d = await api(`/api/projects/${curId}/live-recent`);
    curLiveItems = d.items || [];
    if (!curLiveItems.length) {
      el.innerHTML = '<div class="meta">暂无局内对白记录。请先挂载并启动游戏推进几句对话。</div>';
      return;
    }
    el.innerHTML = curLiveItems.map((it, i) => `
      <div class="entry" style="margin-bottom:8px">
        <div class="meta" style="margin-bottom:4px">${it.locked ? '<span class="badge on">已锁定</span> ' : ''}${esc(it.src)}</div>
        <div class="row" style="gap:6px">
          <input id="liveDst_${i}" class="grow" value="${esc(it.dst)}" />
          <button class="ok sm" onclick="saveLiveOverride(${i})">热修并锁定</button>
        </div>
        <div class="row" style="gap:6px;margin-top:6px">
          <input id="liveNote_${i}" class="grow" placeholder="可选：输入AI重翻意见（如：语气更温柔口语一点）" />
          <button class="sec sm" onclick="liveRetranslate(${i})">✨ AI 重翻此句</button>
        </div>
      </div>`).join('');
  } catch (e) { el.innerHTML = `<div class="meta">拉取失败：${esc(e.message)}</div>`; }
}

async function saveLiveOverride(i) {
  const it = curLiveItems[i]; if (!it) return;
  const dst = ($('liveDst_' + i)?.value || '').trim();
  if (!dst) return toast('译文不能为空');
  try {
    await api(`/api/projects/${curId}/live-override`, { src: it.src, dst });
    toast('已锁定并热推送回游戏');
    refreshLiveRecent();
  } catch (e) { toast('保存失败：' + e.message); }
}

async function liveRetranslate(i) {
  const it = curLiveItems[i]; if (!it) return;
  const note = ($('liveNote_' + i)?.value || '').trim();
  try {
    toast('正在用 AI 重新精翻此句...');
    const r = await api(`/api/projects/${curId}/live-retranslate`, { src: it.src, old_dst: it.dst, note });
    if ($('liveDst_' + i)) $('liveDst_' + i).value = r.dst || '';
    toast('AI 重翻完成并已热推回游戏');
    refreshLiveRecent();
  } catch (e) { toast('重翻失败：' + e.message); }
}

function renderTools() {
  const p = curProj(); if (!p) return;
  $('tab_tools').innerHTML = `<div class="grid2">
    <div class="entry"><strong>导入旧词库（MTool JSON / 压缩词库）</strong><div class="meta">自动提取旧角色名与术语到人设卡；支持增量复用或导入为全量精翻底稿</div><button class="sec sm" style="margin-top:8px" onclick="openImportDictModal()">导入旧 JSON（选模式）</button></div>
    <div class="entry"><strong>导出 MTool 挂载 JSON</strong><div class="meta">可选 MTool ManualTransFile.json 对齐占位符碎片键</div><div class="row" style="margin-top:8px"><button class="sec sm" onclick="pAct('export-mtool')">直接导出</button><button class="sm" onclick="pickFileAct('export-mtool','template_path')">选模板对齐导出</button></div></div>
    <div class="entry"><strong>导出独立汉化补丁（.zip）</strong><div class="meta">脱离 NextTrans 可直接发给朋友解压使用${p.engine === 'renpy' ? '；Ren\'Py 也支持导出官方 tl/schinese' : ''}</div><div class="row" style="margin-top:8px"><button class="sm" onclick="pAct('export-patch')">导出独立补丁 ZIP</button>${p.engine === 'renpy' ? `<button class="sec sm" onclick="pAct('export-renpy-tl')">导出官方 tl/schinese</button>` : ''}</div></div>
    <div class="entry"><strong>.ntpack 译文包（跨版本 / 分享）</strong><div class="meta">打包词库（含锁定状态）、人设卡、术语表与三层规则</div><div class="row" style="margin-top:8px"><button class="sec sm" onclick="pAct('export-ntpack')">导出 .ntpack</button><button class="sm" onclick="pickFileAct('import-ntpack','path')">导入 .ntpack</button></div></div>
    <div class="entry"><strong>Excel / CSV 防误改校对表</strong><div class="meta">按哈希回填，避免手改 JSON 破坏原文键</div><div class="row" style="margin-top:8px"><button class="sec sm" onclick="pAct('export-csv',{source:'qa'})">导出质检 CSV</button><button class="sec sm" onclick="pickFileAct('import-csv','path')">导回校对 CSV</button></div></div>
    <div class="entry"><strong>从其他游戏继承词库 / 人设</strong><div class="meta">同一游戏不同名建了重复项目时，一键合并旧版词库与人设卡</div><button class="sec sm" style="margin-top:8px" onclick="openMergeModal()">选择来源游戏合并</button></div>
    <div class="entry"><strong>☁ WebDAV 翻译资产云同步</strong><div class="meta">与存档同属一个游戏目录，单独存放在 <code>translation/</code>（缓存+人设+术语）</div><div class="row" style="margin-top:8px"><button class="sm" onclick="syncTranslationCloud('both',curId)">☁ 双向同步</button><button class="sec sm" onclick="syncTranslationCloud('upload',curId)">⬆ 上传</button><button class="sec sm" onclick="syncTranslationCloud('download',curId)">⬇ 拉取</button></div></div>
    <div class="entry"><strong>运行期漏句回收</strong><div class="meta">游玩时会自动实时翻译漏句并热更新；也可一键回收离线捕获的 nexttrans_missed.json</div><button class="sec sm" style="margin-top:8px" onclick="pAct('import-missed')">一键回收漏句</button></div>
    <div class="entry"><strong>快捷打开目录</strong><div class="meta">在 Windows 资源管理器中打开游戏或词库目录</div><div class="row" style="margin-top:8px"><button class="sec sm" onclick="pAct('open-dir',{which:'game'})">游戏目录</button><button class="sec sm" onclick="pAct('open-dir',{which:'project'})">词库目录</button></div></div>
    <div class="entry"><strong>从库中移除</strong><div class="meta">仅删除 NextTrans 内部项目记录，不删原游戏文件</div><button class="err sm" style="margin-top:8px" onclick="removeProject(curId)">移除此游戏</button></div>
  </div>`;
}

function openImportDictModal() {
  openModal('导入旧 JSON 词库（自动继承旧角色名）', `
    <div class="meta" style="margin-bottom:10px">导入时会自动识别旧 JSON 中的角色中文名并同步到「角色人设卡」和「术语表」，确保后续翻译不串名。</div>
    <div class="entry" style="margin-bottom:8px">
      <label class="chk" style="padding:0;background:none"><input type="radio" name="impMode" value="merge" checked /> <strong>增量复用（翻新版本推荐）</strong></label>
      <div class="meta" style="margin-top:4px">旧译文合入主缓存 + 继承旧角色名；之后点「增量翻译」只翻新版本新增的句子。</div>
    </div>
    <div class="entry" style="margin-bottom:8px">
      <label class="chk" style="padding:0;background:none"><input type="radio" name="impMode" value="polish_base" /> <strong>导入为精翻底稿（洗掉机翻味）</strong></label>
      <div class="meta" style="margin-top:4px">旧译文作为参考底稿（old_dst）+ 继承旧角色名；之后点「全量精翻重译」用大模型整部重翻润色。</div>
    </div>
    <div class="entry" style="margin-bottom:0">
      <label class="chk" style="padding:0;background:none"><input type="radio" name="impMode" value="names_only" /> <strong>仅提取旧角色名与术语（不导入旧译文）</strong></label>
      <div class="meta" style="margin-top:4px">跳过粗糙旧译文，只把旧 JSON 的角色名和专名同步到人设卡/术语表，从零精翻。</div>
    </div>
  `, `
    <button class="sec" onclick="closeModal()">取消</button>
    <button class="ok" onclick="doImportDictWithMode()">选择 JSON 文件并导入</button>
  `);
}

async function doImportDictWithMode() {
  const mode = document.querySelector('input[name="impMode"]:checked')?.value || 'merge';
  const f = await api('/api/browse-file', {});
  if (!f.path) return;
  closeModal();
  try {
    const d = await api(`/api/projects/${curId}/import-dict`, { path: f.path, mode });
    const r = d.result;
    toast(`导入完成：词条 +${r.imported}，自动同步角色名 ${r.synced_chars} 个、术语 ${r.synced_terms} 条`);
    log(`导入旧词库(${mode})：` + JSON.stringify(r));
    await loadProjects();
  } catch (e) { toast('导入失败：' + e.message); }
}

function openPolishAllModal() {
  const p = curProj(); if (!p) return;
  openModal('✨ 全量精翻 / 润色重译（保留角色名）', `
    <div style="font-size:13px;line-height:1.7;margin-bottom:10px">
      将忽略“已译跳过”，把整部游戏的 <strong>${p.total_unique.toLocaleString()}</strong> 句原文按场景上下文重新发给大模型精翻；
      已有旧译文会作为参考底稿（<code>old_dst</code>）传入，并严格遵循「角色人设卡」和「术语表」中的旧命名习惯。
    </div>
    <label class="chk"><input type="checkbox" id="plReset" /> 从头开始（不勾选则从上次中断处断点续翻）</label>
  `, `
    <button class="sec" onclick="closeModal()">取消</button>
    <button class="ok" onclick="startPolishAll()">开始全量精翻</button>
  `);
}

function startPolishAll() {
  const reset_polish = !!$('plReset')?.checked;
  closeModal();
  pAct('translate', { engine: settings.engine || 'llm', polish_all: true, reset_polish });
}

/* ==================== 视图 2：游戏库 ==================== */
function toggleTagBar() {
  showTagBar = !showTagBar;
  $('btnTagToggle').classList.toggle('warn', showTagBar || !!libTagFilter);
  renderLibrary();
}

function setTagFilter(tag) {
  libTagFilter = libTagFilter === tag ? '' : tag;
  renderLibrary();
}

function renderLibrary() {
  const allTags = [...new Set(projects.flatMap(p => p.tags || []))].sort();
  const bar = $('tagFilterBar');
  if (showTagBar || libTagFilter) {
    bar.style.display = 'flex';
    bar.innerHTML = `<span class="meta">标签筛选：</span>` +
      `<span class="tag-pill ${!libTagFilter ? 'active' : ''}" style="cursor:pointer" onclick="setTagFilter('')">全部</span>` +
      (allTags.length
        ? allTags.map(t => `<span class="tag-pill ${libTagFilter === t ? 'active' : ''}" style="cursor:pointer" onclick="setTagFilter('${esc(t)}')">${esc(t)}</span>`).join('')
        : '<span class="meta">暂无标签，可在下方游戏卡片中点击 + 添加</span>');
  } else {
    bar.style.display = 'none';
  }

  const q = ($('libSearch').value || '').trim().toLowerCase();
  const flt = $('libFilter').value || 'all';
  const filtered = projects.filter(p => {
    if (flt === 'favorite' && !p.favorite) return false;
    if (flt === 'running' && !p.running) return false;
    if (flt === 'playing' && p.play_status !== 'playing') return false;
    if (flt === 'completed' && p.play_status !== 'completed') return false;
    if (flt === 'official_zh' && p.translation_mode !== 'official_zh' && p.engine !== 'generic') return false;
    if (flt === 'mounted' && !p.hook_installed) return false;
    if (flt === 'unmounted' && p.hook_installed) return false;
    if (['renpy', 'rpgmaker', 'tyrano', 'unity', 'generic'].includes(flt) && p.engine !== flt) return false;
    if (libTagFilter && !(p.tags || []).includes(libTagFilter)) return false;
    if (!q) return true;
    const hay = `${p.name} ${p.note || ''} ${(p.tags || []).join(' ')} ${p.game_dir} ${p.engine}`.toLowerCase();
    return hay.includes(q);
  });

  if (!filtered.length) {
    $('libraryBody').innerHTML = `<div class="card" style="text-align:center;padding:42px 20px">
      <div class="meta" style="margin-bottom:14px">点击「📁 批量扫盘」一次性导入整个游戏文件夹，或点击「+ 添加游戏」单独添加</div>
      <div class="row" style="justify-content:center">
        <button onclick="openScanWizard()">📁 批量扫盘导入</button>
        <button class="sec" onclick="pickGameFolder()">+ 添加单个游戏</button>
      </div>
    </div>`;
    return;
  }

  // 按年月分组
  const groups = new Map();
  filtered.forEach(p => {
    const m = fmtMonth(p);
    if (!groups.has(m)) groups.set(m, []);
    groups.get(m).push(p);
  });

  const layout = localStorage.getItem('nexttrans_lib_layout') || 'grid';
  $('btnLayoutList')?.classList.toggle('active', layout === 'list');
  $('btnLayoutGrid')?.classList.toggle('active', layout === 'grid');

  let html = '';
  for (const [month, list] of groups.entries()) {
    html += `<div class="month-header"><span>${esc(month)}</span><span class="meta">${list.length} 款游戏</span></div>`;
    html += layout === 'grid'
      ? `<div class="lib-grid">${list.map(p => renderLibGridCard(p)).join('')}</div>`
      : list.map(p => renderLibCard(p)).join('');
  }
  $('libraryBody').innerHTML = html;
}

function setLibLayout(mode) {
  localStorage.setItem('nexttrans_lib_layout', mode === 'grid' ? 'grid' : 'list');
  renderLibrary();
}

function renderLibGridCard(p) {
  const playTxt = typeof formatPlayTime === 'function' ? formatPlayTime(p.play_seconds) : '';
  const isOfficial = p.translation_mode === 'official_zh' || p.engine === 'generic';
  const statusMap = { unplayed: '未玩', playing: '🕹 游玩中', completed: '🏆 已通关', dropped: '⏸ 搁置' };
  const stLabel = statusMap[p.play_status || 'unplayed'] || '未玩';
  return `
  <div class="lib-gcard ${p.id === curId ? 'is-current' : ''}" ondblclick="launchProject('${p.id}')">
    <div class="lib-cover" onclick="enterWorkspace('${p.id}')" title="单击进入详情，双击卡片直接启动游戏">
      ${p.has_cover
        ? `<img src="${esc(p.cover_url)}" alt="${esc(p.name)}" />`
        : `<div class="lib-cover-placeholder"><span class="icon">✦</span><span class="meta">${esc(ENGINE_LABELS[p.engine] || p.engine)}</span></div>`}
      <div class="lib-cover-badges">
        <span class="badge">${esc(ENGINE_LABELS[p.engine] || p.engine)}</span>
        ${p.running ? '<span class="badge running">● 运行中</span>' : (isOfficial ? '<span class="badge on">官中/直玩</span>' : (p.hook_installed ? '<span class="badge on">已挂载</span>' : ''))}
      </div>
    </div>
    <div class="lib-gcard-body">
      <div class="row between" style="gap:4px">
        <div class="lib-gcard-title grow" title="${esc(p.name)}">${esc(p.name)}</div>
        <button class="fav-btn ${p.favorite ? 'on' : ''}" onclick="event.stopPropagation();toggleFavorite('${p.id}',${!p.favorite})" title="${p.favorite ? '取消收藏' : '加入收藏'}">${p.favorite ? '★' : '☆'}</button>
      </div>
      ${isOfficial
        ? `<div class="row between"><span class="meta">${stLabel}</span><span class="meta">${playTxt ? '⏱ ' + playTxt : ('启动 ' + (p.launch_count || 0) + ' 次')}</span></div>`
        : `<div class="row between"><span class="meta">覆盖率 ${p.coverage_pct}% · ${stLabel}</span><span class="meta">${playTxt ? '⏱ ' + playTxt : (p.translated + '/' + p.total_unique)}</span></div><div class="bar"><i style="width:${p.coverage_pct}%"></i></div>`}
      <div class="row" style="margin-top:4px">
        <button class="sm grow" onclick="enterWorkspace('${p.id}')">${isOfficial ? '详情 / 存档' : '详情 / 翻译'}</button>
        <button class="ok sm" onclick="launchProject('${p.id}')">${p.running ? '运行中' : '启动'}</button>
        <button class="sec sm" onclick="relocateGameDialog('${p.id}')" title="换新版目录">换新版</button>
      </div>
    </div>
  </div>`;
}
function renderLibCard(p) {
  const tagsHtml = (p.tags || []).map(t =>
    `<span class="tag-pill">${esc(t)}<button title="移除标签" onclick="removeTag('${p.id}', decodeURIComponent('${encodeURIComponent(t)}'))">×</button></span>`
  ).join('');
  const firstLabel = p.first_launched_at
    ? `首次启动: ${fmtTime(p.first_launched_at)}`
    : `添加时间: ${fmtTime(p.created_at)}`;
  return `
  <div class="lib-card ${p.id === curId ? 'is-current' : ''}">
    <div class="lib-cover" onclick="enterWorkspace('${p.id}')" title="点击进入翻译工作台">
      ${p.has_cover
        ? `<img src="${esc(p.cover_url)}" alt="${esc(p.name)}" />`
        : `<div class="lib-cover-placeholder"><span class="icon">🎮</span><span class="meta">${esc(ENGINE_LABELS[p.engine] || p.engine)}</span></div>`}
      <div class="lib-cover-badges">
        <span class="badge">${esc(ENGINE_LABELS[p.engine] || p.engine)}</span>
        ${p.hook_installed ? '<span class="badge on">已挂载</span>' : ''}
      </div>
    </div>
    <div class="lib-body">
      <div class="lib-title-row">
        <div class="lib-title">译名: ${esc(p.name)}</div>
        <div class="row" style="gap:8px;min-width:170px">
          <div class="bar" style="width:100px"><i style="width:${p.coverage_pct}%"></i></div>
          <span class="meta">${p.translated}/${p.total_unique} (${p.coverage_pct}%)</span>
        </div>
      </div>
      <div class="lib-times">
        <div>最后启动: ${fmtTime(p.last_launched_at)}</div>
        <div>${firstLabel}</div>
      </div>
      <div class="lib-tags">
        <span>标签:</span>
        ${tagsHtml}
        <button class="tag-add-btn" title="添加标签" onclick="promptAddTag('${p.id}')">+</button>
      </div>
      <input class="lib-note" value="${esc(p.note || '')}" placeholder="备注: (编辑 备注，回车或失焦自动保存)"
        onkeydown="if(event.key==='Enter'){this.blur()}"
        onblur="saveNote('${p.id}', this.value)" />
      <div class="lib-actions">
        <button class="sm" onclick="enterWorkspace('${p.id}')">进入工作台</button>
        <button class="ok sm" onclick="launchProject('${p.id}')">启动游戏</button>
        <button class="sec sm" onclick="removeProject('${p.id}')">从库中移除</button>
        <button class="sec sm" onclick="promptRename('${p.id}')">修改游戏名</button>
        <button class="warn sm" onclick="relocateGameDialog('${p.id}')">换新版目录</button>
        <button class="sec sm" onclick="showGameInfo('${p.id}')">信息</button>
        <button class="sec sm" onclick="pickCover('${p.id}')">选择封面图片</button>
        ${p.has_cover ? `<button class="err sm" onclick="deleteCover('${p.id}')">删除封面</button>` : ''}
        <button class="sec sm" onclick="openGameDir('${p.id}')">打开游戏位置</button>
      </div>
    </div>
  </div>`;
}

function enterWorkspace(id) {
  curId = id;
  workspaceOpen = true;
  switchView('current');
}

async function saveNote(id, note) {
  const p = getProj(id);
  if (!p || (p.note || '') === note) return;
  try {
    await api(`/api/projects/${id}/update-meta`, { note });
    p.note = note;
    toast('备注已保存');
  } catch (e) { toast('保存备注失败：' + e.message); }
}

function promptRename(id) {
  const p = getProj(id); if (!p) return;
  openModal('修改游戏名', `
    <div class="meta" style="margin-bottom:8px">原名：${esc(p.name)}</div>
    <input id="renameInput" style="width:100%" value="${esc(p.name)}" onkeydown="if(event.key==='Enter') confirmRename('${id}')" />
  `, `
    <button class="sec" onclick="closeModal()">取消</button>
    <button onclick="confirmRename('${id}')">保存</button>
  `);
  setTimeout(() => $('renameInput')?.focus(), 40);
}

async function confirmRename(id) {
  const name = ($('renameInput').value || '').trim();
  if (!name) { toast('游戏名不能为空'); return; }
  await api(`/api/projects/${id}/update-meta`, { name });
  closeModal();
  toast('游戏名已更新');
  await loadProjects();
}

function promptAddTag(id) {
  const p = getProj(id); if (!p) return;
  openModal(`为「${p.name}」添加标签`, `
    <input id="tagInput" style="width:100%" placeholder="输入标签名（多个可用逗号分隔）" onkeydown="if(event.key==='Enter') confirmAddTag('${id}')" />
  `, `
    <button class="sec" onclick="closeModal()">取消</button>
    <button onclick="confirmAddTag('${id}')">添加</button>
  `);
  setTimeout(() => $('tagInput')?.focus(), 40);
}

async function confirmAddTag(id) {
  const p = getProj(id); if (!p) return;
  const raw = ($('tagInput').value || '').trim();
  if (!raw) return;
  const added = raw.split(/[,，\s]+/).map(s => s.trim()).filter(Boolean);
  const tags = [...new Set([...(p.tags || []), ...added])];
  await api(`/api/projects/${id}/update-meta`, { tags });
  closeModal();
  toast('标签已添加');
  await loadProjects();
}

async function removeTag(id, tag) {
  const p = getProj(id); if (!p) return;
  const tags = (p.tags || []).filter(t => t !== tag);
  await api(`/api/projects/${id}/update-meta`, { tags });
  await loadProjects();
}

async function pickCover(id) {
  try {
    const f = await api('/api/browse-image', {});
    if (!f.path) return;
    await api(`/api/projects/${id}/cover`, { path: f.path });
    toast('封面图片已更新');
    await loadProjects();
  } catch (e) { toast('设置封面失败：' + e.message); }
}

async function autoCover(id) {
  try {
    const d = await api(`/api/projects/${id}/auto-cover`, {});
    toast('已自动抓取游戏封面');
    log(`自动封面：${d.result.source}`);
    await loadProjects();
  } catch (e) { toast(e.message); }
}

async function deleteCover(id) {
  if (!confirm('确定移除该游戏的封面图片？')) return;
  await api(`/api/projects/${id}/cover`, { action: 'delete' });
  toast('已删除封面');
  await loadProjects();
}

function showGameInfo(id) {
  const p = getProj(id); if (!p) return;
  openModal(`游戏信息 — ${p.name}`, `
    <table class="info-table">
      <tr><td>项目 ID</td><td>${esc(p.id)}</td></tr>
      <tr><td>游戏引擎</td><td>${esc(ENGINE_LABELS[p.engine] || p.engine)}</td></tr>
      <tr><td>挂载状态</td><td>${p.hook_installed ? '已挂载' : '未挂载'}</td></tr>
      <tr><td>游戏目录</td><td>${esc(p.game_dir)}</td></tr>
      <tr><td>主程序</td><td>${esc(p.exe_path || '自动检测')}</td></tr>
      <tr><td>翻译进度</td><td>${p.translated} / ${p.total_unique}（${p.coverage_pct}%），缓存 ${p.cache_size} 条</td></tr>
      <tr><td>剧情 / UI</td><td>${p.scenes} 场景 / ${p.ui_items} UI 词条</td></tr>
      <tr><td>异常统计</td><td>Google 兜底 ${p.google_fallback} · 失败 ${p.failed}</td></tr>
      <tr><td>添加时间</td><td>${fmtTime(p.created_at)}</td></tr>
      <tr><td>首次启动</td><td>${fmtTime(p.first_launched_at)}</td></tr>
      <tr><td>最后启动</td><td>${fmtTime(p.last_launched_at)}</td></tr>
    </table>
  `);
}

async function openGameDir(id) {
  try { await api(`/api/projects/${id}/open-dir`, { which: 'game' }); }
  catch (e) { toast('打开失败：' + e.message); }
}

async function removeProject(id) {
  const p = getProj(id); if (!p) return;
  if (!confirm(`确定将「${p.name}」从 NextTrans 游戏库移除？（不会删除电脑上的原游戏文件）`)) return;
  await api(`/api/projects/${id}/delete`, {});
  if (curId === id) curId = '';
  toast('已从游戏库移除');
  await loadProjects();
}

/* ==================== 视图 4：AI 翻译与接口配置 ==================== */
const PROTO_LABELS = { openai: 'OpenAI 兼容', anthropic: 'Claude 原生', gemini: 'Gemini 原生', ollama: '本地 Ollama' };
let llmPresets = [];
let editProfId = '';
let fetchedModels = [];

async function renderSettings() {
  if (!llmPresets.length) {
    try { llmPresets = (await api('/api/llm/presets')).presets || []; } catch (_) {}
  }
  const profs = settings.llm_profiles || [];
  if (!editProfId || !profs.some(p => p.id === editProfId)) {
    editProfId = settings.active_profile_id || profs[0]?.id || '';
  }
  const cur = profs.find(p => p.id === editProfId) || {
    id: '', name: '新大模型方案', protocol: 'openai', api_base: 'https://api.openai.com/v1',
    api_key: '', model: 'gpt-4o-mini', temperature: 0.3, batch_size: 30, workers: 4, timeout: 90, custom_prompt: '',
  };
  const activeProf = profs.find(p => p.id === settings.active_profile_id) || profs[0];

  $('settingsBody').innerHTML = `
  <div class="card">
    <div class="row between">
      <div class="row">
        <strong>默认翻译模式：</strong>
        <select id="s_engine" onchange="saveGlobalEngine()">
          <option value="llm" ${settings.engine !== 'google' ? 'selected' : ''}>大模型上下文精翻（+Google 兜底）</option>
          <option value="google" ${settings.engine === 'google' ? 'selected' : ''}>免费 Google 翻译（免 Key）</option>
        </select>
        <label class="chk" style="margin-left:8px"><input id="s_font" type="checkbox" ${settings.auto_font !== false ? 'checked' : ''} onchange="saveGlobalEngine()" /> Ren'Py 挂载自动修复中文字体</label>
      </div>
      <div class="meta">当前生效接口：<strong>${esc(activeProf?.name || '未设置')}</strong>（${esc(PROTO_LABELS[activeProf?.protocol] || activeProf?.protocol || 'openai')} · ${esc(activeProf?.model || '')}）</div>
    </div>
  </div>

  <div class="ai-layout">
    <div class="card" style="margin-bottom:0">
      <div class="row between" style="margin-bottom:10px">
        <strong>接口方案（${profs.length}）</strong>
        <button class="sm" onclick="newLlmProfile()">+ 新建方案</button>
      </div>
      ${profs.map(p => {
        const isAct = p.id === settings.active_profile_id;
        return `
        <div class="prof-item ${p.id === editProfId ? 'editing' : ''}" onclick="selectEditProfile('${esc(p.id)}')">
          <div class="row between" style="margin-bottom:4px">
            <strong style="font-size:13px">${esc(p.name)}</strong>
            ${isAct ? '<span class="badge on">使用中</span>' : '<span class="badge">' + esc(PROTO_LABELS[p.protocol] || p.protocol) + '</span>'}
          </div>
          <div class="meta">${esc(p.model)}</div>
          <div class="row" style="margin-top:6px" onclick="event.stopPropagation()">
            ${!isAct ? `<button class="ok sm" onclick="activateLlmProfile('${esc(p.id)}')">启用</button>` : ''}
            ${profs.length > 1 ? `<button class="err sm" onclick="deleteLlmProfile('${esc(p.id)}')">删除</button>` : ''}
          </div>
        </div>`;
      }).join('')}
    </div>

    <div class="card" style="margin-bottom:0">
      <div class="row between" style="margin-bottom:10px">
        <strong>${cur.id ? `编辑方案：${esc(cur.name)}` : '新建大模型接口方案'}</strong>
        <span class="meta">支持 OpenAI 兼容 / Claude / Gemini / 本地 Ollama</span>
      </div>
      <div class="preset-bar">
        <span class="meta" style="align-self:center">快速填入预设：</span>
        ${llmPresets.map(pr => `<button class="sec sm" onclick="applyLlmPreset('${esc(pr.id)}')">${esc(pr.label)}</button>`).join('')}
      </div>
      <div class="grid2">
        <label class="entry" style="margin-bottom:0">
          <span class="meta">方案名称</span>
          <input id="p_name" style="width:100%;margin-top:6px" value="${esc(cur.name)}" placeholder="如 DeepSeek 主力 / 本地 Ollama" />
        </label>
        <label class="entry" style="margin-bottom:0">
          <span class="meta">接口协议适配层</span>
          <select id="p_proto" style="width:100%;margin-top:6px" onchange="onProtoChange(this.value)">
            <option value="openai" ${cur.protocol === 'openai' ? 'selected' : ''}>OpenAI 兼容（DeepSeek / 中转站 / OpenRouter / 硅基流动）</option>
            <option value="anthropic" ${cur.protocol === 'anthropic' ? 'selected' : ''}>Anthropic Claude 原生协议</option>
            <option value="gemini" ${cur.protocol === 'gemini' ? 'selected' : ''}>Google Gemini 原生协议</option>
            <option value="ollama" ${cur.protocol === 'ollama' ? 'selected' : ''}>本地 Ollama（免 API Key）</option>
          </select>
        </label>
        <label class="entry" style="margin-bottom:0">
          <span class="meta">API Base URL</span>
          <input id="p_base" style="width:100%;margin-top:6px" value="${esc(cur.api_base)}" placeholder="https://api.deepseek.com/v1" />
        </label>
        <label class="entry" style="margin-bottom:0">
          <span class="meta">API Key（本地保存，Ollama 可留空）</span>
          <div class="row" style="margin-top:6px">
            <input id="p_key" type="password" class="grow" value="${esc(cur.api_key)}" placeholder="sk-..." />
            <button class="sec sm" type="button" onclick="toggleKeyVis()">显示</button>
          </div>
        </label>
      </div>

      <div class="entry" style="margin-top:10px">
        <div class="row between" style="margin-bottom:6px">
          <span class="meta">模型名称（Model）</span>
          <button class="sec sm" onclick="fetchLlmModels()">🔄 拉取可用模型列表</button>
        </div>
        <div class="row">
          <input id="p_model" class="grow" value="${esc(cur.model)}" placeholder="如 deepseek-chat / gpt-4o-mini / qwen2.5:14b" />
          ${fetchedModels.length ? `
          <select style="max-width:260px" onchange="if(this.value)$('p_model').value=this.value">
            <option value="">-- 从已拉取模型选择 (${fetchedModels.length}) --</option>
            ${fetchedModels.map(m => `<option value="${esc(m)}" ${m === cur.model ? 'selected' : ''}>${esc(m)}</option>`).join('')}
          </select>` : ''}
        </div>
      </div>

      <div class="grid2" style="margin-top:10px">
        <label class="entry" style="margin-bottom:0">
          <span class="meta">每批句数 / 并发线程数</span>
          <div class="row" style="margin-top:6px">
            <input id="p_bs" type="number" min="1" max="100" value="${cur.batch_size || 30}" style="width:90px" title="每批句数" />
            <input id="p_wk" type="number" min="1" max="16" value="${cur.workers || 4}" style="width:90px" title="并发线程数" />
          </div>
        </label>
        <label class="entry" style="margin-bottom:0">
          <span class="meta">温度 (Temperature) / 超时(秒)</span>
          <div class="row" style="margin-top:6px">
            <input id="p_temp" type="number" step="0.1" min="0" max="1.5" value="${cur.temperature ?? 0.3}" style="width:90px" />
            <input id="p_to" type="number" min="15" max="300" value="${cur.timeout || 90}" style="width:90px" />
          </div>
        </label>
      </div>

      <div class="entry" style="margin-top:10px">
        <span class="meta">附加翻译风格提示词（可选，追加在系统提示词末尾，不影响变量/标签校验）</span>
        <textarea id="p_prompt" style="width:100%;height:70px;margin-top:6px" placeholder="例如：对话尽量自然口语化，避免翻译腔；亲密称呼更贴合中文习惯。">${esc(cur.custom_prompt || '')}</textarea>
      </div>

      <div class="row" style="margin-top:12px">
        <button onclick="saveLlmProfile(true)">✅ 保存并设为当前</button>
        <button class="sec" onclick="saveLlmProfile(false)">💾 仅保存方案</button>
        <button class="sec" onclick="testLLM()">⚡ 测试接口连通性</button>
      </div>
    </div>
  </div>`;
}

/* ==================== 视图 5：软件设置与自动更新 ==================== */
function renderPrefs() {
  const curTheme = localStorage.getItem('nexttrans_theme') || 'ocean';
  const themes = [
    { id: 'ocean', name: '深海琉璃', desc: '深邃蓝黑 + 青蓝微光（默认）', color: '#38bdf8' },
    { id: 'sky', name: '晴空蓝', desc: '通透天蓝玻璃质感（经典）', color: '#0ea5e9' },
    { id: 'violet', name: '暗夜紫晶', desc: '深紫曜石 + 霓虹紫高光', color: '#a78bfa' },
    { id: 'light', name: '极简浅色', desc: '清爽冷白 + 护眼高对比', color: '#e2e8f0' },
  ];
  $('prefsBody').innerHTML = `
  <div id="updateCard" class="card">
    <div class="row between" style="margin-bottom:12px">
      <div class="row">
        <strong style="font-size:15px">🔄 版本与自动更新</strong>
        <span class="badge">当前版本 v${esc(appInfo.version || '0.6.0')}</span>
        <span class="badge on">已内置更新源：${esc(settings.update_repo || 'juezei/KotoDeck')}</span>
      </div>
      <label class="chk"><input id="u_auto" type="checkbox" ${settings.auto_check_update !== false ? 'checked' : ''} onchange="saveUpdateCfg(true)" /> 启动时自动检查更新</label>
    </div>
    <div class="row between" style="margin-bottom:10px">
      <div class="row">
        <span class="meta" style="font-size:13px">版本频道：</span>
        <select id="u_chan" onchange="saveUpdateCfg(true)">
          <option value="stable" ${(settings.update_channel || 'stable') === 'stable' ? 'selected' : ''}>稳定版 (stable)</option>
          <option value="beta" ${settings.update_channel === 'beta' ? 'selected' : ''}>测试版 (beta / Pre-release)</option>
        </select>
        <button onclick="checkUpdateNow(false)">🔍 立即检查更新</button>
      </div>
      <span class="meta">${appInfo.is_frozen ? '绿色版支持一键下载并自动重启（自动保留 projects 与 .env）' : '当前为源码运行模式'}</span>
    </div>
    <div id="updateResultBox" style="margin-bottom:10px">${renderUpdateResultHtml()}</div>
    <details style="margin-top:8px">
      <summary class="meta" style="cursor:pointer;user-select:none">高级更新源设置（默认已内置 juezei/KotoDeck，通常无需修改）</summary>
      <div class="grid2" style="margin-top:10px">
        <label class="entry" style="margin-bottom:0">
          <span class="meta">更新源类型</span>
          <select id="u_src" style="width:100%;margin-top:6px" onchange="toggleUpdateSrc()">
            <option value="github" ${(settings.update_source || 'github') === 'github' ? 'selected' : ''}>GitHub Releases（默认）</option>
            <option value="manifest" ${settings.update_source === 'manifest' ? 'selected' : ''}>自定义 version.json 清单地址</option>
          </select>
        </label>
        <label id="u_repo_box" class="entry" style="margin-bottom:0;display:${settings.update_source === 'manifest' ? 'none' : 'block'}">
          <span class="meta">GitHub 仓库</span>
          <input id="u_repo" style="width:100%;margin-top:6px" value="${esc(settings.update_repo || 'juezei/KotoDeck')}" />
        </label>
        <label id="u_murl_box" class="entry" style="margin-bottom:0;display:${settings.update_source === 'manifest' ? 'block' : 'none'}">
          <span class="meta">自定义 version.json 地址</span>
          <input id="u_murl" style="width:100%;margin-top:6px" value="${esc(settings.update_manifest_url || '')}" placeholder="https://example.com/version.json" />
        </label>
        <label class="entry" style="margin-bottom:0">
          <span class="meta">GitHub 下载加速前缀（国内网络可选填）</span>
          <input id="u_proxy" style="width:100%;margin-top:6px" value="${esc(settings.update_proxy_prefix || '')}" placeholder="留空直连，或填如 https://gh-proxy.com/" />
        </label>
      </div>
      <div class="row" style="margin-top:10px">
        <button class="sec sm" onclick="saveUpdateCfg()">保存高级更新源</button>
      </div>
    </details>
  </div>

  <div class="card">
    <strong style="font-size:15px;display:block;margin-bottom:10px">🎨 外观与主题</strong>
    <div class="grid2">
      ${themes.map(t => `
        <div class="prof-item ${curTheme === t.id ? 'editing' : ''}" onclick="applyTheme('${t.id}');renderPrefs()">
          <div class="row between">
            <div class="row"><span style="width:14px;height:14px;border-radius:50%;background:${t.color};display:inline-block;border:1px solid rgba(255,255,255,.4)"></span><strong>${t.name}</strong></div>
            ${curTheme === t.id ? '<span class="badge on">当前</span>' : ''}
          </div>
          <div class="meta" style="margin-top:5px">${t.desc}</div>
        </div>`).join('')}
    </div>
  </div>

  <div class="card">
    <strong style="font-size:15px;display:block;margin-bottom:10px">⚡ 默认运行行为与数据目录</strong>
    <div class="row" style="margin-bottom:12px">
      <label class="chk"><input type="checkbox" ${settings.auto_mount_on_launch !== false ? 'checked' : ''} onchange="savePrefToggle('auto_mount_on_launch',this.checked)" /> 启动游戏前自动挂载</label>
      <label class="chk"><input type="checkbox" ${settings.auto_backup_on_launch ? 'checked' : ''} onchange="savePrefToggle('auto_backup_on_launch',this.checked)" /> 启动游戏前自动备份存档</label>
      <label class="chk"><input type="checkbox" ${settings.capture_missed !== false ? 'checked' : ''} onchange="savePrefToggle('capture_missed',this.checked)" /> 运行期捕获漏句</label>
      <label class="chk"><input type="checkbox" ${settings.auto_font !== false ? 'checked' : ''} onchange="savePrefToggle('auto_font',this.checked)" /> Ren'Py 自动中文字体修复</label>
    </div>
    <div class="row">
      <button class="sec sm" onclick="openSaveVault()">📂 打开本地存档备份库</button>
      <button class="sec sm" onclick="switchView('settings')">🤖 前往 AI 接口配置</button>
    </div>
  </div>`;
}

async function savePrefToggle(key, val) {
  settings = (await api('/api/settings', { [key]: val })).settings;
  syncControlsFromSettings();
  toast('设置已保存');
}
function selectEditProfile(id) {
  editProfId = id;
  fetchedModels = [];
  renderSettings();
}

function newLlmProfile() {
  editProfId = '__new__';
  fetchedModels = [];
  renderSettings();
}

function applyLlmPreset(presetId) {
  const pr = llmPresets.find(x => x.id === presetId);
  if (!pr) return;
  $('p_proto').value = pr.protocol;
  $('p_base').value = pr.api_base;
  $('p_model').value = pr.model;
  if (!$('p_name').value.trim() || $('p_name').value === '新大模型方案' || $('p_name').value === '默认大模型接口') {
    $('p_name').value = pr.label;
  }
  toast(`已套用「${pr.label}」预设`);
}

function onProtoChange(proto) {
  if (proto === 'ollama' && !$('p_base').value.includes('11434')) {
    $('p_base').value = 'http://127.0.0.1:11434';
  }
}

function toggleKeyVis() {
  const el = $('p_key');
  el.type = el.type === 'password' ? 'text' : 'password';
}

function readProfileForm() {
  return {
    id: (editProfId && editProfId !== '__new__') ? editProfId : '',
    name: ($('p_name').value || '').trim() || '自定义方案',
    protocol: $('p_proto').value,
    api_base: $('p_base').value.trim(),
    api_key: $('p_key').value.trim(),
    model: $('p_model').value.trim(),
    batch_size: +$('p_bs').value || 30,
    workers: +$('p_wk').value || 4,
    temperature: parseFloat($('p_temp').value) || 0.3,
    timeout: +$('p_to').value || 90,
    custom_prompt: $('p_prompt').value || '',
  };
}

async function saveGlobalEngine() {
  settings = (await api('/api/settings', {
    engine: $('s_engine').value,
    auto_font: $('s_font').checked,
  })).settings;
  syncControlsFromSettings();
  toast('全局翻译模式已更新');
}

async function saveLlmProfile(activate) {
  try {
    const d = await api('/api/llm/profiles', { action: 'save', profile: readProfileForm(), activate });
    settings = d.settings;
    editProfId = d.profile.id;
    syncControlsFromSettings();
    toast(activate ? `已保存并启用「${d.profile.name}」` : `已保存「${d.profile.name}」`);
    renderSettings();
  } catch (e) { toast('保存失败：' + e.message); }
}

async function activateLlmProfile(id) {
  settings = (await api('/api/llm/profiles', { action: 'activate', id })).settings;
  editProfId = id;
  toast('已切换当前生效的大模型接口');
  renderSettings();
}

async function deleteLlmProfile(id) {
  if (!confirm('确定删除该大模型配置方案？')) return;
  try {
    settings = (await api('/api/llm/profiles', { action: 'delete', id })).settings;
    editProfId = settings.active_profile_id;
    toast('已删除方案');
    renderSettings();
  } catch (e) { toast('删除失败：' + e.message); }
}

async function fetchLlmModels() {
  try {
    const p = readProfileForm();
    toast('正在拉取可用模型列表...');
    const d = await api('/api/llm/models', { protocol: p.protocol, api_base: p.api_base, api_key: p.api_key });
    fetchedModels = d.models || [];
    toast(`拉取成功：共 ${fetchedModels.length} 个可用模型`);
    renderSettings();
  } catch (e) { toast('拉取模型失败：' + e.message); }
}

async function testLLM() {
  try {
    const p = readProfileForm();
    toast('正在测试接口连通性...');
    const d = await api('/api/test-llm', { protocol: p.protocol, api_base: p.api_base, api_key: p.api_key, model: p.model, timeout: p.timeout });
    toast(`接口连通！延迟 ${d.ms}ms（回复：${d.reply}）`);
  } catch (e) { toast('测速失败：' + e.message); }
}
/* ==================== 通用项目动作与后台任务 ==================== */
async function pickFileAct(action, key) {
  const f = await api('/api/browse-file', {});
  if (f.path) pAct(action, { [key]: f.path });
}

async function pAct(action, extra = {}) {
  if (!curId) return;
  if (action === 'launch') return launchProject(curId);
  try {
    log(`执行 ${action} ...`);
    const d = await api(`/api/projects/${curId}/${action}`, extra);
    if (d.task_id) { taskStartedAt = Date.now(); poll(d.task_id, action); return; }
    toast(`${action} 完成`);
    log(`${action} 完成：` + JSON.stringify(d.result || d));
    await loadProjects();
  } catch (e) { toast('失败：' + e.message); log(`${action} 失败：` + e.message); }
}

async function stopTask() {
  if (activeTask) { await api(`/api/tasks/${activeTask}/stop`, {}); toast('正在安全停止……'); }
}

let taskStartedAt = 0;
async function poll(tid, label = '翻译任务') {
  activeTask = tid;
  $('stopBtn').style.display = 'inline-block';
  const card = $('taskProgressCard');
  if (card) card.style.display = 'block';
  const t = await api(`/api/tasks/${tid}`);
  if (t.status === 'running') {
    const p = t.progress || {};
    const done = Number(p.done_jobs || 0), total = Number(p.total_jobs || 0);
    const pct = total > 0 ? Math.min(99.5, Math.round(done / total * 1000) / 10) : 0;
    const elapsed = Math.max(1, (Date.now() - (taskStartedAt || Date.now())) / 1000);
    const rate = (Number(p.translated || 0) / elapsed).toFixed(1);
    const etaSec = (done > 0 && total > done) ? Math.round((total - done) * (elapsed / done)) : 0;
    const etaTxt = etaSec > 0 ? ` · 预计剩余 ${etaSec >= 60 ? `${Math.floor(etaSec / 60)}分${etaSec % 60}秒` : `${etaSec}秒`}` : '';
    const u = p.usage || {};
    const tokTxt = (u.prompt_tokens || u.completion_tokens)
      ? ` · Token 入 ${u.prompt_tokens || 0} / 出 ${u.completion_tokens || 0}${u.cached_tokens ? `（缓存 ${u.cached_tokens}）` : ''}`
      : '';
    if (card) {
      $('tpTitle').textContent = `正在执行：${label}`;
      $('tpPct').textContent = `${pct}%`;
      $('tpBar').style.width = `${pct}%`;
      $('tpDetail').textContent = `批次进度 ${done}/${total} · 本次已译 +${p.translated || 0} 句 · 失败 ${p.failed || 0} · 速率 ${rate} 句/秒${etaTxt}${tokTxt}`;
    }
    log(`任务进度：${done}/${total} (${pct}%)，已译 +${p.translated || 0}，失败 ${p.failed || 0}`);
    setTimeout(() => poll(tid, label), 1800);
  } else {
    activeTask = '';
    $('stopBtn').style.display = 'none';
    if (card) {
      $('tpPct').textContent = t.status === 'done' ? '100%' : t.status;
      $('tpBar').style.width = t.status === 'done' ? '100%' : '0%';
      setTimeout(() => { if (!activeTask && card) card.style.display = 'none'; }, 2500);
    }
    toast(t.status === 'error' ? '任务出错' : '任务结束');
    log(`${t.status}：` + JSON.stringify(t.result || t.error));
    loadProjects();
  }
}
/* ==================== 视图 3：存档库 & 云存档 ==================== */
let saveState = {
  vaultDir: '',
  backups: [],
  selectedProjId: '',
  saveDirs: { primary: '', candidates: [] },
  selectedSaveDir: '',
  filterScope: 'all',
  q: '',
};

function fmtSize(bytes) {
  const b = Number(bytes) || 0;
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(2)} MB`;
}

async function refreshSaveCount() {
  try {
    const d = await api('/api/saves');
    saveState.vaultDir = d.vault_dir || '';
    saveState.backups = d.backups || [];
    $('saveCount').textContent = saveState.backups.length;
  } catch (_) {}
}

async function openSaveVault() {
  try {
    await api('/api/saves/open-vault', {});
  } catch (e) { toast('打开失败：' + e.message); }
}

async function quickBackupCurrent() {
  const p = curProj(); if (!p) return;
  try {
    const d = await api('/api/saves/backup', { project_id: p.id, note: '主页快捷备份' });
    toast(`已备份 ${d.backup.file_count} 个存档文件`);
    log(`存档备份完成：${d.backup.filename}`);
    await refreshSaveCount();
  } catch (e) { toast('备份失败：' + e.message); log('备份失败：' + e.message); }
}

async function loadSaveDirsFor(pid) {
  if (!pid) { saveState.saveDirs = { primary: '', candidates: [] }; saveState.selectedSaveDir = ''; return; }
  try {
    const det = await api(`/api/projects/${pid}/save-dirs`);
    saveState.saveDirs = det;
    saveState.selectedSaveDir = det.primary || '';
  } catch (_) {
    saveState.saveDirs = { primary: '', candidates: [] };
    saveState.selectedSaveDir = '';
  }
}

async function renderSaves(reloadData = true) {
  if (!saveState.selectedProjId || !getProj(saveState.selectedProjId)) {
    saveState.selectedProjId = curId || projects[0]?.id || '';
  }
  if (reloadData) {
    const [d] = await Promise.all([api('/api/saves'), loadSaveDirsFor(saveState.selectedProjId)]);
    saveState.vaultDir = d.vault_dir || '';
    saveState.backups = d.backups || [];
    $('saveCount').textContent = saveState.backups.length;
  }

  const sp = getProj(saveState.selectedProjId);
  const cands = saveState.saveDirs.candidates || [];
  const q = (saveState.q || '').trim().toLowerCase();
  const filtered = saveState.backups.filter(b => {
    if (saveState.filterScope === 'current' && saveState.selectedProjId && b.project_id !== saveState.selectedProjId) return false;
    if (!q) return true;
    return `${b.game_name} ${b.game_version || ''} ${b.note || ''} ${b.engine}`.toLowerCase().includes(q);
  });

  const curName = sp ? sp.name : '';
  $('savesBody').innerHTML = `
  <div class="saves-top">
    <div class="card" style="margin-bottom:0">
      <div class="row between" style="margin-bottom:10px">
        <strong>💾 备份当前游戏存档</strong>
        <span class="meta">支持 Ren'Py / RPG Maker / Unity 自动识别</span>
      </div>
      ${projects.length ? `
      <div class="row" style="margin-bottom:8px">
        <select id="svProjSel" class="grow" onchange="onSaveProjChange(this.value)">
          ${projects.map(p => `<option value="${p.id}" ${p.id === saveState.selectedProjId ? 'selected' : ''}>${esc(p.name)} (${ENGINE_LABELS[p.engine] || p.engine})</option>`).join('')}
        </select>
        <button class="sec sm" onclick="pickCustomSaveDir()">手动指定目录</button>
        <button class="sec sm" onclick="openSelectedSaveDir()">打开存档目录</button>
      </div>
      <div style="margin-bottom:8px">
        <select id="svDirSel" style="width:100%" onchange="saveState.selectedSaveDir=this.value">
          ${cands.length
            ? cands.map(c => `<option value="${esc(c.path)}" ${c.path === saveState.selectedSaveDir ? 'selected' : ''}>[${c.exists ? `${c.file_count}文件 · ${fmtSize(c.size)}` : '目录未创建'}] ${esc(c.label)} — ${esc(c.path)}</option>`).join('')
            : '<option value="">未自动检测到存档目录，请点击右上角「手动指定目录」</option>'}
        </select>
      </div>
      <div class="row" style="margin-bottom:10px">
        <input id="svVer" style="width:120px" placeholder="版本号 如 v0.8" />
        <input id="svNote" class="grow" placeholder="备注（如 第3章前 / 路线分支）" onkeydown="if(event.key==='Enter') doCreateBackup()" />
        <button class="ok" onclick="doCreateBackup()">💾 立即备份快照</button>
      </div>
      <div class="meta">提示：换新版本游戏后，在下方列表找到旧版快照点击「跨版本恢复」，恢复前会自动备份当前存档防覆盖。</div>
      ` : '<div class="meta">请先在「当前游戏」或「游戏库」中添加一款游戏。</div>'}
    </div>

    <div class="card" style="margin-bottom:0">
      <div class="row between" style="margin-bottom:10px">
        <strong>☁ 本地备份库 &amp; WebDAV 云同步</strong>
        <div class="row">
          <button class="sec sm" onclick="applyWebdavPreset('jianguoyun')">坚果云预设</button>
          <button class="sec sm" onclick="applyWebdavPreset('alist')">Alist 预设</button>
        </div>
      </div>
      <div class="row" style="margin-bottom:8px">
        <input id="svVaultDir" class="grow" value="${esc(settings.save_backup_dir || saveState.vaultDir)}" readonly title="可改到 OneDrive / 坚果云同步盘实现零配置上云" />
        <button class="sec sm" onclick="pickVaultDir()">修改路径</button>
        <button class="sec sm" onclick="openSaveVault()">打开</button>
      </div>
      <div class="row" style="margin-bottom:6px">
        <input id="wdUrl" class="grow" value="${esc(settings.webdav_url || '')}" placeholder="WebDAV 地址（如 https://dav.jianguoyun.com/dav/）" />
        <input id="wdDir" style="width:140px" value="${esc(settings.webdav_dir || 'NextTrans')}" placeholder="远端目录" />
      </div>
      <div class="row" style="margin-bottom:8px">
        <input id="wdUser" class="grow" value="${esc(settings.webdav_user || '')}" placeholder="账号 / 邮箱" />
        <input id="wdPass" type="password" class="grow" value="${esc(settings.webdav_pass || '')}" placeholder="应用密码" />
      </div>
      <div class="meta" style="margin-bottom:8px">云端目录结构：<code>&lt;远端目录&gt;/&lt;游戏ID&gt;/saves/</code>（存档）与 <code>translation/</code>（译文+人设+术语）</div>
      <div class="row" style="margin-bottom:6px">
        <button class="sec sm" onclick="saveWebdavCfg()">保存配置</button>
        <button class="sec sm" onclick="testWebdav()">⚡ 测试连接</button>
        <button class="sm" onclick="syncWebdav('both')">☁ 同步存档</button>
        <button class="sec sm" onclick="syncWebdav('upload')">⬆ 上传存档</button>
        <button class="sec sm" onclick="syncWebdav('download')">⬇ 拉取存档</button>
      </div>
      <div class="row">
        <button class="sm" ${sp ? '' : 'disabled'} onclick="syncTranslationCloud('both','${sp ? esc(sp.id) : ''}')">🌐 同步当前游戏翻译资产</button>
        <button class="sec sm" ${sp ? '' : 'disabled'} onclick="syncTranslationCloud('upload','${sp ? esc(sp.id) : ''}')">⬆ 上传译文</button>
        <button class="sec sm" ${sp ? '' : 'disabled'} onclick="syncTranslationCloud('download','${sp ? esc(sp.id) : ''}')">⬇ 拉取译文</button>
      </div>
    </div>
  </div>

  <div class="card">
    <div class="row between" style="margin-bottom:10px">
      <div class="row grow">
        <strong>存档快照列表（${filtered.length}）</strong>
        <input id="svSearch" class="grow" value="${esc(saveState.q)}" placeholder="搜索游戏名、版本号或备注..." oninput="saveState.q=this.value;renderSaves(false)" />
      </div>
      <div class="row">
        <select onchange="saveState.filterScope=this.value;renderSaves(false)">
          <option value="all" ${saveState.filterScope === 'all' ? 'selected' : ''}>全部游戏快照（支持跨版本迁移）</option>
          <option value="current" ${saveState.filterScope === 'current' ? 'selected' : ''}>仅看当前选中游戏</option>
        </select>
        <button class="sec sm" onclick="renderSaves(true)">🔄 刷新</button>
      </div>
    </div>
    ${filtered.length ? filtered.map(b => {
      const isCross = sp && b.project_id !== sp.id;
      return `
      <div class="snap-item">
        <div class="snap-meta">
          <div class="snap-title">
            <span>${esc(b.game_name)}</span>
            <span class="badge">${esc(ENGINE_LABELS[b.engine] || b.engine)}</span>
            ${b.game_version ? `<span class="badge on">${esc(b.game_version)}</span>` : ''}
            ${b.auto ? '<span class="badge qa">自动备份</span>' : ''}
          </div>
          <div class="meta">备份时间：${fmtTime(b.created_at)} · ${b.file_count} 个文件 · 压缩包 ${fmtSize(b.zip_size)}</div>
          ${b.note ? `<div style="font-size:12px;color:#dbeafe">备注：${esc(b.note)}</div>` : ''}
        </div>
        <div class="row">
          ${sp ? `<button class="${isCross ? 'warn' : 'ok'} sm" onclick="quickRestoreSnap('${esc(b.id)}')">${isCross ? `跨版本恢复到「${esc(curName)}」` : '恢复到此游戏'}</button>` : ''}
          <button class="sec sm" onclick="openRestoreModal('${esc(b.id)}')">恢复到指定游戏...</button>
          <button class="err sm" onclick="deleteSnap('${esc(b.id)}')">删除</button>
        </div>
      </div>`;
    }).join('') : '<div class="meta" style="padding:16px 0;text-align:center">暂无存档快照，点击左上方「立即备份快照」或点击「⬇ 拉取」从云端下载。</div>'}
  </div>`;
}

async function onSaveProjChange(pid) {
  saveState.selectedProjId = pid;
  await loadSaveDirsFor(pid);
  renderSaves(false);
}

async function pickCustomSaveDir() {
  if (!saveState.selectedProjId) return;
  const d = await api('/api/browse-folder', {});
  if (!d.path) return;
  const r = await api(`/api/projects/${saveState.selectedProjId}/save-dir`, { save_dir: d.path });
  saveState.saveDirs = r.result;
  saveState.selectedSaveDir = r.result.primary || d.path;
  toast('已保存自定义存档目录');
  renderSaves(false);
}

async function openSelectedSaveDir() {
  if (!saveState.selectedProjId) return;
  await api(`/api/projects/${saveState.selectedProjId}/open-dir`, { which: 'save', path: saveState.selectedSaveDir });
}

async function doCreateBackup() {
  if (!saveState.selectedProjId) return;
  try {
    const d = await api('/api/saves/backup', {
      project_id: saveState.selectedProjId,
      save_dir: saveState.selectedSaveDir,
      game_version: ($('svVer')?.value || '').trim(),
      note: ($('svNote')?.value || '').trim(),
    });
    toast(`快照已创建（${d.backup.file_count} 个文件，${fmtSize(d.backup.zip_size)}）`);
    await renderSaves(true);
  } catch (e) { toast('备份失败：' + e.message); }
}

async function quickRestoreSnap(snapId) {
  const sp = getProj(saveState.selectedProjId);
  if (!sp) return;
  if (!confirm(`确定将该快照恢复到「${sp.name}」的存档目录？\n（恢复前会自动备份目标目录现有存档，防止覆盖丢失）`)) return;
  try {
    const d = await api('/api/saves/restore', {
      snap_id: snapId,
      target_project_id: sp.id,
      target_dir: saveState.selectedSaveDir,
      safety_backup: true,
    });
    toast(`已恢复 ${d.result.restored_files} 个文件到 ${sp.name}`);
    await renderSaves(true);
  } catch (e) { toast('恢复失败：' + e.message); }
}

function openRestoreModal(snapId) {
  if (!projects.length) { toast('请先添加目标游戏'); return; }
  openModal('跨版本 / 指定游戏恢复存档', `
    <div class="meta" style="margin-bottom:8px">选择要将此存档恢复到哪款游戏（例如新版本游戏目录）：</div>
    <select id="rmProjSel" style="width:100%;margin-bottom:10px">
      ${projects.map(p => `<option value="${p.id}" ${p.id === saveState.selectedProjId ? 'selected' : ''}>${esc(p.name)} (${ENGINE_LABELS[p.engine] || p.engine})</option>`).join('')}
    </select>
    <label class="chk"><input type="checkbox" id="rmSafety" checked /> 恢复前先自动备份目标游戏现有存档（推荐）</label>
  `, `
    <button class="sec" onclick="closeModal()">取消</button>
    <button class="ok" onclick="confirmRestoreModal('${esc(snapId)}')">确认恢复</button>
  `);
}

async function confirmRestoreModal(snapId) {
  const tpid = $('rmProjSel').value;
  const safety = $('rmSafety').checked;
  try {
    const d = await api('/api/saves/restore', { snap_id: snapId, target_project_id: tpid, safety_backup: safety });
    closeModal();
    toast(`恢复成功：写入 ${d.result.restored_files} 个文件`);
    await renderSaves(true);
  } catch (e) { toast('恢复失败：' + e.message); }
}

async function deleteSnap(snapId) {
  if (!confirm('确定删除该本地存档快照？')) return;
  await api('/api/saves/delete', { snap_id: snapId });
  toast('已删除快照');
  await renderSaves(true);
}

async function pickVaultDir() {
  const d = await api('/api/browse-folder', {});
  if (!d.path) return;
  settings = (await api('/api/settings', { save_backup_dir: d.path })).settings;
  toast('已切换本地存档备份库路径');
  await renderSaves(true);
}

function applyWebdavPreset(kind) {
  if (kind === 'jianguoyun') {
    $('wdUrl').value = 'https://dav.jianguoyun.com/dav/';
    if (!$('wdDir').value) $('wdDir').value = 'NextTrans_Saves';
    toast('已填入坚果云 WebDAV 地址，请填写邮箱与应用密码');
  } else if (kind === 'alist') {
    $('wdUrl').value = 'http://127.0.0.1:5244/dav/';
    toast('已填入本地 Alist WebDAV 地址');
  }
}

function readWebdavForm() {
  return {
    cloud_provider: 'webdav',
    webdav_url: ($('wdUrl')?.value || '').trim(),
    webdav_user: ($('wdUser')?.value || '').trim(),
    webdav_pass: ($('wdPass')?.value || '').trim(),
    webdav_dir: ($('wdDir')?.value || 'NextTrans').trim(),
  };
}

async function saveWebdavCfg() {
  settings = (await api('/api/settings', readWebdavForm())).settings;
  toast('WebDAV 云存档配置已保存');
}

async function testWebdav() {
  try {
    const cfg = readWebdavForm();
    settings = (await api('/api/settings', cfg)).settings;
    const r = await api('/api/saves/cloud/test', cfg);
    toast(`WebDAV 连接成功（${r.ms}ms，云端已有 ${r.remote_count} 个条目）`);
  } catch (e) { toast('连接失败：' + e.message); }
}

async function syncWebdav(direction) {
  try {
    const cfg = readWebdavForm();
    settings = (await api('/api/settings', cfg)).settings;
    toast('正在与云端同步存档（saves/）...');
    const r = (await api('/api/saves/cloud/sync', { ...cfg, direction })).result;
    toast(`存档同步完成：上传 ${r.uploaded.length} 个，下载 ${r.downloaded.length} 个`);
    await renderSaves(true);
  } catch (e) { toast('同步失败：' + e.message); }
}

async function syncTranslationCloud(direction, pid) {
  const targetId = pid || saveState.projectId || curId;
  if (!targetId) return toast('请先选择一个游戏');
  try {
    const extra = $('wdUrl') ? readWebdavForm() : {};
    if (extra.webdav_url) {
      settings = (await api('/api/settings', extra)).settings;
    }
    if (!(extra.webdav_url || settings.webdav_url)) {
      return toast('请先在「存档库」中配置 WebDAV 地址与账号密码');
    }
    toast('正在与云端同步翻译资产（translation/）...');
    const res = await api(`/api/projects/${targetId}/cloud-sync`, { ...extra, direction });
    const r = res.result || {};
    const m = r.merged || {};
    const parts = [];
    if (r.downloaded) parts.push(`合入译文 +${m.cache_added || 0} / 更新 ${m.cache_updated || 0}，人设 +${m.glossary_added || 0}，术语 +${m.terms_added || 0}`);
    if (r.uploaded) parts.push(`已上传至 ${r.remote_path}`);
    toast('翻译资产同步完成：' + (parts.join('；') || '无变更'));
    await refreshProjects();
    if (curId === targetId) renderCurrent();
  } catch (e) { toast('翻译资产同步失败：' + e.message); }
}
/* ==================== 版本与自动更新 ==================== */
let appInfo = { version: '0.6.0', is_frozen: false };
let updateCheckRes = null;
let updateProgressText = '';

async function initUpdater() {
  try {
    appInfo = await api('/api/update/info');
    $('verBadge').textContent = `v${appInfo.version}`;
    const hasSrc = (settings.update_source === 'manifest' && settings.update_manifest_url) ||
                   ((settings.update_source || 'github') === 'github' && settings.update_repo);
    if (settings.auto_check_update !== false && hasSrc) {
      checkUpdateNow(true);
    }
  } catch (_) {}
}
function openUpdateSection() {
  switchView('prefs');
}
function toggleUpdateSrc() {
  const isM = $('u_src').value === 'manifest';
  $('u_repo_box').style.display = isM ? 'none' : 'block';
  $('u_murl_box').style.display = isM ? 'block' : 'none';
}

function readUpdateForm() {
  return {
    update_source: $('u_src')?.value || settings.update_source || 'github',
    update_channel: $('u_chan')?.value || settings.update_channel || 'stable',
    update_repo: ($('u_repo')?.value ?? settings.update_repo ?? '').trim(),
    update_manifest_url: ($('u_murl')?.value ?? settings.update_manifest_url ?? '').trim(),
    update_proxy_prefix: ($('u_proxy')?.value ?? settings.update_proxy_prefix ?? '').trim(),
    auto_check_update: $('u_auto') ? $('u_auto').checked : (settings.auto_check_update !== false),
  };
}

async function saveUpdateCfg(silent = false) {
  settings = (await api('/api/settings', readUpdateForm())).settings;
  if (!silent) toast('自动更新配置已保存');
}

function renderUpdateResultHtml() {
  if (!updateCheckRes) return '';
  const r = updateCheckRes;
  if (!r.has_update) {
    return `<div class="entry" style="margin-bottom:0"><span class="badge on">已是最新</span> <span class="meta">当前 v${esc(r.current_version)} 已是 ${esc(r.channel)} 频道最新版本（远端 v${esc(r.latest_version)}）</span></div>`;
  }
  return `
  <div class="entry" style="margin-bottom:0;border-color:var(--ok)">
    <div class="row between" style="margin-bottom:6px">
      <div><span class="badge on">发现新版本 v${esc(r.latest_version)}</span> <span class="meta">${esc(r.published_at || '')}</span></div>
      <div class="row">
        ${r.download_url ? `<button class="ok sm" onclick="applyUpdateNow()">⬇ 一键下载并更新</button>` : ''}
        ${r.release_url ? `<button class="sec sm" onclick="window.open('${esc(r.release_url)}','_blank')">查看发布页</button>` : ''}
      </div>
    </div>
    ${r.notes ? `<pre style="max-height:140px;margin-top:6px">${esc(r.notes)}</pre>` : ''}
    ${updateProgressText ? `<div class="meta" style="color:var(--pri);margin-top:6px">${esc(updateProgressText)}</div>` : ''}
  </div>`;
}

async function checkUpdateNow(silent = false) {
  try {
    const cfg = $('u_src') ? readUpdateForm() : settings;
    if ($('u_src')) settings = (await api('/api/settings', cfg)).settings;
    const r = await api('/api/update/check', cfg);
    updateCheckRes = r;
    const badge = $('verBadge');
    if (r.has_update) {
      badge.textContent = `有新版 v${r.latest_version}`;
      badge.className = 'badge on';
      if (!silent) toast(`发现新版本 v${r.latest_version}！`);
    } else {
      badge.textContent = `v${r.current_version}`;
      badge.className = 'badge';
      if (!silent) toast(`当前 v${r.current_version} 已是最新版本`);
    }
    const box = $('updateResultBox');
    if (box) box.innerHTML = renderUpdateResultHtml();
  } catch (e) {
    if (!silent) toast('检查更新失败：' + e.message);
  }
}

async function applyUpdateNow() {
  if (!updateCheckRes || !updateCheckRes.download_url) return;
  if (!confirm(`确定下载并更新到 v${updateCheckRes.latest_version}？\n（更新过程会保留你的 projects 词库/存档和 .env 配置）`)) return;
  try {
    updateProgressText = '正在连接服务器下载更新包...';
    if ($('updateResultBox')) $('updateResultBox').innerHTML = renderUpdateResultHtml();
    const d = await api('/api/update/apply', { download_url: updateCheckRes.download_url });
    pollUpdateTask(d.task_id);
  } catch (e) {
    updateProgressText = '更新失败：' + e.message;
    if ($('updateResultBox')) $('updateResultBox').innerHTML = renderUpdateResultHtml();
    toast('更新失败：' + e.message);
  }
}

async function pollUpdateTask(tid) {
  try {
    const t = await api(`/api/tasks/${tid}`);
    if (t.status === 'running') {
      const p = t.progress || {};
      updateProgressText = p.stage === 'extracting'
        ? '下载完成，正在解压更新包...'
        : `正在下载更新包：${p.pct || 0}%（${fmtSize(p.downloaded || 0)}${p.total ? ' / ' + fmtSize(p.total) : ''}）`;
      if ($('updateResultBox')) $('updateResultBox').innerHTML = renderUpdateResultHtml();
      setTimeout(() => pollUpdateTask(tid), 600);
    } else if (t.status === 'done') {
      const r = t.result || {};
      if (r.mode === 'frozen_auto_restart') {
        updateProgressText = '更新包已就绪，正在自动重启应用完成替换，请稍候...';
        toast('正在自动重启应用完成更新...');
      } else {
        updateProgressText = `源码模式已下载并解压更新包到：${r.src_dir}`;
        toast('更新包已下载解压完成');
      }
      if ($('updateResultBox')) $('updateResultBox').innerHTML = renderUpdateResultHtml();
    } else {
      updateProgressText = '更新出错：' + (t.error || '未知错误');
      if ($('updateResultBox')) $('updateResultBox').innerHTML = renderUpdateResultHtml();
      toast(updateProgressText);
    }
  } catch (_) {
    updateProgressText = '应用正在重启以完成更新，请稍候...';
    if ($('updateResultBox')) $('updateResultBox').innerHTML = renderUpdateResultHtml();
  }
}

init();

/* ==================== 图片翻译工作台 & 截屏/粘贴 OCR ==================== */
let imgState = { items: [], scope: 'ui', filter: 'all', q: '', bust: Date.now() };

async function renderImagesTab(reload = false) {
  const el = $('tab_images');
  if (!el || !curId) return;
  if (reload) {
    try {
      const man = await api(`/api/projects/${curId}/images`);
      imgState.items = man.items || [];
      imgState.scope = man.scope || imgState.scope || 'ui';
      imgState.bust = Date.now();
    } catch (e) {
      imgState.items = [];
    }
  }
  const appliedCnt = imgState.items.filter(x => x.applied).length;
  const readyCnt = imgState.items.filter(x => x.has_preview).length;
  const q = (imgState.q || '').trim().toLowerCase();
  const list = imgState.items.filter(it => {
    if (imgState.filter === 'applied' && !it.applied) return false;
    if (imgState.filter === 'orig' && it.applied) return false;
    if (q && !(it.rel_path || '').toLowerCase().includes(q) && !(it.lines || []).some(l => (l.text || '').toLowerCase().includes(q) || (l.dst || '').toLowerCase().includes(q))) return false;
    return true;
  });

  el.innerHTML = `
    <div class="row between" style="margin-bottom:10px;flex-wrap:wrap;gap:8px">
      <div class="row" style="flex-wrap:wrap;gap:6px">
        <select id="imgScope" onchange="imgState.scope=this.value">
          <option value="ui" ${imgState.scope === 'ui' ? 'selected' : ''}>优先扫 UI / 菜单 / 按钮图（快）</option>
          <option value="all" ${imgState.scope === 'all' ? 'selected' : ''}>扫描游戏全部图片（最多 220 张）</option>
        </select>
        <button onclick="scanGameImagesNow()">🔍 扫描含字图片</button>
        <button class="sec" ${imgState.items.length ? '' : 'disabled'} onclick="translateAllImagesNow()">✨ 翻译并重绘全部</button>
        <button class="ok sm" ${readyCnt ? '' : 'disabled'} onclick="toggleAllImages(true)">✅ 全部用汉化图</button>
        <button class="sec sm" ${appliedCnt ? '' : 'disabled'} onclick="toggleAllImages(false)">↩ 全部切回原图</button>
      </div>
      <div class="row" style="gap:6px">
        <button class="sec sm" onclick="triggerScreenOcr()">📷 截屏OCR</button>
        <button class="sec sm" onclick="openPasteOcrModal()">📋 粘贴/选图OCR</button>
      </div>
    </div>
    <div class="row between" style="margin-bottom:6px;flex-wrap:wrap;gap:8px">
      <div class="meta">已抓取含字图片 <b>${imgState.items.length}</b> 张 · 已生成汉化图 <b>${readyCnt}</b> 张 · 当前生效汉化图 <b style="color:#34d399">${appliedCnt}</b> 张（封包图自动无损覆盖，明文图自动备份原图）</div>
      <div class="row" style="gap:6px">
        <input style="width:180px" value="${esc(imgState.q)}" placeholder="搜索路径或文字..." oninput="imgState.q=this.value;renderImagesTab(false)" />
        <select onchange="imgState.filter=this.value;renderImagesTab(false)">
          <option value="all" ${imgState.filter === 'all' ? 'selected' : ''}>全部状态</option>
          <option value="applied" ${imgState.filter === 'applied' ? 'selected' : ''}>仅看已用汉化图</option>
          <option value="orig" ${imgState.filter === 'orig' ? 'selected' : ''}>仅看当前用原图</option>
        </select>
      </div>
    </div>
    ${!imgState.items.length ? `
      <div class="entry" style="text-align:center;padding:30px 16px;margin-top:8px">
        <div style="font-size:15px;font-weight:600;margin-bottom:6px">尚未扫描游戏图片</div>
        <div class="meta">点击上方「🔍 扫描含字图片」，会先用 Windows 本地离线 OCR 免费筛出真正含外文的图片（自动跳过无字立绘与背景），之后可预览对比并逐张自由切换原图/汉化图。</div>
      </div>
    ` : !list.length ? `<div class="meta" style="padding:18px;text-align:center">当前筛选条件下无匹配图片</div>` : `
      <div class="img-grid">
        ${list.map(it => {
          const origUrl = `/api/projects/${curId}/image-file?id=${encodeURIComponent(it.id)}&kind=orig&t=${imgState.bust}`;
          const prevUrl = `/api/projects/${curId}/image-file?id=${encodeURIComponent(it.id)}&kind=preview&t=${imgState.bust}`;
          const srcBadge = (it.source || '').startsWith('rpa:') ? `<span class="badge">${esc(it.source)}</span>` : '<span class="badge">磁盘原图</span>';
          return `
          <div class="img-card ${it.applied ? 'applied' : ''}">
            <div class="row between" style="gap:6px">
              <div style="min-width:0;flex:1">
                <div style="font-size:12px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(it.rel_path)}">${esc(it.rel_path)}</div>
                <div class="row" style="gap:5px;margin-top:3px">${srcBadge}<span class="meta">${it.width}×${it.height} · ${(it.lines || []).length} 处文字</span></div>
              </div>
              <button class="${it.applied ? 'ok' : 'sec'} sm" ${it.has_preview ? '' : 'disabled title="请先翻译并重绘"'} onclick="toggleSingleImage('${esc(it.id)}', ${it.applied ? 'false' : 'true'})">
                ${it.applied ? '✅ 当前：汉化图（切回原图）' : '🖼️ 当前：原图（切换汉化图）'}
              </button>
            </div>
            <div class="img-compare">
              <div class="img-pane ${!it.applied ? 'active-pane' : ''}" onclick="zoomImagePreview('${origUrl}','原图：${esc(it.rel_path)}')">
                <span class="img-tag">${!it.applied ? '● 原图（生效中）' : '原图'}</span>
                <img src="${origUrl}" loading="lazy" />
              </div>
              <div class="img-pane ${it.applied ? 'active-pane' : ''}" onclick="${it.has_preview ? `zoomImagePreview('${prevUrl}','汉化图：${esc(it.rel_path)}')` : ''}">
                <span class="img-tag">${it.applied ? '● 汉化图（生效中）' : '汉化预览'}</span>
                ${it.has_preview ? `<img src="${prevUrl}" loading="lazy" />` : '<span class="meta">待翻译重绘</span>'}
              </div>
            </div>
            <div class="img-lines" id="imgLines_${esc(it.id)}">
              ${(it.lines || []).map((ln, idx) => `
                <div class="img-line-row">
                  <span class="img-line-src" title="${esc(ln.text)}">${esc(ln.text)}</span>
                  <input data-idx="${idx}" value="${esc(ln.dst || '')}" placeholder="中文译文..." />
                </div>
              `).join('')}
            </div>
            <div class="row between" style="gap:6px">
              <select id="imgMode_${esc(it.id)}" style="font-size:12px">
                <option value="erase" ${(it.mode || 'erase') === 'erase' ? 'selected' : ''}>智能吸色擦除</option>
                <option value="banner" ${it.mode === 'banner' ? 'selected' : ''}>半透明底条嵌字</option>
              </select>
              <div class="row" style="gap:6px">
                <button class="sec sm" onclick="translateSingleImage('${esc(it.id)}')">✨ AI翻译</button>
                <button class="sm" onclick="saveAndRenderImage('${esc(it.id)}')">🔄 重绘预览</button>
              </div>
            </div>
          </div>`;
        }).join('')}
      </div>
    `}
  `;
}

async function scanGameImagesNow() {
  if (!curId) return;
  try {
    const scope = $('imgScope')?.value || imgState.scope || 'ui';
    const r = await api(`/api/projects/${curId}/images-scan`, { scope });
    if (r.task_id) {
      await pollTask(r.task_id, '扫描游戏含字图片');
      await renderImagesTab(true);
      toast(`图片扫描完成：共筛出 ${imgState.items.length} 张含字图片`);
    }
  } catch (e) { toast('扫描失败：' + e.message); }
}

async function translateAllImagesNow() {
  if (!curId) return;
  try {
    const r = await api(`/api/projects/${curId}/images-translate`, {});
    if (r.task_id) {
      await pollTask(r.task_id, '翻译并重绘游戏图片');
      await renderImagesTab(true);
      toast('全部图片已生成汉化预览，可按喜好自由切换原图/汉化图');
    }
  } catch (e) { toast('图片翻译失败：' + e.message); }
}

async function translateSingleImage(id) {
  if (!curId) return;
  try {
    const r = await api(`/api/projects/${curId}/images-translate`, { ids: [id] });
    if (r.task_id) {
      await pollTask(r.task_id, '翻译并重绘单张图片');
      await renderImagesTab(true);
      toast('已生成汉化预览图');
    }
  } catch (e) { toast('翻译失败：' + e.message); }
}

async function saveAndRenderImage(id) {
  const it = imgState.items.find(x => x.id === id);
  if (!it) return;
  const box = $('imgLines_' + id);
  const inputs = box ? box.querySelectorAll('input[data-idx]') : [];
  const lines = (it.lines || []).map((ln, idx) => ({ ...ln, dst: inputs[idx] ? inputs[idx].value : (ln.dst || '') }));
  const mode = $('imgMode_' + id)?.value || it.mode || 'erase';
  try {
    const r = await api(`/api/projects/${curId}/image-update`, { id, lines, mode });
    const i = imgState.items.findIndex(x => x.id === id);
    if (i >= 0 && r.item) imgState.items[i] = r.item;
    imgState.bust = Date.now();
    renderImagesTab(false);
    toast('已重新渲染预览图' + (r.item?.applied ? '（并同步更新游戏内图片）' : ''));
  } catch (e) { toast('重绘失败：' + e.message); }
}

async function toggleSingleImage(id, applied) {
  try {
    const r = await api(`/api/projects/${curId}/image-toggle`, { id, applied });
    const i = imgState.items.findIndex(x => x.id === id);
    if (i >= 0 && r.item) imgState.items[i] = r.item;
    imgState.bust = Date.now();
    renderImagesTab(false);
    toast(applied ? '已切换为汉化图（立即生效）' : '已无损切回原图');
  } catch (e) { toast('切换失败：' + e.message); }
}

async function toggleAllImages(applied) {
  try {
    const r = await api(`/api/projects/${curId}/image-toggle`, { all: true, applied });
    if (r.manifest) imgState.items = r.manifest.items || [];
    imgState.bust = Date.now();
    renderImagesTab(false);
    toast(applied ? `已将 ${r.changed} 张图片切换为汉化图` : `已将 ${r.changed} 张图片还原为原图`);
  } catch (e) { toast('批量切换失败：' + e.message); }
}

function zoomImagePreview(url, title) {
  openModal(title || '图片预览', `<div style="text-align:center"><img src="${url}" style="max-width:100%;max-height:70vh;border-radius:8px;border:1px solid var(--bd)" /></div>`,
    `<button class="sec" onclick="closeModal()">关闭</button>`);
}

function showOcrResultModal(res, title) {
  const prevHtml = res.preview_b64 ? `
    <div class="img-compare" style="margin-bottom:10px">
      <div class="img-pane"><span class="img-tag">截图原图</span><img src="data:image/png;base64,${res.orig_b64}" /></div>
      <div class="img-pane active-pane"><span class="img-tag">中文重绘预览</span><img src="data:image/png;base64,${res.preview_b64}" /></div>
    </div>` : (res.orig_b64 ? `<div style="text-align:center;margin-bottom:10px"><img src="data:image/png;base64,${res.orig_b64}" style="max-height:200px;border-radius:8px" /></div>` : '');
  openModal(title || '📷 图片 OCR 翻译结果', `
    ${prevHtml}
    <div class="meta" style="margin-bottom:4px">识别引擎：<b>${esc(res.engine || 'auto')}</b></div>
    <label class="meta">识别原文</label>
    <textarea rows="3" style="width:100%;margin-bottom:8px" readonly>${esc(res.ocr_text || '')}</textarea>
    <label class="meta">中文译文</label>
    <textarea id="ocrDstOut" rows="4" style="width:100%">${esc(res.translated || '')}</textarea>
  `, `
    <button class="sec" onclick="triggerScreenOcr()">📷 重新框选截屏</button>
    <button onclick="navigator.clipboard?.writeText($('ocrDstOut').value);toast('已复制译文')">📋 复制译文</button>
    <button class="sec" onclick="closeModal()">关闭</button>
  `);
}

async function triggerScreenOcr(engine = 'auto') {
  toast('请在屏幕上拖拽框选要翻译的区域（Esc 取消）...');
  try {
    const res = await api('/api/ocr/screen', { project_id: curId || '', engine });
    if (res.cancelled) return toast('已取消截屏 OCR');
    showOcrResultModal(res, '📷 截屏 OCR 翻译结果');
  } catch (e) { toast('截屏 OCR 失败：' + e.message); }
}

function openPasteOcrModal() {
  openModal('📋 粘贴截图 / 选择图片 OCR 翻译', `
    <div class="row" style="margin-bottom:10px">
      <label class="meta">识别引擎：</label>
      <select id="pasteOcrEng" class="grow">
        <option value="auto">自动（Windows 离线 OCR 优先 + 大模型兜底）</option>
        <option value="vision">Vision 多模态大模型直译（适合艺术字/竖排日文）</option>
        <option value="winocr">仅 Windows 离线 OCR + 文本翻译</option>
      </select>
    </div>
    <div id="pasteOcrZone" tabindex="0" style="border:2px dashed var(--bd-hi);border-radius:12px;padding:26px;text-align:center;cursor:pointer;background:rgba(15,23,42,.35)">
      <div style="font-size:15px;font-weight:600;margin-bottom:6px">按 Ctrl+V 粘贴截图，或点击选择本地图片文件</div>
      <div class="meta">支持 PNG / JPG / WEBP，可自动结合当前游戏人设表翻译</div>
      <input id="pasteOcrFile" type="file" accept="image/*" style="display:none" />
    </div>
  `, `<button class="sec" onclick="closeModal()">关闭</button>`);
  const zone = $('pasteOcrZone'), inp = $('pasteOcrFile');
  const runFile = async (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      toast('正在识别并翻译图片...');
      try {
        const eng = $('pasteOcrEng')?.value || 'auto';
        const res = await api('/api/ocr/image', { image_b64: reader.result, project_id: curId || '', engine: eng });
        showOcrResultModal(res, '🖼️ 图片 OCR 翻译结果');
      } catch (e) { toast('图片 OCR 失败：' + e.message); }
    };
    reader.readAsDataURL(file);
  };
  zone.onclick = () => inp.click();
  inp.onchange = () => runFile(inp.files?.[0]);
  zone.onpaste = (ev) => {
    const item = Array.from(ev.clipboardData?.items || []).find(x => x.type.startsWith('image/'));
    if (item) runFile(item.getAsFile());
  };
  setTimeout(() => zone.focus(), 50);
}
