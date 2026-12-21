'use strict';
const $ = selector => document.querySelector(selector);
const stage = $('#stage');
const params = new URLSearchParams(location.search);
const screenId = params.get('screen');
const room = params.get('room');
const views = {board: standings, queue, stats, clock, welcome, notice};
const defaults = ['board', 'queue', 'stats', 'clock'];
const hms = sec => [Math.floor(sec/3600), Math.floor(sec/60)%60, Math.floor(sec)%60]
  .map(n=>String(n).padStart(2,'0')).join(':');
let current, started, nextSwitch, dark = params.get('theme') !== 'light';
let serverOffset = 0;

function node(tag, text='', cls='') {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}
function message(text) {
  stage.replaceChildren(node('p',text,'empty'));
}
function heading(title, hint='', host=stage) {
  const top = node('div','','heading');
  top.append(node('h1',title),node('span',hint));
  host.replaceChildren(top);
}
function standings({board,speed=32}) {
  const frame = node('iframe');
  frame.title = '比赛榜单';
  frame.src = 'index.html?' + new URLSearchParams({
    contest:board.id, kiosk:'1', scroll:speed?'1':'0', speed, theme:dark?'dark':'light'
  });
  if (room) frame.inert = true;
  stage.replaceChildren(frame);
}
function problemLabel(p) {
  const label = node('b',p.label,'problem');
  const balloon = node('i');
  if (/^#([a-f0-9]{3}|[a-f0-9]{6})$/i.test(p.color)) balloon.style.backgroundColor = p.color;
  label.prepend(balloon);
  return label;
}
function recentSolves(board) {
  const items = [];
  for (const t of board.teams) {
    for (const p of board.problems) {
      const c = t.cells[p.id];
      if (c?.solved && Number.isFinite(c.time)) {
        items.push({team_id:t.id,problem_id:p.id,seconds:c.time*60,status:c.fb?'首杀':'AC'});
      }
    }
  }
  return items.sort((a,b)=>b.seconds-a.seconds);
}
function queue({board}, host=stage) {
  const feed = board.queue;
  const fallback = !['live','mock'].includes(feed?.mode);
  const items = fallback ? recentSolves(board) : feed.items;
  heading(fallback?'最近过题':'提交队列',fallback?'仅显示已通过的题目':'按提交时间倒序',host);
  const teams = new Map(board.teams.map(t=>[t.id,t]));
  const problems = new Map(board.problems.map(p=>[p.id,p]));
  const table = node('table');
  const head = table.createTHead().insertRow();
  for (const title of [fallback?'用时（分）':'比赛用时','队伍','题目','结果']) head.append(node('th',title));
  const body = table.createTBody();
  for (const item of items) {
    const team = teams.get(item.team_id), p = problems.get(item.problem_id);
    if (!team || !p) continue;
    const row = body.insertRow();
    row.insertCell().textContent = fallback ? item.seconds/60 : hms(item.seconds);
    row.insertCell().textContent = (team.star && !/^[★☆*]/.test(team.name)?'★ ':'') + team.name;
    row.insertCell().append(problemLabel(p));
    const status = item.status;
    const pending = status==='PENDING' || status==='FROZEN';
    const verdict = pending ? (status==='FROZEN'?'封榜':'待判') : status;
    const cls = pending ? 'wait' : ['AC','首杀'].includes(status) ? 'ac' : 'wa';
    row.insertCell().append(node('b',verdict,cls));
    if (body.rows.length===(host===stage?12:9)) break;
  }
  host.append(body.rows.length ? table : node('p',fallback?'暂无公开过题记录':'暂无公开提交','empty'));
}
function stats({board}) {
  const list = node('div','','list');
  let total = 0, passed = 0;
  for (const p of board.problems) {
    let solved = 0, attempts = 0, pending = 0;
    for (const t of board.teams) {
      const c = t.cells[p.id];
      if (!c) continue;
      solved += Number(c.solved);
      attempts += c.judged+c.pending;
      pending += c.pending;
    }
    total += attempts;
    passed += solved;
    const line = node('div','','line');
    const bar = node('progress');
    bar.max = board.teams.length || 1;
    bar.value = solved;
    bar.setAttribute('aria-label',p.label+' 通过队数');
    line.append(problemLabel(p),bar,node('strong',solved+' / '+attempts),node('span','待判 '+pending));
    list.append(line);
  }
  heading('题目统计',board.teams.length+' 队　通过 / 尝试　'+passed+' / '+total);
  stage.append(board.problems.length ? list : node('p','暂未公开题目','empty'));
}
function clock(data, host=stage) {
  const box = node('div','','center dial');
  const bar = node('progress');
  bar.setAttribute('aria-label','比赛进度');
  box.append(node('h1'),node('strong'),bar,node('p'));
  host.replaceChildren(box);
}
function welcome({index,board,text}) {
  const box = node('div','','center');
  box.append(node('p',text || '欢迎参加'),node('h1',index.brand.title || board.label),
    node('strong',board.label),node('p',index.brand.subtitle));
  stage.replaceChildren(box);
}
function notice({announcement}) {
  const box = node('div','','center');
  box.append(node('h1','赛场公告'),node('p',announcement || '暂无公告'));
  stage.replaceChildren(box);
}
function render() {
  const {playlist,seconds} = current;
  const turn = Math.max(0,Math.floor((Date.now()-started)/(seconds*1000)));
  const page = turn % playlist.length;
  const mode = playlist[page];
  nextSwitch = started + (turn+1)*seconds*1000;
  $('#position').textContent = playlist.length>1 ? '轮播 '+(page+1)+' / '+playlist.length : '';
  $('header').hidden = mode==='board';
  stage.className = mode;
  views[mode](current);
}
function tick() {
  if (!current) return;
  if (current.playlist?.length>1 && Date.now()>=nextSwitch) render();
  const {index, board} = current;
  const start = Date.parse(board.start)/1000;
  const now = index.mock ? board.updated : (Date.now()+serverOffset)/1000;
  const remaining = start+board.duration-now;
  const ended = board.ended || remaining<=0;
  const future = now<start && !ended;
  const phase = ended?'已结束':future?'未开赛':Number.isFinite(start)?'进行中':'时间待定';
  $('#phase').textContent = board.frozen ? (ended?'已结束 · 封榜中':'封榜中') : phase;
  const dial = stage.querySelector('.dial');
  if (!dial) return;
  const valid = Number.isFinite(start);
  dial.querySelector('h1').textContent = !valid?'时间待定':ended?'比赛结束':future?'距离开赛':'比赛剩余时间';
  dial.querySelector('strong').textContent = valid ? hms(ended?0:Math.ceil(future?start-now:remaining)) : '';
  const bar = dial.querySelector('progress');
  bar.max = board.duration || 1;
  bar.value = ended ? board.duration : Math.max(0,now-start) || 0;
  dial.querySelector('p').textContent = '比赛时长　'+hms(board.duration);
}
function clearScreen(reason) {
  current = null;
  stage.className = '';
  $('header').hidden = false;
  $('#title').textContent = '赛场大屏';
  document.title = '赛场大屏';
  for (const id of ['subtitle','contest','phase','position']) $('#'+id).textContent = '';
  $('#school').hidden = $('#acm').hidden = true;
  $('#leave').href = 'index.html';
  $('#sync').textContent = '正在等待同步';
  message(reason);
}
async function json(path) {
  const response = await fetch('../data/'+path+'.json',{
    credentials:'omit',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(7000)
  });
  if (!response.ok) throw Error('读取失败');
  return response.json();
}
function updateHeader({index,board}) {
  const brand = index.brand;
  $('#title').textContent = brand.title;
  $('#subtitle').textContent = brand.subtitle;
  $('#school').hidden = !brand.school_logo;
  $('#acm').hidden = !brand.acm_logo;
  $('#contest').textContent = board.label;
  $('#leave').href = 'index.html?' + new URLSearchParams({contest:board.id,theme:dark?'dark':'light'});
  document.title = board.label+' · 赛场大屏';
}
async function refresh() {
  try {
    const [index,remote] = await Promise.all([json('index'),screenId ? json('screens') : null]);
    if (screenId && !Object.hasOwn(remote.screens,screenId)) return clearScreen('等待分配屏幕');
    const command = screenId ? remote.screens[screenId] : Object.fromEntries(params);
    const mode = command.mode || 'queue';
    const rotation = screenId ? command.rotation : command.rotation?.split(',');
    const playlist = mode==='rotate' ? rotation || defaults : [mode];
    if (!Array.isArray(playlist) || !playlist.length || playlist.some(m=>typeof m!=='string' || !Object.hasOwn(views,m))) {
      return clearScreen('无法识别显示模式，请检查大屏配置');
    }
    const seconds = Math.min(3600,Math.max(1,Number(command.seconds)||15));
    const meta = command.contest ? index.contests.find(c=>c.id===command.contest) : index.contests[0];
    if (!meta || !/^[\w-]+$/.test(meta.slug)) return clearScreen('当前场次未公开');
    if (current && current.board.id!==meta.id) clearScreen('正在切换比赛…');
    const board = await json('contests/'+meta.slug);
    if (board.id!==meta.id || !Array.isArray(board.teams) || !Array.isArray(board.problems)) {
      return clearScreen('比赛数据异常，正在重试');
    }
    const announcement = (screenId && command.announcement) || index.announcement || '';
    const stamp = new Date(board.updated*1000).toLocaleTimeString('zh-CN',{timeZone:index.timezone,hourCycle:'h23'});
    const late = meta.stale || (!index.mock && Date.now()/1000-board.updated > Math.max(60,index.interval*3));
    $('#sync').textContent = [index.mock?'演示':'',late?'同步延迟':'','同步 '+stamp].filter(Boolean).join(' · ');
    const key = JSON.stringify([board.id,playlist,seconds]);
    const changed = current?.key!==key;
    current = {index,board,playlist,seconds,announcement,key};
    if (changed) started = Date.now();
    updateHeader(current);
    if (changed || stage.className!=='board') render();
    tick();
  } catch {
    clearScreen('暂时无法同步大屏，正在重试');
  } finally {
    setTimeout(refresh,4000);
  }
}
function setTheme() {
  document.documentElement.classList.toggle('dark',dark);
  $('#theme').textContent = dark?'浅色':'深色';
}
$('#theme').onclick = ()=>{
  dark = !dark;
  setTheme();
  const url = new URL(location.href);
  url.searchParams.set('theme',dark?'dark':'light');
  history.replaceState(null,'',url);
  if (current && stage.className==='board') render();
};
$('#fullscreen').hidden = !document.fullscreenEnabled;
$('#fullscreen').onclick = async ()=>{
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch { $('#sync').textContent = '未能全屏，请尝试 F11'; }
};
document.addEventListener('fullscreenchange',()=>{
  $('#fullscreen').textContent = document.fullscreenElement?'退出全屏':'全屏';
});

function combo(data) {
  const {board, split} = data;
  const rankings = node('section','','rankings');
  const side = node('aside');
  const feed = node('section','','recent');
  clock(data,side);
  queue(data,feed);
  side.append(feed);
  const table = node('table','','scores');
  table.setAttribute('aria-label','比赛总榜');
  const head = table.createTHead().insertRow();
  for (const title of ['排名','队伍','过题','罚时']) head.append(node('th',title));
  const body = table.createTBody();
  const columns = board.problems;
  const width = innerWidth * (innerWidth<=760 ? 1 : split/100);
  const unit = parseFloat(getComputedStyle(stage).fontSize);
  const showCells = width/unit >= 22 + 2*columns.length;
  if (showCells) {
    for (const p of columns) head.append(node('th',p.label,'task'));
  }
  for (const team of board.teams) {
    const row = body.insertRow();
    const {rank,medal} = team.ranks.all;
    row.insertCell().append(node('b',team.star?'*':rank,team.star?'star':medal || ''));
    row.insertCell().textContent = team.name;
    row.insertCell().textContent = team.solved;
    row.insertCell().textContent = team.penalty;
    if (!showCells) continue;
    for (const p of columns) {
      const cell = team.cells[p.id];
      const td = row.insertCell();
      if (cell?.solved) td.append(node('b',cell.fb?'★':'+',cell.fb?'first':'pass'));
      else if (cell?.pending) td.append(node('b','?','wait'));
      else if (cell?.judged) td.append(node('b','−','wa'));
    }
  }
  rankings.append(table);
  if (!board.teams.length) rankings.append(node('p','暂无公开队伍','empty'));
  const previous = stage.querySelector('.rankings')?.scrollTop || 0;
  stage.style.setProperty('--split',split+'%');
  stage.replaceChildren(rankings,side);
  rankings.scrollTop = previous;
}

function scrollRankings(speed, signal) {
  let last = performance.now()+1500, y = 0;
  function scroll(time) {
    if (signal.aborted) return;
    const list = stage.querySelector('.rankings');
    if (list && time>=last) {
      const end = list.scrollHeight - list.clientHeight;
      if (y>=end) {
        y = 0;
        last = time+1500;
      } else {
        y = Math.min(end,y + speed*Math.min(time-last,100)/1000);
        last = y===end ? time+1800 : time;
      }
      list.scrollTop = y;
    }
    requestAnimationFrame(scroll);
  }
  if (speed) requestAnimationFrame(scroll);
}

function loadMedia(id, token, signal) {
  return fetch('/media/'+encodeURIComponent(id),{
    headers:{'X-Room':token},credentials:'omit',redirect:'error',cache:'no-store',
    signal:AbortSignal.any([signal,AbortSignal.timeout(60000)])
  }).then(response=>{
    if (!response.ok) throw Error('素材下载失败');
    return response.blob();
  });
}

async function poster(item, blob, signal) {
  const url = URL.createObjectURL(blob);
  const video = blob.type.startsWith('video/');
  const media = node(video?'video':'img');
  media.src = url;
  if (video) media.loop = media.muted = media.playsInline = true;
  try {
    await (video ? media.play() : media.decode());
    signal.throwIfAborted();
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  }
  signal.addEventListener('abort',()=>URL.revokeObjectURL(url),{once:true});
  const overlay = node('div','','overlay');
  if (item.countdown) clock(item,overlay);
  if (item.text) overlay.prepend(node('div',item.text));
  Object.assign(overlay.style,{
    left:item.x+'%',top:item.y+'%',color:item.color,fontSize:item.size+'vw'
  });
  stage.replaceChildren(media,overlay);
  requestAnimationFrame(()=>{
    if (signal.aborted) return;
    const bounds = overlay.getBoundingClientRect();
    const dx = Math.max(-bounds.left,Math.min(0,innerWidth-bounds.right));
    const dy = Math.max(-bounds.top,Math.min(0,innerHeight-bounds.bottom));
    overlay.style.translate = dx+'px '+dy+'px';
  });
}

async function projectionData(item) {
  const index = await json('index');
  const now = (Date.now()+serverOffset)/1000;
  const meta = item.contest ? index.contests.find(c=>c.id===item.contest) :
    index.contests.find(c=>!c.ended && Date.parse(c.start)<=now*1000) ||
    index.contests.find(c=>!c.ended) || index.contests[0];
  if (!meta) return null;
  if (!/^[\w-]+$/.test(meta.slug)) throw Error('比赛标识异常');
  const board = await json('contests/'+meta.slug);
  if (board.id!==meta.id || !Array.isArray(board.teams) || !Array.isArray(board.problems)) {
    throw Error('比赛数据异常');
  }
  const stale = meta.stale || (!index.mock && now-board.updated>Math.max(60,index.interval*3));
  return {...item,index,board,stale};
}

function receive(id) {
  const key = 'room:'+id;
  const token = location.hash.slice(1) || sessionStorage.getItem(key);
  if (location.hash) {
    history.replaceState(null,'',location.pathname+location.search);
    sessionStorage.setItem(key,token);
  }
  document.body.classList.add('receiver');
  $('footer').hidden = $('header').hidden = true;
  message('正在连接控制台…');
  if (!token) return message('请用控制台提供的教室链接打开');
  const credentials = {headers:{'X-Room':token,'Content-Type':'application/json'},
    credentials:'omit',cache:'no-store',redirect:'error'};
  const status = {id,ack:0,refresh:Number(sessionStorage.getItem(key+':refresh'))||0,ready:'',error:''};
  const assets = new Map();
  let active, preload = '', offline = false, assetError = '';

  function feedback() {
    const text = offline ? '控制台连接中断，正在重连' : status.error;
    $('#signal').textContent = text;
    $('#signal').hidden = !text || stage.className==='blank';
  }
  function cacheMedia(media) {
    if (!assets.has(media)) {
      const controller = new AbortController();
      const blob = loadMedia(media,token,controller.signal).catch(error=>{
        if (!controller.signal.aborted) assets.delete(media);
        throw error;
      });
      assets.set(media,{blob,controller});
    }
    return assets.get(media).blob;
  }
  function keepMedia(item, next) {
    for (const [media,entry] of assets) {
      if (media===next || (item.mode==='poster' && media===item.media)) continue;
      entry.controller.abort();
      assets.delete(media);
    }
    if (next!==preload) {
      preload = next;
      assetError = status.ready = '';
    }
    if (next && next!==status.ready) {
      cacheMedia(next).then(()=>{
        if (next===preload) {
          status.ready = next;
          assetError = '';
        }
      },()=>{
        if (next===preload) assetError = '素材预加载失败';
      });
    }
  }

  async function apply(program) {
    const {rev,item,controller} = program;
    const {signal} = controller;
    const {mode} = item;
    program.busy = true;
    try {
      const needsData = !['blank','notice'].includes(mode) && (mode!=='poster' || item.countdown);
      const data = needsData ? await projectionData(item) : null;
      signal.throwIfAborted();
      if (needsData && !data) {
        clearScreen('当前场次未公开');
        if (mode==='poster') program.rendered = false;
        status.ack = 0;
        status.error = '等待公开场次';
        program.next = Date.now()+3800;
        return;
      }
      const first = !program.rendered;
      if (mode==='poster' && first) {
        const blob = await cacheMedia(item.media);
        signal.throwIfAborted();
        await poster(item,blob,signal);
        signal.throwIfAborted();
      }
      current = data;
      dark = item.theme!=='light';
      setTheme();
      stage.className = mode;
      $('header').hidden = !data || mode==='board' || mode==='poster';
      if (data) updateHeader(data);
      if (mode==='blank') stage.replaceChildren();
      else if (mode==='notice') notice({announcement:item.text});
      else if (mode==='combo') {
        combo(data);
        if (first) scrollRankings(item.speed,signal);
      } else if (mode!=='poster') views[mode](data);
      tick();
      if (mode==='board') {
        program.frame = stage.querySelector('iframe');
        program.next = Date.now()+12000;
        return;
      }
      program.rendered = true;
      status.ack = rev;
      status.error = data?.stale ? '榜单同步延迟' : '';
      program.next = data ? Date.now()+3800 : Infinity;
    } catch {
      if (signal.aborted) return;
      status.error = mode==='poster'?'无法显示海报，请检查素材和场次':'无法读取比赛，正在重试';
    } finally {
      program.busy = false;
      feedback();
    }
  }

  async function poll() {
    try {
      const response = await fetch('/room',{...credentials,method:'POST',
        body:JSON.stringify({...status,width:innerWidth,height:innerHeight,error:status.error || assetError}),
        signal:AbortSignal.timeout(5000)});
      if (response.status===403) {
        active?.controller.abort();
        keepMedia({},'');
        sessionStorage.removeItem(key);
        sessionStorage.removeItem(key+':refresh');
        current = null;
        stage.className = '';
        $('header').hidden = $('#signal').hidden = true;
        message('教室链接已失效，请从控制台重新获取');
        return;
      }
      if (!response.ok) throw Error();
      const {current:item,rev,refresh,preload:next,now} = await response.json();
      serverOffset = now-Date.now();
      offline = false;
      if (refresh!==status.refresh) {
        sessionStorage.setItem(key+':refresh',refresh);
        location.reload();
        return;
      }
      if (active?.rev!==rev) {
        active?.controller.abort();
        active = {rev,item,controller:new AbortController(),next:0};
        status.error = '';
      }
      keepMedia(item,next);
      if (active.frame) {
        const panel = active.frame.contentDocument?.querySelector('#panel');
        if (panel && !panel.hidden) {
          status.ack = rev;
          status.error = '';
        } else {
          status.ack = 0;
          status.error = '等待榜单加载';
          if (!panel && !active.busy && Date.now()>=active.next) apply(active);
        }
      } else if (!active.busy && Date.now()>=active.next) apply(active);
    } catch {
      offline = true;
    }
    feedback();
    setTimeout(poll,2000);
  }
  poll();
}

setTheme();
setInterval(tick,1000);
if (room) receive(room);
else refresh();
