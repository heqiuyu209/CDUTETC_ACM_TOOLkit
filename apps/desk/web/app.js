'use strict';
const $ = id => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem('desk');
if (token) sessionStorage.setItem('desk', token);
history.replaceState(null, '', '/');
const modes = {board:'实时榜单',queue:'提交队列',stats:'题目统计',clock:'大屏时钟',welcome:'欢迎画面',notice:'赛场公告'};
const medals = {gold:'金',silver:'银',bronze:'铜'};
let state, view='home', report, verified, tasks=[], pending=false;
function node(tag,text) {
  const el=document.createElement(tag);
  el.textContent=text;
  return el;
}
function link(href,label) {
  const a=node('a',label);
  a.href=href;
  a.target='_blank';
  a.rel='noopener';
  return a;
}
function message(text,ok=false) {
  $('feedback').hidden=!text;
  $('feedback').className=ok?'ok':'';
  $('feedback').textContent=text;
}
async function api(action,body={}) {
  const file=body instanceof File;
  const res=await fetch('/api/'+action,{method:'POST',cache:'no-store',redirect:'error',headers:{
    'X-Desk':token,'Content-Type':file?'application/octet-stream':'application/json'
  },body:file?body:JSON.stringify(body)});
  if (res.ok && action==='results') return res.blob();
  const data=await res.json();
  if (!res.ok) throw Error(data.error || '会话已失效，请用终端中的本机链接打开');
  return data;
}
function run(fn) {
  return async () => {
    if (pending) return;
    pending=true;
    message('');
    try {await fn()} catch(e) {message(e.message || '请求失败，请检查本机赛务台')}
    finally {pending=false}
  };
}
function contest() {return $('contest').value}
function screen(params) {return state.public+'screen.html?'+new URLSearchParams(params)}
function home() {
  const c=state.contests.find(x=>x.id===contest());
  $('label').textContent=c?.label || '等待公开比赛';
  $('phase').textContent=!c?'未接入':c.frozen?'封榜中':c.ended?'已结束':Date.parse(c.start)>Date.now()?'未开赛':'进行中';
  $('fresh').textContent=c?'更新于 '+new Date(c.updated*1000).toLocaleTimeString('zh-CN'):'';
  $('metrics').replaceChildren();
  $('board').hidden=$('links').hidden=$('apply').disabled=!c;
  if (c) {
    $('board').href=state.public+'?'+new URLSearchParams({contest:c.id});
    for (const [value,label] of [[c.count,'支队伍'],[state.contests.length,'个场次'],[state.online+' / '+state.rooms,'间机房在线']]) {
      const text=node('span',label);
      text.prepend(node('b',value));
      $('metrics').append(text);
    }
    $('links').replaceChildren(...Object.entries(modes).map(([mode,label],i)=>{
      const a=link(screen({mode,contest:c.id}),label);
      a.prepend(node('b','0'+(i+1)));
      return a;
    }));
  }
  $('checks').replaceChildren();
  for (const [name,hint] of [
    ['数据源',!state.live?'模拟赛 · 不连接 DOMjudge':state.healthy?'同步正常':'请检查同步服务、场次与快照时间'],
    ['官方工具',state.busy?'工具运行中':state.ready?'已找到 Java 和 ICPC Tools · 赛后请校验滚榜步骤':'未找到 Java 或 Resolver · 仍可预览成绩与奖项'],
    ['公开范围','外榜面向观众，教师机向选手投屏，滚榜文件仅在工作人员电脑上处理']
  ]) {
    const line=node('div','');
    line.append(node('b',name),node('span',hint));
    $('checks').append(line);
  }
}
function assigned() {
  $('assigned').replaceChildren();
  for (const [key,s] of Object.entries(state.screens)) {
    const line=node('div','');
    line.className='card bar';
    const edit=node('button','编辑'), clear=node('button','撤下');
    edit.onclick=()=>{
      $('key').value=key;
      $('contest').value=s.contest;
      for (const id of ['mode','seconds','announcement']) $(id).value=s[id];
      for (const box of $('rotation').querySelectorAll('input')) box.checked=s.rotation.includes(box.value);
      home();
      playlist();
    };
    clear.onclick=run(async()=>{
      if (!confirm('撤下屏幕 '+key+' 的画面？')) return;
      state.screens=await api('screen',{key,remove:true});
      assigned();
    });
    const label=state.contests.find(c=>c.id===s.contest)?.label||'已撤榜';
    line.append(link(screen({screen:key}),key+'　↗'),node('span',label+' · '+(modes[s.mode]||'轮播')),edit,clear);
    $('assigned').append(line);
  }
  if (!$('assigned').childElementCount) $('assigned').textContent='暂无分配。发布后点击屏幕名打开大屏。';
}
function playlist() {
  $('rotation').hidden=$('seconds').parentElement.hidden=$('mode').value!=='rotate';
}
for (const [mode,label] of Object.entries(modes)) {
  $('mode').add(new Option(label,mode));
  const check=node('label',label);
  check.className='check';
  const input=document.createElement('input');
  input.type='checkbox';
  input.value=mode;
  input.checked=['board','queue','stats','clock'].includes(mode);
  check.prepend(input);
  $('rotation').append(check);
}
$('mode').add(new Option('轮播','rotate'));
$('mode').onchange=playlist;
playlist();
$('apply').onclick=run(async()=>{
  const mode=$('mode').value;
  const rotation=Array.from($('rotation').querySelectorAll(':checked'),x=>x.value);
  const data={key:$('key').value.trim(),mode,contest:contest(),seconds:+$('seconds').value,
    rotation:mode==='rotate'?rotation:[mode],announcement:$('announcement').value.trim()};
  if (state.live && !confirm('屏幕指令及公告将写入公开目录，确认发布？')) return;
  state.screens=await api('screen',data);
  assigned();
  message('已发布，点击下方屏幕名打开大屏。',true);
});
function tableRow(body,values) {
  const tr=body.insertRow();
  for (const v of values) tr.insertCell().append(v instanceof Node?v:String(v??'—'));
}
function drawTasks() {
  $('deliveries').replaceChildren();
  $('pending').textContent=tasks.filter(t=>!t.done).length+' 个待派送';
  const filter=$('find').value.toLowerCase().trim();
  for (const t of tasks) {
    if (t.done && !$('done').checked || ![t.team,t.number,t.problem].join(' ').toLowerCase().includes(filter)) continue;
    const action=node('button',t.done?'撤销':'已送达');
    action.onclick=run(()=>balloons({key:t.key,done:!t.done}));
    tableRow($('deliveries'),[t.time==null?'—':t.time+'′',t.problem+(t.fb?' · 首杀':''),t.number,(t.star?'★ ':'')+t.team,action]);
  }
}
async function balloons(options={}) {
  const id=contest();
  const rows=id?await api('balloons',{contest:id,...options}):[];
  if (id===contest()) {tasks=rows;drawTasks()}
}
$('find').oninput=$('done').onchange=drawTasks;
async function refresh() {
  state=await api('status');
  const selected=contest()||state.selected;
  if (!$('publicUrl').dataset.loaded) {
    $('publicUrl').value=state.board_url;
    $('publicUrl').dataset.loaded='1';
    $('planName').value=state.plan.name||'';
  }
  $('activePlan').textContent=state.plan.name?'恢复自 · '+state.plan.name:'当前为临时会话';
  $('contest').replaceChildren(...state.contests.map(c=>new Option(c.label,c.id)));
  $('contest').value=state.contests.some(c=>c.id===selected)?selected:
    (state.contests.find(c=>c.frozen)?.id||state.contests[0]?.id||'');
  $('env').textContent=state.live?'实况':'演示模式';
  $('config').href=state.public+'tools/config.html';
  $('sample').hidden=state.live;
  $('connect').hidden=state.live;
  $('connected').textContent=state.local_sync?'本机同步中，修改仅用于导出，重启后再接入':state.live?'已接入已有实况目录':'仅连接本机，云端需单独部署';
  $('check').hidden=!state.live;
  home();
  assigned();
  if (view==='tasks') await balloons();
  if (['show','setup'].includes(view)) $('contest').hidden=true;
}
function openTab(id) {
  view=id;
  message('');
  document.querySelectorAll('section').forEach(s=>s.hidden=s.id!==view);
  for (const btn of document.querySelectorAll('nav button')) {
    btn.removeAttribute('aria-current');
    if (btn.dataset.view===id) {
      btn.setAttribute('aria-current','page');
      document.querySelector('h1').textContent=btn.textContent;
    }
  }
  if (id==='plans') versions().catch(e=>message(e.message));
  if (id==='screens') document.querySelector('h1').textContent='本机轮播';
  if (id==='setup' && !$('address').dataset.loaded) defaults().catch(e=>message(e.message));
  $('contest').hidden=['show','setup'].includes(id);
  if (state) home();
  if (id==='tasks') run(()=>balloons())();
}
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>openTab(b.dataset.view));
$('contest').onchange=()=>{tasks=[];drawTasks();openTab(view)};
$('refresh').onclick=run(refresh);
$('check').onclick=run(async()=>{
  $('log').hidden=false;
  $('log').textContent='正在核查匿名接口，最长等待 120 秒…';
  try {
    const result=await api('check');
    $('log').textContent=(result.ok?'已完成，请核对下方告警':'自检失败')+'\n'+result.output;
  } catch(e) {
    $('log').textContent='未完成自检，请检查网络或在终端运行 --check';
    throw e;
  }
});
async function versions() {
  const items=await api('plans');
  $('planCount').textContent=items.length+' 个本机版本';
  $('versions').replaceChildren();
  if (!items.length) $('versions').textContent='还没有保存过方案。';
  for (const item of items) {
    const row=node('div',''), restore=node('button','恢复此版');
    row.className='card bar';
    const label=node('div','');
    label.className='space';
    label.append(node('b',item.name),node('p',new Date(item.saved*1000).toLocaleString('zh-CN')+
      ' · '+item.count+' 间机房 · '+item.media+' 份素材'));
    restore.onclick=run(async()=>{
      if (!confirm('恢复「'+item.name+'」？未保存的节目将被替换，旧链接和滚榜批次失效。请先停止现场投影。')) return;
      const result=await api('restore-plan',{id:item.id});
      sessionStorage.setItem('restored',result.configured&&!result.live?'setup':'home');
      location.reload();
    });
    row.append(label,restore);
    $('versions').append(row);
  }
}
$('savePlan').onclick=run(async()=>{
  const name=$('planName').value.trim();
  if (!name) return message('请填写方案名称');
  if (!$('private').hidden && $('results').hidden) return message('奖项规则尚未生效，请先回到滚榜与颁奖重算并校验');
  const data={name,board_url:$('publicUrl').value.trim(),contest:contest()};
  if (!state.live && $('address').value.trim()) data.settings=settings();
  await api('save-plan',data);
  $('diagnostics').hidden=true;
  await versions();
  message('已保存「'+name+'」的新版本。',true);
});
$('quickCheck').onclick=run(async()=>{
  const labels={error:'异常',warn:'关注',manual:'人工',ok:'通过'};
  $('quickCheck').disabled=true;
  $('diagnostics').hidden=false;
  $('checkedAt').textContent='';
  $('healthList').replaceChildren();
  $('healthSummary').textContent='正在检查匿名接口、榜单、机房和滚榜工具…';
  try {
    const rows=await api('preflight',{board_url:$('publicUrl').value.trim()});
    await refresh();
    $('checkedAt').textContent='检查于 '+new Date().toLocaleTimeString('zh-CN');
    $('healthSummary').textContent=Object.entries(labels).map(([k,v])=>v+' '+rows.filter(r=>r.level===k).length).join('　');
    for (const level in labels) for (const r of rows.filter(r=>r.level===level)) {
      const line=node('div',''), badge=node('b',labels[level]);
      badge.className='pill '+level;
      line.append(badge,node('b',r.title),node('p',r.detail));
      $('healthList').append(line);
    }
  } catch(e) {
    $('healthSummary').textContent='体检未完成，请检查服务后重试。';
    throw e;
  } finally {$('quickCheck').disabled=false}
});
function cover() {if (!$('mask').open) $('mask').showModal()}
$('cover').onclick=cover;
$('mask').oncancel=e=>e.preventDefault();
$('mask').querySelector('button').onclick=()=>$('mask').close();
document.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();cover()}});
function approved() {
  return verified && !verified.issues.length && $('reviewed').checked && $('confirmId').value.trim()===report.contest_id;
}
function resetApproval() {
  $('reviewed').checked=false;
  $('confirmId').value='';
  $('differences').replaceChildren();
}
function gate() {
  const reasons=verified?.issues||[...report.issues,'尚未通过官方引擎校验'];
  const ready=approved();
  $('rehearse').disabled=!verified;
  $('present').disabled=!ready;
  $('approval').hidden=!!reasons.length;
  $('confirmId').placeholder=report.contest_id;
  $('verdict').className='pill '+(reasons.length?'warn':'ok');
  $('verdict').textContent=reasons.length?'正式操作已锁定':ready?'已核准':'待人工核准';
  $('gate').textContent=reasons.length?reasons.join('。'):'比赛 ID '+report.contest_id+' · '+$('scope').selectedOptions[0].textContent+' · 请核对名单和奖项，确认后可直接正式滚榜。';
  $('edition').textContent=ready?'最终版 · '+report.revision.slice(0,8):'内部复核草稿 · 禁止公开';
}
$('reviewed').onchange=$('confirmId').oninput=gate;
async function download(format) {
  const edition=approved()?'final':'review', table=$('sheet').value;
  const file=await api('results',{edition,format,table,reviewed:$('reviewed').checked,revision:report.revision,confirm:$('confirmId').value.trim()});
  const a=node('a','');
  a.href=URL.createObjectURL(file);
  a.download=['cdutetc',report.contest_id.replace(/[^a-z0-9_-]/gi,'_'),edition,report.revision.slice(0,8),
    format==='xlsx'?'results':table].join('-')+'.'+format;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  message((edition==='final'?'最终版':'内部复核草稿')+'已生成。请在本机下载目录核对，解封前请勿分发。',true);
}
$('workbook').onclick=run(()=>download('xlsx'));
$('csv').onclick=run(()=>download('csv'));
function renderReport(r,initial) {
  report=r;
  resetApproval();
  verified=null;
  $('private').hidden=$('results').hidden=false;
  $('launch').hidden=!!r.blocking.length;
  $('copy').hidden=true;
  $('verification').textContent='';
  if (initial) {
    $('scope').replaceChildren(new Option('仅正式队','official'),new Option('全场核查（含打星）','all'),
      ...r.groups.map(g=>new Option(g.name+' · '+g.id,g.id)));
    $('method').value=r.medals.mode;
    $('base').value=r.medals.base||'solved';
    for (const id in medals) $(id).value=r.medals[id];
    if (![...$('scope').options].some(o=>o.value===r.scope)) $('scope').add(new Option('当前无队伍 · '+r.scope,r.scope));
    $('scope').value=r.scope;
    $('rank_count').value=r.rank_count;
    $('fts').checked=r.fts;
    $('custom').value=$('reference').value='';
  }
  if(initial) $('advanced').open=false;
  $('source').textContent='比赛 '+r.contest_id+' · '+r.events+' 条事件 · '+(r.finalized?'已确认最终结果':'尚未最终确认');
  $('podium').replaceChildren(node('b',$('scope').selectedOptions[0].textContent),...Object.entries(medals).map(([k,v])=>{
    const badge=node('b',v+'牌 '+r.teams.filter(t=>t.medal===k).length);
    badge.className='pill '+k;
    return badge;
  }));
  $('diffTitle').textContent='与原奖项的差异 · '+r.changes.length+' 项';
  $('totals').textContent=r.teams.length+' 队 · 已排除 '+r.excluded+' 队 · '+r.submissions+' 次有效提交 · 封榜时段 '+r.frozen+' 次';
  $('alerts').replaceChildren(...r.blocking.concat(r.warnings).map(w=>{const d=node('p',w);d.className='warn';return d}));
  if (r.mismatch) {
    const result=node('p',r.mismatch.length?'与核准名单不符，队伍 ID '+r.mismatch.join('、'):'核准名单五列全部一致');
    if (r.mismatch.length) result.className='warn';
    $('alerts').append(result);
  }
  $('changes').replaceChildren(...r.changes.map(c=>node('p',c.id+'　移除 '+(c.removed.join('、')||'无')+'　新增 '+(c.added.join('、')||'无'))));
  if (!r.changes.length) $('changes').textContent='奖项 ID 和获奖队伍均一致';
  const names=new Map(r.teams.map(t=>[t.id,t.name]));
  $('awards').replaceChildren(...r.awards.map(a=>node('p',a.citation+'　'+a.team_ids.map(i=>names.get(i)).join('、'))));
  $('ranks').replaceChildren();
  for (const t of r.teams) tableRow($('ranks'),[t.star?'*':t.rank,t.id,t.name,t.solved,t.penalty,medals[t.medal]]);
  gate();
}
async function compute(action,data) {
  $('rules').inert=true;
  $('results').hidden=$('launch').hidden=true;
  if (action!=='prepare') $('private').hidden=true;
  $('progress').textContent='正在读取事件流并重算成绩…';
  try {
    renderReport(await api(action,data),action!=='prepare');
    $('progress').textContent=report.blocking.length?'核对下方阻止滚榜的原因。':'副本已生成。';
    if (report.blocking.length) return;
    if (!state.ready) {
      $('progress').textContent='已生成成绩预览。校验和滚榜需安装 JDK 17+，并指定 Resolver 工具目录。';
      return;
    }
    $('progress').textContent='正在调用本机官方引擎，最多等待 120 秒…';
    await verify();
    $('progress').textContent=verified.differences.length?'引擎校验完成，名次差异待复核。':'引擎校验完成，请核对奖项。';
  } catch(e) {
    $('progress').textContent=e.message;
    throw e;
  } finally {
    $('rules').inert=false;
    if (view==='show' && !$('results').hidden) $('private').scrollIntoView({block:'start'});
  }
}
const drop=$('drop');
drop.ondragover=e=>{e.preventDefault();drop.classList.add('over')};
drop.ondragleave=()=>drop.classList.remove('over');
drop.ondrop=e=>{
  e.preventDefault();
  drop.classList.remove('over');
  if(e.dataTransfer.files.length!==1) return message('请一次拖入一场比赛的事件流');
  run(()=>compute('load',e.dataTransfer.files[0]))();
};
$('file').onchange=run(async()=>{
  const file=$('file').files[0];
  $('file').value='';
  if(file) await compute('load',file);
});
$('sample').onclick=run(()=>compute('sample',{}));
$('rules').oninput=()=>{$('podium').replaceChildren();$('results').hidden=$('launch').hidden=true;verified=null;$('progress').textContent='规则已修改，请重算并校验。'};
$('prepare').onclick=run(()=>{
  const custom=$('custom').value.split(/\r?\n/).filter(x=>x.trim()).map(x=>{
    const parts=x.split('|').map(s=>s.trim());
    if (parts.length!==3) throw Error('自定义奖项请使用 标识 | 奖名 | 队伍 ID');
    return {id:parts[0],citation:parts[1],team_ids:parts[2].split(/[,，]/).map(i=>i.trim())};
  });
  const rules={mode:$('method').value,base:$('base').value};
  for (const id in medals) {
    if (!$(id).value) throw Error('请填写全部奖牌配额');
    rules[id]=+$(id).value;
  }
  return compute('prepare',{revision:report.revision,scope:$('scope').value,rank_count:+$('rank_count').value,
    fts:$('fts').checked,custom,medals:rules,reference:$('reference').value});
});
async function verify() {
  $('verification').textContent='官方引擎正在生成滚榜步骤…';
  verified=null;
  resetApproval();
  gate();
  $('launch').inert=true;
  $('rules').inert=true;
  try {
    verified=await api('verify',{revision:report.revision});
    $('verification').textContent=verified.steps+' 个滚榜步骤 · 计分一致 · 名次差异 '+verified.differences.length+' 队';
    const teams=new Map(report.teams.map(t=>[t.id,t]));
    for (const d of verified.differences) {
      const t=teams.get(d.id), line=node('p',t.name+'（ID '+d.id+'）　本机第 '+t.rank+' 名　官方引擎第 '+d.rank+' 名');
      line.className='warn';
      $('differences').append(line);
    }
  } finally {
    $('launch').inert=false;
    if (!verified) $('verification').textContent='未通过校验，请检查官方工具和参评数据。';
    $('rules').inert=false;
    gate();
  }
}
$('verify').onclick=run(async()=>{
  $('progress').textContent='正在重新校验…';
  try {await verify()}
  finally {$('progress').textContent=$('verification').textContent}
});
$('review').onclick=run(async()=>{
  const result=await api('awards',{revision:report.revision});
  $('copy').hidden=false;
  $('copy').querySelector('input').value=result.review;
});
for (const name of ['rehearse','present']) $(name).onclick=run(async()=>{
  const display=+$('display').value;
  const data={display,revision:report.revision};
  if (name==='present') {
    if (!approved() || !confirm('在显示器 '+display+' 正式滚榜，比赛 '+report.contest_id+'。确认开始？')) return;
    data.reviewed=true;
    data.confirm=$('confirmId').value.trim();
  } else if (!confirm('彩排会在显示器 '+display+' 展示最终结果。确认与观众隔离？')) return;
  await api(name,data);
  message('已发起启动，请确认官方窗口显示。',true);
});
async function defaults() {
  const d=await api('defaults');
  if (!$('address').value) $('address').value=d.address;
  $('exclude').value=d.exclude_contests.join(', ');
  $('stars').value=d.star_ids.join(', ');
  $('queueOn').checked=d.queue;
  $('preset').textContent='每 '+d.interval+' 秒同步 · '+(d.contest?'锁定 '+d.contest:'自动发现公开场次')+
    '。仅匿名访问，沿用本机 config.json 或示例配置的分组与奖牌规则。';
  $('address').dataset.loaded='1';
}
function settings() {
  const list=id=>$(id).value.split(/[,，]/).map(v=>v.trim()).filter(Boolean);
  if (!$('address').value.trim()) throw Error('请先填写 DOMjudge 地址');
  return {address:$('address').value,exclude_contests:list('exclude'),star_ids:list('stars'),queue:$('queueOn').checked};
}
$('setup').oninput=()=>{$('found').replaceChildren()};
$('probe').onclick=run(async()=>{
  const data=settings();
  $('found').textContent='正在读取公开场次与分组…';
  try {
    const result=await api('probe',data);
    $('found').replaceChildren(node('p','共 '+result.total+' 场，按当前规则同步 '+result.contests.length+' 场'));
    for(const c of result.contests) {
      const row=node('div','');
      row.append(node('b',c.name+' · '+c.id),node('p',c.groups.join('　')||'未公开分组'));
      $('found').append(row);
    }
  } catch(e) {
    $('found').textContent='未连接';
    throw e;
  }
});
$('connect').onclick=run(async()=>{
  const data=settings();
  if(!confirm('切到实况后，演示机房链接和滚榜批次会失效。请重新分发教师机链接。继续？')) return;
  message('正在抓取第一份公开榜单…',true);
  await api('connect',data);
  location.reload();
});
$('export').onclick=run(async()=>{
  const config=await api('export',settings());
  const a=node('a','');
  a.href=URL.createObjectURL(new Blob([JSON.stringify(config,null,2)+'\n'],{type:'application/json'}));
  a.download='config.json';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
  message('已生成本机配置。放入部署主机项目根目录，不要提交到 Git。',true);
});
function deployment() {
  const ip=$('deployMode').value==='ip', port=Number($('port').value);
  $('ipField').hidden=!ip;
  $('copyCommand').disabled=true;
  const host=$('bind').value.trim();
  $('deployHint').textContent=ip?'绑定外榜主机实际持有的地址。云主机采用公网映射时，请填网卡内网 IP。':
    '绑定全部 IPv4 网卡，选择空闲端口，避开 DOMjudge。仅限受信网络或另配 HTTPS 反向代理。';
  if (!Number.isInteger(port)||port<1||port>65535) return $('command').textContent='请输入 1 到 65535 的整数端口';
  if (ip && (host.split('.').length!==4 || host.split('.').some(v=>!/^(0|[1-9]\d{0,2})$/.test(v)||+v>255) || host==='0.0.0.0'))
    return $('command').textContent='请填写外榜服务器实际网卡的 IPv4 地址';
  $('command').textContent='sh deploy/start.sh '+(ip?'ip '+host:'port')+' '+port;
  $('copyCommand').disabled=false;
}
$('deployMode').onchange=()=>{$('port').value=$('deployMode').value==='port'?18080:80;deployment()};
$('port').oninput=$('bind').oninput=deployment;
$('copyCommand').onclick=run(async()=>{
  await navigator.clipboard.writeText($('command').textContent);
  message('已复制。请在安装 Docker Compose 的外榜主机上执行。',true);
});
deployment();

run(async()=>{
  await refresh();
  const tab=sessionStorage.getItem('restored');
  if (tab) {
    sessionStorage.removeItem('restored');
    openTab(tab);
    message('方案已恢复。'+(tab==='setup'?'请核对配置并启动本机同步。':'')+'请重新分发教师机链接，再恢复播放。',true);
  }
})();
setInterval(()=>{if(view!=='show'&&!pending) refresh().catch(()=>message('无法刷新，请检查本机服务'))},15000);
