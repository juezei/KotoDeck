/* NextTrans v1.0 桌面端启动器模块：批量扫盘向导、统一任务中心、收藏、进程/Runtime 底部状态栏与上下文同句异译管理 */

function formatPlayTime(sec) {
  const s = Number(sec || 0);
  if (!s || s < 60) return s > 0 ? '<1m' : '';
  const mins = Math.floor(s / 60);
  if (mins < 60) return `${mins}m`;
  const h = (mins / 60).toFixed(1).replace(/\.0$/, '');
  return `${h}h`;
}

async function toggleFavorite(pid, fav) {
  try {
    await api(`/api/projects/${encodeURIComponent(pid)}/update-meta`, { favorite: !!fav });
    const item = projects.find(p => p.id === pid);
    if (item) item.favorite = !!fav;
    renderLibrary();
    toast(fav ? '已加入收藏' : '已取消收藏');
  } catch (e) {
    toast('更新收藏失败：' + e.message);
  }
}

/* ==================== 批量扫盘向导（支持三层身份识别与疑似新版升级） ==================== */
let _scanResults = [];

function openScanWizard() {
  openModal('📁 批量扫盘导入游戏库', `
    <div class="meta" style="margin-bottom:10px">
      选择一个存放多款游戏的总目录（如 <code>D:\\Galgame</code>），KotoDeck 会递归识别所有 Ren'Py / RPG Maker / TyranoScript / Unity 游戏，并通过<strong>内部硬指纹 + 剧情内容指纹</strong>自动发现改名换版本的老游戏。
    </div>
    <div class="row" style="margin-bottom:10px">
      <input id="scanRootInput" class="grow" placeholder="选择或粘贴游戏总目录路径..." />
      <button class="sec sm" onclick="pickScanRoot()">浏览...</button>
      <select id="scanDepthSel" title="最大扫描目录深度">
        <option value="2">深度 2</option>
        <option value="3" selected>深度 3</option>
        <option value="4">深度 4</option>
      </select>
      <button id="btnRunScan" onclick="runScanRoot()">开始扫描</button>
    </div>
    <div id="scanResultBox"><div class="meta" style="text-align:center;padding:24px 0">请选择目录后点击「开始扫描」</div></div>
  `, `<button class="sec" onclick="closeModal()">关闭</button>`);
}

async function pickScanRoot() {
  try {
    const r = await api('/api/browse-folder', {});
    if (r.path && $('scanRootInput')) {
      $('scanRootInput').value = r.path;
      runScanRoot();
    }
  } catch (e) {
    toast(e.message);
  }
}

async function runScanRoot() {
  const root = ($('scanRootInput')?.value || '').trim();
  if (!root) { toast('请先选择或输入扫描目录'); return; }
  const depth = Number($('scanDepthSel')?.value || 3);
  $('scanResultBox').innerHTML = '<div class="meta" style="padding:18px;text-align:center">正在扫描目录并计算引擎与剧情指纹...</div>';
  try {
    const res = await api('/api/projects/scan', { root_dir: root, max_depth: depth });
    _scanResults = res.games || [];
    renderScanResults();
  } catch (e) {
    $('scanResultBox').innerHTML = `<div class="meta" style="color:var(--err);padding:14px">扫描失败：${esc(e.message)}</div>`;
  }
}

function renderScanResults() {
  const box = $('scanResultBox');
  if (!box) return;
  if (!_scanResults.length) {
    box.innerHTML = '<div class="meta" style="padding:20px;text-align:center">未在该目录下发现支持的游戏（Ren\'Py / RPG Maker / TyranoScript / Unity）</div>';
    return;
  }
  const newCount = _scanResults.filter(g => g.status === 'new').length;
  const upgCount = _scanResults.filter(g => g.status === 'upgrade_candidate').length;
  const insCount = _scanResults.filter(g => g.status === 'installed').length;

  let html = `<div class="row between" style="margin-bottom:8px">
    <div class="meta">共发现 <b>${_scanResults.length}</b> 款：新游戏 <b>${newCount}</b> · 疑似新版本 <b>${upgCount}</b> · 已在库 <b>${insCount}</b></div>
    ${newCount ? `<button class="ok sm" onclick="batchImportScanned()">批量导入 ${newCount} 款新游戏</button>` : ''}
  </div><div class="scan-list">`;

  _scanResults.forEach((g, idx) => {
    const eng = ENGINE_LABELS[g.engine] || g.engine_display || g.engine;
    if (g.status === 'upgrade_candidate') {
      html += `<div class="scan-row upgrade">
        <div class="grow" style="min-width:0">
          <div class="row" style="gap:6px">
            <strong style="font-size:13px">${esc(g.name)}</strong>
            <span class="badge">${esc(eng)}</span>
            <span class="badge" style="color:#fbbf24;border-color:rgba(251,191,36,.5)">疑似新版</span>
          </div>
          <div class="meta" style="margin-top:3px">匹配老游戏：<b>${esc(g.matched_project_name)}</b> · ${esc(g.reason || '')}</div>
          <div class="meta" style="font-size:11px;opacity:.75">${esc(g.game_dir)}</div>
        </div>
        <div class="row" style="flex-shrink:0">
          <button class="ok sm" onclick="applyScanUpgrade(${idx})">升级继承</button>
          <button class="sec sm" onclick="applyScanForceNew(${idx})">另建新游戏</button>
        </div>
      </div>`;
    } else if (g.status === 'new') {
      html += `<div class="scan-row">
        <label class="row grow" style="gap:8px;min-width:0;cursor:pointer">
          <input type="checkbox" class="scan-chk" data-idx="${idx}" checked />
          <div class="grow" style="min-width:0">
            <div class="row" style="gap:6px">
              <strong style="font-size:13px">${esc(g.name)}</strong>
              <span class="badge">${esc(eng)}</span>
              <span class="badge on">新游戏</span>
            </div>
            <div class="meta" style="font-size:11px;opacity:.8">${esc(g.game_dir)}</div>
          </div>
        </label>
        <button class="sec sm" onclick="applyScanForceNew(${idx})">单独导入</button>
      </div>`;
    } else {
      html += `<div class="scan-row" style="opacity:.65">
        <div class="grow" style="min-width:0">
          <div class="row" style="gap:6px">
            <strong style="font-size:13px">${esc(g.name)}</strong>
            <span class="badge">${esc(eng)}</span>
            <span class="badge">已在库</span>
          </div>
          <div class="meta" style="font-size:11px">${esc(g.game_dir)}</div>
        </div>
      </div>`;
    }
  });
  html += '</div>';
  box.innerHTML = html;
}

async function applyScanUpgrade(idx) {
  const g = _scanResults[idx];
  if (!g) return;
  try {
    await api('/api/projects/open', {
      game_dir: g.game_dir,
      engine: g.engine,
      relocate_project_id: g.matched_project_id,
    });
    g.status = 'installed';
    renderScanResults();
    await loadProjects();
    toast(`已将《${g.matched_project_name}》升级到新目录并保留全部词库与存档`);
  } catch (e) {
    toast('升级失败：' + e.message);
  }
}

async function applyScanForceNew(idx) {
  const g = _scanResults[idx];
  if (!g) return;
  try {
    await api('/api/projects/open', { game_dir: g.game_dir, engine: g.engine, force_new: true });
    g.status = 'installed';
    renderScanResults();
    await loadProjects();
    toast(`已导入《${g.name}》`);
  } catch (e) {
    toast('导入失败：' + e.message);
  }
}

async function batchImportScanned() {
  const checks = [...document.querySelectorAll('.scan-chk:checked')];
  if (!checks.length) { toast('请至少勾选一款新游戏'); return; }
  let ok = 0;
  for (const ch of checks) {
    const idx = Number(ch.dataset.idx);
    const g = _scanResults[idx];
    if (!g || g.status !== 'new') continue;
    try {
      await api('/api/projects/open', { game_dir: g.game_dir, engine: g.engine, force_new: true });
      g.status = 'installed';
      ok += 1;
    } catch (_) {}
  }
  renderScanResults();
  await loadProjects();
  toast(`批量导入完成，共新增 ${ok} 款游戏`);
}

/* ==================== 统一任务中心视图 ==================== */
async function renderTasksView() {
  const box = $('tasksBody');
  if (!box) return;
  try {
    const [tRes, rRes] = await Promise.all([
      api('/api/tasks?limit=80'),
      api('/api/games/running'),
    ]);
    const tasks = tRes.tasks || [];
    const runningMap = rRes.running || {};
    const runningList = Object.values(runningMap);

    let html = `<div class="lib-header-row">
      <div>
        <h2 style="margin:0;font-size:20px">统一任务中心</h2>
        <div class="meta" style="margin-top:2px">集中查看运行中的游戏进程、批量翻译、扫描、图片 OCR 与存档任务</div>
      </div>
      <button class="sec" onclick="renderTasksView()">刷新状态</button>
    </div>`;

    // 正在运行的游戏
    html += `<div class="card" style="margin-bottom:14px">
      <div class="row between" style="margin-bottom:8px">
        <strong>🎮 正在运行的游戏（${runningList.length}）</strong>
        <span class="meta">退出游戏后将自动累计游玩时长</span>
      </div>`;
    if (!runningList.length) {
      html += `<div class="meta">当前没有正在运行的游戏。在游戏库双击卡片或点击「启动」即可自动跟踪时长。</div>`;
    } else {
      html += `<div class="task-list">` + runningList.map(r => {
        const p = projects.find(x => x.id === r.project_id);
        const name = p ? p.name : r.project_id;
        return `<div class="task-row">
          <div>
            <div class="row" style="gap:6px">
              <strong>${esc(name)}</strong>
              <span class="badge running">● 运行中</span>
              <span class="meta">PID ${r.pid} · 已游玩 ${formatPlayTime(r.elapsed_sec) || (r.elapsed_sec + 's')}</span>
            </div>
            <div class="meta" style="font-size:11px;margin-top:2px">${esc(r.exe_path)}</div>
          </div>
          <button class="sec sm" onclick="enterWorkspace('${esc(r.project_id)}')">打开工作台</button>
        </div>`;
      }).join('') + `</div>`;
    }
    html += `</div>`;

    // 后台任务列表
    const runningTasks = tasks.filter(t => t.status === 'running').length;
    html += `<div class="card">
      <div class="row between" style="margin-bottom:8px">
        <strong>⚙️ 后台任务记录（运行中 ${runningTasks} / 共 ${tasks.length}）</strong>
      </div>`;
    if (!tasks.length) {
      html += `<div class="meta">暂无后台任务记录。</div>`;
    } else {
      html += `<div class="task-list">` + tasks.map(t => {
        const stBadge = t.status === 'running'
          ? '<span class="badge on">运行中</span>'
          : (t.status === 'done' ? '<span class="badge">已完成</span>'
            : (t.status === 'stopped' ? '<span class="badge">已停止</span>' : '<span class="badge" style="color:var(--err)">失败</span>'));
        const pct = t.progress && typeof t.progress.pct === 'number' ? t.progress.pct : (t.status === 'done' ? 100 : 0);
        const msg = (t.progress && (t.progress.stage || t.progress.msg)) || t.error || '';
        return `<div class="task-row">
          <div class="grow" style="min-width:0">
            <div class="row" style="gap:6px">
              <strong>${esc(t.title || t.type || '后台任务')}</strong>
              <span class="badge">${esc(t.type || 'task')}</span>
              ${stBadge}
              <span class="meta">${pct}%</span>
            </div>
            ${msg ? `<div class="meta" style="margin-top:3px">${esc(msg)}</div>` : ''}
          </div>
          ${t.status === 'running' ? `<button class="err sm" onclick="cancelBgTask('${esc(t.id)}')">⏹ 停止</button>` : ''}
        </div>`;
      }).join('') + `</div>`;
    }
    html += `</div>`;
    box.innerHTML = html;
  } catch (e) {
    box.innerHTML = `<div class="card"><div class="meta" style="color:var(--err)">加载任务中心失败：${esc(e.message)}</div></div>`;
  }
}

async function cancelBgTask(tid) {
  try {
    await api(`/api/tasks/${encodeURIComponent(tid)}/cancel`, {});
    toast('已发送停止信号');
    setTimeout(renderTasksView, 400);
  } catch (e) {
    toast(e.message);
  }
}

/* ==================== Runtime 实时指标弹窗 ==================== */
async function openRuntimeStatsModal() {
  try {
    const res = await api('/api/runtime/stats');
    const s = res.stats || {};
    const hitPct = ((s.hit_rate || 0) * 100).toFixed(1);
    openModal('⚡ Runtime 实时翻译监控面板', `
      <div class="kpis" style="margin-bottom:12px">
        <div class="kpi"><span class="meta">缓存命中率</span><b>${hitPct}%</b></div>
        <div class="kpi"><span class="meta">总请求 / 并发</span><b>${s.requests || 0} / ${s.inflight || 0}</b></div>
        <div class="kpi"><span class="meta">P50 / P95 延迟</span><b>${s.latency_p50_ms || 0} / ${s.latency_p95_ms || 0}ms</b></div>
        <div class="kpi"><span class="meta">熔断 / 过载丢弃</span><b>${s.circuit_open_blocked || 0} / ${s.dropped || 0}</b></div>
      </div>
      <div class="card" style="margin:0">
        <div class="row between" style="padding:4px 0"><span class="meta">精确缓存命中（cache_hits）</span><b>${s.cache_hits || 0}</b></div>
        <div class="row between" style="padding:4px 0"><span class="meta">空白标准化命中（ws_hits）</span><b>${s.ws_hits || 0}</b></div>
        <div class="row between" style="padding:4px 0"><span class="meta">数字模板命中（template_hits）</span><b>${s.template_hits || 0}</b></div>
        <div class="row between" style="padding:4px 0"><span class="meta">Singleflight 并发合并（deduped）</span><b>${s.deduped || 0}</b></div>
        <div class="row between" style="padding:4px 0"><span class="meta">上游 LLM 调用 / 失败</span><b>${s.llm_calls || 0} / ${s.failures || 0}</b></div>
      </div>
    `, `<button class="sec" onclick="openRuntimeStatsModal()">刷新</button><button onclick="closeModal()">关闭</button>`);
  } catch (e) {
    toast('获取 Runtime 指标失败：' + e.message);
  }
}

/* ==================== 上下文同句异译管理弹窗 ==================== */
async function openContextCacheModal() {
  if (!curId) { toast('请先选择一款游戏'); return; }
  try {
    const res = await api(`/api/projects/${encodeURIComponent(curId)}/context-cache?limit=200`);
    const entries = res.entries || [];
    const listHtml = entries.length
      ? `<div class="task-list" style="max-height:260px">` + entries.map(e => `
          <div class="task-row">
            <div class="grow" style="min-width:0">
              <div class="row" style="gap:6px">
                <strong style="font-size:13px">${esc(e.src)}</strong>
                <span class="meta">→</span>
                <strong style="font-size:13px;color:var(--ok)">${esc(e.dst)}</strong>
                ${e.status === 'locked' ? '<span class="badge on">🔒 锁定</span>' : '<span class="badge">自动</span>'}
              </div>
              <div class="meta" style="font-size:11px;margin-top:2px">
                角色: ${esc(e.speaker || '-')} · 场景: ${esc(e.scene_id || '-')} · 前句: ${esc((e.prev_src || '').slice(0, 30) || '-')}
              </div>
            </div>
            <button class="err sm" onclick="deleteContextEntry('${esc(e.context_hash)}')">删除</button>
          </div>`).join('') + `</div>`
      : `<div class="meta" style="padding:14px;text-align:center">暂无上下文专属译文。批量剧情翻译会自动积累，也可在下方手动添加锁定覆盖。</div>`;

    openModal('🧩 上下文同句异译管理（context_entries）', `
      <div class="meta" style="margin-bottom:8px">同一句原文在不同角色、场景、前后文下可保存不同译文；人工锁定上下文项拥有最高优先级。</div>
      ${listHtml}
      <div class="card" style="margin-top:12px;margin-bottom:0">
        <div style="font-weight:600;margin-bottom:8px;font-size:13px">+ 新增 / 锁定上下文译文</div>
        <div class="row" style="margin-bottom:6px">
          <input id="ctxSrc" class="grow" placeholder="原文（如 そうですか。）" />
          <input id="ctxDst" class="grow" placeholder="专属译文（如 是吗？那太好了。）" />
        </div>
        <div class="row">
          <input id="ctxSpeaker" style="width:120px" placeholder="角色（可选）" />
          <input id="ctxScene" style="width:120px" placeholder="场景（可选）" />
          <input id="ctxPrev" class="grow" placeholder="前一句原文（可选）" />
          <button class="ok sm" onclick="saveNewContextEntry()">保存并锁定</button>
        </div>
      </div>
    `, `<button onclick="closeModal()">关闭</button>`);
  } catch (e) {
    toast('加载上下文译文失败：' + e.message);
  }
}

async function saveNewContextEntry() {
  const src = ($('ctxSrc')?.value || '').trim();
  const dst = ($('ctxDst')?.value || '').trim();
  if (!src || !dst) { toast('请填写原文与专属译文'); return; }
  try {
    await api(`/api/projects/${encodeURIComponent(curId)}/context-cache`, {
      op: 'upsert',
      locked: true,
      items: [{
        src, dst,
        speaker: ($('ctxSpeaker')?.value || '').trim(),
        scene_id: ($('ctxScene')?.value || '').trim(),
        prev_src: ($('ctxPrev')?.value || '').trim(),
      }],
    });
    toast('已保存并锁定上下文译文');
    openContextCacheModal();
  } catch (e) {
    toast('保存失败：' + e.message);
  }
}

async function deleteContextEntry(chash) {
  try {
    await api(`/api/projects/${encodeURIComponent(curId)}/context-cache`, { op: 'delete', context_hash: chash });
    toast('已删除该上下文译文');
    openContextCacheModal();
  } catch (e) {
    toast('删除失败：' + e.message);
  }
}

/* ==================== 底部全局状态栏轮询 ==================== */
async function pollStatusBar() {
  try {
    const [rRes, tRes, rtRes] = await Promise.all([
      api('/api/games/running').catch(() => ({ running: {} })),
      api('/api/tasks?limit=30').catch(() => ({ tasks: [] })),
      api('/api/runtime/stats').catch(() => ({ stats: {} })),
    ]);
    const runList = Object.values(rRes.running || {});
    const tasks = tRes.tasks || [];
    const activeTasks = tasks.filter(t => t.status === 'running').length;
    const st = rtRes.stats || {};

    const sbDot = $('sbDot');
    const sbRun = $('sbRunning');
    if (sbDot) sbDot.classList.toggle('busy', activeTasks > 0 || runList.length > 0);
    if (sbRun) {
      if (runList.length) {
        const r0 = runList[0];
        const p = projects.find(x => x.id === r0.project_id);
        sbRun.textContent = `🎮 正在运行：${p ? p.name : r0.project_id}（已玩 ${formatPlayTime(r0.elapsed_sec) || (r0.elapsed_sec + 's')}）`;
      } else if (activeTasks > 0) {
        sbRun.textContent = `⚙️ 正在执行 ${activeTasks} 个后台任务`;
      } else {
        sbRun.textContent = 'KotoDeck 就绪';
      }
    }
    if ($('taskCount')) $('taskCount').textContent = activeTasks;
    if ($('sbTasksPill')) $('sbTasksPill').textContent = `后台任务 ${activeTasks}`;
    if ($('sbRtPill')) {
      const pct = ((st.hit_rate || 0) * 100).toFixed(0);
      $('sbRtPill').textContent = `⚡ Runtime 命中 ${pct}%${st.latency_p95_ms ? ' · P95 ' + st.latency_p95_ms + 'ms' : ''}`;
    }
    if (curView === 'tasks') renderTasksView();
  } catch (_) {}
}

/* ==================== 条件词典可视化编辑器（rules.conditional） ==================== */
async function openConditionalRulesModal() {
  if (!curId) { toast('请先选择一款游戏'); return; }
  try {
    const res = await api(`/api/projects/${encodeURIComponent(curId)}/rules`);
    const rules = res.rules || { pre_replace: [], post_replace: [], dnt: [], conditional: [] };
    const conds = rules.conditional || [];
    const rowsHtml = conds.length
      ? `<div class="task-list" style="max-height:240px">` + conds.map((r, idx) => `
          <div class="task-row">
            <div class="grow" style="min-width:0">
              <div class="row" style="gap:6px">
                <strong style="font-size:13px">${esc(r.src)}</strong>
                <span class="meta">→</span>
                <strong style="font-size:13px;color:var(--ok)">${esc(r.dst)}</strong>
                <span class="badge">${r.phase === 'post' ? '译后' : '译前'}</span>
                <span class="badge">${esc(r.scope || 'global')}</span>
                <span class="meta">P${r.priority ?? 100}</span>
              </div>
              <div class="meta" style="font-size:11px;margin-top:2px">
                角色: ${esc(r.speaker || '不限')} · 场景: ${esc(r.scene || '不限')} · 包含词: ${esc((r.condition?.contains || []).join(',') || '无')} · 前句含: ${esc((r.condition?.prev_contains || []).join(',') || '无')}${r.once ? ' · 仅替换一次' : ''}
              </div>
            </div>
            <button class="err sm" onclick="deleteConditionalRule(${idx})">删除</button>
          </div>`).join('') + `</div>`
      : `<div class="meta" style="padding:14px;text-align:center">暂无条件词典规则。可在下方按角色、场景或前后文条件添加精准替换规则。</div>`;

    openModal('📐 条件词典规则管理（rules.conditional）', `
      <div class="meta" style="margin-bottom:8px">支持按作用域（对话/旁白/UI）、说话人、场景名、当前句或前句关键词触发，按优先级降序执行。</div>
      ${rowsHtml}
      <div class="card" style="margin-top:12px;margin-bottom:0">
        <div style="font-weight:600;margin-bottom:8px;font-size:13px">+ 新增条件规则</div>
        <div class="row" style="margin-bottom:6px">
          <input id="crSrc" class="grow" placeholder="匹配词（如 先輩）" />
          <input id="crDst" class="grow" placeholder="替换为（如 学长）" />
          <select id="crPhase"><option value="pre">译前</option><option value="post">译后</option></select>
          <select id="crScope"><option value="dialogue">仅对话</option><option value="global">全局</option><option value="narration">仅旁白</option><option value="ui">仅 UI</option></select>
        </div>
        <div class="row" style="margin-bottom:6px">
          <input id="crSpeaker" style="width:110px" placeholder="角色（可选）" />
          <input id="crScene" style="width:110px" placeholder="场景（可选）" />
          <input id="crContains" class="grow" placeholder="当前句包含词（逗号分隔）" />
          <input id="crPrevContains" class="grow" placeholder="前句包含词（逗号分隔）" />
        </div>
        <div class="row between">
          <div class="row">
            <span class="meta">优先级</span>
            <input id="crPrio" type="number" value="100" style="width:74px" />
            <label class="chk"><input id="crOnce" type="checkbox" /> 仅替换一次</label>
            <label class="chk"><input id="crRegex" type="checkbox" /> 正则</label>
          </div>
          <button class="ok sm" onclick="addConditionalRule()">添加规则</button>
        </div>
      </div>
    `, `<button onclick="closeModal()">关闭</button>`);
  } catch (e) {
    toast('加载条件词典失败：' + e.message);
  }
}

async function addConditionalRule() {
  const src = ($('crSrc')?.value || '').trim();
  const dst = ($('crDst')?.value || '').trim();
  if (!src) { toast('请填写匹配词'); return; }
  try {
    const res = await api(`/api/projects/${encodeURIComponent(curId)}/rules`);
    const rules = res.rules || { pre_replace: [], post_replace: [], dnt: [], conditional: [] };
    const splitKw = s => (s || '').split(/[,，]/).map(x => x.trim()).filter(Boolean);
    rules.conditional = rules.conditional || [];
    rules.conditional.push({
      src, dst,
      phase: $('crPhase')?.value || 'pre',
      scope: $('crScope')?.value || 'dialogue',
      speaker: ($('crSpeaker')?.value || '').trim(),
      scene: ($('crScene')?.value || '').trim(),
      condition: {
        contains: splitKw($('crContains')?.value),
        prev_contains: splitKw($('crPrevContains')?.value),
        next_contains: [],
      },
      priority: Number($('crPrio')?.value || 100),
      once: !!$('crOnce')?.checked,
      regex: !!$('crRegex')?.checked,
      enabled: true,
    });
    await api(`/api/projects/${encodeURIComponent(curId)}/rules`, { rules });
    toast('已添加条件词典规则');
    openConditionalRulesModal();
  } catch (e) {
    toast('保存规则失败：' + e.message);
  }
}

async function deleteConditionalRule(idx) {
  try {
    const res = await api(`/api/projects/${encodeURIComponent(curId)}/rules`);
    const rules = res.rules || { pre_replace: [], post_replace: [], dnt: [], conditional: [] };
    if (Array.isArray(rules.conditional)) rules.conditional.splice(idx, 1);
    await api(`/api/projects/${encodeURIComponent(curId)}/rules`, { rules });
    toast('已删除规则');
    openConditionalRulesModal();
  } catch (e) {
    toast('删除失败：' + e.message);
  }
}

/* ==================== AI 配置页增强：高阶翻译策略 + 本地 Ollama/Sakura 一键探测 ==================== */
function injectAiStrategyCard() {
  const host = $('settingsBody');
  if (!host || $('aiStrategyCard')) return;
  const profs = settings.llm_profiles || [];
  const fbOpts = `<option value="">不启用备用模型（仅主模型 + Google 兜底）</option>` +
    profs.map(p => `<option value="${esc(p.id)}" ${settings.fallback_profile_id === p.id ? 'selected' : ''}>${esc(p.name)}（${esc(p.model)}）</option>`).join('');
  const card = document.createElement('div');
  card.id = 'aiStrategyCard';
  card.className = 'card';
  card.style.marginTop = '12px';
  card.innerHTML = `
    <div class="row between" style="margin-bottom:10px">
      <div>
        <strong style="font-size:15px">🧠 高阶翻译策略 &amp; 本机免费模型探测</strong>
        <div class="meta">配置多轮剧情上下文会话、防风控备用模型双通道，或一键探测本机 Ollama / LM Studio / Sakura</div>
      </div>
      <button class="sec sm" onclick="probeLocalLlms()">🔍 探测本机模型</button>
    </div>
    <div class="grid2" style="gap:10px">
      <label class="entry" style="margin-bottom:0">
        <span class="meta">剧情上下文会话模式（context_mode）</span>
        <select id="stContextMode" style="width:100%;margin-top:6px" onchange="saveAiStrategyOpts()">
          <option value="window" ${(settings.context_mode || 'window') === 'window' ? 'selected' : ''}>窗口模式 window（稳定、断点易恢复，默认）</option>
          <option value="hybrid" ${settings.context_mode === 'hybrid' ? 'selected' : ''}>混合多轮 hybrid（多轮连续记忆 + 显式前后文）</option>
          <option value="multi_turn" ${settings.context_mode === 'multi_turn' ? 'selected' : ''}>多轮会话 multi_turn（连续剧情连贯性最强）</option>
        </select>
      </label>
      <label class="entry" style="margin-bottom:0">
        <span class="meta">防风控备用模型（主模型拒答/失败时自动接管）</span>
        <select id="stFallbackProfile" style="width:100%;margin-top:6px" onchange="saveAiStrategyOpts()">
          ${fbOpts}
        </select>
      </label>
    </div>
    <div id="localLlmBox" style="margin-top:10px"></div>
  `;
  host.appendChild(card);
}

async function saveAiStrategyOpts() {
  try {
    settings = (await api('/api/settings', {
      context_mode: $('stContextMode')?.value || 'window',
      fallback_profile_id: $('stFallbackProfile')?.value || '',
    })).settings;
    toast('翻译策略已保存');
  } catch (e) {
    toast('保存失败：' + e.message);
  }
}

async function probeLocalLlms() {
  const box = $('localLlmBox');
  if (box) box.innerHTML = '<div class="meta">正在探测本机 Ollama (11434) / LM Studio (1234) / Sakura (8080)...</div>';
  try {
    const res = await api('/api/llm/detect-local');
    const svcs = res.services || [];
    if (!svcs.length) {
      if (box) box.innerHTML = '<div class="meta">未探测到运行中的本机模型服务（请确认 Ollama / LM Studio / Sakura 已启动）。</div>';
      return;
    }
    if (box) {
      box.innerHTML = `<div class="task-list">` + svcs.map((s, idx) => `
        <div class="task-row">
          <div>
            <div class="row" style="gap:6px"><strong>${esc(s.name)}</strong><span class="badge on">${esc(s.protocol)}</span><span class="meta">${esc(s.api_base)}</span></div>
            <div class="meta" style="font-size:11px;margin-top:2px">已发现模型：${esc((s.models || []).slice(0, 6).join(', ') || s.default_model)}</div>
          </div>
          <button class="ok sm" onclick='applyDetectedLocalLlm(${JSON.stringify(s).replace(/'/g, "&#39;")})'>一键启用</button>
        </div>`).join('') + `</div>`;
    }
  } catch (e) {
    if (box) box.innerHTML = `<div class="meta" style="color:var(--err)">探测失败：${esc(e.message)}</div>`;
  }
}

async function applyDetectedLocalLlm(svc) {
  try {
    settings = (await api('/api/settings', {
      engine: 'llm',
      protocol: svc.protocol,
      api_base: svc.api_base,
      api_key: svc.protocol === 'ollama' ? '' : 'local',
      model: svc.default_model,
    })).settings;
    toast(`已切换至 ${svc.name}（${svc.default_model}）`);
    renderSettings();
    setTimeout(injectAiStrategyCard, 50);
  } catch (e) {
    toast('启用失败：' + e.message);
  }
}

// 监听切换到 AI 配置页时自动挂载高阶策略面板
const _origSwitchView = window.switchView;
if (typeof _origSwitchView === 'function') {
  window.switchView = function (v) {
    _origSwitchView(v);
    if (v === 'settings') setTimeout(injectAiStrategyCard, 30);
  };
}


/* ==================== 游玩状态 & 官中免翻模式切换 ==================== */
function syncCurPlayMetaControls() {
  const p = projects.find(x => x.id === curId);
  if (!p) return;
  const sel = $('pPlayStatusSel');
  if (sel) sel.value = p.play_status || 'unplayed';
  const btn = $('btnToggleOfficialZh');
  const isOff = p.translation_mode === 'official_zh' || p.engine === 'generic';
  if (btn) {
    btn.textContent = isOff ? '🇨🇳 已设为官中直玩' : '🇨🇳 设为官中免翻';
    btn.classList.toggle('ok', isOff);
    btn.classList.toggle('sec', !isOff);
  }
  const pb = $('pPlayBadge');
  if (pb) {
    const pt = formatPlayTime(p.play_seconds);
    if (pt || p.launch_count) {
      pb.style.display = 'inline-block';
      pb.textContent = `⏱ ${pt || '<1m'} · 启动 ${p.launch_count || 0} 次`;
    } else {
      pb.style.display = 'none';
    }
  }
}

async function updateCurPlayStatus(st) {
  if (!curId) return;
  try {
    const res = await api(`/api/projects/${encodeURIComponent(curId)}/update-meta`, { play_status: st });
    const idx = projects.findIndex(x => x.id === curId);
    if (idx >= 0 && res.project) projects[idx] = res.project;
    syncCurPlayMetaControls();
    toast('游玩状态已更新');
  } catch (e) {
    toast('更新失败：' + e.message);
  }
}

async function toggleCurOfficialZh() {
  const p = projects.find(x => x.id === curId);
  if (!p) return;
  const nextMode = (p.translation_mode === 'official_zh') ? 'auto' : 'official_zh';
  try {
    const res = await api(`/api/projects/${encodeURIComponent(curId)}/update-meta`, { translation_mode: nextMode });
    const idx = projects.findIndex(x => x.id === curId);
    if (idx >= 0 && res.project) projects[idx] = res.project;
    syncCurPlayMetaControls();
    toast(nextMode === 'official_zh' ? '已设为「官中 / 直玩」模式（启动跳过翻译挂载）' : '已切回「需要翻译」模式');
  } catch (e) {
    toast('切换失败：' + e.message);
  }
}

const _origRenderCurrentGame = window.renderCurrentGame;
if (typeof _origRenderCurrentGame === 'function') {
  window.renderCurrentGame = function () {
    _origRenderCurrentGame();
    syncCurPlayMetaControls();
  };
}

window.addEventListener('DOMContentLoaded', () => {
  // 默认激活游戏库视图，并启动状态栏 4 秒轮询
  setTimeout(() => {
    if (curView === 'library') renderLibrary();
    pollStatusBar();
    setInterval(pollStatusBar, 4000);
  }, 300);
});
