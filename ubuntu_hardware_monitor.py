#!/usr/bin/env python3
"""
Simple Ubuntu hardware dashboard:
CPU per-core, NVIDIA VRAM and memory clock, RAM, SSD I/O and Ethernet traffic.

Install:
  sudo apt update
  sudo apt install -y python3-venv
  python3 -m venv .venv
  .venv/bin/pip install flask psutil
  python3 monitor.py

Optional:
  DISK_DEVICE=sda DISK_MOUNTPOINT=/ PORT=8080 python3 monitor.py
  LLAMA_SWAP_URL=http://192.168.0.27:3000 LLAMA_MODEL_ID=qwen4-35B-A3B-UD-IQ4_XS python3 monitor.py
"""

import os
import shutil
import subprocess
import threading
import time
import json
import re
import urllib.parse
import urllib.request

import psutil
from flask import Flask, jsonify, render_template_string, request

app = Flask(__name__)

PORT = int(os.environ.get("PORT", "8080"))
DISK_DEVICE = os.environ.get("DISK_DEVICE", "sda").strip()
DISK_MOUNTPOINT = os.environ.get("DISK_MOUNTPOINT", "/")

# llama-swap HTTP API для панели LLAMA
LLAMA_SWAP_URL = os.environ.get("LLAMA_SWAP_URL", "http://192.168.0.27:3000").rstrip("/")
LLAMA_MODEL_ID = os.environ.get("LLAMA_MODEL_ID", "").strip()

# Кэш последних успешных значений, чтобы панель не «мерцала» при сбоях
_llama_cache = {}
_llama_cache_lock = threading.Lock()
_llama_last_good = None

_disk_lock = threading.Lock()
_last_disk_counters = None
_last_disk_time = None

_net_lock = threading.Lock()
_last_net_counters = None
_last_net_time = None

HTML = r"""
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Server Monitor</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
:root { color-scheme:dark; --bg:#0b1020; --panel:#141c2f; --muted:#9aa8c0;
 --text:#edf2ff; --line:#27344d; --blue:#60a5fa; --green:#34d399;
 --purple:#a78bfa; --orange:#fb923c; }
* { box-sizing:border-box }
body { margin:0; padding:18px; background:var(--bg); color:var(--text);
 font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif }
header { max-width:1600px; margin:0 auto 14px; display:flex;
 justify-content:space-between; align-items:center; gap:12px }
h1 { margin:0; font-size:21px }
.status { color:var(--green); font-size:12px }
main { max-width:1600px; margin:auto; display:flex; flex-direction:column; gap:12px }
.band { display:grid; gap:12px; min-width:0 }
.band-one { grid-template-columns:minmax(260px,1.05fr) minmax(260px,1fr) minmax(260px,1fr) }
.band-two { grid-template-columns:minmax(220px,.8fr) minmax(300px,1.4fr) minmax(220px,.8fr) }
.band-three { grid-template-columns:1fr 1fr }
.card { background:var(--panel); border:1px solid var(--line); border-radius:13px;
 padding:14px; min-width:0; overflow:hidden }
h2 { font-size:14px; margin:0 0 10px }
.metrics { display:flex; flex-wrap:wrap; gap:14px; margin-bottom:8px }
.metric { min-width:85px }
.label { color:var(--muted); font-size:11px }
.value { font-size:19px; font-weight:650; font-variant-numeric:tabular-nums }
.chartbox { height:190px; position:relative }
.chartbox.small { height:165px }
.hint { color:var(--muted); font-size:11px; margin-top:8px; overflow-wrap:anywhere }
.core-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(28px,1fr));
 gap:7px; align-items:end; min-height:145px; padding:5px 0 }
.vbar-wrap { display:flex; flex-direction:column; align-items:center; gap:5px; min-width:0 }
.vbar { width:100%; max-width:25px; height:105px; background:#202c43; border-radius:5px;
 display:flex; align-items:flex-end; overflow:hidden }
.vbar-fill { width:100%; height:0%; background:var(--blue); border-radius:4px;
 transition:height .25s ease }
.vbar-fill.vram { background:var(--purple) }
.vbar-fill.clock { background:var(--orange) }
.vbar-label { color:var(--muted); font-size:10px; white-space:nowrap }
.vbar-value { font-size:10px; font-variant-numeric:tabular-nums }
.bar-single { display:flex; justify-content:center; align-items:flex-end; min-height:145px }
.bar-single .vbar { width:48px; max-width:48px; height:112px }
.bar-single .vbar-fill { background:var(--purple) }
@media(max-width:1050px) {
 .band-one,.band-two { grid-template-columns:repeat(2,minmax(0,1fr)) }
 .band-one .card:first-child,.band-two .card:nth-child(2) { grid-column:1/-1 }
}
@media(max-width:680px) {
 body { padding:10px }
 header { align-items:flex-start; flex-direction:column }
 .band-one,.band-two,.band-three { grid-template-columns:1fr }
 .band-one .card:first-child,.band-two .card:nth-child(2) { grid-column:auto }
 .chartbox { height:175px }
}
.llama-toggle {
  position:fixed;
  left:14px;
  top:14px;
  z-index:1002;
  border:1px solid var(--line);
  border-radius:9px;
  padding:9px 12px;
  color:var(--text);
  background:#1d2942;
  cursor:pointer;
  box-shadow:0 4px 18px #0005;
}

.llama-panel {
  position:fixed;
  z-index:1001;
  left:0;
  top:0;
  bottom:0;
  width:min(390px,92vw);
  overflow-y:auto;
  padding:64px 16px 20px;
  background:#10182a;
  border-right:1px solid var(--line);
  box-shadow:8px 0 30px #0006;
  transform:translateX(-105%);
  transition:transform .22s ease;
}

.llama-panel.open {
  transform:translateX(0);
}

.llama-panel h2 {
  margin:0 0 14px;
  font-size:17px;
}

.llama-section {
  margin:14px 0 6px;
  color:var(--blue);
  font-size:11px;
  font-weight:700;
  letter-spacing:.08em;
  text-transform:uppercase;
}

.llama-row {
  display:flex;
  justify-content:space-between;
  gap:12px;
  padding:6px 0;
  border-bottom:1px solid #27344d88;
  font-size:12px;
}

.llama-row span:first-child {
  color:var(--muted);
}

.llama-row span:last-child {
  text-align:right;
  overflow-wrap:anywhere;
}

.llama-state {
  color:var(--green);
  font-size:12px;
  margin-bottom:10px;
}

.llama-state.error {
  color:#fb923c;
}

.llama-model-row {
  display:flex;
  align-items:center;
  gap:8px;
  margin-bottom:10px;
}

.llama-model-row label {
  color:var(--muted);
  font-size:12px;
  white-space:nowrap;
}

.llama-model-row select {
  flex:1;
  min-width:0;
  background:#1d2942;
  color:var(--text);
  border:1px solid var(--line);
  border-radius:8px;
  padding:6px 8px;
  font-size:12px;
}

@media(max-width:760px) {
  .llama-toggle {
    left:10px;
    top:10px;
  }

  header {
    padding-left:86px;
  }
}

</style>
</head>
<body>
<button class="llama-toggle"
        id="llama-toggle"
        type="button"
        aria-controls="llama-panel"
        aria-expanded="false">
  LLAMA ▸
</button>

<aside class="llama-panel"
       id="llama-panel"
       aria-hidden="true">

  <h2>LLAMA.CPP MONITOR</h2>

  <div class="llama-model-row">
    <label for="llama-model-select">Модель</label>
    <select id="llama-model-select">
      <option value="">— нет данных —</option>
    </select>
  </div>

  <div class="llama-state" id="llama-state">
    Получение данных...
  </div>

  <div id="llama-data"></div>

  <div class="hint">
    Обновление каждые 2 секунды
  </div>

</aside>
<header>
<h1>SERVER MONITOR</h1>
<div class="status" id="status">● Подключение…</div>
</header>
<main>
 <section class="band band-one">
  <div class="card">
   <h2>CPU — загрузка по ядрам</h2>
   <div class="metrics"><div class="metric"><div class="label">Общая загрузка</div><div class="value" id="cpu-total">—</div></div></div>
   <div class="core-grid" id="cpu-cores"></div>
   <div class="hint" id="cpu-count"></div>
  </div>
  <div class="card">
   <h2>CPU — история загрузки</h2>
   <div class="metrics"><div class="metric"><div class="label">Температура</div><div class="value" id="cpu-temp">—</div></div></div>
   <div class="chartbox"><canvas id="cpu-chart"></canvas></div>
   <div class="chartbox"><canvas id="cpu-temp-chart"></canvas></div>
  </div>
  <div class="card">
   <h2>RAM — оперативная память</h2>
   <div class="metrics">
    <div class="metric"><div class="label">Используется</div><div class="value" id="ram-used">—</div></div>
    <div class="metric"><div class="label">Всего</div><div class="value" id="ram-total">—</div></div>
    <div class="metric"><div class="label">Загрузка</div><div class="value" id="ram-percent">—</div></div>
   </div>
   <div class="chartbox"><canvas id="ram-chart"></canvas></div>
  </div>
 </section>

 <section class="band band-two">
  <div class="card">
   <h2>VRAM — использование видеопамяти</h2>
   <div class="metrics"><div class="metric"><div class="label">Занято / всего</div><div class="value" id="gpu-vram">—</div></div></div>
   <div class="bar-single"><div class="vbar"><div class="vbar-fill vram" id="vram-bar"></div></div></div>
   <div class="hint" id="vram-percent">—</div>
  </div>
  <div class="card">
   <h2>GPU — график загрузки и VRAM</h2>
   <div class="metrics">
    <div class="metric"><div class="label">Загрузка GPU</div><div class="value" id="gpu-load">—</div></div>
    <div class="metric"><div class="label">Температура</div><div class="value" id="gpu-temp">—</div></div>
    <div class="metric"><div class="label">Мощность</div><div class="value" id="gpu-power">—</div></div>
   </div>
   <div class="chartbox small"><canvas id="gpu-chart"></canvas></div>
   <div class="hint" id="gpu-name">Ожидание данных NVIDIA…</div>
  </div>
  <div class="card">
   <h2>Частота видеопамяти</h2>
   <div class="metrics"><div class="metric"><div class="label">Текущая частота</div><div class="value" id="gpu-mem-clock">—</div></div></div>
   <div class="bar-single"><div class="vbar"><div class="vbar-fill clock" id="clock-bar"></div></div></div>
   <div class="hint" id="gpu-clock-max">Максимальная частота: —</div>
  </div>
 </section>

 <section class="band band-three">
  <div class="card">
   <h2>SSD — чтение и запись</h2>
   <div class="metrics">
    <div class="metric"><div class="label">Чтение</div><div class="value" id="disk-read">—</div></div>
    <div class="metric"><div class="label">Запись</div><div class="value" id="disk-write">—</div></div>
    <div class="metric"><div class="label">Свободно</div><div class="value" id="disk-free">—</div></div>
    <div class="metric"><div class="label">Всего</div><div class="value" id="disk-total">—</div></div>
   </div>
   <div class="chartbox"><canvas id="disk-chart"></canvas></div>
   <div class="hint" id="disk-info"></div>
  </div>
  <div class="card">
   <h2>Ethernet — сетевой трафик</h2>
   <div class="metrics">
    <div class="metric"><div class="label">Входящий</div><div class="value" id="net-recv">—</div></div>
    <div class="metric"><div class="label">Исходящий</div><div class="value" id="net-sent">—</div></div>
    <div class="metric"><div class="label">Интерфейс</div><div class="value" id="net-interface">—</div></div>
   </div>
   <div class="chartbox"><canvas id="net-chart"></canvas></div>
   <div class="hint" id="net-info"></div>
  </div>
 </section>
</main>
<script>
const KEEP=60, charts={};

const llamaPanel = document.getElementById('llama-panel');
const llamaToggle = document.getElementById('llama-toggle');

llamaToggle.addEventListener('click', () => {
  const opened = llamaPanel.classList.toggle('open');

  llamaToggle.setAttribute('aria-expanded', String(opened));
  llamaPanel.setAttribute('aria-hidden', String(!opened));

  llamaToggle.textContent = opened ? 'LLAMA ◂' : 'LLAMA ▸';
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
makeChart('cpu-temp-chart',[{label:'CPU °C',color:'#fb923c'}]);
makeChart('ram-chart',[{label:'RAM %',color:'#34d399'}],100);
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
  set('cpu-total',d.cpu.total.toFixed(1)+'%'); renderCores(d.cpu.cores);
  pushPoint('cpu-chart',[d.cpu.total],now);
  if(d.cpu.temp!=null){set('cpu-temp',d.cpu.temp.toFixed(1)+' °C');pushPoint('cpu-temp-chart',[d.cpu.temp],now);}
  else{set('cpu-temp','N/A');}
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
</script>
</body>
</html>
"""


def nvidia_stats():
    if not shutil.which("nvidia-smi"):
        return {"available": False, "error": "Команда nvidia-smi не найдена"}

    query = (
        "name,utilization.gpu,memory.used,memory.total,"
        "temperature.gpu,power.draw,clocks.current.memory,clocks.max.memory"
    )
    try:
        result = subprocess.run(
            ["nvidia-smi", f"--query-gpu={query}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=True
        )
        line = result.stdout.strip().splitlines()[0]
        fields = [x.strip() for x in line.split(",")]
        if len(fields) < 8:
            raise ValueError("Неожиданный формат ответа nvidia-smi")

        def number(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        load = number(fields[1])
        used_mb = number(fields[2])
        total_mb = number(fields[3])
        temp = number(fields[4])
        power = number(fields[5])
        memory_clock = number(fields[6])
        memory_clock_max = number(fields[7])

        if load is None or used_mb is None or total_mb is None:
            raise ValueError("NVIDIA вернула недоступные значения")

        return {
            "available": True,
            "name": fields[0],
            "load": load,
            "memory_used": used_mb * 1024**2,
            "memory_total": total_mb * 1024**2,
            "temperature": temp,
            "power": power,
            "memory_clock": memory_clock,
            "memory_clock_max": memory_clock_max,
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def cpu_temperature():
    """Температура CPU в °C через psutil.sensors_temperatures(), None если недоступна."""
    try:
        sensors = psutil.sensors_temperatures() or {}
    except Exception:
        return None

    readings = [
        entry.current
        for values in sensors.values()
        for entry in values
        if entry.current is not None
    ]
    if not readings:
        return None

    # Приоритет — специализированные CPU-датчики, иначе максимум по всем
    for name in ("coretemp", "k10temp", "zenpower"):
        for sensor_name, values in sensors.items():
            if name in sensor_name:
                temps = [e.current for e in values if e.current is not None]
                if temps:
                    return max(temps)

    return max(readings)


def disk_stats():
    global _last_disk_counters, _last_disk_time

    now = time.monotonic()
    all_counters = psutil.disk_io_counters(perdisk=True) or {}
    counters = all_counters.get(DISK_DEVICE)

    warning = None
    if counters is None:
        # Do not silently report another disk as the requested SSD.
        read_bps = write_bps = 0.0
        warning = f"Устройство {DISK_DEVICE} не найдено в disk I/O counters"
    else:
        with _disk_lock:
            if _last_disk_counters is None or _last_disk_time is None:
                read_bps = write_bps = 0.0
            else:
                elapsed = max(now - _last_disk_time, 0.001)
                read_bps = max(0, counters.read_bytes - _last_disk_counters.read_bytes) / elapsed
                write_bps = max(0, counters.write_bytes - _last_disk_counters.write_bytes) / elapsed
            _last_disk_counters = counters
            _last_disk_time = now

    try:
        usage = psutil.disk_usage(DISK_MOUNTPOINT)
        total, free = usage.total, usage.free
    except Exception as exc:
        total = free = 0
        warning = (warning + "; " if warning else "") + f"disk_usage: {exc}"

    return {
        "device": DISK_DEVICE,
        "mountpoint": DISK_MOUNTPOINT,
        "read_bytes_sec": read_bps,
        "write_bytes_sec": write_bps,
        "total": total,
        "free": free,
        "warning": warning,
    }


def network_stats():
    """Aggregate traffic over active non-loopback interfaces."""
    global _last_net_counters, _last_net_time
    now = time.monotonic()
    counters = psutil.net_io_counters(pernic=True) or {}
    selected = {
        name: value for name, value in counters.items()
        if name != "lo" and not name.startswith(("docker", "veth", "br-", "virbr"))
    }
    recv = sum(value.bytes_recv for value in selected.values())
    sent = sum(value.bytes_sent for value in selected.values())
    names = sorted(selected)
    with _net_lock:
        if _last_net_counters is None or _last_net_time is None:
            recv_bps = sent_bps = 0.0
        else:
            elapsed = max(now - _last_net_time, 0.001)
            recv_bps = max(0, recv - _last_net_counters[0]) / elapsed
            sent_bps = max(0, sent - _last_net_counters[1]) / elapsed
        _last_net_counters = (recv, sent)
        _last_net_time = now
    return {
        "interface": ", ".join(names) if names else None,
        "recv_bytes_sec": recv_bps,
        "sent_bytes_sec": sent_bps,
        "warning": None if names else "Активные сетевые интерфейсы не найдены"
    }



def human_bytes(value):
    try:
        return f"{int(value) / 1024**3:.2f} GiB"
    except (TypeError, ValueError):
        return "—"


_llama_metric_keys = (
    "pp_tps",
    "tg_tps",
    "prompt_tokens",
    "generated_tokens",
    "requests_processing",
    "mtp_acceptance",
    "mtp_gen_tokens",
    "mtp_acc_tokens",
    "mtp_mean_len",
)


def _llama_http_get(path, timeout=3):
    request = urllib.request.Request(
        LLAMA_SWAP_URL + path,
        headers={"User-Agent": "ubuntu-hardware-monitor"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def _parse_prometheus(text):
    """Значения llamacpp:<metric> из текста Prometheus."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(
            r"^([A-Za-z0-9_:]+)(?:\{[^}]*\})?\s+([-+0-9.eE]+)", line
        )
        if not match:
            continue
        try:
            values[match.group(1)] = float(match.group(2))
        except ValueError:
            pass
    return values


def _llama_models():
    """Список моделей из llama-swap /v1/models."""
    payload = json.loads(_llama_http_get("/v1/models"))
    models = payload.get("data") if isinstance(payload, dict) else payload
    entries = []
    for model in models or []:
        if not isinstance(model, dict) or not model.get("id"):
            continue
        status = model.get("status") or {}
        entries.append({
            "id": model["id"],
            "status": status.get("value") or "unknown",
            "model": model,
        })
    return entries


def _llama_pick(entries, requested):
    """Выбор модели: запрошенная → LLAMA_MODEL_ID → первая загруженная.

    Явно запрошенная модель, которой нет в списке, не подменяется.
    """
    if requested:
        for entry in entries:
            if entry["id"] == requested:
                return entry
        return None
    for entry in entries:
        if entry["id"] == LLAMA_MODEL_ID:
            return entry
    for entry in entries:
        if entry["status"] == "loaded":
            return entry
    return None


def _llama_metrics(model_id):
    """Производительность и MTP из llama-swap /metrics?model=<id>."""
    text = _llama_http_get(
        "/metrics?model=" + urllib.parse.quote(model_id)
    )
    values = _parse_prometheus(text)

    def metric(name):
        return values.get("llamacpp:" + name)

    result = {key: "—" for key in _llama_metric_keys}

    pp = metric("prompt_tokens_seconds")
    tg = metric("predicted_tokens_seconds")
    if pp is not None:
        result["pp_tps"] = f"{pp:.1f}"
    if tg is not None:
        result["tg_tps"] = f"{tg:.1f}"

    prompt_tokens = metric("prompt_tokens_total")
    if prompt_tokens is not None:
        result["prompt_tokens"] = str(int(prompt_tokens))

    predicted = metric("tokens_predicted_total")
    if predicted is not None:
        result["generated_tokens"] = str(int(predicted))

    draft_tokens = metric("spec_decode_num_draft_tokens_total")
    if draft_tokens is not None:
        result["mtp_gen_tokens"] = str(int(draft_tokens))

    accepted = metric("spec_decode_num_accepted_tokens_total")
    if accepted is not None:
        result["mtp_acc_tokens"] = str(int(accepted))

    drafts = metric("spec_decode_num_drafts_total")
    if accepted is not None:
        if drafts:
            # Средняя длина принятия: сколько токенов принимается за шаг
            result["mtp_mean_len"] = f"{accepted / drafts:.2f}"
        if draft_tokens:
            # Доля принятых draft-токенов
            result["mtp_acceptance"] = f"{accepted / draft_tokens * 100:.1f}%"

    processing = metric("requests_processing")
    if processing is not None:
        result["requests_processing"] = str(int(processing))

    return result


def parse_llama_monitor(model_id=None):
    """Данные о llama.cpp из llama-swap HTTP API.

    Источники: GET /v1/models (модели и информация о них) и
    GET /metrics?model=<id> (метрики производительности и MTP).
    При сбое HTTP отдаются последние успешные значения из кэша,
    чтобы панель не пустела во время свопов/перезагрузок моделей.
    """
    global _llama_last_good

    result = {
        "service": "unknown",
        "model_name": "—",
        "model_quant": "—",
        "architecture": "—",
        "n_ctx": "—",
        "n_ctx_train": "—",
        "n_params": "—",
        "model_size": "—",
        "model_status": "—",
        "models": [],
        "pp_tps": "—",
        "prompt_tokens": "—",
        "tg_tps": "—",
        "generated_tokens": "—",
        "requests_processing": "—",
        "mtp_acceptance": "—",
        "mtp_gen_tokens": "—",
        "mtp_acc_tokens": "—",
        "mtp_mean_len": "—",
    }

    # Статус службы
    try:
        service = subprocess.run(
            ["systemctl", "is-active", "llama.service"],
            capture_output=True,
            text=True,
            timeout=3
        )

        result["service"] = service.stdout.strip() or "unknown"

    except Exception:
        pass

    # Список моделей из llama-swap
    entries = None

    try:
        entries = _llama_models()
        result["models"] = [
            {"id": entry["id"], "status": entry["status"]}
            for entry in entries
        ]

    except Exception as exc:
        result["error"] = f"llama-swap недоступен ({LLAMA_SWAP_URL}): {exc}"

    requested = (model_id or "").strip()
    entry = _llama_pick(entries, requested) if entries else None

    if entries is not None and requested and entry is None:
        result["error"] = f"Модель «{requested}» не найдена в llama-swap"

    if entry is None:
        if requested:
            # Явно запрошенная модель не найдена — ничего не подменяем
            return result

        # Авто-выбор не удался (список недоступен или модели не
        # загружены) — отдаём последние успешные значения из кэша.
        with _llama_cache_lock:
            cached = dict(_llama_last_good or {})

        if cached:
            for key, value in cached.items():
                result[key] = value
            result["stale"] = True
        elif not result.get("error"):
            result["error"] = "Загруженная модель не найдена"

        return result

    # Информация о модели
    model = entry["model"]
    meta = model.get("meta") or {}

    result["model_name"] = model.get("id") or "—"
    result["model_status"] = entry["status"]

    modalities = (model.get("architecture") or {}).get("input_modalities")
    if isinstance(modalities, list):
        result["architecture"] = ", ".join(modalities) or "—"
    else:
        result["architecture"] = modalities or "—"
    result["model_quant"] = meta.get("ftype") or "—"

    for key in ("n_ctx", "n_ctx_train", "n_params"):
        if meta.get(key) is not None:
            result[key] = meta[key]

    result["model_size"] = human_bytes(meta.get("size"))

    # Метрики производительности и MTP — только для загруженной модели
    if entry["status"] != "loaded":
        return result

    try:
        result.update(_llama_metrics(entry["id"]))
        snapshot = {
            key: value for key, value in result.items()
            if key not in ("error", "models", "service", "stale")
        }
        with _llama_cache_lock:
            _llama_cache[entry["id"]] = dict(snapshot)
            _llama_last_good = dict(snapshot)

    except Exception as exc:
        with _llama_cache_lock:
            cached = _llama_cache.get(entry["id"]) or _llama_last_good or {}

        for key in _llama_metric_keys:
            if cached.get(key) is not None:
                result[key] = cached[key]

        result["stale"] = True
        result["error"] = (
            f"Метрики модели «{entry['id']}» не получены: {exc}"
        )

    return result


@app.get("/api/llama")
def api_llama():
    model_id = request.args.get("model")
    return jsonify(parse_llama_monitor(model_id))


@app.get("/")
def index():
    return render_template_string(HTML)


@app.get("/api/stats")
def api_stats():
    vm = psutil.virtual_memory()
    per_core = psutil.cpu_percent(interval=None, percpu=True)
    total_cpu = sum(per_core) / len(per_core) if per_core else 0.0

    return jsonify({
        "cpu": {"total": total_cpu, "cores": per_core, "temp": cpu_temperature()},
        "ram": {"used": vm.used, "total": vm.total, "available": vm.available,
                "percent": vm.percent},
        "gpu": nvidia_stats(),
        "disk": disk_stats(),
        "network": network_stats(),
        "timestamp": time.time(),
    })


if __name__ == "__main__":
    print(f"Dashboard: http://0.0.0.0:{PORT}")
    print(f"Disk device: {DISK_DEVICE}; mountpoint: {DISK_MOUNTPOINT}")
    print(f"llama-swap: {LLAMA_SWAP_URL} (model: {LLAMA_MODEL_ID or 'auto'})")
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
