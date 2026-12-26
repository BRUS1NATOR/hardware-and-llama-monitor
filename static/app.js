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
        ['Обработка prompt — сейчас', d.pp_tps + ' tokens/s'],
        ['Обработка prompt — среднее', d.pp_tps_avg + ' tokens/s'],
        ['Обработка prompt — последнее', d.pp_tps_last + ' tokens/s'],
        ['Генерация — сейчас', d.tg_tps + ' tokens/s'],
        ['Генерация — среднее', d.tg_tps_avg + ' tokens/s'],
        ['Генерация — последнее', d.tg_tps_last + ' tokens/s'],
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

/* Сброс накопленных значений скорости: база счётчиков фиксируется на
   сервере, среднее начинает считаться с момента сброса */
document.getElementById('llama-reset').addEventListener('click', async () => {
  const select = document.getElementById('llama-model-select');
  const model = llamaSelectedModel || select.value || '';
  const state = document.getElementById('llama-state');

  if (!confirm('Сбросить накопленные значения скорости' +
      (model ? ' для модели «' + model + '»' : '') + '?')) {
    return;
  }

  const button = document.getElementById('llama-reset');
  button.disabled = true;

  try {
    await fetch('/api/llama/reset?model=' + encodeURIComponent(model), {
      method: 'POST'
    });
  } catch (e) {
    state.textContent = '● Ошибка сброса: ' + e.message;
    state.classList.add('error');
  } finally {
    button.disabled = false;
  }

  updateLlama();
});

/* ===== Настройки вида графиков =====
   Состояние «сетки» и «делений» (чекбоксы в разделе «Графики» панели ⚙).
   Загружается до создания графиков, чтобы динамически создаваемые
   GPU-карточки сразу получали актуальное состояние сетки */
const CHART_OPTS_KEY = 'serverMonitorChartOpts.v1';
const chartOpts = (function () {
 let raw = null;

 try {
  raw = JSON.parse(localStorage.getItem(CHART_OPTS_KEY));
 } catch (e) { /* повреждённый storage — дефолты */ }

 return {
  grid: !(raw && raw.grid === false),  /* сетка включена по умолчанию */
  ticks: !!(raw && raw.ticks === true) /* деления выключены по умолчанию */
 };
})();

/* Цвета берутся из CSS-переменных темы (см. style.css): d.color — имя
   переменной вида '--blue'. Ссылка на переменную хранится на экземпляре
   графика ($colorVars), чтобы rethemeCharts() перекрасила его при смене
   темы; новые графики (GPU-карточки) получают цвета текущей темы сами */
function makeChart(id,datasets,max=null) {
 const ctx=document.getElementById(id);
 charts[id]=new Chart(ctx,{type:'line',data:{labels:[],datasets:datasets.map(d=>({
  label:d.label,data:[],borderColor:cssVar(d.color),backgroundColor:cssVar(d.color),
  borderWidth:2,pointRadius:0,tension:.25,fill:false
 }))},options:{responsive:true,maintainAspectRatio:false,animation:false,
 interaction:{intersect:false,mode:'index'},
 plugins:{legend:{labels:{color:cssVar('--chart-legend'),boxWidth:12}}},
 scales:{x:{ticks:{color:cssVar('--chart-ticks'),maxTicksLimit:6},grid:{color:cssVar('--chart-grid'),display:chartOpts.grid}},
 y:{beginAtZero:true,max:max??undefined,ticks:{color:cssVar('--chart-ticks')},grid:{color:cssVar('--chart-grid'),display:chartOpts.grid}}}}});
 charts[id].$colorVars=datasets.map(d=>d.color);
 return charts[id];
}
makeChart('cpu-chart',[{label:'CPU %',color:'--blue'}],100);
makeChart('cpu-temp-chart',[{label:'CPU °C',color:'--orange'}],100);
makeChart('ram-chart',[{label:'RAM %',color:'--green'}], 100);
makeChart('disk-chart',[{label:'Чтение MB/s',color:'--blue'},{label:'Запись MB/s',color:'--orange'}]);
makeChart('net-chart',[{label:'Входящий MB/s',color:'--green'},{label:'Исходящий MB/s',color:'--blue'}]);
function pushPoint(id,values,label) {
 const c=charts[id]; c.data.labels.push(label);
 values.forEach((v,i)=>c.data.datasets[i].data.push(v));
 while(c.data.labels.length>KEEP){c.data.labels.shift();c.data.datasets.forEach(ds=>ds.data.shift())}
 c.update('none');
}
function set(id,v){document.getElementById(id).textContent=v}

function gpuMaxTemp(gpus) {
  return Math.max.apply(Math, gpus.map(function(o) { return o.temperature; }));
}
function gpuTotalUsed(gpus) {
   return (gpus.map(x=>x.memory_used)).reduce((partialSum, a) => partialSum + a / 1024**3, 0);
}
function gpuTotalLoad(gpus) {
   return (gpus.map(x=>x.load)).reduce((partialSum, a) => partialSum + a, 0) / gpus.length;
}
function fmtGB(b){return (b/1024**3).toFixed(1)+' GB'}
function fmtRate(b){return (b/1024**2).toFixed(2)+' MB/s'}
/* Высота столбика: при включённых «делениях» заправка привязывается
   к сегментам (шаг 10%, округление вверх) — сегмент либо заполнен
   целиком, либо пуст, получастного верхнего сегмента не возникает;
   при выключенных — непрерывная плавная заправка */
function barPct(pct){
 let v=Math.max(0,Math.min(100,pct||0));
 if(chartOpts.ticks)v=Math.ceil(v/10)*10;
 return v;
}
function setBar(id,pct){document.getElementById(id).style.height=barPct(pct)+'%'}
function setBarEl(el,pct){el.style.height=barPct(pct)+'%'}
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
  const gpus = d.gpu.gpus;
  document.title= gpus ? 'GPU ' + gpuMaxTemp(gpus) + '°C '+ gpuTotalUsed(gpus).toFixed(1) + ' GB ' + gpuTotalLoad(gpus) + '%' : 'Server Monitor';
  set('cpu-total',d.cpu.total.toFixed(1)+'%'); renderCores(d.cpu.cores);
  pushPoint('cpu-chart',[d.cpu.total],now);
  if(d.cpu.temp!=null){set('cpu-temp',d.cpu.temp.toFixed(1)+' °C');pushPoint('cpu-temp-chart',[d.cpu.temp],now);}
  else{set('cpu-temp','N/A');}
  set('cpu-freq',d.cpu.freq!=null?Math.round(d.cpu.freq)+' MHz':'N/A');
  set('ram-used',fmtGB(d.ram.used));set('ram-total',fmtGB(d.ram.total));
  set('ram-percent',d.ram.percent.toFixed(1)+'%');pushPoint('ram-chart',[d.ram.percent],now);
  updateGpus(d.gpu,now);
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
 'c-ssd':   {x:0, y:4, w:6, h:2},
 'c-net':   {x:6, y:4, w:6, h:2}
 /* GPU-карточки (c-vram-N, c-gpu-N) добавляются динамически
    по числу найденных GPU — см. updateGpus() ниже */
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
  float: true,    /* карточка остаётся ровно там, куда бросили; при
                     коллизии соседи выталкиваются. float:false компактил
                     сетку и «притягивал» карточку вверх, к соседней сверху */
  handle: 'h2',    /* перетаскивание начинается с заголовка карточки */
  resizable: true, /* изменение размера за угол (se): высота карточки
                      меняется, столбцы VRAM растягиваются/сжимаются */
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

/* ===== Динамические GPU-карточки =====
   nvidia-smi выдаёт по строке на GPU; для каждого найденного GPU
   создаётся набор из двух карточек (VRAM с частотой памяти / график)
   из <template id="gpu-card-template">. Количество наборов сверяется
   с API на каждом тике update(): лишние удаляются, недостающие —
   добавляются через GridStack.makeWidget() (коллизии выталкивают
   соседние карточки вниз). Если GPU нет вовсе — один слот с N/A. */
const gpuTemplate = document.getElementById('gpu-card-template');
/* [класс карточки в шаблоне, x, w] — строка из двух карточек на 12 колонок */
const GPU_CARD_KINDS = [
 ['.c-vram',  0, 3],
 ['.c-gpu',   3, 6]
];

/* Ряд под карточками CPU/RAM (в дефолтной раскладке это ряд 2) */
function gpuBaseRow() {
 let y = 2;

 if (grid) {
  for (const id of ['c-cores', 'c-load', 'c-temp', 'c-ram']) {
   const n = grid.engine.nodes.find(n => n.id === id);

   if (n) y = Math.max(y, n.y + n.h);
  }
 }

 return y;
}

/* Позиция карточки из сохранённой раскладки (если пользователь её
   перемещал), иначе — дефолтная. saveLayout() пишет в storage все
   узлы сетки, включая GPU-карточки, поэтому позиции переживают
   перезагрузку страницы. */
function savedSlotPos(id, fallback) {
 let raw = null;

 try {
  raw = JSON.parse(localStorage.getItem(LAYOUT_KEY));
 } catch (e) { /* повреждённый storage — дефолт */ }

 const p = raw && raw[id];

 if (p && Number.isInteger(p.x) && Number.isInteger(p.y) &&
     p.x >= 0 && p.y >= 0) {
  return {
   x: p.x,
   y: p.y,
   w: Number.isInteger(p.w) && p.w > 0 ? p.w : fallback.w,
   h: Number.isInteger(p.h) && p.h > 0 ? p.h : fallback.h
  };
 }

 return fallback;
}

function createGpuSlot(idx) {
 const holder = document.createElement('div');
 holder.innerHTML = gpuTemplate.innerHTML.replaceAll('__IDX__', String(idx));
 const baseY = gpuBaseRow() + idx * 2; /* по одному ряду двух карточек на GPU */

 for (const [sel, x, w] of GPU_CARD_KINDS) {
  const el = holder.querySelector(sel);
  const pos = savedSlotPos(el.getAttribute('gs-id'), {x, y: baseY, w, h: 2});

  el.setAttribute('gs-x', String(pos.x));
  el.setAttribute('gs-y', String(pos.y));
  el.setAttribute('gs-w', String(pos.w));
  el.setAttribute('gs-h', String(pos.h));

  /* в сетке — карточка должна быть прямым потомком контейнера;
     вне GridStack (или на узком экране) — обычный CSS-поток */
  if (grid) {
   mainEl.appendChild(el);
   grid.makeWidget(el);
  } else {
   mainEl.insertBefore(el, mainEl.querySelector('.c-ssd'));
  }
 }

 applyVramCols();

 holder.remove();

 const chartId = 'gpu-chart-' + idx;

 if (charts[chartId]) charts[chartId].destroy();
 makeChart(chartId, [{label:'GPU %',color:'--green'},{label:'VRAM %',color:'--purple'}], 100);
}

function removeGpuSlot(idx) {
 for (const el of document.querySelectorAll('.gpu-card[data-gpu="' + idx + '"]')) {
  if (grid && el.gridstackNode) grid.removeWidget(el);
  else el.remove();
 }

 const chartId = 'gpu-chart-' + idx;

 if (charts[chartId]) {
  charts[chartId].destroy();
  delete charts[chartId];
 }
}

function fillGpuSlot(idx, g, now, error) {
 const txt = (sel, v) => {
  const el = document.querySelector('.gpu-card[data-gpu="' + idx + '"] ' + sel);

  if (el) el.textContent = v;
 };
 const bar = (sel, pct) => {
  const el = document.querySelector('.gpu-card[data-gpu="' + idx + '"] ' + sel);

  if (el) setBarEl(el, pct);
 };

 txt('.g-name', g ? g.name : (error || 'nvidia-smi недоступен'));

 if (!g) {
  txt('.g-vram', 'N/A');
  bar('.g-vram-bar', 0);
  txt('.g-vram-percent', '');
  txt('.g-load', 'N/A');
  txt('.g-temp', 'N/A');
  txt('.g-power', 'N/A');
  txt('.g-mem-clock', 'N/A');
  bar('.g-clock-bar', 0);
  txt('.g-clock-max', '');
  return;
 }

 const vp = g.memory_total ? g.memory_used / g.memory_total * 100 : 0;

 txt('.g-vram', fmtGB(g.memory_used) + ' / ' + fmtGB(g.memory_total));
 bar('.g-vram-bar', vp);
 txt('.g-vram-percent', vp.toFixed(1) + '% видеопамяти занято');
 txt('.g-load', g.load.toFixed(0) + '%');
 txt('.g-temp', g.temperature == null ? '—' : g.temperature + ' °C');
 txt('.g-power', g.power == null ? '—' : g.power.toFixed(1) + ' W');

 if (g.memory_clock != null) {
  const max = g.memory_clock_max || g.memory_clock;

  txt('.g-mem-clock', Math.round(g.memory_clock) + ' MHz');
  bar('.g-clock-bar', max ? g.memory_clock / max * 100 : 0);
  txt('.g-clock-max', 'Максимальная частота: ' + Math.round(max) + ' MHz');
 } else {
  txt('.g-mem-clock', 'N/A');
  txt('.g-clock-max', 'Частота недоступна в nvidia-smi');
 }

 const chartId = 'gpu-chart-' + idx;

 if (charts[chartId]) pushPoint(chartId, [g.load, vp], now);
}

function updateGpus(gpu, now) {
 const gpus = gpu && gpu.available && Array.isArray(gpu.gpus) ? gpu.gpus : [];
 const count = gpus.length || 1; /* нет GPU — один слот с N/A */
 const present = new Set();

 for (const el of document.querySelectorAll('.gpu-card')) {
  const idx = Number(el.dataset.gpu);

  if (Number.isInteger(idx) && idx < count) present.add(idx);
 }

 for (const el of document.querySelectorAll('.gpu-card')) {
  const idx = Number(el.dataset.gpu);

  if (!Number.isInteger(idx) || idx >= count) removeGpuSlot(idx);
 }

 for (let i = 0; i < count; i++) {
  if (!present.has(i)) createGpuSlot(i);
 }

 gpus.forEach((g, i) => fillGpuSlot(i, g, now));

 if (!gpus.length) fillGpuSlot(0, null, now, gpu && gpu.error);
}

/* ===== Настройки столбцов карточки VRAM =====
   Шестерёнка в правом верхнем углу карточки открывает меню с
   чекбоксами «Отображать VRAM» и «Отображать частоту». Состояние
   общее для всех VRAM-карточек, хранится в localStorage. */
const VRAM_COLS_KEY = 'serverMonitorVramCols.v1';

function loadVramCols() {
 let raw = null;

 try {
  raw = JSON.parse(localStorage.getItem(VRAM_COLS_KEY));
 } catch (e) { /* повреждённый storage — оба столбца видны */ }

 return {
  vram: !(raw && raw.vram === false),
  clock: !(raw && raw.clock === false)
 };
}

const vramCols = loadVramCols();

/* Скрытые столбцы — классами на самой карточке сетки (.c-vram);
   чекбоксы во всех меню синхронизируются с общим состоянием */
function applyVramCols() {
 for (const card of document.querySelectorAll('.c-vram')) {
  card.classList.toggle('hide-vram', !vramCols.vram);
  card.classList.toggle('hide-clock', !vramCols.clock);
 }

 for (const box of document.querySelectorAll('.card-menu input[data-col]')) {
  box.checked = !!vramCols[box.dataset.col];
 }
}

function closeCardMenus(except) {
 for (const menu of document.querySelectorAll('.card-menu')) {
  if (menu === except) continue;

  menu.hidden = true;

  const btn = menu.parentElement.querySelector('.card-gear');

  if (btn) {
   btn.setAttribute('aria-expanded', 'false');
   btn.classList.remove('open');
  }
 }
}

document.addEventListener('click', (e) => {
 const btn = e.target.closest('.card-gear');

 if (btn) {
  const menu = btn.parentElement.querySelector('.card-menu');
  const opened = menu.hidden;

  closeCardMenus(opened ? menu : null);
  menu.hidden = !opened;
  btn.setAttribute('aria-expanded', String(opened));
  btn.classList.toggle('open', opened);
  return;
 }

 if (!e.target.closest('.card-menu')) closeCardMenus(null);
});

document.addEventListener('keydown', (e) => {
 if (e.key === 'Escape') closeCardMenus(null);
});

/* Чекбоксы — делегирование: карточки создаются динамически.
   Скрыть оба столбца нельзя: отключение последнего откатывается */
document.addEventListener('change', (e) => {
 const box = e.target.closest('.card-menu input[data-col]');

 if (!box) return;

 const col = box.dataset.col;
 const other = col === 'vram' ? 'clock' : 'vram';

 if (!box.checked && !vramCols[other]) {
  box.checked = true;
  return;
 }

 vramCols[col] = box.checked;
 localStorage.setItem(VRAM_COLS_KEY, JSON.stringify(vramCols));
 applyVramCols();
});

/* ===== Темы =====
   Имя темы хранится в localStorage строкой (THEME_KEY) и применяется
   атрибутом data-theme на <html> — палитры описаны CSS-переменными в
   style.css. Инлайн-скрипт в index.html выставляет тему до первой
   отрисовки (без вспышки); этот блок синхронизирует селект и
   перекрашивает графики при переключении */
const THEME_KEY = 'serverMonitorTheme.v1';
const THEMES = ['dark', 'light', 'green', 'violet'];

function cssVar(name) {
 return getComputedStyle(document.documentElement)
  .getPropertyValue(name).trim();
}

/* Перекрасить все графики при смене темы: цвета осей/легенды и линий
   дата-сетов перечитываются из CSS-переменных. GPU-графики, созданные
   позже, уже получают актуальные цвета в makeChart() */
function rethemeCharts() {
 for (const c of Object.values(charts)) {
  c.data.datasets.forEach((ds, i) => {
   const col = cssVar(c.$colorVars[i]);
   ds.borderColor = col;
   ds.backgroundColor = col;
  });
  c.options.plugins.legend.labels.color = cssVar('--chart-legend');
  c.options.scales.x.ticks.color = cssVar('--chart-ticks');
  c.options.scales.y.ticks.color = cssVar('--chart-ticks');
  c.options.scales.x.grid.color = cssVar('--chart-grid');
  c.options.scales.y.grid.color = cssVar('--chart-grid');
  c.update('none');
 }
}

function applyTheme(name) {
 if (!THEMES.includes(name)) return;

 document.documentElement.dataset.theme = name;
 localStorage.setItem(THEME_KEY, name);
 document.getElementById('theme-select').value = name;
 rethemeCharts();
}

document.getElementById('theme-select').addEventListener('change', (e) => {
 applyTheme(e.target.value);
});

/* Синхронизация селекта с темой, выставленной инлайн-скриптом в <head> */
document.getElementById('theme-select').value =
 THEMES.includes(document.documentElement.dataset.theme)
 ? document.documentElement.dataset.theme : 'dark';

/* ===== Чекбоксы графиков =====
   «Отображать сетку» — линии сетки графиков Chart.js; «Деления на
   столбиках» — класс body.bar-ticks (CSS рисует деления на .vbar).
   Состояние — в chartOpts (загружен перед makeChart); applyChartOpts()
   применяет его к существующим графикам и синхронизирует чекбоксы */
const gridToggle = document.getElementById('chart-grid-toggle');
const ticksToggle = document.getElementById('bar-ticks-toggle');

function applyChartOpts() {
 document.body.classList.toggle('bar-ticks', chartOpts.ticks);

 for (const c of Object.values(charts)) {
  c.options.scales.x.grid.display = chartOpts.grid;
  c.options.scales.y.grid.display = chartOpts.grid;
  c.update('none');
 }

 gridToggle.checked = chartOpts.grid;
 ticksToggle.checked = chartOpts.ticks;
}

gridToggle.addEventListener('change', () => {
 chartOpts.grid = gridToggle.checked;
 localStorage.setItem(CHART_OPTS_KEY, JSON.stringify(chartOpts));
 applyChartOpts();
});

ticksToggle.addEventListener('change', () => {
 chartOpts.ticks = ticksToggle.checked;
 localStorage.setItem(CHART_OPTS_KEY, JSON.stringify(chartOpts));
 applyChartOpts();
});

applyChartOpts();
