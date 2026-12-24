#!/usr/bin/env python3
"""
Simple Ubuntu hardware dashboard:
CPU per-core, NVIDIA GPUs (VRAM, load, memory clock), RAM, SSD I/O and Ethernet traffic.

Install:
  sudo apt update
  sudo apt install -y python3-venv
  python3 -m venv .venv
  .venv/bin/pip install flask psutil
  python3 ubuntu_hardware_monitor.py

Optional:
  DISK_DEVICE=sda DISK_MOUNTPOINT=/ PORT=8080 python3 ubuntu_hardware_monitor.py
  LLAMA_SWAP_URL=http://192.168.0.27:3000 LLAMA_MODEL_ID=qwen4-35B-A3B-UD-IQ4_XS python3 ubuntu_hardware_monitor.py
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
from flask import Flask, jsonify, render_template, request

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


def nvidia_stats():
    """Статистика по всем NVIDIA GPU: nvidia-smi выдаёт по строке CSV на GPU."""
    if not shutil.which("nvidia-smi"):
        return {"available": False, "error": "Команда nvidia-smi не найдена", "gpus": []}

    query = (
        "name,utilization.gpu,memory.used,memory.total,"
        "temperature.gpu,power.draw,clocks.current.memory,clocks.max.memory"
    )
    try:
        result = subprocess.run(
            ["nvidia-smi", f"--query-gpu={query}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=True
        )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if not lines:
            raise ValueError("nvidia-smi не вернула данных о GPU")

        def number(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        gpus = []
        for index, line in enumerate(lines):
            fields = [x.strip() for x in line.split(",")]
            if len(fields) < 8:
                continue  # битую строку пропускаем, остальные GPU не теряем

            load = number(fields[1])
            used_mb = number(fields[2])
            total_mb = number(fields[3])
            if load is None or used_mb is None or total_mb is None:
                continue

            gpus.append({
                "index": index,
                "name": fields[0],
                "load": load,
                "memory_used": used_mb * 1024**2,
                "memory_total": total_mb * 1024**2,
                "temperature": number(fields[4]),
                "power": number(fields[5]),
                "memory_clock": number(fields[6]),
                "memory_clock_max": number(fields[7]),
            })

        if not gpus:
            raise ValueError("Неожиданный формат ответа nvidia-smi")

        return {"available": True, "count": len(gpus), "gpus": gpus}
    except Exception as exc:
        return {"available": False, "error": str(exc), "gpus": []}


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


def cpu_frequency():
    """Текущая частота CPU в МГц через psutil.cpu_freq(), None если недоступна."""
    try:
        freq = psutil.cpu_freq()
    except Exception:
        return None
    return freq.current if freq else None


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
    return render_template("index.html")


@app.get("/api/stats")
def api_stats():
    vm = psutil.virtual_memory()
    per_core = psutil.cpu_percent(interval=None, percpu=True)
    total_cpu = sum(per_core) / len(per_core) if per_core else 0.0

    return jsonify({
        "cpu": {"total": total_cpu, "cores": per_core, "temp": cpu_temperature(),
                "freq": cpu_frequency()},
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
