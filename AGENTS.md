# AGENTS.md

Flask dashboard for a Linux (Ubuntu) server: CPU/RAM, NVIDIA GPU (VRAM, memory clock), SSD I/O, Ethernet traffic, plus a llama.cpp panel fed by a llama-swap service. All server logic lives in `ubuntu_hardware_monitor.py`; the UI is split into `templates/index.html`, `static/style.css`, and `static/app.js`.

## Layout

- `ubuntu_hardware_monitor.py` — metrics collection, llama-swap client, routes.
- `templates/index.html` — dashboard markup only; no Jinja variables except `url_for` for the static assets.
- `static/style.css` — all styles.
- `static/app.js` — Chart.js charts, 2 s polling of `/api/stats` and `/api/llama`, LLAMA panel rendering.
- `templates/` and `static/` must stay next to `ubuntu_hardware_monitor.py` (Flask resolves them relative to the module).

## Run

```sh
pip install flask psutil
python3 ubuntu_hardware_monitor.py
```

- There is no `requirements.txt`; `flask` and `psutil` are the only third-party deps.
- No tests, lint, or CI. Verify by running the app and hitting endpoints.

## Endpoints

- `GET /` — dashboard UI (Chart.js from CDN, polls every 2 s). UI text is Russian, in `templates/index.html` and `static/app.js`.
- `GET /api/stats` — CPU/RAM/GPU/disk/network JSON.
- `GET /api/llama` — llama-swap data; optional `?model=<id>` selects a model.

## Environment variables

- `PORT` — default `8080`.
- `DISK_DEVICE` (default `sda`), `DISK_MOUNTPOINT` (default `/`).
- `LLAMA_SWAP_URL` — default is a hardcoded LAN IP `http://192.168.0.27:3000`; override per host.
- `LLAMA_MODEL_ID` — default auto-pick: explicitly requested model (not substituted if missing) → `LLAMA_MODEL_ID` → first `loaded` model.

## Gotchas

- External subprocess calls (all timeout 3 s, failures degrade gracefully, never crash the app):
  - `nvidia-smi --query-gpu=... --format=csv,noheader,nounits` (парсится по строке CSV на каждый GPU; `/api/stats` отдаёт массив `gpu.gpus`, битые строки пропускаются).
  - `systemctl is-active llama.service` for the llama panel service status.
- llama-swap integration: `GET /v1/models` (model list + meta) and `GET /metrics?model=<id>` (Prometheus text; metrics are `llamacpp:<name>`, e.g. `prompt_tokens_seconds`, `spec_decode_num_accepted_tokens_total` for MTP stats).
- Disk and network I/O rates are deltas between consecutive `/api/stats` calls (thread-locked); the first call returns 0.
- llama-swap results are cached: on HTTP failure or model swap the last good values are served with `stale: true` so the panel doesn't blink empty. Don't remove this caching without replacing it.
- The app is intended to run unattended on the monitored server (systemd-style), not in dev mode: `app.run(..., debug=False, threaded=True)`.
