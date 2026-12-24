'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');
const scenesStyle = {
  home:['#edf5e9','#518348'],away:['#ecf2ff','#5375b3'],movie:['#f2edfc','#8057be'],
  sleep:['#eaeffa','#4e69a6'],morning:['#fff3dc','#cb862a'],read:['#fcece3','#be6740']
};
let room='living', allDevices=false;
const xy = {
  master_light:[55,22],master_ac:[76,13],master_lamp:[87,47],master_curtain:[12,22],master_humidifier:[10,56],
  guest_light:[57,25],guest_ac:[81,15],guest_curtain:[11,22],
  study_light:[51,21],study_lamp:[24,39],study_ac:[78,14],study_purifier:[92,65],
  kitchen_light:[61,23],kitchen_fan:[90,19],bath_light:[40,26],bath_fan:[91,18],
 light:[31,41], ac:[76,13], curtain:[12,22], tv:[76,35], lamp:[52,24], speaker:[83,54], purifier:[93,61], vacuum:[73,82], humidifier:[45,65]};
const examples = [
  ['我回来了，打开空气净化器','我要看电影，把空调调到 24 度','关掉主灯，打开落地灯'],
  ['我准备睡觉了','窗帘开到 50%，音箱音量调到 20%','查询所有设备状态'],
  ['打开空调并调到二十五度','客厅太吵了','我要出门了，关闭扫地机器人']
];
const routeLabel = {manual:'手动调度',guard:'约束检查',local:'本地偏好',llm:'大模型',rules:'规则基线',laya:'Laya'};
const labelNames = {off:'关闭',on:'开启',set:'调节',query:'查询',other:'其他'};
const groupLabel = {scene:'场景意图',switch:'设备开关',value:'参数设置',compound:'多动作联动',query:'状态查询',guard:'拒绝执行',indirect:'间接表达',scope:'设备范围',context:'当前房间'};
const modes = {rules:'规则基线',laya:'Laya',llm:'Qwen',laya_policy:'Laya＋Qwen'};
let home, busy=false, filter='all', page, exampleIndex=0, markerOn=true, records=[], timer;
const dialog = $('dialog');
document.querySelectorAll('[data-icon]').forEach(el=>el.outerHTML=icon(el.dataset.icon));
function toast(text){
  clearTimeout(timer); $('toast').textContent=text; $('toast').hidden=false;
  timer=setTimeout(()=>$('toast').hidden=true,3400);
}
async function api(path, payload){
  const res=await fetch('/api/'+path, payload ? {method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{});
  const body=await res.json();
  if(!res.ok){
    if(res.status===409){home=await api('state'); renderHome();renderResult(home.last);}
    throw new Error(body.error || '服务暂不可用');
  }
  return body;
}
function description(k,v){
  const d=home.devices[k];
  if(d.kind==='curtain') return v ? '开合度 '+v+'%' : '已合上';
  if(!v) return '已关闭';
  return d.unit ? d.param+' '+v+d.unit : '已开启';
}
function status(e){
  const name=e.error?'未执行':e.query.length?'查询完成':'已执行';
  return `<span class="status ${e.error?'fail':''}">${icon(e.error?'alert':'check')}${name}</span>`;
}
function diff(e){return Object.keys(e.actions).filter(k=>e.before[k]!==e.after[k]);}
function sceneName(e){return e.scene?home.scenes[e.scene].name+'模式':'';}
function cost(e){return e.ms===null?'':` · ${e.ms.toFixed(3)} ms`;}
function activeScene(){
  const matches=Object.keys(home.scenes).filter(s=>Object.entries(home.scenes[s].values).every(([k,v])=>home.state[k]===v));
  if(matches.includes(home.last?.scene))return home.last.scene;
  return matches.find(s=>Object.keys(home.scenes[s].values).some(k=>home.devices[k].room===room))||matches[0];
}
function renderHome(){
  const all=Object.keys(home.devices), current=activeScene();
  const keys=all.filter(k=>home.devices[k].room===room);
  const name=home.rooms[room],on=keys.filter(k=>home.state[k]>0);
  $('roomNav').innerHTML=Object.entries(home.rooms).map(([id,label])=>{
    const list=all.filter(k=>home.devices[k].room===id);
    const active=list.filter(k=>home.state[k]>0).length;
    return `<button class="roomBtn" data-room="${id}" aria-pressed="${id===room}">
      ${icon(id)}<span>${label}</span><small aria-label="${active} 台开启，共 ${list.length} 台">${active}/${list.length}</small></button>`;
  }).join('');
  $('roomTitle').textContent=name;
  const path=room==='living'?'/room.png':'/'+room+'.png';
  if($('roomPhoto').getAttribute('src')!==path)$('roomPhoto').src=path;
  $('roomPhoto').alt='模拟'+name+'，标记可控制对应设备';
  $('activeCount').textContent=on.length+' / '+keys.length+' 台已开';
  $('activeScene').hidden=!current||!Object.keys(home.scenes[current].values).some(k=>home.devices[k].room===room);
  if(current)$('activeScene').textContent=home.scenes[current].name+'模式';
  $('deviceTitle').textContent=(allDevices?'全屋':name)+'设备';
  $('deviceCount').textContent=(allDevices?all:keys).length;
  $('showAll').textContent=allDevices?'只看'+name:'查看全屋';
  $('showAll').setAttribute('aria-pressed',allDevices);
  $('scopeHint').textContent='默认控制'+name+'，说出房间名可跨房间操作';
  $('command').placeholder='试试说「打开'+name+'的灯」';
  $('markersToggle').innerHTML=icon(markerOn?'eye':'hide')+(markerOn?'隐藏标记':'显示标记');
  $('markersToggle').setAttribute('aria-pressed',markerOn);
  $('markers').hidden=!markerOn;
  $('markers').innerHTML=keys.map(k=>`<button class="marker ${home.state[k]?'on':''}" style="--x:${xy[k][0]}%;--y:${xy[k][1]}%" data-toggle="${k}" aria-label="${home.devices[k].name} · ${description(k,home.state[k])}" aria-pressed="${!!home.state[k]}">${icon(home.devices[k].kind)}</button>`).join('');
  const val=type=>home.state[keys.find(k=>home.devices[k].kind===type)]||0;
  const daylight=keys.some(k=>home.devices[k].kind==='curtain')?val('curtain'):70;
  $('shade').style.opacity=Math.max(0,.53-.0035*daylight-.0025*val('light')-.0016*val('lamp'));
  $('screen').style.opacity=val('tv')?'1':'0';
  $('scenes').innerHTML=Object.entries(home.scenes).map(([k,scene])=>`<button class="scene ${k===current?'selected':''}" data-scene="${k}" aria-label="${scene.name}模式" aria-pressed="${k===current}"><span class="disc" style="--tint:${scenesStyle[k][0]};--color:${scenesStyle[k][1]}">${icon(k)}</span>${scene.name}</button>`).join('');
  const shown=(allDevices?all:keys).filter(k=>filter==='all'||(filter==='on')===!!home.state[k]);
  $('devices').innerHTML=shown.map(k=>{
    const d=home.devices[k],v=home.state[k];
    return `<div class="tile ${v?'on':''}">
      <button class="detail" data-detail="${k}" aria-label="设置${d.name}"><span class="disc">${icon(home.devices[k].kind)}</span><span><strong>${allDevices?d.name:d.short}</strong><small>${description(k,v)}</small></span></button>
      <button role="switch" aria-checked="${!!v}" aria-label="${d.name}开关" data-toggle="${k}" class="switch"></button></div>`;
  }).join('')||'<div class="empty">没有符合筛选条件的设备</div>';
}
function renderExamples(){
  $('feedback').innerHTML=`<div class="row"><strong>试试这些指令</strong><button class="muted" id="rotate">${icon('refresh')}换一组</button></div><div class="examples">${examples[exampleIndex].map((text,i)=>`<button data-example="${i}">${text}${icon('arrow')}</button>`).join('')}</div>`;
}
function renderResult(e){
  if(!e) return renderExamples();
  const changed=diff(e), query=e.query.length, canUndo=changed.length&&e.kind!=='undo';
  const list=query?e.query:changed;
  const brief=query?`查询了 ${query} 台设备`:`${sceneName(e)?sceneName(e)+'，':''}${changed.length?'已更新 '+changed.length+' 台设备':'设备已处于目标状态'}`;
  $('feedback').innerHTML=`<div class="row">${status(e)}<button class="muted" id="examplesBtn">指令示例 ${icon('right')}</button></div>
    <div class="result"><p class="clip">${e.error?esc(e.error):esc(e.text)}</p>
    ${e.error?'':`<strong>${brief}</strong>`}
    <div class="row">${list.slice(0,2).map(k=>`<span class="tag">${home.devices[k].name} ${description(k,e.after[k])}</span>`).join('')}${list.length>2?`<span class="hint">+${list.length-2}</span>`:''}</div></div>
    <div class="row"><span class="small muted">${routeLabel[e.route]||'历史方案'}${cost(e)}</span>
    <div class="row" style="gap:14px">${canUndo?`<button class="action" id="undo">撤销</button>`:''}<button class="action" id="last">详情</button></div></div>`;
}
async function dispatch(path, data={}){
  if(busy) return;
  busy=true; $('submit').disabled=true; $('submit').textContent='决策中…';
  try{
    const snap=await api(path,{version:home.version,room,...data});
    Object.assign(home,snap);
    if(path==='command'&&!home.last.error&&$('command').value.trim()===data.text) $('command').value='';
    renderHome();renderResult(home.last);
    if(page==='log') await loadLog();
    if($('feedback').getBoundingClientRect().top>innerHeight-80||$('feedback').getBoundingClientRect().bottom<0) toast(home.last.error||`${home.last.text} · 已执行`);
  }catch(e){toast(e.message);}
  finally{busy=false; $('submit').disabled=false; $('submit').innerHTML=icon('send')+'执行指令';}
}
function runCommand(text){
  if(!text){$('command').focus();return toast('请先输入指令');}
  return dispatch('command',{text, mode:$('mode').value});
}
async function comparePlans(){
  const text=$('command').value.trim();
  if(!text){$('command').focus();return toast('请先输入一条要比较的指令');}
  if(busy)return;
  busy=true;$('submit').disabled=true;$('compare').disabled=true;
  $('compare').textContent='对比中…';
  try{
    const result=await api('compare',{text,room,version:home.version});
    const rows=Object.entries(result.results).map(([key,r])=>{
      const targets=Object.entries(r.actions).map(([k,v])=>home.devices[k].name+' '+description(k,v));
      const query=r.query.map(k=>home.devices[k].name+' '+description(k,result.state[k]));
      const label=r.scene?home.scenes[r.scene].name+'模式':query.length?'状态查询':r.error?'未执行':'设备控制';
      const intent=r.trace.map(t=>(home.scenes[t.label]?.name||labelNames[t.label])+' '+(100*t.confidence).toFixed(1)+'%').join('，');
      return `<tr><td>${modes[key]}</td><td>${routeLabel[r.route]}${intent?'<br><small>'+esc(intent)+'</small>':''}</td><td>${label}</td>
        <td class="planText">${esc(r.error||[...targets,...query].join('，'))}</td><td>${r.ms.toFixed(3)}</td></tr>`;
    }).join('');
    modal('单条指令对比',`<p>「${esc(result.text)}」</p><p>默认房间为${home.rooms[result.room]}，使用同一份全屋状态生成计划。本次对比不会改动设备或调度记录。</p>
      <div class="tablebox"><table><thead><tr><th>方案</th><th>处理路径</th><th>结果</th><th class="planText">预期动作或说明</th><th>耗时 ms</th></tr></thead>
      <tbody>${rows}</tbody></table></div><p>${home.local_model?'本机模型为 '+esc(home.local_model)+'。':'当前只比较本机可用的方案。'}单次推理用时会随系统负载和缓存状态变化。</p>`,'wide');
  }catch(e){toast(e.message);}
  finally{busy=false;$('submit').disabled=false;$('compare').disabled=false;$('compare').innerHTML=icon('chart')+'对比方案';}
}
$('compare').onclick=comparePlans;
function modal(title,html,cls=''){
  $('dialogTitle').textContent=title; $('content').innerHTML=html;dialog.className=cls;
  if(!dialog.open) dialog.showModal();
}
function showDevice(k){
  const d=home.devices[k],v=home.state[k];
  const controls=d.unit?`<div class="line"><strong>${d.param}</strong><span id="value">${v||d.normal}${d.unit}</span></div>
    <input id="range" type="range" min="${d.min}" max="${d.max}" value="${v||d.normal}" aria-label="${d.param}"><div class="row between small muted"><span>${d.min}${d.unit}</span><span>${d.max}${d.unit}</span></div>
    <button class="primary" id="save">${v?'应用设置':'开启并应用'}</button>`:'';
  modal(d.name,`<div class="line"><span>${description(k,v)}</span><button aria-label="切换开关" role="switch" class="switch" data-toggle="${k}" aria-checked="${!!v}"></button></div>${controls}`);
  if(d.unit){
    $('range').oninput=e=>$('value').textContent=e.target.value+d.unit;
    $('save').onclick=()=>{const value=Number($('range').value);dialog.close();dispatch('control',{device:k,value});};
  }
}
function showEvent(e){
  const rows=(e.query.length?e.query:Object.keys(e.actions)).map(k=>`<div class="line"><strong>${home.devices[k].name}</strong><span>${e.query.length?'':description(k,e.before[k])+' → '}${description(k,e.after[k])}</span></div>`).join('');
  modal('调度详情',`<p>${esc(e.text)}</p><div class="row between">${status(e)}<span class="muted">${routeLabel[e.route]||'历史方案'}${cost(e)}</span></div>
    ${e.room?`<div class="line"><span>操作时选中的房间</span><span>${home.rooms[e.room]}</span></div>`:''}
    ${e.kind==='command'?`<div class="line"><span>决策模式</span><span>${e.mode==='llm'&&!home.local_model?'外部大模型':modes[e.mode]||'历史方案'}</span></div>`:''}
    ${e.model?`<div class="line"><span>${e.route==='laya'?'分类模型':'生成模型'}</span><span>${esc(e.model)}</span></div>`:''}
    ${e.error?`<p class="fail">${esc(e.error)}</p>`:''}
    ${e.scene?`<div class="line">场景<strong>${sceneName(e)}</strong></div>`:''}
    ${rows}
    ${e.trace.length?`<h3 style="margin:20px 0 8px">${e.mode.startsWith('laya')?'Laya':'历史记录'} 意图分类</h3><p>分类分数仅表示意图倾向，最终动作还需通过设备和参数校验。</p>`:''}
    ${e.trace.map(s=>`<div class="line"><p>${esc(s.text)}</p><span>${home.scenes[s.label]?.name||labelNames[s.label]} ${(s.confidence*100).toFixed(1)}%</span></div>`).join('')}`);
}
function showPlans(){
  const sceneKeys=Object.keys(home.scenes);
  modal('场景联动表',`<p>「保持」表示不改变该设备。指令中的明确参数优先于场景预设。</p>
    <div class="tablebox"><table><thead><tr><th>设备</th>${sceneKeys.map(k=>'<th>'+home.scenes[k].name+'</th>').join('')}</tr></thead>
    <tbody>${Object.keys(home.devices).map(k=>`<tr><td>${home.devices[k].name}</td>${sceneKeys.map(s=>{
      const v=home.scenes[s].values[k],unit=home.devices[k].unit;
      if(v===undefined)return '<td class="muted">保持</td>';
      return `<td class="${v?'best':''}">${v?unit?v+unit:'开':'关'}</td>`;
    }).join('')}</tr>`).join('')}</tbody></table></div>`,'wide');
}
function showSettings(){
  modal('系统设置',`<div class="line"><span>当前环境<small>只控制本机的模拟设备</small></span><strong>模拟家庭</strong></div>
  ${home.laya_model?`<div class="line"><span>Laya 多语言模型<small>${esc(home.laya_model.hardware)}</small></span><strong>${esc(home.laya_model.device.toUpperCase())}</strong></div>
  <p>Laya 在本机判断每个分句的意图。选择「Laya＋Qwen」后，未解析的指令先匹配固定偏好，再交给本地 Qwen。</p>`:''}
  <div class="line"><span>大模型接口</span><strong>${home.local_model?'本机推理':home.llm?'已配置':'未配置'}</strong></div>
  <p style="margin:15px 0">${home.local_model?esc(home.local_model)+' 在本机处理指令。':home.llm?'选择外部大模型时，指令和模拟设备状态会发至已配置的模型服务。':'当前仅使用规则。双击「启动Laya试验版.bat」可在本机比较四种方案。'}</p>
  <button class="primary" id="reset">恢复全屋初始状态</button>`);
  $('reset').onclick=()=>{dialog.close(); dispatch('reset');};
}
function drawLog(){
  const term=$('search').value.trim().toLowerCase(), mode=$('logFilter').value;
  $('records').innerHTML=records.map((e,i)=>{
    const type=e.error?'error':e.query.length?'query':'ok';
    const names=[...Object.keys(e.actions),...e.query].map(k=>home.devices[k].name).join(' ');
    if((mode!=='all'&&mode!==type)||!(e.text+' '+names+' '+(home.rooms[e.room]||'')).toLowerCase().includes(term))return '';
    return `<button class="record" data-record="${i}"><div><strong>${esc(e.text)}</strong><p>${e.time.slice(0,19).replace('T',' ')} · ${routeLabel[e.route]||'历史方案'}${cost(e)}</p></div>${status(e)}${icon('right')}</button>`;
  }).join('')||'<div class="empty">暂无匹配的记录</div>';
}
async function loadLog(){
  records=await api('history');drawLog();
}
let experimentTab='';
async function showBenchmarks(tab='-rooms'){
  experimentTab=tab;
  const [base,trial]=await Promise.all(['live','laya'].map(k=>api(k+tab).catch(()=>null)));
  if(experimentTab!==tab)return;
  if(!base||!trial){
    $('experiments').innerHTML='<div class="panel">该组报告尚未生成。<button class="muted" data-exp="">查看原客厅实验</button></div>';
    $('report').innerHTML='';return;
  }
  if(!['dataset_sha256','model','build','prompt_sha256'].every(k=>base[k]===trial[k])){
    $('experiments').innerHTML='<div class="panel">两次实验的数据集或模型配置不一致，请重测后比较。</div>';
    $('report').innerHTML='';
    return;
  }
  const all={rules:base.results.rules,laya:trial.results.laya,llm:base.results.llm,laya_policy:trial.results.laya_policy};
  const active=all.laya_policy;
  const dataName={'-rooms':'rooms','':'test','-challenge':'challenge','-holdout':'holdout'}[tab];
  $('datasetDownload').href='/data/'+dataName+'.csv';
  const cells=[['测试指令',active.count+' 条'],['整条匹配率',active.accuracy.toFixed(2)+'%'],['P95 决策耗时',active.p95+' ms'],['Qwen 调用', (active.routes.llm||0)+' 次']];
  const links=[['live','规则与 Qwen'],['laya','Laya 与组合方案']].map(([tag,name])=>
    ['predictions','errors'].map(t=>`<a class="muted" href="/reports/${tag}${tab}-${t}.csv" download>${icon('download')}${name} · ${t==='errors'?'错例':'逐条结果'}</a>`).join('')).join('');
  $('experiments').innerHTML=`<div class="panel">
    <div class="row between benchhead"><h2>Laya＋Qwen 实测</h2><div class="segmented">
      <button data-exp="-rooms" class="${tab==='-rooms'?'selected':''}">六房间</button>
      <button data-exp="" class="${!tab?'selected':''}">原客厅</button>
      <button data-exp="-challenge" class="${tab==='-challenge'?'selected':''}">原口语</button>
      <button data-exp="-holdout" class="${tab==='-holdout'?'selected':''}">原留出</button></div></div>
    <p>${tab==='-rooms'?'六房间版 · 25 台模拟设备。':'历史数据 · 原客厅 9 台设备，场景与房间范围和当前版本不同。'}</p>
    <p class="benchinfo">${esc(trial.laya.model)}　${esc(base.model)}　${esc(trial.laya.hardware)}</p>
    <div class="summary">${cells.map(([name,n])=>`<div class="panel"><span class="muted">${name}</span><strong>${n}</strong></div>`).join('')}</div>
    <p>在 ${active.count} 条指令中，组合方案匹配 ${active.correct} 条。Laya 先解析指令，未能确定动作时先检查固定偏好，再按需调用 Qwen。</p>
    <div class="tablebox"><table class="benchtable"><thead><tr><th>决策方案</th><th>整条匹配率</th><th>错误动作计划</th><th>Qwen 调用</th><th>平均 ms</th><th>P95 ms</th><th>最大 ms</th><th>超 500 ms</th></tr></thead>
    <tbody>${Object.entries(all).map(([k,v])=>`<tr class="${v===active?'best':''}"><td>${modes[k]}</td>
      <td><div class="benchbar"><span style="width:${Number(v.accuracy)}%"></span><strong>${v.accuracy.toFixed(2)}%</strong></div></td>
      <td>${v.wrong_actions}</td><td>${v.routes.llm||0}</td><td>${v.mean}</td><td>${v.p95}</td><td>${v.max}</td><td class="${v.over500?'fail':''}">${v.over500}</td></tr>`).join('')}</tbody></table></div>
    <p>整条匹配要求场景、动作、参数、查询和拒绝行为符合标注。错误动作计划指匹配失败却仍产生设备动作的结果。超时和格式错误均计入失败。</p>
    <p class="benchinfo">同一测试集分批实测。规则与 Qwen 于 ${esc(base.time.replace('T',' '))} 测得，Laya 两组于 ${esc(trial.time.replace('T',' '))} 测得。</p>
    <div class="benchlinks">${links}</div></div>`;
  $('report').innerHTML=`<div class="panel"><h2>按指令类型查看匹配率</h2>
    <div class="tablebox"><table><thead><tr><th>指令类型</th><th>样本数</th>${Object.keys(all).map(k=>`<th>${modes[k]}</th>`).join('')}</tr></thead>
    <tbody>${Object.entries(groupLabel).filter(([k])=>active.groups[k]).map(([k,name])=>`<tr><td>${name}</td><td>${active.groups[k][1]}</td>${Object.values(all).map(m=>`<td>${(m.groups[k][0]*100/m.groups[k][1]).toFixed(1)}%</td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <p>仅统计产生一次分类记录的场景指令，Laya 首选命中 ${all.laya.scene_top1} / ${all.laya.scene_single} 条。该项在阈值过滤、设备规则和 Qwen 介入前计算。</p></div>`;
  if(tab&&tab!=='-rooms')return;
  const httpName='http'+tab;
  const http=await Promise.all([httpName,httpName+'-laya'].map(k=>api(k).catch(()=>null)));
  if(experimentTab!==tab||!http.every(Boolean))return;
  $('report').insertAdjacentHTML('beforeend',`<div class="panel"><h2>本地 HTTP 回放</h2>
    <p>按顺序在独立模拟家庭中执行指令，包含接口请求、决策和状态保存的耗时。</p>
    <div class="tablebox"><table><thead><tr><th>方案</th><th>完整匹配</th><th>平均 ms</th><th>P95 ms</th><th>最大 ms</th><th>超 500 ms</th><th>记录</th></tr></thead>
    <tbody>${http.map((v,i)=>`<tr><td>${modes[v.mode]}</td><td>${v.correct} / ${v.count}</td><td>${v.mean_ms}</td><td>${v.p95_ms}</td><td>${v.max_ms}</td><td>${v.over500}</td><td><a href="/reports/${httpName}${i?'-laya':''}-timings.csv" download>下载</a></td></tr>`).join('')}</tbody></table></div></div>`);
}
async function navigate(){
  page=location.hash.slice(1);
  if(!['home','log','metrics'].includes(page))page='home';
  for(const link of document.querySelectorAll('nav a'))link.classList.toggle('current',link.dataset.page===page);
  for(const section of document.querySelectorAll('section.page'))section.hidden=section.id!==page;
  window.scrollTo(0,0);
  try{if(page==='log')await loadLog(); if(page==='metrics')await showBenchmarks();}
  catch(e){toast(e.message);}
}
$('commandForm').onsubmit=e=>{e.preventDefault();runCommand($('command').value.trim());};
$('command').onkeydown=e=>{
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();$('commandForm').requestSubmit();}
};
$('search').oninput=drawLog; $('logFilter').onchange=drawLog;
$('reload').onclick=()=>loadLog().catch(e=>toast(e.message));
$('options').onclick=()=>{if(home)showSettings();};
$('close').onclick=()=>dialog.close();
dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close();});
dialog.addEventListener('close',()=>{if($('content').contains($('room')))document.querySelector('.environment').append($('room'));});
$('zoom').onclick=()=>{modal(home.rooms[room],'', 'large');$('content').append($('room'));};
$('markersToggle').onclick=()=>{markerOn=!markerOn;renderHome();};
$('sceneDetails').onclick=showPlans;
document.addEventListener('click',e=>{
  const btn=e.target.closest('button');
  if(!btn||!home)return;
  const a=btn.dataset;
  if(a.exp!==undefined)showBenchmarks(a.exp).catch(e=>toast(e.message));
  if(a.toggle){
    if(dialog.open&&!dialog.classList.contains('large'))dialog.close();
    const k=a.toggle;
    dispatch('control',{device:k,value:home.state[k]?0:home.devices[k].normal});
  }
  if(a.scene)dispatch('scene',{scene:a.scene});
  if(a.room){
    if(busy)return toast('请等待本次调度结束');
    room=a.room; allDevices=false; filter='all';
    for(const el of $('filter').children)el.classList.toggle('selected',el.dataset.filter==='all');
    renderHome();
    $('roomNav').querySelector('[data-room="'+room+'"]').focus({preventScroll:true});
  }
  if(btn.id==='showAll'){allDevices=!allDevices;renderHome();}
  if(a.detail)showDevice(a.detail);
  if(a.filter){
    filter=a.filter;
    for(const el of $('filter').children)el.classList.toggle('selected',el===btn);
    renderHome();
  }
  if(a.example!==undefined){$('command').value=examples[exampleIndex][a.example];$('command').focus();}
  if(a.record!==undefined)showEvent(records[a.record]);
  if(btn.id==='rotate'){exampleIndex=(exampleIndex+1)%examples.length;renderExamples();}
  if(btn.id==='examplesBtn')renderExamples();
  if(btn.id==='undo')dispatch('undo');
  if(btn.id==='last')showEvent(home.last);
});
async function init(){
  try{
    home=await api('state');
    for(const key of home.modes){
      const name=key==='llm'&&!home.local_model?'外部大模型':modes[key];
      $('mode').add(new Option(name,key));
    }
    $('mode').value=home.default_mode;
    $('compare').hidden=home.compare_modes.length<2;
    if(home.laya_model){
      $('online').innerHTML='<b></b>Laya'+(home.local_model?' + Qwen':'')+' · 模拟环境';
      examples.unshift(['我回来了','我出门上班啦','想在客厅看看书']);
    }else if(home.local_model){
      $('online').innerHTML='<b></b>本地 Qwen · 模拟环境';
      examples.unshift(['现在想看个片子放松放松','地上好多饼干屑','今天好累，准备睡了']);
    }
    examples.unshift(['打开卧室的灯，关闭客厅的电视','把客厅空调调到26度，卧室调到24度','关闭除书房以外的所有灯']);
    renderHome();renderResult(home.last);
    window.addEventListener('hashchange',navigate);
    $('loading').hidden=true;
    await navigate();
  }catch(e){$('loading').textContent='连接失败，请确认本机服务已启动后刷新。'+e.message;}
}
init();
