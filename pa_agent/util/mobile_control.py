"""Mobile control backend: market fetch, headless AI analysis jobs, Self-Evolving proxy."""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pa_agent.util import mobile_trading

logger = logging.getLogger(__name__)

SE_BASE = "http://127.0.0.1:8777"
_FETCH_LOCK = threading.Lock()
_FETCH_CACHE: dict[str, Any] = {}
_SYMBOL_CACHE: dict[str, tuple[float, list[str]]] = {}
_JOB_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_ACTIVE_JOB: str | None = None
_JOB_STAGES = {
    "Stage1Started": "阶段一分析中",
    "Stage1Retry": "阶段一重试",
    "Stage1Done": "阶段一完成",
    "Stage2Started": "阶段二分析中",
    "Stage2Retry": "阶段二重试",
    "Stage2Done": "阶段二完成",
    "RecordSaved": "记录已保存",
    "Stage1Failed": "阶段一失败",
    "Stage2Failed": "阶段二失败",
    "Cancelled": "已取消",
}


def _http_json(url: str, *, method: str = "GET", body: Any = None,
               headers: dict[str, str] | None = None, timeout: float = 20.0) -> dict[str, Any]:
    data = None
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    elif method.upper() in ("POST", "PUT", "DELETE"):
        data = b""
    req = Request(url, data=data, headers=hdrs, method=method.upper())
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw else {}
    except HTTPError as exc:
        text = ""
        try:
            text = exc.read().decode("utf-8", "replace")[:400]
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(f"HTTP {exc.code}: {text or exc.reason}") from exc
    except URLError as exc:
        raise RuntimeError(f"服务不可达：{exc.reason}") from exc


# ── Self-Evolving proxy ──────────────────────────────────────────────────────

def se_markets() -> dict[str, Any]:
    try:
        data = _http_json(f"{SE_BASE}/api/markets", timeout=8)
        if isinstance(data, dict):
            data.setdefault("ok", True)
        return data
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "markets": [], "active": None}


def se_toggle(market_id: str | None = None) -> dict[str, Any]:
    data = se_markets()
    if data.get("ok") is False or "markets" not in data:
        raise RuntimeError(data.get("error") or "Self-Evolving 服务未运行")
    markets = data.get("markets") or []
    active = data.get("active")
    ids = [str(m.get("id")) for m in markets if isinstance(m, dict)]
    if not markets:
        res = _http_json(f"{SE_BASE}/api/toggle", method="POST", body={})
        return {"ok": True, "result": res, "markets": se_markets()}
    target = str(market_id or active or "")
    if target not in ids:
        raise ValueError(f"市场 {target} 不存在")
    if len(markets) == 1 or target == active:
        res = _http_json(f"{SE_BASE}/api/toggle", method="POST", body={},
                         headers={"X-Market-Id": target} if len(markets) > 1 else None)
    else:
        _http_json(f"{SE_BASE}/api/markets/{target}/select", method="POST", body={})
        try:
            res = _http_json(f"{SE_BASE}/api/toggle", method="POST", body={},
                             headers={"X-Market-Id": target})
        finally:
            try:
                _http_json(f"{SE_BASE}/api/markets/{active}/select", method="POST", body={})
            except Exception:  # noqa: BLE001
                pass
    return {"ok": True, "result": res, "markets": se_markets()}


# ── Market data ──────────────────────────────────────────────────────────────

def market_sources() -> list[dict[str, Any]]:
    from pa_agent.data.factory import (
        data_source_label,
        default_symbol_for_kind,
        normalize_data_source_kind,
    )

    kinds = [
        "binance_futures", "binance_futures_testnet", "mt5", "tradingview",
        "eastmoney_futures", "tushare", "ashare", "akshare", "yfinance",
    ]
    return [
        {"kind": k, "label": data_source_label(k), "default_symbol": default_symbol_for_kind(k)}
        for k in kinds if normalize_data_source_kind(k) == k
    ]


def _default_symbol(source: str) -> str:
    from pa_agent.data.factory import default_symbol_for_kind

    return default_symbol_for_kind(source)


def _normalize_symbol(source: str, symbol: str) -> str:
    from pa_agent.data.market_defaults import normalize_binance_futures_symbol

    raw = str(symbol or "").strip()
    if source in ("binance_futures", "binance_futures_testnet"):
        return normalize_binance_futures_symbol(raw) or raw.upper()
    return raw or _default_symbol(source)


def market_symbols(source: str) -> dict[str, Any]:
    from pa_agent.data.factory import create_data_source, normalize_data_source_kind

    kind = normalize_data_source_kind(source)
    now = time.time()
    cached = _SYMBOL_CACHE.get(kind)
    if cached and now - cached[0] < 300:
        return {"ok": True, "source": kind, "symbols": cached[1]}
    ds = None
    try:
        ds = create_data_source(kind)
        symbols = [str(x) for x in ds.list_symbols() if str(x).strip()]
    except Exception as exc:  # noqa: BLE001
        logger.debug("list_symbols failed for %s: %s", kind, exc)
        symbols = []
    finally:
        if ds is not None:
            try:
                ds.disconnect()
            except Exception:  # noqa: BLE001
                pass
    if not symbols:
        symbols = [_default_symbol(kind)]
    _SYMBOL_CACHE[kind] = (now, symbols)
    return {"ok": True, "source": kind, "symbols": symbols}


def _save_last_market(source: str, symbol: str, timeframe: str) -> None:
    try:
        from pa_agent.config.paths import SETTINGS_JSON_PATH
        from pa_agent.config.settings import load_settings, save_settings

        s = load_settings(SETTINGS_JSON_PATH)
        g = s.general
        if (g.last_data_source, g.last_symbol, g.last_timeframe) != (source, symbol, timeframe):
            g.last_data_source = source
            g.last_symbol = symbol
            g.last_timeframe = timeframe
            save_settings(s, SETTINGS_JSON_PATH)
    except Exception as exc:  # noqa: BLE001
        logger.debug("save_last_market failed: %s", exc)


def fetch_market_data(source: str, symbol: str, timeframe: str, bars: int = 100) -> dict[str, Any]:
    from pa_agent.data.factory import create_data_source, normalize_data_source_kind
    from pa_agent.data.snapshot import INDICATOR_WARMUP_BARS, build_analysis_frame

    kind = normalize_data_source_kind(source)
    sym = _normalize_symbol(kind, symbol)
    tf = str(timeframe or "15m").strip()
    try:
        n = max(20, min(500, int(bars)))
    except (TypeError, ValueError) as exc:
        raise ValueError("K线数量无效") from exc
    fetch_n = min(1500, n + INDICATOR_WARMUP_BARS + 10)
    ds = create_data_source(kind)
    try:
        if kind == "tradingview":
            from pa_agent.data.tradingview import TradingViewSource

            if isinstance(ds, TradingViewSource):
                try:
                    from pa_agent.config.paths import SETTINGS_JSON_PATH
                    from pa_agent.config.settings import load_settings

                    saved = getattr(load_settings(SETTINGS_JSON_PATH).general, "last_tradingview_exchange", "") or ""
                    ds.set_exchange(saved)
                except Exception:  # noqa: BLE001
                    pass
        ds.connect()
        ds.subscribe(sym, tf)
        raw = list(ds.latest_snapshot(fetch_n))
    finally:
        try:
            ds.unsubscribe()
        except Exception:  # noqa: BLE001
            pass
        try:
            ds.disconnect()
        except Exception:  # noqa: BLE001
            pass
    if not raw:
        raise ValueError("未获取到 K 线数据")
    now_ms = int(time.time() * 1000)
    frame = build_analysis_frame(raw, n, sym, tf, now_ms=now_ms)
    if frame is None:
        raise ValueError(f"数据不足，无法构建 {n} 根已收盘 K 线快照")
    newest = frame.bars[0]
    ema = frame.indicators.ema20[0] if frame.indicators.ema20 else None
    atr = frame.indicators.atr14[0] if frame.indicators.atr14 else None
    latest_price = float(raw[0].close)
    preview = {
        "fetch_id": uuid.uuid4().hex[:12],
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": kind,
        "symbol": sym,
        "timeframe": tf,
        "bars": n,
        "latest_price": round(latest_price, 8),
        "last_close": round(float(newest.close), 8),
        "last_bar_time": datetime.fromtimestamp(newest.ts_open / 1000.0).strftime("%Y-%m-%d %H:%M"),
        "ema20": round(float(ema), 6) if ema is not None and ema == ema else None,
        "atr14": round(float(atr), 6) if atr is not None and atr == atr else None,
        "high": round(float(newest.high), 8),
        "low": round(float(newest.low), 8),
        "volume": round(float(newest.volume), 4),
    }
    with _FETCH_LOCK:
        _FETCH_CACHE.clear()
        _FETCH_CACHE.update({
            "ts": time.time(),
            "preview": preview,
            "frame": frame,
            "source": kind,
            "symbol": sym,
            "timeframe": tf,
            "bars": n,
        })
    _save_last_market(kind, sym, tf)
    return preview


# ── Headless AI analysis jobs ────────────────────────────────────────────────

def _build_orchestrator():
    from pa_agent.config.paths import (
        EXPERIENCE_DIR,
        PROMPT_DIR,
        RECORDS_PENDING_DIR,
        SETTINGS_JSON_PATH,
    )
    from pa_agent.config.settings import load_settings
    from pa_agent.ai.client_factory import create_ai_client
    from pa_agent.ai.prompt_assembler import PromptAssembler
    from pa_agent.ai.router import route_strategy_files
    from pa_agent.ai.json_validator import JsonValidator
    from pa_agent.records.pending_writer import PendingWriter
    from pa_agent.records.experience_reader import ExperienceReader
    from pa_agent.orchestrator.two_stage import TwoStageOrchestrator

    settings = load_settings(SETTINGS_JSON_PATH)
    log = logging.getLogger("pa_agent.mobile_analysis")
    client = create_ai_client(settings.provider, logger_=log)
    exp_reader = ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=log)
    assembler = PromptAssembler(PROMPT_DIR, exp_reader, prompt_settings=settings.prompt)
    validator = JsonValidator(settings)
    pending = PendingWriter(RECORDS_PENDING_DIR, None, log, api_key=settings.provider.api_key)
    orch = TwoStageOrchestrator(
        client=client,
        assembler=assembler,
        router=route_strategy_files,
        validator=validator,
        pending_writer=pending,
        exp_reader=exp_reader,
        settings=settings,
    )
    return orch


def _job_update(job_id: str, **fields: Any) -> None:
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job.update(fields)
            job["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")


def _cached_frame(source: str, symbol: str, timeframe: str, bars: int):
    with _FETCH_LOCK:
        c = dict(_FETCH_CACHE)
    if (
        c.get("frame") is not None
        and c.get("source") == source
        and c.get("symbol") == symbol
        and c.get("timeframe") == timeframe
        and c.get("bars") == bars
        and time.time() - float(c.get("ts") or 0) < 600
    ):
        return c["frame"]
    return None


def _run_analysis_job(job_id: str, source: str, symbol: str, timeframe: str, bars: int) -> None:
    global _ACTIVE_JOB
    try:
        from pa_agent.util.threading import CancelToken

        _job_update(job_id, status="running", stage="获取行情数据")
        frame = _cached_frame(source, symbol, timeframe, bars)
        if frame is None:
            preview = fetch_market_data(source, symbol, timeframe, bars)
            frame = _cached_frame(source, symbol, timeframe, bars)
            _job_update(job_id, symbol=preview.get("symbol"), timeframe=timeframe)
        if frame is None:
            raise RuntimeError("无法构建分析快照")
        _job_update(job_id, stage="初始化分析引擎")
        orch = _build_orchestrator()
        cancel = CancelToken()

        def on_event(ev) -> None:
            name = getattr(ev, "name", str(ev))
            label = _JOB_STAGES.get(name, name)
            with _JOB_LOCK:
                job = _JOBS.get(job_id)
                if job is not None:
                    job["stage"] = label
                    job["events"].append({"ts": time.strftime("%H:%M:%S"), "event": name, "label": label})
                    job["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

        record = orch.submit(frame, cancel, on_event)
        decision = getattr(record, "stage2_decision", None) or {}
        result = {
            "symbol": getattr(frame, "symbol", symbol),
            "timeframe": getattr(frame, "timeframe", timeframe),
            "record_id": getattr(record, "record_id", None) or getattr(record, "id", None),
            "stage2_decision": decision,
            "exception": getattr(record, "exception", None),
        }
        _job_update(job_id, status="done", stage="分析完成", result=result)
    except Exception as exc:  # noqa: BLE001
        logger.exception("mobile analysis job failed")
        _job_update(job_id, status="error", stage="分析失败", error=str(exc))
    finally:
        with _JOB_LOCK:
            if _ACTIVE_JOB == job_id:
                _ACTIVE_JOB = None


def submit_analysis(source: str, symbol: str, timeframe: str, bars: int = 100) -> dict[str, Any]:
    global _ACTIVE_JOB
    from pa_agent.data.factory import normalize_data_source_kind

    kind = normalize_data_source_kind(source)
    sym = _normalize_symbol(kind, symbol)
    tf = str(timeframe or "15m").strip()
    try:
        n = max(20, min(500, int(bars)))
    except (TypeError, ValueError) as exc:
        raise ValueError("K线数量无效") from exc
    with _JOB_LOCK:
        if _ACTIVE_JOB and _JOBS.get(_ACTIVE_JOB, {}).get("status") in ("queued", "running"):
            return {"ok": False, "error": "已有分析任务在进行中，请稍后再试", "job_id": _ACTIVE_JOB}
        job_id = uuid.uuid4().hex[:12]
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        _JOBS[job_id] = {
            "job_id": job_id, "status": "queued", "stage": "排队中", "events": [],
            "source": kind, "symbol": sym, "timeframe": tf, "bars": n,
            "created_at": now, "updated_at": now, "result": None, "error": "",
        }
        _ACTIVE_JOB = job_id
    threading.Thread(
        target=_run_analysis_job, args=(job_id, kind, sym, tf, n),
        daemon=True, name=f"mobile-analysis-{job_id}",
    ).start()
    return {"ok": True, "job_id": job_id, "status": "queued"}


def analysis_status(job_id: str | None = None) -> dict[str, Any]:
    with _JOB_LOCK:
        jid = job_id or _ACTIVE_JOB or (max(_JOBS, key=lambda k: _JOBS[k].get("created_at", "")) if _JOBS else None)
        if not jid or jid not in _JOBS:
            return {"ok": False, "error": "没有分析任务"}
        job = dict(_JOBS[jid])
        job["events"] = list(job.get("events") or [])
    job["ok"] = True
    return job


def _python_exe() -> str:
    import sys
    from pathlib import Path
    exe = Path(sys.executable)
    cand = exe.with_name("python.exe")
    return str(cand if cand.exists() else exe)


def _run_switch_env_cli(args: list[str], timeout: int = 180) -> tuple[str, int]:
    import os
    import subprocess
    from pa_agent.config.paths import PROJECT_ROOT

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        r = subprocess.run(
            [_python_exe(), "-m", "pa_agent.util.switch_env", *args],
            cwd=str(PROJECT_ROOT), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return ((r.stdout or "") + (r.stderr or "")).strip(), r.returncode
    except subprocess.TimeoutExpired:
        return f"命令执行超时（{timeout}s）", 1
    except Exception as exc:  # noqa: BLE001
        return f"命令执行失败：{exc}", 1


def env_preflight(env_name: str) -> dict[str, Any]:
    env = "testnet" if str(env_name or "").lower() == "testnet" else "live"
    out, rc = _run_switch_env_cli(["preflight", "--env", env], timeout=240)
    return {"ok": rc == 0, "rc": rc, "env": env, "output": out,
            "message": out or ("预检通过" if rc == 0 else f"预检失败（{rc}）")}


def env_switch(target: str) -> dict[str, Any]:
    tgt = str(target or "").lower()
    if tgt not in ("paper", "live"):
        raise ValueError("目标环境必须是 paper 或 live")
    cmd = "to-live" if tgt == "live" else "to-paper"
    out, rc = _run_switch_env_cli([cmd, "--yes", "--force"])
    ok = rc == 0
    msg = out or ("环境已切换" if ok else "切换失败")
    if ok:
        msg += "\n请重启 PA Agent 与 Self-Evolving 使新环境生效。"
    return {"ok": ok, "rc": rc, "output": out, "message": msg}


def stop_self_evolving() -> dict[str, Any]:
    import subprocess

    ps = r"""
$conns = Get-NetTCPConnection -State Listen -LocalPort 8777 -ErrorAction SilentlyContinue
$pids = @($conns | Select-Object -ExpandProperty OwningProcess -Unique)
$stopped = @()
foreach ($procId in $pids) {
  $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $procId) -ErrorAction SilentlyContinue
  if ($p -and $p.CommandLine -match 'web\.server') {
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    $stopped += $procId
  }
}
Get-CimInstance Win32_Process | Where-Object {
  $_.Name -eq 'python.exe' -and $_.CommandLine -match 'Self-Evolving_Trader.*web\.server'
} | ForEach-Object {
  Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
  $stopped += $_.ProcessId
}
if ($stopped.Count -gt 0) { Write-Output ('STOPPED ' + (($stopped | Select-Object -Unique) -join ',')) }
else { Write-Output 'NOT_RUNNING' }
"""
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return {"ok": r.returncode == 0, "message": out or "已停止", "output": out}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"停止失败：{exc}", "output": str(exc)}


# ── Aggregate state ──────────────────────────────────────────────────────────

def full_state(summary: dict[str, Any]) -> dict[str, Any]:
    from pa_agent.util import mobile_trading as mt

    settings = mt._load_settings()
    data = dict(summary or {})
    data["env"] = {
        "paper": bool(settings.binance_trading.paper_mode),
        "testnet": bool(settings.binance_trading.testnet),
        "enabled": bool(settings.binance_trading.enabled),
    }
    data["trading"] = mt.trading_public(settings)
    data["provider"] = mt.provider_public(settings)
    data["general"] = mt.general_public(settings)
    data["feishu"] = mt.feishu_public(settings)
    data["email"] = mt.email_public(settings)
    data["trades"] = mt.list_trades()
    data["market_sources"] = market_sources()
    try:
        data["se"] = se_markets()
    except Exception as exc:  # noqa: BLE001
        data["se"] = {"ok": False, "error": str(exc), "markets": []}
    return data
