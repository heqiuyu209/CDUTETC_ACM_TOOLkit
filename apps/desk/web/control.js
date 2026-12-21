'use strict';

const $ = id => document.getElementById(id);
const token = sessionStorage.getItem('desk');
const scenes = {
  combo: '榜单与队列', board: '实时榜单', queue: '提交队列', stats: '题目统计',
  clock: '比赛时钟', welcome: '欢迎画面', notice: '赛场公告', poster: '海报与视频'
};
const cards = new Map();
let state, busy = false, polling = false, mode = 'combo', playlist = [];
let feedbackTimer;

function node(tag, text = '', cls = '') {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}

function feedback(message, error = false) {
  const panel = $('feedback');
  (document.querySelector('dialog[open]') || document.body).append(panel);
  panel.hidden = false;
  panel.classList.toggle('failed', error);
  panel.textContent = message;
  clearTimeout(feedbackTimer);
  feedbackTimer = setTimeout(() => panel.hidden = true, error ? 6500 : 3200);
}

async function api(action, data = {}) {
  const upload = data instanceof File;
  const response = await fetch('/api/' + action, {
    method: 'POST', cache: 'no-store', redirect: 'error',
    headers: {'X-Desk': token || '', 'Content-Type': upload ? 'application/octet-stream' : 'application/json'},
    body: upload ? data : JSON.stringify(data)
  });
  if (response.ok && action === 'preview') return response.blob();
  const result = await response.json();
  if (!response.ok) throw Error(result.error || '请从本机赛务台重新进入');
  return result;
}

async function change(action, data, confirmation) {
  if (busy) return feedback('操作进行中，请稍候');
  busy = true;
  try {
    const result = await api(action, data);
    render(result);
    document.querySelector('dialog[open]')?.close();
    feedback(confirmation);
    return result;
  } catch (err) {
    feedback(err.message, true);
  } finally {
    busy = false;
  }
}

const selected = () => state?.rooms.filter(r => cards.get(r.id).querySelector('input').checked) || [];
const ids = () => selected().map(r => r.id);
const formatTime = ms => new Date(ms).toLocaleString('zh-CN', {
  month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
});

function targets() {
  const rooms = selected();
  const count = rooms.length;
  $('all').checked = count > 0 && count === state?.rooms.length;
  $('all').indeterminate = count > 0 && !$('all').checked;
  $('targets').textContent = count ? '已选 ' + count + ' 间教室' : '请先选择教室';
  $('targets').title = rooms.map(r => r.name).join('、');
  for (const button of document.querySelectorAll('[data-target]')) button.disabled = !count;
  $('load').disabled = count !== 1;
  $('load').title = count === 1 ? '' : '请只选一间教室';
  $('play').disabled = !count || !playlist.length;
  $('preload').disabled = !count || !$('media').value;
  const pending = rooms.filter(r => r.at);
  $('event').hidden = !pending.length;
  $('pending').textContent = pending.length + ' 间教室已定时';
  const offline = rooms.filter(r => !r.online).length;
  const hint = $('schedule').checked ? '按本机时间执行，每间教室仅保留一项定时。' : '立即投放会替换原节目并取消已有定时。';
  $('castHint').textContent = (offline ? offline + ' 间离线，连接后显示届时的画面。' : '') + hint;
}

function download(room) {
  if (!/^http:\/\/(?:\d{1,3}\.){3}\d{1,3}:\d{1,5}\/screen\.html\?room=room\d+#[A-Za-z0-9_-]+$/.test(room.link)
      || new URL(room.link).origin !== state.url) {
    return feedback('教室地址无效，请检查连接设置', true);
  }
  const script = [
    '@echo off', 'setlocal', 'set "edge=%ProgramFiles(x86)%\\Microsoft\\Edge\\Application\\msedge.exe"',
    'if not exist "%edge%" set "edge=%ProgramFiles%\\Microsoft\\Edge\\Application\\msedge.exe"',
    'if not exist "%edge%" set "edge=%LocalAppData%\\Microsoft\\Edge\\Application\\msedge.exe"',
    'if not exist "%edge%" set "edge=msedge.exe"',
    'start "" "%edge%" --kiosk "' + room.link + '" --edge-kiosk-type=fullscreen --no-first-run',
    'endlocal', ''
  ].join('\r\n');
  const link = node('a');
  link.href = URL.createObjectURL(new Blob([script], {type: 'application/octet-stream'}));
  link.download = room.id + '.bat';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

async function roomAction(id, action) {
  const room = state.rooms.find(r => r.id === id);
  if (action === 'revoke') {
    if (confirm('重置 ' + room.name + ' 的链接？旧链接和启动文件将失效。')) {
      await change('revoke', {ids:[id]}, '链接已重置，请重新分发');
    }
    return;
  }
  if (action === 'start') return download(room);
  try {
    await navigator.clipboard.writeText(room.link);
    feedback('已复制 ' + room.name + ' 的链接');
  } catch {
    prompt('请复制 ' + room.name + ' 的专属链接', room.link);
  }
}

function renderRoom(room) {
  let card = cards.get(room.id);
  if (!card) {
    card = $('room').content.firstElementChild.cloneNode(true);
    cards.set(room.id, card);
    $('rooms').append(card);
    card.querySelector('input').checked = !state;
    card.querySelector('input').onchange = targets;
    for (const button of card.querySelectorAll('button')) {
      button.onclick = () => roomAction(room.id, button.dataset.action);
    }
  }
  const set = (css, text) => card.querySelector(css).textContent = text;
  card.classList.toggle('online', room.online);
  set('b', room.name);
  set('.signal', room.online ? '在线' : '离线');
  const info = room.paused ? '已暂停' : room.items.length > 1 ? room.items.length + ' 项轮播' : '单画面';
  const contest = Array.from($('contest').options).find(o => o.value === room.current.contest);
  const showContest = !['notice','blank'].includes(room.current.mode);
  const match = showContest ? contest?.text || room.current.contest : '';
  set('.program', [scenes[room.current.mode] || '黑屏', info, match].filter(Boolean).join(' · '));
  const receipt = room.ack === room.rev && !room.error ? '已确认' : '等待确认';
  set('.receipt', room.online
    ? receipt + ' ' + room.ack + '/' + room.rev + '　' + room.width + ' × ' + room.height
    : room.last ? '上次连接 ' + formatTime(room.last) : '等待老师打开链接');
  const ready = room.ready ? '已预载 ' + room.ready.slice(0, 6) : '';
  set('.detail', [ready, room.at ? '定时 ' + formatTime(room.at) : ''].filter(Boolean).join('　'));
  set('.error', room.error);
}

function render(next) {
  next.rooms.forEach(renderRoom);
  const previous = state;
  state = next;
  $('status').hidden = true;
  $('online').textContent = state.rooms.filter(r => r.online).length + ' / ' + state.rooms.length + ' 在线';
  const url = new URL(state.url);
  const local = url.hostname.startsWith('127.');
  $('listen').disabled = false;
  $('address').textContent = local ? '仅本机演练' : url.host;
  $('networkHint').textContent = local ? '跨电脑投屏，请先在设置中选择局域网地址。' : '请让老师电脑接入同一局域网。';
  if (JSON.stringify(previous?.media) !== JSON.stringify(state.media)) {
    const chosen = $('media').value;
    $('media').replaceChildren(...state.media.map(m => new Option(
      m.mime.split('/')[1].toUpperCase() + '　' + m.id.slice(0, 6) + '　' + (m.size / 1048576).toFixed(2) + ' MiB', m.id)));
    if (!state.media.length) $('media').add(new Option('素材库为空', ''));
    if (state.media.some(m => m.id === chosen)) $('media').value = chosen;
    preview();
  }
  targets();
}

async function poll() {
  if (polling || busy || !token) return;
  polling = true;
  const baseline = state;
  try {
    const next = await api('rooms');
    if (!busy && baseline === state) render(next);
  } catch (err) {
    if (baseline === state) {
      $('status').hidden = false;
      $('status').textContent = '无法更新教室状态，当前显示上次结果。' + err.message;
    }
  } finally {
    polling = false;
  }
}

async function contests() {
  try {
    const result = await api('status');
    $('source').textContent = !result.live ? '模拟赛' : result.healthy ? '同步正常' : '同步异常';
    const current = $('contest').value || (!$('contest').dataset.loaded && result.selected);
    $('contest').dataset.loaded='1';
    $('contest').replaceChildren(new Option('自动选场', ''), ...result.contests.map(c => new Option(c.label, c.id)));
    if (current) {
      if (![...$('contest').options].some(o => o.value === current)) $('contest').add(new Option('场次不可用', current));
      $('contest').value = current;
    }
  } catch {
    $('source').textContent = '场次读取失败';
  }
}

$('savePlan').onclick = async () => {
  const name = prompt('保存各教室已投放的节目、素材和接入配置。未投放的轮播草稿与定时任务不保存。请输入方案名');
  if (!name?.trim()) return;
  $('savePlan').disabled = true;
  try {
    const saved = await api('save-plan', {name:name.trim(), contest:$('contest').value});
    feedback('已保存「' + saved.name + '」。可在赛务台的比赛方案中恢复。');
  } catch (error) {
    feedback(error.message, true);
  } finally {
    $('savePlan').disabled = false;
  }
};
$('all').onchange = () => {
  for (const card of cards.values()) card.querySelector('input').checked = $('all').checked;
  targets();
};
$('connected').onclick = () => {
  for (const room of state?.rooms || []) cards.get(room.id).querySelector('input').checked = room.online;
  targets();
};
$('enroll').onclick = () => {
  const name = prompt('请输入教室名称，最多 20 个字');
  if (name?.trim()) change('enroll', {name:name.trim()}, '已添加教室');
};
$('listen').onclick = () => {
  const url = new URL(state.url);
  $('host').replaceChildren(...state.hosts.map(host => new Option(
    host.startsWith('127.') ? '仅本机 ' + host : host, host)));
  $('host').value = url.hostname;
  $('port').value = url.hostname.startsWith('127.') ? 18765 : url.port || 80;
  $('network').showModal();
};
$('rebind').onsubmit = event => {
  event.preventDefault();
  change('listen', {host:$('host').value, port:$('port').valueAsNumber}, '连接设置已应用');
};
for (const button of document.querySelectorAll('[data-close]')) button.onclick = () => button.closest('dialog').close();
for (const button of document.querySelectorAll('[data-op]')) button.onclick = () => {
  change('command', {ids:ids(), op:button.dataset.op}, '已提交' + button.textContent + '指令');
};
$('interrupt').onclick = () => {
  $('recipients').textContent = $('targets').title;
  $('notice').showModal();
  $('announcement').focus();
};
$('send').onclick = () => {
  const text = $('announcement').value.trim();
  if (!text) return feedback('请填写公告', true);
  change('command', {ids:ids(), op:'notice', text}, '公告已提交，请查看教室回执');
};

const captions = {welcome:'欢迎语', notice:'公告正文', poster:'叠加文字'};
const draftText = {welcome:'', notice:'', poster:''};

function chooseScene(name) {
  mode = name;
  for (const button of $('scenes').children) button.setAttribute('aria-pressed', button.dataset.mode === mode);
  for (const panel of document.querySelectorAll('[data-for]')) panel.hidden = !panel.dataset.for.split(' ').includes(mode);
  if (captions[mode]) {
    $('textLabel').textContent = captions[mode];
    $('text').value = draftText[mode];
    $('text').placeholder = mode === 'welcome' ? '默认显示“欢迎参加”' : mode === 'notice' ? '输入公告正文' : '可选，留空不显示文字';
  }
  preview();
}

function thumbnail(name) {
  const picture = node('span', '', 'sample ' + name);
  picture.setAttribute('aria-hidden','true');
  if (name === 'board' || name === 'combo') {
    const table = node('span', '', 'scores');
    for (let i = 1; i <= 5; i++) {
      table.append(node('b', i),node('i'));
      for (const result of ['pgppgg', 'pgpgrg', 'gpggrg', 'prgggr', 'rgggrg'][i-1]) table.append(node('i','',result));
    }
    picture.append(table);
  }
  if (name === 'queue' || name === 'combo') {
    const feed = node('span', '', 'feed');
    if (name === 'combo') feed.append(node('b', '02:30:00'));
    for (const [index, status] of ['AC','WA','AC','AC'].entries()) {
      const line = node('span');
      line.append(node('i'),node('b', 'CBFA'[index]),node('b',status, status === 'AC' ? 'p' : 'r'));
      feed.append(line);
    }
    picture.append(feed);
  }
  if (name === 'stats') {
    for (const [index, percent] of [74,52,86,39,63].entries()) {
      const line = node('span', 'ABCDE'[index]);
      const bar = node('i');
      bar.style.width = percent + '%';
      line.append(bar);
      picture.append(line);
    }
  }
  if (name === 'clock') picture.append(node('b', '02:30:00'),node('i'));
  if (name === 'welcome') {
    const logo = node('img');
    logo.src = '/logo.webp';
    logo.alt = '';
    picture.append(logo,node('b','欢迎参加'));
  }
  if (name === 'notice') picture.append(node('b','赛场公告'),node('i'),node('i'));
  if (name === 'poster') picture.append(node('i'),node('b','▶'));
  return picture;
}

for (const [name, title] of Object.entries(scenes)) {
  const button = node('button');
  button.dataset.mode = name;
  button.append(thumbnail(name),node('span',title));
  button.onclick = () => chooseScene(name);
  $('scenes').append(button);
}
$('theme').onchange = () => $('scenes').classList.toggle('light', $('theme').value === 'light');
$('text').oninput = () => {
  draftText[mode] = $('text').value;
  overlay();
};

function overlay() {
  if (mode !== 'poster') return;
  const layer = $('overlay');
  $('caption').textContent = $('text').value.trim();
  $('time').hidden = !$('countdown').checked;
  layer.hidden = !$('media').value || ($('time').hidden && !$('caption').textContent);
  Object.assign(layer.style, {left:$('x').value + '%', top:$('y').value + '%', color:$('color').value,
    fontSize:$('size').value + 'cqw', translate:'none'});
  const bounds = $('preview').getBoundingClientRect();
  const rect = layer.getBoundingClientRect();
  const dx = Math.max(bounds.left - rect.left, Math.min(0, bounds.right - rect.right));
  const dy = Math.max(bounds.top - rect.top, Math.min(0, bounds.bottom - rect.bottom));
  layer.style.translate = dx + 'px ' + dy + 'px';
}
for (const key of ['size','color','countdown','x','y']) $(key).oninput = overlay;
new ResizeObserver(overlay).observe($('preview'));
$('preview').onpointerdown = event => {
  if (!event.isPrimary || event.button !== 0) return;
  $('preview').setPointerCapture(event.pointerId);
  position(event);
};
$('preview').onpointermove = event => {
  if ($('preview').hasPointerCapture(event.pointerId)) position(event);
};
function position(event) {
  const box = $('preview').getBoundingClientRect();
  const percent = value => Math.min(100, Math.max(0, Math.round(value * 100)));
  $('x').value = percent((event.clientX - box.left)/box.width);
  $('y').value = percent((event.clientY - box.top)/box.height);
  overlay();
}

let previewRequest = 0;
async function preview() {
  const key = ++previewRequest;
  const panel = $('picture');
  const media = $('media').value;
  $('discard').disabled = !media;
  $('preload').disabled = !media || !ids().length;
  if (panel.firstElementChild) URL.revokeObjectURL(panel.firstElementChild.src);
  panel.textContent = '选择或上传素材';
  overlay();
  if (mode !== 'poster' || !media) return;
  panel.textContent = '正在加载预览';
  try {
    const blob = await api('preview', {media});
    if (key !== previewRequest) return;
    const frame = node(blob.type.startsWith('video/') ? 'video' : 'img');
    frame.onerror = () => {
      if (key !== previewRequest) return;
      URL.revokeObjectURL(frame.src);
      panel.textContent = '无法解码，请检查素材格式';
    };
    if (frame.tagName === 'VIDEO') frame.autoplay = frame.loop = frame.muted = frame.playsInline = true;
    frame.src = URL.createObjectURL(blob);
    panel.replaceChildren(frame);
  } catch (err) {
    if (key === previewRequest) panel.textContent = err.message;
  }
}

$('media').onchange = preview;
$('upload').onclick = () => $('file').click();
$('file').onchange = async () => {
  const [file] = $('file').files;
  $('file').value = '';
  if (!file) return;
  if (file.size > 64 * 1024 * 1024) return feedback('单个文件最多 64 MiB', true);
  $('upload').disabled = true;
  $('upload').textContent = '上传中';
  const result = await change('upload', file, '已上传素材');
  $('upload').textContent = '上传素材';
  $('upload').disabled = false;
  if (result && $('media').value !== result.media.at(-1).id) {
    $('media').value = result.media.at(-1).id;
    preview();
  }
};
$('discard').onclick = () => {
  const media = $('media').value;
  if (playlist.some(item => item.media === media)) return feedback('轮播草稿仍在使用这份素材', true);
  if (confirm('删除选中的素材？')) change('discard', {media}, '已删除素材');
};
$('preload').onclick = () => change('command', {ids:ids(), op:'preload', media:$('media').value}, '预加载已提交，请查看教室回执');
$('release').onclick = () => change('command', {ids:ids(), op:'preload', media:''}, '已取消预加载');

function item() {
  const value = {mode, contest:$('contest').value, theme:$('theme').value, seconds:20};
  if (captions[mode]) value.text = $('text').value.trim();
  if (mode === 'notice' && !value.text) return feedback('请填写公告正文', true);
  if (mode === 'poster') {
    if (!$('media').value) return feedback('请上传或选择素材', true);
    Object.assign(value, {media:$('media').value, countdown:$('countdown').checked, color:$('color').value});
  }
  for (const input of document.querySelectorAll('[data-for]:not([hidden]) input[type=number]')) {
    if (!input.reportValidity()) return;
    value[input.id] = input.valueAsNumber;
  }
  return value;
}

function duration() {
  if (document.querySelector('#playlist input:invalid')) {
    $('duration').textContent = '每项 2 至 3600 秒';
    return;
  }
  const seconds = playlist.reduce((total, entry) => total + entry.seconds, 0);
  $('duration').textContent = playlist.length ? playlist.length + ' 项，' + seconds + ' 秒' : '';
}

function deck() {
  const list = $('playlist');
  list.replaceChildren();
  $('empty').hidden = !!playlist.length;
  playlist.forEach((entry, index) => {
    const row = node('li','','row');
    const seconds = node('input');
    seconds.type = 'number';
    seconds.required = true;
    seconds.min = 2;
    seconds.max = 3600;
    seconds.value = entry.seconds;
    seconds.setAttribute('aria-label','第 ' + (index+1) + ' 项秒数');
    seconds.oninput = () => {
      entry.seconds = seconds.valueAsNumber;
      duration();
    };
    const label = node('span', (index+1) + '. ' + scenes[entry.mode], 'push');
    const hint = entry.text || entry.media?.slice(0, 6) || entry.contest;
    if (hint) label.append(node('small','　' + hint));
    row.append(label, seconds, node('span','秒'));
    for (const [text, step] of [['上移',-1],['下移',1],['移除',0]]) {
      const button = node('button', text, 'link');
      button.disabled = !playlist[index + step];
      button.onclick = () => {
        playlist.splice(index,1);
        if (step) playlist.splice(index + step,0,entry);
        deck();
      };
      row.append(button);
    }
    list.append(row);
  });
  duration();
  targets();
}

$('add').onclick = () => {
  if (playlist.length >= 12) return feedback('每份轮播单最多 12 项', true);
  const draft = item();
  if (draft) {
    playlist.push(draft);
    deck();
    feedback('已加入轮播单，第 ' + playlist.length + ' 项');
  }
};
$('load').onclick = () => {
  if (playlist.length && !confirm('用教室现有节目覆盖轮播草稿？')) return;
  playlist = selected()[0].items.map(entry => ({...entry}));
  deck();
};
$('schedule').onchange = () => {
  const scheduled = $('schedule').checked;
  $('at').hidden = !scheduled;
  $('cast').textContent = scheduled ? '定时投放' : '立即投放';
  $('play').textContent = scheduled ? '定时轮播' : '投放轮播';
  if (scheduled) {
    const date = new Date(Date.now() + 60000);
    $('at').value = new Date(date - date.getTimezoneOffset()*60000).toISOString().slice(0,19);
  }
  targets();
};

function cast(items) {
  const body = {ids:ids(), items};
  if ($('schedule').checked) {
    if (!$('at').reportValidity()) return;
    body.at = new Date($('at').value).getTime();
    if (!(body.at > Date.now())) return feedback('请选择未来的投放时间', true);
  }
  change('cast', body, body.at ? '已安排 ' + formatTime(body.at) + ' 投放' : '已提交投放，请查看教室回执');
}
$('cast').onclick = () => {
  const draft = item();
  if (draft) cast([draft]);
};
$('play').onclick = () => {
  for (const input of $('playlist').querySelectorAll('input')) if (!input.reportValidity()) return;
  cast(playlist);
};

chooseScene(mode);
deck();
if (token) {
  poll();
  contests();
  setInterval(poll, 2000);
  setInterval(contests, 30000);
} else {
  $('status').hidden = false;
  $('status').textContent = '请用终端中的本机链接打开赛务台，再进入投屏控制台。';
}
