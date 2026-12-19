"""Self-Evolving 服务控制与状态重置：归档旧局、清理桥接状态并在运行中时重启。"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pa_agent.config.paths import PROJECT_ROOT, SETTINGS_JSON_PATH

SE_ROOT = PROJECT_ROOT.parent / "Self-Evolving_Trader"
EP_DIR = SE_ROOT / "episodes_live"
BRIDGE_STATE = SE_ROOT / "web" / ".pa_bridge_state.json"
MULTI_SETTINGS = SE_ROOT / "web" / ".multi_settings.json"
PA_STATE = PROJECT_ROOT / "records" / "auto_trade" / "state.json"
SE_PORT = 8777
SUPPORTED_INTERVALS = ("1m", "5m", "15m", "30m", "1h", "4h")
DEFAULT_INTERVAL = "15m"


def port_open(port: int = SE_PORT) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1.0):
            return True
    except OSError:
        return False


def _python_exe() -> str | None:
    candidates = [
        SE_ROOT / ".venv" / "Scripts" / "python.exe",
        SE_ROOT / ".venv" / "bin" / "python",
        Path(sys.executable),
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return None


def stop_self_evolving() -> dict[str, Any]:
    """停止本机 Self-Evolving web.server 进程。"""
    if os.name == "nt":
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
  $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match 'Self-Evolving_Trader.*web\.server'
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
    try:
        subprocess.run(["pkill", "-f", "web.server"], timeout=10, check=False)
        return {"ok": True, "message": "已停止", "output": "STOPPED"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"停止失败：{exc}", "output": str(exc)}


def start_self_evolving() -> dict[str, Any]:
    if port_open():
        return {"ok": True, "message": "Self-Evolving 已在运行", "started": False}
    py = _python_exe()
    if not py:
        return {"ok": False, "message": "未找到 Self-Evolving 的 Python 环境", "started": False}
    if not (SE_ROOT / "web" / "server.py").exists():
        return {"ok": False, "message": f"未找到 Self-Evolving 目录：{SE_ROOT}", "started": False}
    log_out = PROJECT_ROOT.parent / "se_server.out.log"
    log_err = PROJECT_ROOT.parent / "se_server.err.log"
    try:
        if os.name == "nt":
            ps = (
                f"Start-Process -FilePath '{py.replace(chr(39), chr(39)*2)}' "
                f"-ArgumentList '-m','web.server' "
                f"-WorkingDirectory '{str(SE_ROOT).replace(chr(39), chr(39)*2)}' "
                "-WindowStyle Hidden "
                f"-RedirectStandardOutput '{str(log_out).replace(chr(39), chr(39)*2)}' "
                f"-RedirectStandardError '{str(log_err).replace(chr(39), chr(39)*2)}'"
            )
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-Command", ps],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            with log_out.open("a", encoding="utf-8") as out_fh, log_err.open("a", encoding="utf-8") as err_fh:
                subprocess.Popen(
                    [py, "-m", "web.server"], cwd=str(SE_ROOT),
                    stdin=subprocess.DEVNULL, stdout=out_fh, stderr=err_fh,
                    env=env, close_fds=True, start_new_session=True,
                )
        for _ in range(60):
            if port_open():
                return {"ok": True, "message": "Self-Evolving 已重启", "started": True}
            time.sleep(0.25)
        return {"ok": False, "message": "Self-Evolving 已启动但尚未监听 8777", "started": True}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"启动失败：{exc}", "started": False}


def _archive_state_dir(tag: str = "reset") -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    dest = EP_DIR / f"archive_{tag}_{ts}"
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def _archive_files(dest: Path) -> list[str]:
    moved: list[str] = []
    if EP_DIR.exists():
        for pat in (".active_*.json.gz", ".pending_labels_*.json"):
            for src in sorted(EP_DIR.glob(pat)):
                dst = dest / src.name
                if dst.exists():
                    dst.unlink()
                shutil.move(str(src), str(dst))
                moved.append(f"episodes_live/{src.name}")
    if BRIDGE_STATE.exists():
        try:
            shutil.copy2(BRIDGE_STATE, dest / BRIDGE_STATE.name)
        except OSError:
            pass
        BRIDGE_STATE.write_text("{}", encoding="utf-8")
        moved.append("web/.pa_bridge_state.json")
    if PA_STATE.exists():
        try:
            shutil.copy2(PA_STATE, dest / "pa_state.json")
            data = json.loads(PA_STATE.read_text(encoding="utf-8"))
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            changed = 0
            for t in (data.get("trades") or {}).values():
                if isinstance(t, dict) and t.get("status") == "open":
                    t["status"] = "closed"
                    t["closed_at"] = now
                    t["close_reason"] = "self_evolving_reset"
                    changed += 1
            if changed:
                tmp = PA_STATE.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
                tmp.replace(PA_STATE)
                moved.append(f"auto_trade/state.json(archived_open={changed})")
        except Exception:  # noqa: BLE001
            pass
    return moved


def _http_json(url: str, *, method: str = "GET", body: Any = None, timeout: float = 3.0) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(url, data=data, method=method, headers={
        "Content-Type": "application/json", "Accept": "application/json",
    })
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _markets_from_file() -> list[dict[str, Any]]:
    try:
        data = json.loads(MULTI_SETTINGS.read_text(encoding="utf-8-sig"))
        rows = data.get("markets") if isinstance(data, dict) else []
        active = data.get("active") if isinstance(data, dict) else None
        out = []
        for r in rows or []:
            if not isinstance(r, dict):
                continue
            out.append({
                "id": str(r.get("id") or ""),
                "source": str(r.get("source") or "binance"),
                "symbol": str(r.get("symbol") or "").upper(),
                "interval": str(r.get("interval") or DEFAULT_INTERVAL),
                "paused": bool(r.get("paused")),
                "active": r.get("id") == active,
            })
        return out
    except Exception:  # noqa: BLE001
        return []


def list_self_evolving_markets() -> list[dict[str, Any]]:
    """回显 Self-Evolving 当前监控市场；服务不可达时读取本机配置文件。"""
    if port_open():
        try:
            res = _http_json(f"http://127.0.0.1:{SE_PORT}/api/markets", timeout=3.0)
            if isinstance(res, dict) and isinstance(res.get("markets"), list):
                out = []
                for m in res["markets"]:
                    if not isinstance(m, dict):
                        continue
                    out.append({
                        "id": str(m.get("id") or ""),
                        "source": str(m.get("source") or "binance"),
                        "symbol": str(m.get("symbol") or "").upper(),
                        "interval": str(m.get("interval") or DEFAULT_INTERVAL),
                        "paused": bool(m.get("paused")),
                        "active": bool(m.get("active")),
                    })
                return out
        except Exception:  # noqa: BLE001
            pass
    return _markets_from_file()


def _sync_targets() -> tuple[list[str], str]:
    from pa_agent.config.settings import load_settings

    settings = load_settings(SETTINGS_JSON_PATH)
    raw = str(getattr(settings.binance_trading, "symbols", "") or "").replace("，", ",")
    symbols: list[str] = []
    for part in raw.split(","):
        sym = part.strip().upper()
        if sym and sym not in symbols:
            symbols.append(sym)
    iv = str(getattr(settings.general, "last_timeframe", "") or "").strip()
    if iv not in SUPPORTED_INTERVALS:
        iv = DEFAULT_INTERVAL
    return symbols, iv


def _market_summary(markets: list[dict[str, Any]]) -> str:
    if not markets:
        return "无"
    items = []
    for m in markets:
        label = f"{m.get('symbol', '')} {m.get('interval', '')}"
        if m.get("active"):
            label += "(当前)"
        if m.get("paused"):
            label += "(暂停)"
        items.append(label)
    return " / ".join(items)


def self_evolving_markets_info() -> dict[str, Any]:
    symbols, iv = _sync_targets()
    markets = list_self_evolving_markets()
    existing = {
        (str(m.get("symbol") or "").upper(), str(m.get("interval") or ""))
        for m in markets
        if str(m.get("source") or "binance") == "binance"
    }
    missing = [sym for sym in symbols if (sym, iv) not in existing]
    return {
        "markets": markets,
        "whitelist": symbols,
        "timeframe": iv,
        "missing": missing,
        "summary": _market_summary(markets),
    }


def sync_self_evolving_markets(targets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """确保指定/白名单币种按所选周期存在于 SE；返回 SE 市场回显与补充结果。"""
    symbols, iv = _sync_targets()
    if targets:
        pairs: list[tuple[str, str]] = []
        for item in targets:
            if not isinstance(item, dict):
                continue
            sym = str(item.get("symbol") or "").strip().upper()
            tfs = str(item.get("interval") or item.get("timeframe") or "").strip()
            if tfs not in SUPPORTED_INTERVALS:
                tfs = iv
            if sym and (sym, tfs) not in pairs:
                pairs.append((sym, tfs))
        if pairs:
            symbols = list(dict.fromkeys(sym for sym, _ in pairs))
    else:
        pairs = [(sym, iv) for sym in symbols]
    before = list_self_evolving_markets()
    existing = {
        (str(m.get("symbol") or "").upper(), str(m.get("interval") or ""))
        for m in before
        if str(m.get("source") or "binance") == "binance"
    }
    missing = [p for p in pairs if p not in existing]
    added: list[dict[str, str]] = []
    errors: list[str] = []
    if missing and port_open():
        for sym, tfs in missing:
            res = None
            for attempt in range(3):
                try:
                    res = _http_json(
                        f"http://127.0.0.1:{SE_PORT}/api/markets", method="POST",
                        body={"source": "binance", "symbols": [sym], "intervals": [tfs]},
                        timeout=10.0,
                    )
                    break
                except Exception as exc:  # noqa: BLE001
                    if attempt == 2:
                        errors.append(f"{sym} {tfs}: {exc}")
                    else:
                        time.sleep(0.5)
            if isinstance(res, dict):
                if res.get("ok"):
                    if int(res.get("added") or 0) > 0:
                        added.append({"symbol": sym, "interval": tfs})
                else:
                    errors.append(f"{sym} {tfs}: {res.get('error', '添加失败')}")
    elif missing:
        try:
            data = json.loads(MULTI_SETTINGS.read_text(encoding="utf-8-sig"))
            rows = data.setdefault("markets", [])
            next_id = int(data.get("next_id") or len(rows) + 1)
            cur_existing = {
                (str(r.get("symbol") or "").upper(), str(r.get("interval") or ""))
                for r in rows if isinstance(r, dict)
            }
            for sym, tfs in missing:
                if (sym, tfs) in cur_existing:
                    continue
                mid = f"m{next_id}"
                next_id += 1
                rows.append({"id": mid, "paused": False, "source": "binance",
                             "symbol": sym, "interval": tfs})
                cur_existing.add((sym, tfs))
                added.append({"symbol": sym, "interval": tfs})
            if added:
                data["next_id"] = next_id
                tmp = MULTI_SETTINGS.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                tmp.replace(MULTI_SETTINGS)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"配置写入失败：{exc}")
    after = list_self_evolving_markets()
    if not after:
        after = before
    msg = "SE 市场：" + _market_summary(after)
    if added:
        msg += "；已补充：" + "、".join(f"{a['symbol']} {a['interval']}" for a in added)
    if errors:
        msg += "；未补充：" + "；".join(errors)
    return {
        "ok": not errors,
        "message": msg,
        "markets": after,
        "before": before,
        "added": added,
        "errors": errors,
        "matrix": [{"symbol": sym, "interval": tfs} for sym, tfs in pairs],
        "whitelist": symbols,
        "timeframe": iv,
        "summary": _market_summary(after),
    }


def reset_self_evolving(
    *, restart_if_running: bool = True, tag: str = "reset",
    markets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """归档 Self-Evolving 当前局/桥接状态并重启服务；不平掉交易所实际持仓。"""
    was_running = port_open()
    if was_running:
        stop_res = stop_self_evolving()
        for _ in range(20):
            if not port_open():
                break
            time.sleep(0.25)
    dest = _archive_state_dir(tag)
    moved = _archive_files(dest)
    restarted = False
    start_res: dict[str, Any] = {}
    if was_running and restart_if_running:
        start_res = start_self_evolving()
        restarted = bool(start_res.get("ok"))
    sync_res = sync_self_evolving_markets(markets)
    msg = "Self-Evolving 旧局已归档"
    if moved:
        msg += f"（{len(moved)} 项）"
    if was_running and restart_if_running:
        msg += "，服务已重启" if restarted else "，但服务重启失败"
    elif was_running:
        msg += "，服务未重启"
    if sync_res.get("message"):
        msg += "；" + str(sync_res["message"])
    return {
        "ok": (not was_running) or (not restart_if_running) or restarted,
        "message": msg,
        "archive_dir": str(dest) if moved else "",
        "archived": moved,
        "was_running": was_running,
        "restarted": restarted,
        "start": start_res,
        "markets_sync": sync_res,
    }
