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

from pa_agent.config.paths import PROJECT_ROOT

SE_ROOT = PROJECT_ROOT.parent / "Self-Evolving_Trader"
EP_DIR = SE_ROOT / "episodes_live"
BRIDGE_STATE = SE_ROOT / "web" / ".pa_bridge_state.json"
PA_STATE = PROJECT_ROOT / "records" / "auto_trade" / "state.json"
SE_PORT = 8777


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
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        out_fh = log_out.open("a", encoding="utf-8")
        err_fh = log_err.open("a", encoding="utf-8")
        kwargs: dict[str, Any] = dict(
            cwd=str(SE_ROOT), stdin=subprocess.DEVNULL, stdout=out_fh, stderr=err_fh,
            env=env, close_fds=True,
        )
        if os.name == "nt":
            kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
        subprocess.Popen([py, "-m", "web.server"], **kwargs)
        for _ in range(40):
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


def reset_self_evolving(*, restart_if_running: bool = True, tag: str = "reset") -> dict[str, Any]:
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
    msg = "Self-Evolving 旧局已归档"
    if moved:
        msg += f"（{len(moved)} 项）"
    if was_running and restart_if_running:
        msg += "，服务已重启" if restarted else "，但服务重启失败"
    elif was_running:
        msg += "，服务未重启"
    return {
        "ok": (not was_running) or (not restart_if_running) or restarted,
        "message": msg,
        "archive_dir": str(dest) if moved else "",
        "archived": moved,
        "was_running": was_running,
        "restarted": restarted,
        "start": start_res,
    }
