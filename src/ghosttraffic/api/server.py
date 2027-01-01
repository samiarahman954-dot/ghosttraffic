from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from ghosttraffic.api.routes import router
from ghosttraffic.db.models import Base
from ghosttraffic.db.session import get_engine
from ghosttraffic.obs.logs import install_handler, log_bus
from ghosttraffic.obs.metrics_prom import prom
from ghosttraffic.postback import postback_router
from ghosttraffic.security.auth import api_token

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
install_handler()


def _ensure_playwright_chromium() -> None:
    """Install Patchright's chromium if it's missing. Patchright is a
    Playwright-compatible fork with binary-level stealth patches
    (JA3-correct TLS, CDP leak defences, no sourceURL tells).

    Multiple strategies, in order of preference:
      1. Bundled: when GT_PLAYWRIGHT_BUNDLED=1 (set by backend_entry.py
         for PyInstaller builds), skip entirely — chromium ships inside
         the installer.
      2. Normal python: shell out to `python -m patchright install chromium`.
      3. Frozen (PyInstaller): invoke patchright's node driver directly.
    """
    marker = Path.home() / ".ghosttraffic" / ".pw_installed"
    if os.environ.get("GT_PLAYWRIGHT_BUNDLED") == "1":
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("bundled-patchright")
        return
    if marker.exists():
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    try:
        if getattr(sys, "frozen", False):
            # Frozen: use patchright's node driver directly.
            from patchright._impl._driver import compute_driver_executable  # type: ignore
            driver_exe, driver_cli = compute_driver_executable()
            subprocess.run([str(driver_exe), str(driver_cli),
                            "install", "chromium"], check=True, timeout=600)
        else:
            subprocess.run(
                [sys.executable, "-m", "patchright", "install", "chromium"],
                check=True, timeout=600,
            )
        marker.write_text("ok-patchright")
    except Exception as e:
        log.warning("patchright install failed: %r (sessions will error "
                    "until a chromium is installed manually)", e)


@asynccontextmanager
async def _lifespan(_: FastAPI):
    # Order matters: token first (so Electron's preload sees it the moment
    # the port opens), then DB schema, then optional chromium install.
    # Install the debug log handler ASAP so even init-time warnings reach
    # the Debug tab.
    try:
        from ghosttraffic.obs.debug import install_log_handler
        install_log_handler()
    except Exception:
        pass
    try:
        api_token()
    except Exception as e:
        log.warning("api_token init failed: %r", e)
    try:
        Base.metadata.create_all(get_engine())
    except Exception as e:
        log.exception("DB schema create failed")
        try:
            from ghosttraffic.obs import debug as _dbg
            _dbg.record_exception(e, source="backend",
                kind="db_schema_create_failed",
                detail={"url": "set via DATABASE_URL env"})
        except Exception:
            pass
    _ensure_playwright_chromium()
    # Cron runner — maintenance jobs so chef never has to click Housekeep,
    # Guard Sweep, or trigger a DB backup. Jobs register themselves and the
    # runner loops until lifespan tear-down.
    try:
        from ghosttraffic.scheduler.cron import cron, is_enabled
        if is_enabled():
            from ghosttraffic.scheduler.maintenance import (
                job_housekeep, job_guard_sweep, job_db_backup,
                job_age_nursery,
            )
            from ghosttraffic.scheduler.maintenance import (
                job_profile_restock, job_weekly_report, job_db_vacuum,
                job_leak_guard, job_prune_traces, job_session_archive,
                job_scrub_blocked_sites)
            cron.register("housekeep",       3600,  job_housekeep)
            cron.register("guard_sweep",     1800,  job_guard_sweep)
            cron.register("db_backup",       86400, job_db_backup)
            cron.register("age_nursery",     3600,  job_age_nursery)
            cron.register("profile_restock", 21600, job_profile_restock)
            cron.register("weekly_report",   604800, job_weekly_report)
            # v0.12.57: weekly VACUUM keeps SQLite's .db file from
            # accumulating dead pages. Runs at startup + every 7d so
            # chef's disk doesn't creep up over months of sessions.
            cron.register("db_vacuum",       604800, job_db_vacuum)
            cron.register("leak_guard_scan", 86400,  job_leak_guard)
            cron.register("prune_traces",    21600, job_prune_traces)
            cron.register("session_archive", 86400, job_session_archive)
            cron.register("scrub_blocked_sites", 86400, job_scrub_blocked_sites)
            await cron.start()
            log.info("cron runner active with 11 maintenance jobs")
            # v0.12.175 — immediate housekeep on startup so old
            # Safari/Firefox profiles from pre-v171 are retired the
            # moment chef installs this build; without this chef
            # would wait up to 1h for the first scheduled housekeep.
            try:
                await job_housekeep()
            except Exception as e:
                log.debug("startup housekeep pre-run failed: %r", e)
    except Exception as e:
        log.exception("cron bootstrap failed")
    try:
        yield
    finally:
        try:
            from ghosttraffic.scheduler.cron import cron
            await cron.stop()
        except Exception:
            pass


app = FastAPI(title="GhostTraffic API", version="0.10.5", lifespan=_lifespan)
# v0.12.57: CORS tightened. Only the Electron renderer (file:// or
# app:// in production, http://localhost:* in dev) and Vite dev server
# are allowed to call the API. Any arbitrary browser tab chef happens
# to visit can no longer hit /scheduler/start even if the token leaks.
# allow_origin_regex covers every localhost port variant so the dev
# server works whichever port Vite picks.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "file://",                 # Electron prod: renderer loads via file://
        "app://.",                 # Electron app:// scheme
        "http://localhost",        # dev
        "http://127.0.0.1",
    ],
    allow_origin_regex=r"^(file://|app://|http://(localhost|127\.0\.0\.1)(:\d+)?)$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-GT-Token"],
)
app.include_router(router)
# Postback receiver is deliberately mounted at the root (no auth token) so
# Adsterra can hit /postback/<cid> directly; integrity is enforced by HMAC sig.
app.include_router(postback_router)

# Export/import router — moves chef's whole setup between PCs.
from ghosttraffic.api.portability import portability_router  # noqa: E402
app.include_router(portability_router)

# One-click preset router — chef presses "Apply Preset" and everything
# recommended gets set at once.
from ghosttraffic.api.presets import presets_router  # noqa: E402
app.include_router(presets_router)

from ghosttraffic.api.flow import flow_router  # noqa: E402
app.include_router(flow_router)

from ghosttraffic.api.settings_routes import settings_router
app.include_router(settings_router)


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics() -> str:
    return prom.render()


@app.websocket("/ws/logs")
async def ws_logs(ws: WebSocket) -> None:
    await ws.accept()
    # Token enforcement for WS: expects ?token=... since browsers can't
    # send Authorization on a WebSocket upgrade cleanly.
    want = os.environ.get("GT_API_TOKEN") or _file_token()
    if want:
        got = ws.query_params.get("token", "")
        if got != want:
            await ws.close(code=4401)
            return
    q = await log_bus.subscribe()
    try:
        while True:
            rec = await q.get()
            await ws.send_json(rec)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.warning("ws_logs: %r", e)
    finally:
        await log_bus.unsubscribe(q)


def _file_token() -> str:
    p = Path.home() / ".ghosttraffic" / "api_token"
    return p.read_text().strip() if p.exists() else ""


def _find_free_port(start: int, span: int = 13) -> int:
    """Try `start` first; if taken, walk up to `start + span - 1`. Picks
    the first port a bind() succeeds on so uvicorn doesn't later crash
    with [Errno 98] mid-start. 13 slots: 8787 → 8799."""
    import socket
    for offset in range(span):
        candidate = start + offset
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", candidate))
            return candidate
        except OSError:
            continue
    raise RuntimeError(
        f"Could not find a free port in range {start}-{start+span-1}. "
        "Another GhostTraffic may already be running — close it and retry."
    )


def _write_port_file(port: int) -> None:
    """Tell the Electron shell which port we actually picked. The shell
    reads ~/.ghosttraffic/port once the probe loop starts and connects
    to whichever port is there — no hardcoded fallback, no 120s timeout."""
    try:
        p = Path.home() / ".ghosttraffic" / "port"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(port))
    except Exception as e:
        log.warning("could not write port file: %r", e)


def run() -> None:
    requested = int(os.environ.get("GT_API_PORT", "8787"))
    port = _find_free_port(requested)
    if port != requested:
        log.warning("port %d busy, using %d instead", requested, port)
    _write_port_file(port)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    run()
