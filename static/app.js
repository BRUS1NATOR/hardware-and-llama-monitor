const KEEP=60, charts={};

const llamaPanel = document.getElementById('llama-panel');
const llamaToggle = document.getElementById('llama-toggle');

llamaToggle.addEventListener('click', () => {
  const opened = llamaPanel.classList.toggle('open');

  llamaToggle.setAttribute('aria-expanded', String(opened));
  llamaPanel.setAttribute('aria-hidden', String(!opened));

  llamaToggle.textContent = opened ? 'LLAMA ◂' : 'LLAMA ▸';
});

const settingsPanel = document.getElementById('settings-panel');
const gearToggle = document.getElementById('gear-toggle');

gearToggle.addEventListener('click', () => {
  const opened = settingsPanel.classList.toggle('open');

  gearToggle.setAttribute('aria-expanded', String(opened));
  settingsPanel.setAttribute('aria-hidden', String(!opened));
  gearToggle.classList.toggle('open', opened);
});

let llamaSelectedModel = null;
let llamaModelSignature = null;

function renderLlamaModels(models, selectedId) {
  const select = document.getElementById('llama-model-select');
  const signature = JSON.stringify(models);

  if (signature !== llamaModelSignature) {
    llamaModelSignature = signature;

    if (llamaSelectedModel && !models.some(m => m.id === llamaSelectedModel)) {
      llamaSelectedModel = null;
    }

    select.replaceChildren();

    for (const model of models) {
      const option = document.createElement('option');
      option.value = model.id;
      option.textContent = model.status
        ? model.id + ' (' + model.status + ')'
        : model.id;
      select.appendChild(option);
    }
  }

  const wanted = llamaSelectedModel || selectedId;

  if (wanted && [...select.options].some(o => o.value === wanted)) {
    select.value = wanted;
  }
}

async function updateLlama() {
  const state = document.getElementById('llama-state');
  const root = document.getElementById('llama-data');
  const select = document.getElementById('llama-model-select');

  try {
    let url = '/api/llama';
    const wanted = llamaSelectedModel || select.value;

    if (wanted) {
      url += '?model=' + encodeURIComponent(wanted);
    }

    const response = await fetch(url, {
      cache: 'no-store'
    });

    if (!response.ok) {
      throw new Error('HTTP ' + response.status);
    }

    const d = await response.json();

    if (Array.isArray(d.models) && d.models.length) {
      renderLlamaModels(d.models, d.model_name);
    }

    state.textContent = '● Сервис: ' + d.service +
      (d.model_status && d.model_status !== '—'
        ? ' · Модель: ' + d.model_status
        : '');
    state.classList.toggle(
      'error',
      d.service !== 'active' || !!d.error
    );

    const sections = [
      ['Модель', [
        ['Название', d.model_name],
        ['Статус', d.model_status],
        ['Квантизация', d.model_quant],
        ['Архитектура', d.architecture],
        ['Контекст', d.n_ctx],
        ['Контекст обучения', d.n_ctx_train],
        ['Параметры', d.n_params],
        ['Размер файла', d.model_size]
      ]],

      ['Производительность', [
        ['Обработка prompt', d.pp_tps + ' tokens/s'],
        ['Генерация', d.tg_tps + ' tokens/s'],
        ['Запросов в обработке', d.requests_processing],
        ['Токенов в prompt', d.prompt_tokens],
        ['Сгенерировано токенов', d.generated_tokens]
      ]],

      ['MTP статистика', [
        ['Acceptance', d.mtp_acceptance],
        ['Принято токенов', d.mtp_acc_tokens],
        ['Сгенерировано draft', d.mtp_gen_tokens],
        ['Средняя длина принятия', d.mtp_mean_len]
      ]]
    ];

    root.replaceChildren();

    for (const [heading, rows] of sections) {
      const title = document.createElement('div');
      title.className = 'llama-section';
      title.textContent = heading;
      root.appendChild(title);

      for (const [label, value] of rows) {
        const row = document.createElement('div');
        row.className = 'llama-row';

        const left = document.createElement('span');
        const right = document.createElement('span');

        left.textContent = label;
        right.textContent = value ?? '—';

        row.append(left, right);
        root.appendChild(row);
      }
    }

    if (d.error) {
      const error = document.createElement('p');
      error.className = 'hint';
      error.textContent = d.error;
      root.appendChild(error);
    }

  } catch (e) {
    state.textContent = '● Ошибка: ' + e.message;
    state.classList.add('error');
  }
}

document.getElementById('llama-model-select').addEventListener('change', (e) => {
  llamaSelectedModel = e.target.value || null;
  updateLlama();
});

function makeChart(id,datasets,max=null) {
 const ctx=document.getElementById(id);
 charts[id]=new Chart(ctx,{type:'line',data:{labels:[],datasets:datasets.map(d=>({
  label:d.label,data:[],borderColor:d.color,backgroundColor:d.color,
  borderWidth:2,pointRadius:0,tension:.25,fill:false
 }))},options:{responsive:true,maintainAspectRatio:false,animation:false,
 interaction:{intersect:false,mode:'index'},
 plugins:{legend:{labels:{color:'#cbd5e1',boxWidth:12}}},
 scales:{x:{ticks:{color:'#8492aa',maxTicksLimit:6},grid:{color:'#27344d'}},
 y:{beginAtZero:true,max:max??undefined,ticks:{color:'#8492aa'},grid:{color:'#27344d'}}}}});
}
makeChart('cpu-chart',[{label:'CPU %',color:'#60a5fa'}],100);
makeChart('cpu-temp-chart',[{label:'CPU °C',color:'#fb923c'}],100);
makeChart('ram-chart',[{label:'RAM %',color:'#34d399'}], 100);
makeChart('gpu-chart',[{label:'GPU %',color:'#34d399'},{label:'VRAM %',color:'#a78bfa'}],100);
makeChart('disk-chart',[{label:'Чтение MB/s',color:'#60a5fa'},{label:'Запись MB/s',color:'#fb923c'}]);
makeChart('net-chart',[{label:'Входящий MB/s',color:'#34d399'},{label:'Исходящий MB/s',color:'#60a5fa'}]);
function pushPoint(id,values,label) {
 const c=charts[id]; c.data.labels.push(label);
 values.forEach((v,i)=>c.data.datasets[i].data.push(v));
 while(c.data.labels.length>KEEP){c.data.labels.shift();c.data.datasets.forEach(ds=>ds.data.shift())}
 c.update('none');
}
function set(id,v){document.getElementById(id).textContent=v}
function fmtGB(b){return (b/1024**3).toFixed(1)+' GB'}
function fmtRate(b){return (b/1024**2).toFixed(2)+' MB/s'}
function setBar(id,pct){document.getElementById(id).style.height=Math.max(0,Math.min(100,pct||0))+'%'}
function renderCores(cores){
 const root=document.getElementById('cpu-cores');
 if(root.dataset.count!==String(cores.length)){
  root.innerHTML=cores.map((_,i)=>`<div class="vbar-wrap"><div class="vbar"><div class="vbar-fill" id="core-${i}"></div></div><div class="vbar-value" id="core-val-${i}">0%</div><div class="vbar-label">${i+1}</div></div>`).join('');
  root.dataset.count=String(cores.length);
 }
 cores.forEach((v,i)=>{setBar('core-'+i,v);set('core-val-'+i,v.toFixed(0)+'%')});
 set('cpu-count',`Ядер: ${cores.length} · отображаются все ядра`);
}
async function update(){
 try{
  const response=await fetch('/api/stats',{cache:'no-store'});
  if(!response.ok)throw new Error('HTTP '+response.status);
  const d=await response.json(), now=new Date().toLocaleTimeString();
  document.title=d.gpu.available?'VRAM '+fmtGB(d.gpu.memory_used)+' · GPU '+d.gpu.load.toFixed(0)+'%':'Server Monitor';
  set('cpu-total',d.cpu.total.toFixed(1)+'%'); renderCores(d.cpu.cores);
  pushPoint('cpu-chart',[d.cpu.total],now);
  if(d.cpu.temp!=null){set('cpu-temp',d.cpu.temp.toFixed(1)+' °C');pushPoint('cpu-temp-chart',[d.cpu.temp],now);}
  else{set('cpu-temp','N/A');}
  set('cpu-freq',d.cpu.freq!=null?Math.round(d.cpu.freq)+' MHz':'N/A');
  set('ram-used',fmtGB(d.ram.used));set('ram-total',fmtGB(d.ram.total));
  set('ram-percent',d.ram.percent.toFixed(1)+'%');pushPoint('ram-chart',[d.ram.percent],now);
  if(d.gpu.available){
   const vp=d.gpu.memory_total?d.gpu.memory_used/d.gpu.memory_total*100:0;
   set('gpu-vram',fmtGB(d.gpu.memory_used)+' / '+fmtGB(d.gpu.memory_total));
   setBar('vram-bar',vp);set('vram-percent',vp.toFixed(1)+'% видеопамяти занято');
   set('gpu-load',d.gpu.load.toFixed(0)+'%');
   set('gpu-temp',d.gpu.temperature==null?'—':d.gpu.temperature+' °C');
   set('gpu-power',d.gpu.power==null?'—':d.gpu.power.toFixed(1)+' W');
   set('gpu-name',d.gpu.name);
   pushPoint('gpu-chart',[d.gpu.load,vp],now);
   if(d.gpu.memory_clock!=null){
    set('gpu-mem-clock',Math.round(d.gpu.memory_clock)+' MHz');
    const max=d.gpu.memory_clock_max||d.gpu.memory_clock;
    setBar('clock-bar',max?d.gpu.memory_clock/max*100:0);
    set('gpu-clock-max','Максимальная частота: '+Math.round(max)+' MHz');
   }else{set('gpu-mem-clock','N/A');set('gpu-clock-max','Частота недоступна в nvidia-smi')}
  }else{
   ['gpu-vram','gpu-load','gpu-temp','gpu-power','gpu-mem-clock'].forEach(id=>set(id,'N/A'));
   setBar('vram-bar',0);setBar('clock-bar',0);
   set('vram-percent','');set('gpu-clock-max','');
   set('gpu-name',d.gpu.error||'nvidia-smi недоступен');
  }
  set('disk-read',fmtRate(d.disk.read_bytes_sec));set('disk-write',fmtRate(d.disk.write_bytes_sec));
  set('disk-free',fmtGB(d.disk.free));set('disk-total',fmtGB(d.disk.total));
  set('disk-info','Устройство: '+d.disk.device+' · Точка монтирования: '+d.disk.mountpoint+(d.disk.warning?' · '+d.disk.warning:''));
  pushPoint('disk-chart',[d.disk.read_bytes_sec/1024**2,d.disk.write_bytes_sec/1024**2],now);
  set('net-recv',fmtRate(d.network.recv_bytes_sec));set('net-sent',fmtRate(d.network.sent_bytes_sec));
  set('net-interface',d.network.interface||'—');set('net-info',d.network.warning||'Суммарный трафик сетевых интерфейсов');
  pushPoint('net-chart',[d.network.recv_bytes_sec/1024**2,d.network.sent_bytes_sec/1024**2],now);
  set('status','● Обновлено '+now);
 }catch(e){set('status','● Ошибка: '+e.message)}
}
update();
updateLlama();

setInterval(update, 2000);
setInterval(updateLlama, 2000);

/* ===== Раскладка дашборда: Gridstack.js ===== */
/* Координаты: x/y — с нуля, w/h — размер в клетках стандартной сетки 12×6.
   Раскладка сохраняется в localStorage (ключ v4, формат {id:{x,y,w,h}}),
   сервер при этом не меняется. Выталкивание соседей, рост строк,
   коллизии и placeholder — на стороне GridStack */
const LAYOUT_KEY = 'serverMonitorLayout.v4';
/* Стандартная сетка 12 колонок × 6 рядов (y — ряд 0..5) */
const DEFAULT_LAYOUT = {
 'c-cores': {x:0, y:0, w:4, h:2},  /* ряды 1–2, кол. 1–4  */
 'c-load':  {x:4, y:0, w:4, h:1},  /* ряд 1, кол. 5–8     */
 'c-temp':  {x:4, y:1, w:4, h:1},  /* ряд 2, кол. 5–8     */
 'c-ram':   {x:8, y:0, w:4, h:2},  /* ряд 1, кол. 9–12    */
 'c-vram':  {x:0, y:2, w:3, h:2},
 'c-gpu':   {x:3, y:2, w:6, h:2},
 'c-clock': {x:9, y:2, w:3, h:2},
 'c-ssd':   {x:0, y:4, w:6, h:2},
 'c-net':   {x:6, y:4, w:6, h:2}
};
const mainEl = document.querySelector('main');
const wideScreen = window.matchMedia('(min-width:1051px)');
let grid = null;

function layoutItems() {
 return Object.entries(DEFAULT_LAYOUT).map(([id, p]) => ({id, ...p}));
}

/* Сохранённая раскладка поверх дефолтной; битые записи игнорируются */
function loadSavedLayout() {
 let raw = null;

 try {
  raw = JSON.parse(localStorage.getItem(LAYOUT_KEY));
 } catch (e) { /* повреждённый storage — начинаем с дефолта */ }

 const items = layoutItems();

 if (!raw) return items;

 for (const it of items) {
  const p = raw[it.id];

  if (p && Number.isInteger(p.x) && Number.isInteger(p.y) &&
      p.x >= 0 && p.y >= 0) {
   it.x = p.x;
   it.y = p.y;

   if (Number.isInteger(p.w) && p.w > 0) it.w = p.w;
   if (Number.isInteger(p.h) && p.h > 0) it.h = p.h;
  }
 }

 return items;
}

function saveLayout() {
 if (!grid) return;

 const simple = {};

 for (const n of grid.engine.nodes) {
  simple[n.id] = {x:n.x, y:n.y, w:n.w, h:n.h};
 }

 localStorage.setItem(LAYOUT_KEY, JSON.stringify(simple));
}

/* ≤1050px (и случай отказа GridStack): drag выключен, карточки
   выстраиваются CSS-потоком (см. main.grid-static в style.css) */
function applyResponsive() {
 const wide = wideScreen.matches;

 mainEl.classList.toggle('grid-static', !wide);

 if (grid) grid.setStatic(!wide);
}

function initGrid() {
 if (!window.GridStack) {
  mainEl.classList.add('grid-static');
  return;
 }

 grid = GridStack.init({
  column: 12,
  cellHeight: 202, /* карточка 190px + зазор 12px (margin 6px с каждой стороны) */
  margin: 6,
  float: false,    /* брошенная карточка остаётся на месте, соседи выталкиваются */
  handle: 'h2',    /* перетаскивание начинается с заголовка карточки */
  resizable: false,
  staticGrid: !wideScreen.matches
 }, mainEl);

 grid.on('change', saveLayout);
 grid.on('dragstart', () => {
  mainEl.classList.add('grid-dragging');
  document.body.classList.add('dragging');
 });
 grid.on('dragstop', () => {
  mainEl.classList.remove('grid-dragging');
  document.body.classList.remove('dragging');
 });

 grid.load(loadSavedLayout());
 applyResponsive();
}

document.getElementById('layout-reset').addEventListener('click', () => {
 localStorage.removeItem(LAYOUT_KEY);

 if (grid) grid.load(layoutItems());
});

wideScreen.addEventListener('change', applyResponsive);

initGrid();
