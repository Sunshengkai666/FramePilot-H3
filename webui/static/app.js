const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

async function api(path, opts = {}) {
  const r = await fetch(path, {
    method: opts.method || 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await r.json().catch(() => ({ ok: false, error: '返回解析失败' }));
  if (!data.ok && data.error) toast(data.error, 'err');
  return data;
}

function toast(msg, type = '') {
  const el = document.createElement('div');
  el.className = 'toast' + (type ? ' ' + type : '');
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 220); }, 4200);
}

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const mmss = (s) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const kb = (n) => (n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.round(n / 1024) + ' KB');

let state = { services: {}, busy: false };
let current = null;
let pickedCast = [];
let pollTimer = null;
let lastSeq = 0;
let lastRetake = 0;

function go(view) {
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + view));
  $$('.nav-item').forEach((a) => a.classList.toggle('active', a.dataset.view === view));
  if (view === 'projects') { loadProjects(); loadTrash(); }
  if (view === 'progress') showLastJob();
  if (view === 'cast') loadCast();
  if (view === 'gallery') loadGallery();
  if (view === 'services') loadServices();
}

$$('.nav-item').forEach((a) => a.addEventListener('click', () => go(a.dataset.view)));

async function loadState() {
  const d = await api('/api/state');
  if (!d.ok) return;
  state = d;
  for (const [k, v] of Object.entries(d.services)) {
    const el = $('#svc-' + k);
    el.classList.toggle('on', !!v.online);
    el.classList.toggle('off', !v.online);
  }
  const setDis = (id, dis) => { const b = $(id); if (b) b.disabled = dis; };
  setDis('#btn-plan', d.busy);
  setDis('#btn-all', d.busy);
  setDis('#btn-render', d.busy);
}

async function loadCast() {
  const d = await api('/api/characters');
  const list = d.characters || [];
  const grid = $('#cast-grid');
  if (grid) {
    grid.innerHTML = list.map(castCard).join('') || '<div class="hint">还没有角色卡。先在 ComfyAgent 里建卡。</div>';
    grid.querySelectorAll('.card').forEach((card) => {
      card.querySelector('[data-act="use"]').addEventListener('click', (e) => {
        e.stopPropagation();
        togglePick(card.dataset.id);
      });
      card.querySelector('[data-act="edit"]').addEventListener('click', (e) => {
        e.stopPropagation();
        window.open('http://127.0.0.1:8190/', '_blank');
      });
    });
  }
  const pick = $('#cast-pick');
  pick.innerHTML = list.map((c) =>
    `<span class="pick${pickedCast.includes(c.id) ? ' on' : ''}" data-id="${esc(c.id)}">${esc(c.name || c.id)}</span>`).join('')
    || '<span class="hint">没有可用角色卡，将走纯文字生成</span>';
  $$('.pick').forEach((p) => p.addEventListener('click', () => togglePick(p.dataset.id)));
  const hint = $('#plan-hint');
  if (hint) hint.textContent = pickedCast.length ? `已选 ${pickedCast.length} 位：${pickedCast.join('、')}` : '未选角色，纯文字生成';
}

function togglePick(id) {
  pickedCast = pickedCast.includes(id) ? pickedCast.filter((x) => x !== id) : pickedCast.concat(id);
  loadCast();
}

function castCard(c) {
  const faces = (c.refs || []).slice(0, 4).map((r) => `<img src="/api/media?path=${encodeURIComponent(r)}" alt="${esc(c.id)}">`).join('');
  const used = pickedCast.includes(c.id);
  return `<div class="card castcard" data-id="${esc(c.id)}">
    <div class="row" style="margin:0;justify-content:space-between"><h3>${esc(c.name || c.id)}</h3><span class="tag">${esc(c.id)}</span></div>
    <div class="faces">${faces || '<span class="hint">无参考图</span>'}</div>
    <div class="lock">${esc(c.lock || '（未写锁脸串）')}</div>
    <div class="acts">
      <button class="ghost" data-act="use">${used ? '移出演员表' : '加入演员表'}</button>
      <button class="ghost" data-act="edit">去编辑</button>
    </div>
  </div>`;
}

async function loadProjects() {
  const d = await api('/api/projects');
  const list = d.projects || [];
  const grid = $('#project-grid');
  grid.innerHTML = list.map((p) => {
    const pct = p.镜数 ? Math.round((p.已完成 / p.镜数) * 100) : 0;
    return `<div class="card" data-id="${esc(p.id)}" data-folder="${esc(p.folder)}">
      <div class="row" style="margin:0;justify-content:space-between"><h3>${esc(p.片名)}</h3>
        ${p.成片 ? '<span class="tag ok">已成片</span>' : '<span class="tag warn">未出片</span>'}</div>
      <div class="sub">${p.镜数} 镜 · 已完成 ${p.已完成} · ${esc(p.更新)}${p.有角色 ? ' · 锁脸' : ''}${p.接力 ? ' · 接力' : ''}</div>
      <div class="bar"><i style="width:${pct}%"></i></div>
      <div class="acts">
        <button class="ghost" data-act="open">查看分镜</button>
        <button class="primary" data-act="render">续做出片</button>
        <button class="ghost" data-act="del">删除</button>
      </div>
    </div>`;
  }).join('') || '<div class="hint">还没有项目。去创作页写一个。</div>';
  grid.querySelectorAll('.card').forEach((card) => {
    card.querySelector('[data-act="open"]').addEventListener('click', () => openProject(card.dataset.id));
    card.querySelector('[data-act="render"]').addEventListener('click', () => renderFolder(card.dataset.folder, card.dataset.id));
    card.querySelector('[data-act="del"]').addEventListener('click', async () => {
      if (!confirm(`把「${card.querySelector('h3').textContent}」移进回收站？作品文件会留着，随时能捞回来。`)) return;
      const r = await api('/api/projects/delete', { method: 'POST', body: { id: card.dataset.id } });
      if (r.ok) { toast(r.msg); loadProjects(); }
    });
  });
}

async function loadTrash() {
  const d = await api('/api/trash');
  const list = d.items || [];
  const grid = $('#trash-grid');
  $('#trash-hint').textContent = list.length ? `${list.length} 项 · 恢复后回到项目列表` : '空的';
  grid.innerHTML = list.map((p) => `<div class="card" data-name="${esc(p.name)}">
    <h3>${esc(p.name)}</h3>
    <div class="sub">${kb(p.size)} · ${p.files} 个文件 · ${esc(p.mtime)}</div>
    <div class="acts"><button class="ghost" data-act="back">恢复</button></div>
  </div>`).join('') || '<div class="hint">回收站是空的，删掉的项目会出现在这里。</div>';
  grid.querySelectorAll('.card').forEach((card) => {
    card.querySelector('[data-act="back"]').addEventListener('click', async () => {
      const r = await api('/api/projects/restore', { method: 'POST', body: { name: card.dataset.name } });
      if (r.ok) { toast('已恢复 ' + r.id); loadTrash(); loadProjects(); }
    });
  });
}

async function openProject(id) {
  const d = await api('/api/projects/get?id=' + encodeURIComponent(id));
  if (!d.ok) return;
  current = { id, folder: d.folder, script: d.script };
  renderScript(d.script, id);
  go('create');
}

function renderScript(s, id) {
  $('#script-panel').hidden = false;
  $('#script-title').textContent = `${s.片名 || id} · ${(s.镜头 || []).length} 镜`;
  $('#shots').innerHTML = (s.镜头 || []).map((x, i) => `<div class="shot" data-i="${i}">
    <div class="shot-head"><span class="shot-no">${i + 1}</span>
      <span class="hint">${Math.round((x.帧数 || 124) / 24 * 100) / 100} 秒</span>
      <span class="shot-meta">${x.人物 && x.人物.length ? '锁脸：' + esc(x.人物.join('、')) : '纯文字'}</span></div>
    <div class="field-row"><textarea class="grow" rows="3" data-k="画面">${esc(x.画面)}</textarea></div>
    <div class="field-row">
      <textarea class="grow" rows="1" data-k="台词" placeholder="台词（留空则无对白）">${esc(x.台词 || '')}</textarea>
      <input class="narrow" data-k="说话人" value="${esc(x.说话人 || '')}" placeholder="谁来说">
    </div>
  </div>`).join('');
}

async function saveScript() {
  if (!current) return;
  const s = current.script;
  $$('#shots .shot').forEach((el) => {
    const x = s.镜头[+el.dataset.i];
    el.querySelectorAll('[data-k]').forEach((f) => { x[f.dataset.k] = f.value.trim(); });
  });
  const r = await api('/api/script', { method: 'POST', body: { folder: current.folder, script: s } });
  if (r.ok) toast('分镜已保存');
}

async function loadGallery() {
  const d = await api('/api/gallery');
  const items = d.items || [];
  $('#gallery').innerHTML = items.map((g) => `<div class="gitem" data-path="${esc(g.path)}">
    <video preload="metadata" muted src="/api/media?path=${encodeURIComponent(g.path)}"></video>
    <div class="cap"><div class="n">${esc(g.name)}</div><div class="m">${esc(g.folder)} · ${kb(g.size)} · ${esc(g.mtime)}</div></div>
  </div>`).join('') || '<div class="hint">还没有成片。</div>';
  $$('.gitem').forEach((it) => it.addEventListener('click', () => play(it.dataset.path)));
}

function play(rel) {
  $('#viewer-video').src = '/api/media?path=' + encodeURIComponent(rel);
  $('#viewer').hidden = false;
  $('#viewer-video').play().catch(() => {});
}
$('#viewer-close').addEventListener('click', () => { $('#viewer').hidden = true; $('#viewer-video').pause(); });
$('#viewer').addEventListener('click', (e) => { if (e.target.id === 'viewer') $('#viewer-close').click(); });

async function loadServices() {
  const d = await api('/api/state');
  const svc = d.services || {};
  const rows = [
    ['comfy', 'ComfyUI', '渲染引擎。生成时必须在线，占用显存。', 8188],
    ['agent', 'ComfyAgent', '角色库与任务记录。读取角色卡时请保持服务在线。', 8190],
    ['ollama', 'Ollama', '写分镜用的本地大模型 qwen3.5:9b。', 11434],
  ];
  $('#service-grid').innerHTML = rows.map(([k, name, desc, port]) => `<div class="card">
    <div class="row" style="margin:0;justify-content:space-between"><h3>${name}</h3>
      <span class="tag ${svc[k] && svc[k].online ? 'ok' : 'warn'}">${svc[k] && svc[k].online ? '在线' : '离线'}</span></div>
    <div class="sub">${desc}</div>
    <div class="sub">127.0.0.1:${port}${svc[k] && svc[k].version ? ' · v' + esc(svc[k].version) : ''}</div>
    <div class="acts">
      <button class="ghost" data-act="start" data-name="${k}">启动 / 就绪</button>
      ${k === 'comfy' ? '<button class="ghost" data-act="stop" data-name="comfy">释放显存</button>' : ''}
    </div>
  </div>`).join('');
  $('#service-grid').querySelectorAll('button').forEach((b) => b.addEventListener('click', async () => {
    b.disabled = true;
    const r = await api('/api/services', { method: 'POST', body: { name: b.dataset.name, action: b.dataset.act } });
    if (r.ok) toast(r.msg);
    b.disabled = false;
    loadServices(); loadState();
  }));

  const c = svc.comfy || {};
  $('#env-info').innerHTML = [
    ['作品根目录', esc(d.root)],
    ['ComfyUI', c.online ? `在线 · 显存空闲 ${(c.vram_free / 1073741824).toFixed(1)} GB / ${(c.vram_total / 1073741824).toFixed(1)} GB` : '离线'],
    ['当前任务', d.busy ? esc(d.job) : '空闲'],
  ].map(([k, v]) => `<div class="k">${k}</div><div>${v}</div>`).join('');
  $('#reload-hint').textContent = '改完后端代码后点这里，不用重启进程';
}

async function doReload() {
  const b = $('#btn-reload');
  b.disabled = true;
  $('#reload-hint').textContent = '正在重载…';
  const r = await api('/api/reload', { method: 'POST' });
  if (!r.ok) { b.disabled = false; $('#reload-hint').textContent = '重载没成功'; return; }
  if (!r.restart) {
    toast(r.msg);
    $('#reload-hint').textContent = '引擎已重读，直接生效';
    b.disabled = false;
    return;
  }
  // 后端路由也改过，光重读模块不够，得原地换个新进程
  toast('后端改过，正在原地换新…');
  $('#reload-hint').textContent = '换新中，稍等几秒';
  await api('/api/reexec', { method: 'POST' });
  waitBack(0);
}

function waitBack(n) {
  setTimeout(async () => {
    try {
      const d = await api('/api/state');
      if (d.ok) {
        $('#reload-hint').textContent = '已换上新代码';
        $('#btn-reload').disabled = false;
        toast('代码已刷新');
        loadServices();
        return;
      }
    } catch (e) { /* 进程还没起来，继续等 */ }
    if (n < 25) return waitBack(n + 1);
    $('#reload-hint').textContent = '没等到服务回来，请手动运行 webui/server.py';
    $('#btn-reload').disabled = false;
  }, n ? 500 : 1200);
}

function chips() {
  const ideas = ['中国高中教室，课间，两名男生差点打起来，最后突然跳起舞'];
  $('#chips').innerHTML = ideas.map((t) => `<span class="chip">${esc(t)}</span>`).join('');
  $$('.chip').forEach((c) => c.addEventListener('click', () => { $('#idea').value = c.textContent; }));
}

function readForm() {
  return {
    idea: $('#idea').value.trim(),
    seconds: +$('#seconds').value,
    each: +$('#each').value,
    vertical: $('#aspect').value.includes('竖'),
    relay: $('#relay').value === '1',
    retake: +$('#retake').value,
    cast: pickedCast,
  };
}

function startPoll() {
  if (pollTimer) return;
  pollTimer = setInterval(poll, 1200);
}

async function showLastJob() {
  const d = await api('/api/job');
  if (!d.ok || !d.job) return;
  const j = d.job;
  const log = $('#job-log');
  log.innerHTML = '';
  log.classList.remove('empty');
  log.insertAdjacentHTML('beforeend', (j.lines || []).map((l) =>
    `<div><span class="t">${l.t}</span><span class="${/失败/.test(l.text) ? 'err' : ''}">${esc(l.text)}</span></div>`).join('')
    || '<div class="hint">这次任务没有输出日志。</div>');
  log.scrollTop = log.scrollHeight;
  $('#job-title').textContent = ({ plan: '写分镜', render: '渲染' }[j.kind] || j.kind)
    + ' · ' + ({ running: '进行中', done: '已完成', failed: '失败' }[j.status]);
  $('#job-eta').textContent = mmss(j.elapsed);
  lastSeq = j.seq;
  trackShots(j);
  if (j.status === 'running' && !pollTimer) startPoll();
}


async function poll() {
  const d = await api('/api/job?since=' + lastSeq);
  if (!d.ok || !d.job) return;
  const j = d.job;
  if (j.lines && j.lines.length) {
    lastSeq = j.seq;
    const log = $('#job-log');
    if (log.classList.contains('empty')) { log.innerHTML = ''; log.classList.remove('empty'); }
    log.insertAdjacentHTML('beforeend', j.lines.map((l) =>
      `<div><span class="t">${l.t}</span><span class="${/失败/.test(l.text) ? 'err' : ''}">${esc(l.text)}</span></div>`).join(''));
    log.scrollTop = log.scrollHeight;
  }
  $('#job-title').textContent = ({ plan: '正在写分镜', render: '正在渲染' }[j.kind] || j.kind)
    + ' · ' + ({ running: '进行中', done: '已完成', failed: '失败' }[j.status]);
  $('#job-eta').textContent = mmss(j.elapsed);
  trackShots(j);
    if (j.status !== 'running') {
      clearInterval(pollTimer); pollTimer = null;
      if (j.status === 'done') {
        toast('任务完成');
        if (j.result && j.result.folder) {
          current = current || {};
          current.id = j.result.id || current.id || '';
          current.folder = j.result.folder;
          if (j.kind === 'plan') {
            const r = await api('/api/projects/get?id=' + encodeURIComponent(j.result.id));
            if (r.ok) { current.folder = r.folder; current.script = r.script; renderScript(r.script, j.result.id); }
          }
        }
      } else if (j.error) toast(j.error, 'err');
      loadState();
    }
}

function trackShots(j) {
  const m = (j.lines || []).map((l) => l.text).join('\n');
  const hits = [...m.matchAll(/镜头 (\d+)\/(\d+)/g)];
  if (!hits.length) return;
  const total = +hits[hits.length - 1][2];
  const cur = +hits[hits.length - 1][1];
  $('#shots-track').hidden = false;
  $('#track-hint').textContent = `共 ${total} 镜`;
  $('#track').innerHTML = Array.from({ length: total }, (_, i) => {
    const n = i + 1;
    const cls = n < cur ? 'done' : (n === cur ? 'run' : 'wait');
    return `<div class="slot ${cls}"><div class="k">镜头 ${n}</div><div class="v">${n < cur ? '已完成' : n === cur ? '进行中' : '等待'}</div></div>`;
  }).join('');
}

async function doPlan(render) {
  const f = readForm();
  if (!f.idea) return toast('先写一句要求', 'err');
  lastRetake = f.retake;
  const r = await api('/api/plan', { method: 'POST', body: f });
  if (!r.ok) return;
  toast(render ? '开始写分镜，稍后自动出片' : '开始写分镜');
  go('progress');
  $('#job-log').innerHTML = ''; $('#job-log').classList.add('empty'); lastSeq = 0;
  startPoll();
  if (render) waitThenRender();
}

async function waitThenRender() {
  const t = setInterval(async () => {
    const d = await api('/api/job');
    if (!d.job || d.job.status !== 'running') {
      clearInterval(t);
      if (d.job && d.job.status === 'done' && d.job.result && d.job.result.folder) renderFolder(d.job.result.folder, d.job.result.id, lastRetake);
    }
  }, 2000);
}

async function renderFolder(folder, id, retake) {
  const r = await api('/api/render', { method: 'POST', body: { folder, retake: retake ?? lastRetake } });
  if (!r.ok) return;
  toast('开始渲染');
  if (id) openProject(id);
  go('progress');
  $('#job-log').innerHTML = ''; $('#job-log').classList.add('empty'); lastSeq = 0;
  $('#shots-track').hidden = true;
  startPoll();
}

$('#btn-plan').addEventListener('click', () => doPlan(false));
$('#btn-all').addEventListener('click', () => doPlan(true));
$('#btn-render').addEventListener('click', () => current && renderFolder(current.folder, current.id));
$('#btn-save-script').addEventListener('click', saveScript);
$('#btn-stop').addEventListener('click', async () => { const r = await api('/api/stop', { method: 'POST' }); if (r.ok) toast(r.msg); });
$('#btn-reload').addEventListener('click', doReload);

$('#job-log').classList.add('empty');
$('#job-log').textContent = '任务日志会显示在这里。';

chips();
loadState();
loadCast();
setInterval(loadState, 5000);
setInterval(() => { if ($('#view-services').classList.contains('active')) loadServices(); }, 6000);
go('create');

