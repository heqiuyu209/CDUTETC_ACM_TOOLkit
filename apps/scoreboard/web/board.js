'use strict';
const $ = selector => document.querySelector(selector);
const url = new URL(location.href);
const params = url.searchParams;
const view = $('#viewport');
const icons = {
  moon:'M20.9 13A9 9 0 0 1 11 3.1 9 9 0 1 0 20.9 13Z',
  sun:'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0',
  reload:'M21 5v6h-6M3 19v-6h6M4 8a9 9 0 0 1 16.5 2M20 16a9 9 0 0 1-16.5-2',
  screen:'M4 4h16q2 0 2 2v10H2V6q0-2 2-2M12 16v4m-4 0h8',
  close:'M6 6l12 12M18 6L6 18',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
  test:'M4 21V4q4-3 8 0t8 0v10q-4 3-8 0t-8 0',
  reg:'M7 3h10v7a5 5 0 0 1-10 0ZM7 5H3q0 7 5 7m9-7h4q0 7-5 7m-4 3v5m-5 1h10',
  pro:'M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2',
  lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3'
};
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  const path = document.createElementNS(svg.namespaceURI,'path');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  path.setAttribute('d',icons[name] || icons.reg);
  svg.append(path);
  return svg;
}
function node(tag, cls='', text='') {
  const e = document.createElement(tag);
  e.className = cls;
  e.textContent = text;
  return e;
}
function param(key, value) {
  if (value) params.set(key,value);
  else params.delete(key);
  history.replaceState(null,'',url);
}
let index, board, current, tab = params.get('tab') || 'all';
let deadline = 0, busy = false, auto = false, offline = false;
let kiosk = params.get('kiosk') === '1', dark = params.get('theme') === 'dark';
let compact = params.get('compact') === '1';
let frame = 0, last = 0, offset = 0, hold = 0, idleTimer, toastTimer;
let events = [];
const memory = 'cdutetc-board.';
function saved(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(memory+key);
    localStorage.setItem(memory+key,value);
  } catch { return null; }
}
auto = (params.get('scroll') ?? saved('scroll'))==='1';
const speed = params.get('speed') || saved('speed');
if (/^[1-9]\d{0,2}$/.test(speed) && Number(speed)<=120) {
  if (!['16','32','60'].includes(speed)) $('#speed').add(new Option(speed+' px/s',speed));
  $('#speed').value=speed;
}
if (kiosk && window.parent!==window) document.body.classList.add('projected');

function wake() {
  clearTimeout(idleTimer);
  document.body.classList.remove('idle');
  if (kiosk) idleTimer=setTimeout(()=>{
    if (kiosk && !$('#detail').open) document.body.classList.add('idle');
  },4200);
}
for (const event of ['pointermove','pointerdown','keydown','focusin']) {
  document.addEventListener(event,wake,{passive:true});
}
function mode() {
  document.documentElement.classList.toggle('dark',dark);
  document.body.classList.toggle('kiosk',kiosk);
  document.body.classList.toggle('compact',compact && !kiosk);
  $('#compact').setAttribute('aria-label',compact?'切回标准布局':'切换紧凑布局');
  $('#compact').title=compact?'切回标准布局':'切换紧凑布局';
  $('#theme').replaceChildren(icon(dark?'sun':'moon'));
  $('#compact').setAttribute('aria-pressed',String(compact));
  $('#compact').textContent=compact?'标准':'紧凑';
  $('#kiosk').replaceChildren(icon(kiosk?'close':'screen'),kiosk?'退出':'大屏');
  $('#scroll').hidden = $('#speed').hidden = !kiosk;
  $('#fullscreen').hidden = !kiosk || !document.fullscreenEnabled;
  $('#scroll').textContent = auto?'暂停滚动':'自动滚动';
  if (kiosk && auto && !frame) frame=requestAnimationFrame(animate);
  wake();
}
$('#theme').onclick = () => { dark=!dark; param('theme',dark?'dark':'light'); mode(); };
$('#compact').onclick = () => { compact=!compact; param('compact',compact?'1':''); mode(); };
$('#kiosk').onclick = () => {
  kiosk=!kiosk;
  param('kiosk',kiosk?'1':'');
  if (kiosk) {
    $('#query').value='';
    view.scrollTo(0,0);
    table();
  } else if (document.fullscreenElement) document.exitFullscreen();
  mode();
};
$('#fullscreen').onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch { announce('浏览器未允许全屏，可用 F11 切换'); }
};
document.addEventListener('fullscreenchange',()=>{
  $('#fullscreen').textContent=document.fullscreenElement?'退出全屏':'全屏';
});
$('#scroll').onclick = () => {
  auto=!auto;
  saved('scroll',auto?'1':'0');
  param('scroll',auto?'1':'0');
  mode();
};
$('#speed').onchange=()=>{
  saved('speed',$('#speed').value);
  param('speed',$('#speed').value);
};
$('#matrix').onclick=()=>{
  const expanded=document.body.classList.toggle('matrix');
  $('#matrix').setAttribute('aria-pressed',String(expanded));
  $('#matrix').textContent=expanded?'概览':'题目表';
  view.scrollLeft=0;
};
function showTeam(id) {
  const dialog=$('#detail');
  const t=board.teams.find(t=>t.id===id);
  if (!t) return dialog.close();
  dialog.dataset.team=id;
  $('#team-title').textContent=t.name;
  const caption=[t.school,'#'+t.number,t.solved+' 题',t.penalty+' 罚时'].filter(Boolean).join(' · ');
  const grid=node('div','grid');
  for (const problem of board.problems) {
    const item=node('div','problem');
    const label=node('b','',problem.label);
    label.title=problem.name;
    const cell=problemCell(t.cells[problem.id]);
    item.append(label,cell.firstChild || node('div','result empty','—'));
    grid.append(item);
  }
  $('#results').replaceChildren(node('p','',caption),grid);
  if (!dialog.open) dialog.showModal();
}
$('#detail').onclick=e=>{if(e.target===$('#detail')) e.target.close();};
function announce(text) {
  const el=$('#broadcast');
  el.textContent=text;
  el.hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>el.hidden=true,5500);
}
$('#news').onclick=()=>{
  $('#feed').hidden=!$('#feed').hidden;
  $('#news').setAttribute('aria-expanded',String(!$('#feed').hidden));
};
function updates(previous, changed) {
  const delta=new Map();
  const enabled=index.activity!==false;
  const notices=[];
  $('#news').hidden=!enabled;
  if (!enabled || changed || !previous) {
    events=[];
    $('#feed').hidden=true;
    $('#news').setAttribute('aria-expanded','false');
    $('#broadcast').hidden=true;
  } else if (board.updated>previous.updated) {
    const old=new Map(previous.teams.map(t=>[t.id,t]));
    for (const t of board.teams) {
      const before=old.get(t.id);
      if (!before) continue;
      const solves=new Set();
      for (const p of board.problems) {
        const cell=t.cells[p.id];
        if (!cell?.solved || before.cells[p.id]?.solved) continue;
        solves.add(p.id);
        notices.push({fb:cell.fb,text:t.name+'  '+(cell.fb?'首杀':'通过')+' '+p.label});
      }
      const a=before.ranks[tab]?.rank,b=t.ranks[tab]?.rank;
      if (solves.size || (a && b && a!==b)) delta.set(t.id,{solves,move:a && b ? a-b : 0});
    }
    if (notices.length) {
      notices.sort((a,b)=>Number(b.fb)-Number(a.fb));
      const stamp=clock(board.updated*1000,false,true);
      events=notices.map(item=>stamp+'  '+item.text).concat(events).slice(0,12);
      announce(notices[0].text+(notices.length>1?'  ·  共 '+notices.length+' 次过题':''));
    }
  }
  $('#feed').replaceChildren(...(events.length?events:['等候下一次公开过题，动态按全场统计']).map(s=>node('div','',s)));
  return delta;
}

$('#reload').append(icon('reload'));
$('#reload').onclick = () => refresh();
$('.search').prepend(icon('search'));
$('#query').oninput = () => { view.scrollTop = 0; table(); };

const pad = n => String(n).padStart(2,'0');
const hms = sec => [Math.floor(sec/3600),Math.floor(sec/60)%60,Math.floor(sec)%60].map(pad).join(':');
function clock(ms, day=false, seconds=false) {
  return new Date(ms).toLocaleString('zh-CN',{
    timeZone:index.timezone,hourCycle:'h23', month:day?'2-digit':undefined,day:day?'2-digit':undefined,
    hour:'2-digit',minute:'2-digit',second:seconds?'2-digit':undefined
  });
}
function status(c) {
  const start = Date.parse(c.start);
  const now = index.mock ? c.updated*1000 : Date.now();
  if (c.frozen) return ['frozen','封榜中'];
  if (c.ended || now >= start+c.duration*1000) return ['ended','已结束'];
  return now >= start ? ['live','进行中'] : ['future','未开赛'];
}
function renderBrand() {
  const b = index.brand;
  $('#school').hidden = !b.school_logo;
  $('#acm').hidden = !b.acm_logo;
  $('#title').textContent = b.title;
  $('#subtitle').textContent = b.subtitle;
  document.title = [board.label,b.title].filter(Boolean).join(' · ');
  $('#demo').hidden = !index.mock;
  $('#copyright').textContent = b.footer;
  $('#links').replaceChildren();
  for (const link of b.links) {
    try {
      const address = new URL(link.url);
      if (!['http:','https:'].includes(address.protocol) || address.username || address.password) continue;
      const a = node('a','',link.label);
      a.href = address.href;
      a.rel = 'noopener noreferrer';
      a.target = '_blank';
      $('#links').append(a);
    } catch { continue; }
  }
}
function contestCards() {
  const projected = document.body.classList.contains('projected');
  const single = (projected || index.contests.length === 1) && !!board;
  $('#contests').hidden = single;
  $('#single').hidden = !single;
  const root = single ? $('#single') : $('#contests');
  root.replaceChildren();
  for (const c of index.contests) {
    if (projected && c.id!==current) continue;
    const item = node(single?'div':'button','contest');
    item.setAttribute('aria-pressed',String(c.id===current));
    const [state,label] = status(c);
    const start = Date.parse(c.start);
    const time = Number.isFinite(start) ? clock(start,true)+' – '+clock(start+c.duration*1000) : '时间待定';
    const info = node('div','info');
    info.append(node('strong','',c.label),node('div','meta',time+'  ·  '+c.count+' 队'));
    item.append(icon(c.kind),info,node('span','state '+state,c.stale?'同步延迟':label));
    if (!single) item.onclick = () => refresh(c.id);
    root.append(item);
  }
  const active = root.querySelector('[aria-pressed=true]');
  if (!single && active) root.scrollLeft = active.offsetLeft - root.offsetLeft - (root.clientWidth-active.offsetWidth)/2;
}
function timebar() {
  const d = board.duration;
  const start = Date.parse(board.start);
  const now = index.mock ? board.updated*1000 : Date.now();
  const elapsed = board.ended ? d : Math.max(0,Math.min(d,(now-start)/1000)) || 0;
  $('#elapsed').replaceChildren(icon('clock'),hms(elapsed));
  $('#duration').textContent = hms(d);
  $('#fill').style.width = (d?elapsed/d*100:0)+'%';
  const freeze = $('#freeze');
  freeze.hidden = !board.freeze_duration || !d;
  freeze.style.width = Math.min(100,board.freeze_duration/d*100)+'%';
  freeze.title = '计划封榜区间 · 最后 '+Math.round(board.freeze_duration/60)+' 分钟';
  freeze.replaceChildren(icon('lock'));
}
function tabs() {
  if (!board.tabs.some(t=>t.key===tab)) tab = 'all';
  $('#tabs').replaceChildren();
  for (const t of board.tabs) {
    const btn = node('button','',t.label);
    btn.append(node('span','',t.count));
    btn.setAttribute('aria-pressed',String(tab===t.key));
    btn.onclick = () => {
      tab = t.key;
      param('tab',tab);
      view.scrollTop = 0;
      tabs();
      table();
    };
    $('#tabs').append(btn);
  }
}


function color(value) {
  return /^#(?:[a-f\d]{3}|[a-f\d]{4}|[a-f\d]{6}|[a-f\d]{8})$/i.test(value) ||
    (/^[a-z]{3,22}$/i.test(value) && CSS.supports('color',value) &&
      !/^(inherit|initial|unset|revert|transparent|currentcolor)$/i.test(value)) ? value : '#8896aa';
}
function problemCell(p) {
  const td = node('td');
  if (!p || !(p.solved || p.pending || p.judged)) return td;
  const style = p.solved ? (p.fb?'fb':'ac') : (p.pending?'wait':'wa');
  const wrong = Math.max(0,p.judged-Number(p.solved));
  const box = node('div','result '+style);
  if (p.solved) {
    const score = node('b','',wrong?'+'+wrong:'+');
    if (p.fb) score.prepend(icon('test'));
    box.append(score,node('small','',p.time ?? ''));
    box.title = (p.fb?'首杀':'通过')+' · '+p.time+' 分钟 · '+wrong+' 次未通过';
  } else if (p.pending) {
    box.append(node('b','','?'+p.pending));
    if (wrong) box.append(node('small','','−'+wrong));
    box.title = p.pending+' 次待判，'+wrong+' 次未通过';
  } else {
    box.append(node('b','','−'+wrong));
    box.title = wrong+' 次未通过';
  }
  td.append(box);
  return td;
}
function table(delta = new Map()) {
  if (!board) return;
  const lines = board.tabs.find(t=>t.key===tab).lines;
  const lineNames = {gold:'金',silver:'银',bronze:'铜'};
  $('#lines').replaceChildren();
  let floor = 0;
  for (const [metal,limit] of Object.entries(lines)) {
    if (limit>floor) {
      const chip = node('span',metal,lineNames[metal]+' ≤ '+limit);
      chip.title = lineNames[metal]+'牌截止第 '+limit+' 名，零解不授牌';
      $('#lines').append(chip);
    }
    floor = limit;
  }
  const q = $('#query').value.trim().toLowerCase();
  const teams = board.teams.filter(t => Object.hasOwn(t.ranks,tab) &&
    [t.name,t.school,t.number,t.id].some(s=>String(s).toLowerCase().includes(q)));
  const head = node('tr'), foot = node('tr'), body = document.createDocumentFragment();
  for (const label of ['排名','队伍','过题','罚时']) head.append(node('th','',label));
  const sum = key => teams.reduce((n,t)=>n+t[key],0);
  foot.append(node('td','','Σ'),node('td','','合计 · '+teams.length+' 队'),
    node('td','',sum('solved')),node('td','',sum('penalty')));
  for (const p of board.problems) {
    const th = node('th');
    const balloon = node('i','balloon');
    balloon.style.backgroundColor = color(p.color);
    th.title = p.label+' · '+p.name+'（通过 / 尝试）';
    let solved=0, attempts=0, pending=0;
    for (const t of teams) {
      const r = t.cells[p.id];
      if (!r) continue;
      solved += Number(r.solved);
      attempts += r.judged+r.pending;
      pending += r.pending;
    }
    const caption = node('div','caption',p.label);
    caption.prepend(balloon);
    const stat = solved+' / '+attempts;
    th.append(caption,node('small','',stat));
    head.append(th);
    const total = node('td','',stat);
    if (pending) total.append(node('small','pending','(+'+pending+'?)'));
    foot.append(total);
  }
  let lastOfficial;
  for (const t of teams) {
    const tr = node('tr');
    const {rank,medal} = t.ranks[tab];
    if (!t.star) {
      if (!q && lastOfficial?.medal && lastOfficial.medal!==medal) {
        lastOfficial.tr.classList.add('cut',lastOfficial.medal);
      }
      lastOfficial = {tr,medal};
    }
    const place = node('td');
    const badge = node('span',t.star?'star':medal?'medal '+medal:'',t.star?'*':rank);
    if (medal) badge.title = {gold:'金牌',silver:'银牌',bronze:'铜牌'}[medal];
    place.append(badge);
    const change = delta.get(t.id);
    if (change?.move) {
      const arrow = node('small',change.move>0?'up':'down',
        (change.move>0?'↑':'↓')+Math.abs(change.move));
      place.append(arrow);
    }
    const team = node('td');
    const name = node('button','name',t.name);
    name.onclick = () => showTeam(t.id);
    name.title = t.name;
    const details = node('small','',[t.school,'#'+t.number].filter(Boolean).join(' · '));
    details.title = details.textContent;
    if (index.show_group_rank && t.solved && !t.star) {
      for (const group of board.tabs.filter(v=>t.groups.includes(v.key))) {
        details.append(node('span','subrank',' '+group.label+' #'+t.ranks[group.key].rank));
      }
    }
    team.append(name,details);
    tr.append(place,team,node('td','solved',t.solved),node('td','penalty',t.penalty));
    for (const p of board.problems) {
      const cell = problemCell(t.cells[p.id]);
      if (change?.solves.has(p.id)) cell.firstChild.classList.add('new');
      tr.append(cell);
    }
    body.append(tr);
  }
  $('thead').replaceChildren(head);
  $('tbody').replaceChildren(body);
  $('tfoot').replaceChildren(foot);
  $('#message').textContent = [
    !teams.length ? (q?'没有匹配的队伍，试试其他关键词。':'暂无公开队伍') : '',
    !board.problems.length?'暂未公开题目，开赛后约 '+index.interval+' 秒自动同步显示':''
  ].filter(Boolean).join(' · ');
}

async function json(path) {
  const r = await fetch('../data/'+path+'.json',{cache:'no-store',credentials:'omit',
    redirect:'error',signal:AbortSignal.timeout(10000)});
  if (!r.ok) throw Error('HTTP '+r.status);
  return r.json();
}
async function refresh(requested) {
  if (busy) return;
  busy = true;
  $('#reload').disabled = true;
  try {
    const next = await json('index');
    const id = requested || params.get('contest') || current;
    const meta = next.contests.find(c=>c.id===id) ||
      (!params.has('contest') && next.contests.find(c=>c.frozen ||
        (!c.ended && Date.parse(c.start)<=(next.mock?c.updated*1000:Date.now())))) ||
      (!params.has('contest') && next.contests.find(c=>!c.ended)) ||
      (!params.has('contest') && next.contests[0]);
    if (!next.contests.length || (current && !next.contests.some(c=>c.id===current))) {
      $('#detail').close();
      $('#panel').hidden = $('#timer').hidden = true;
      $('#contests').replaceChildren();
      $('#broadcast').hidden = $('#bulletin').hidden = true;
      for (const part of ['thead','tbody','tfoot','#feed','#results','#team-title','#single']) $(part).replaceChildren();
      $('#sync').textContent = '';
      current = board = null;
      if (!next.contests.length) {
        $('#notice').textContent = '当前没有公开比赛';
        $('#notice').hidden = false;
        offline = false;
        index = next;
        return;
      }
    }
    if (!meta && params.has('contest')) {
      if (requested) throw Error('所选比赛已下线');
      index = next;
      offline = false;
      board = current = null;
      $('#panel').hidden = $('#timer').hidden = true;
      contestCards();
      return;
    }
    if (!meta || !/^[\w-]+$/.test(meta.slug)) throw Error('未找到比赛');
    const data = await json('contests/'+meta.slug);
    if (data.id!==meta.id || !data.tabs?.length || !Array.isArray(data.teams) ||
        !Array.isArray(data.problems)) throw Error('无效快照');
    new Intl.DateTimeFormat('zh-CN',{timeZone:next.timezone});
    const changed = current && current!==meta.id;
    if (changed) {
      $('#detail').close();
      $('#query').value = '';
      view.scrollTo(0,0);
      tab='all';
      param('tab',null);
    }
    if (requested) param('contest',requested);
    if (!current) $('#query').value='';
    if (board && !changed && board.updated === data.updated &&
        JSON.stringify(index)===JSON.stringify(next)) {
      offline = false;
      contestCards();
      return;
    }
    const previous = board;
    index = next;
    board = data;
    current = meta.id;
    $('#openQueue').hidden = !data.queue || data.queue.mode==='disabled';
    $('#openQueue').onclick = () => window.open('screen.html?'+new URLSearchParams({
      mode:'queue', contest:current, theme:dark?'dark':'light'
    }), '_blank','noopener');
    $('#bulletin').textContent = index.announcement || '';
    $('#bulletin').hidden = !index.announcement;
    renderBrand();
    contestCards();
    tabs();
    table(updates(previous,changed));
    if ($('#detail').open) showTeam($('#detail').dataset.team);
    offline = false;
    $('#timer').hidden = $('#panel').hidden = false;
  } catch (err) {
    offline = true;
    console.warn('榜单刷新失败',err);
  } finally {
    busy = false;
    $('#reload').disabled = false;
    deadline = Date.now() + (index?.interval || 15)*1000;
    tick();
  }
}
function tick() {
  const left = Math.max(0,Math.ceil((deadline-Date.now())/1000));
  if (!left && !busy) refresh();
  let alert = offline ? (board?'刷新失败，保留上次榜单，稍后重试。':'无法读取榜单，请检查数据目录和比赛编号。正在重试。') : '';
  if (!board && index && !offline) {
    alert=index.contests.length?'指定比赛未公开，请选择其他场次或等待同步。':'当前没有公开比赛';
  }
  if (board) {
    timebar();
    const meta = index.contests.find(c=>c.id===current);
    if (!index.mock && (meta.stale || Date.now()/1000-board.updated > Math.max(60,index.interval*3))) {
      alert = '数据同步延迟，当前显示上次成功同步的榜单。';
    }
    $('#sync').textContent = '同步 '+clock(board.updated*1000,false,true)+' · '+(busy?'刷新中':left+'s');
  }
  $('#notice').hidden = !alert;
  $('#notice').textContent = alert;
}

function animate(now) {
  if (kiosk && auto && !$('#detail').open && now >= hold && view.scrollHeight>view.clientHeight) {
    offset += Math.min(100,now-last)*Number($('#speed').value)/1000;
    if (offset>=1) {
      view.scrollTop += Math.floor(offset);
      offset %= 1;
    }
    if (view.scrollTop+view.clientHeight>=view.scrollHeight-1) {
      hold = now+4000;
      setTimeout(()=>{ if (auto && kiosk) view.scrollTop=0; },2000);
    }
  }
  last = now;
  frame = kiosk && auto ? requestAnimationFrame(animate) : 0;
}
mode();
setInterval(tick,1000);
refresh();
