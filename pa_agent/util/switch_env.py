"""Safe environment switch / live preflight tool for PA Agent auto trading.

Commands:
    python -m pa_agent.util.switch_env status
    python -m pa_agent.util.switch_env preflight [--env live|testnet]
    python -m pa_agent.util.switch_env to-live   [--dry-run] [--yes] [--force]
    python -m pa_agent.util.switch_env to-paper  [--dry-run] [--yes] [--force]

Switching archives the old mode's state (never deletes data):
  - PA_Agent records/auto_trade/{paper_state,state,auto_trade_log}.json*
  - Self-Evolving active episodes (.active_*.json.gz), pending labels,
    web/.pa_bridge_state.json and .pa_bridge.jsonl
so no stale paper trade IDs leak into live trading (and vice versa).
"""
from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from pa_agent.config.paths import PROJECT_ROOT, SETTINGS_JSON_PATH

AUTO_DIR = PROJECT_ROOT / "records" / "auto_trade"
ARCHIVE_ROOT = AUTO_DIR / "archives"
SE_ROOT = PROJECT_ROOT.parent / "Self-Evolving_Trader"
SE_EP_DIR = SE_ROOT / "episodes_live"
SE_BRIDGE_STATE = SE_ROOT / "web" / ".pa_bridge_state.json"
SE_BRIDGE_LOG = SE_ROOT / "web" / ".pa_bridge.jsonl"

PAPER_DEFAULTS = {
    "paper_mode": True,
    "testnet": False,
    "confirm_mode": "auto",
    "risk_per_trade_pct": 1.0,
    "leverage": 5,
    "max_positions": 5,
    "daily_loss_limit_pct": 2.0,
    "symbols": "BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,LINKUSDT,AVAXUSDT,LTCUSDT,SUIUSDT,1000PEPEUSDT,XAUTUSDT,XAGUSDT,PAXGUSDT,SOXLUSDT,XAUUSDT,ANUUUSDT",
}
LIVE_DEFAULTS = {
    "paper_mode": False,
    "testnet": False,
    "confirm_mode": "confirm",
    "risk_per_trade_pct": 0.5,
    "leverage": 3,
    "max_positions": 1,
    "daily_loss_limit_pct": 2.0,
    "symbols": "BTCUSDT,ETHUSDT",
}


def _load_raw() -> dict[str, Any]:
    return json.loads(SETTINGS_JSON_PATH.read_text(encoding="utf-8"))


def _save_raw(data: dict[str, Any]) -> None:
    SETTINGS_JSON_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1.0):
            return True
    except OSError:
        return False


def _pa_gui_running() -> bool:
    try:
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
            "Where-Object { $_.CommandLine -like '*run.py*' } | "
            "Measure-Object | Select-Object -ExpandProperty Count"
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=15,
        )
        return int((r.stdout or "0").strip() or 0) > 0
    except Exception:  # noqa: BLE001
        return False


def _archive_state(tag: str) -> Path:
    """Move current auto-trade / bridge state into an archive folder."""
    ts = time.strftime("%Y%m%d_%H%M%S")
    dest = ARCHIVE_ROOT / f"{tag}_{ts}"
    dest.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []

    for name in ("paper_state.json", "state.json", "auto_trade_log.jsonl"):
        src = AUTO_DIR / name
        if src.exists():
            dst = dest / name
            if dst.exists():
                dst.unlink()
            shutil.move(str(src), str(dst))
            moved.append(f"auto_trade/{name}")

    se_dest = dest / "self_evolving"
    se_dest.mkdir(parents=True, exist_ok=True)
    if SE_EP_DIR.exists():
        for pat in (".active_*.json.gz", ".pending_labels_*.json"):
            for src in sorted(SE_EP_DIR.glob(pat)):
                dst = se_dest / src.name
                if dst.exists():
                    dst.unlink()
                shutil.move(str(src), str(dst))
                moved.append(f"episodes_live/{src.name}")
    for src in (SE_BRIDGE_STATE, SE_BRIDGE_LOG):
        if src.exists():
            dst = se_dest / src.name
            if dst.exists():
                dst.unlink()
            shutil.move(str(src), str(dst))
            moved.append(f"web/{src.name}")

    (dest / "_moved.txt").write_text("\n".join(moved), encoding="utf-8")
    print(f"已归档 {len(moved)} 个状态文件 -> {dest}")
    for m in moved:
        print(f"  - {m}")
    return dest


def _check_can_switch(force: bool) -> bool:
    ok = True
    if _port_open(8777):
        print("✗ Self-Evolving 服务仍在运行（8777 端口被占用）。请先关闭其命令行窗口后再切换。")
        ok = False
    if _pa_gui_running():
        print("✗ PA_Agent 桌面程序仍在运行。请先在窗口右上角关闭 PA_Agent（避免配置被旧进程覆盖）。")
        ok = False
    if not ok and force:
        print("（--force：忽略上述检查继续）")
        return True
    return ok


def cmd_status() -> int:
    raw = _load_raw()
    bt = raw.get("binance_trading", {})
    mode = "模拟盘(paper)" if bt.get("paper_mode") else ("测试网(testnet)" if bt.get("testnet") else "实盘(live)")
    print("=== 交易环境状态 ===")
    print("当前模式:", mode, "| enabled:", bt.get("enabled"), "| confirm_mode:", bt.get("confirm_mode"))
    print("风控: 单笔风险", bt.get("risk_per_trade_pct"), "% | 杠杆", bt.get("leverage"),
          "x | 最大持仓", bt.get("max_positions"), "| 日亏熔断", bt.get("daily_loss_limit_pct"), "%")
    print("品种白名单:", bt.get("symbols"))
    print("API 凭证: 实盘", bool(bt.get("api_key_enc")), "| 测试网", bool(bt.get("testnet_api_key_enc")))
    print("服务: Self-Evolving(8777)", "运行中" if _port_open(8777) else "未运行",
          "| 手机看板(8899)", "运行中" if _port_open(8899) else "未运行")
    if SE_BRIDGE_STATE.exists():
        try:
            bs = json.loads(SE_BRIDGE_STATE.read_text(encoding="utf-8"))
            print("桥接活跃记录:", {k: v.get("symbol") for k, v in bs.items() if isinstance(v, dict)})
        except Exception:  # noqa: BLE001
            pass
    if ARCHIVE_ROOT.exists():
        dirs = sorted(p.name for p in ARCHIVE_ROOT.iterdir() if p.is_dir())
        print(f"历史归档 ({len(dirs)}):", dirs[-3:])
    return 0


def cmd_preflight(env: str) -> int:
    raw = _load_raw()
    bt = raw.get("binance_trading", {})
    from pa_agent.config.settings import load_settings

    cfg = load_settings(SETTINGS_JSON_PATH).binance_trading.model_copy(deep=True)
    cfg.paper_mode = False
    cfg.testnet = env == "testnet"
    key_field = "testnet_api_key_enc" if cfg.testnet else "api_key_enc"
    if not bt.get(key_field):
        print(f"未配置{'测试网' if cfg.testnet else '实盘'} API Key，先到 PA_Agent「币安自动交易设置」填写。")
        return 2
    from pa_agent.trading.auto_trade import make_client

    try:
        client = make_client(cfg)
    except Exception as exc:  # noqa: BLE001
        print("连接失败:", exc)
        return 1
    print(f"=== 实盘预检（{env}）===")
    try:
        bal = client.get_usdt_balance()
        print(f"账户: 钱包 {bal['balance']:.2f} USDT | 可用 {bal['available']:.2f} USDT")
    except Exception as exc:  # noqa: BLE001
        print("余额查询失败:", exc)
    try:
        positions = client.get_positions()
        print(f"当前持仓 {len(positions)} 个:", [p["symbol"] for p in positions] or "无")
        print("持仓模式:", "双向(hedge)" if client.get_position_mode() else "单向(one-way)")
        print("今日已实现盈亏:", round(client.get_today_realized_pnl(), 4), "USDT")
    except Exception as exc:  # noqa: BLE001
        print("持仓/模式查询失败:", exc)
    symbols = [s.strip() for s in str(bt.get("symbols", "")).replace("，", ",").split(",") if s.strip()]
    print(f"品种检查（配置杠杆 {cfg.leverage}x，白名单 {len(symbols)} 个）:")
    for sym in symbols:
        try:
            f = client.get_exchange_filters(sym)
            px = client.get_ticker_price(sym)
            max_lev = None
            try:
                rows = client.get_leverage_brackets(sym)
                if rows and isinstance(rows[0], dict):
                    br = rows[0].get("brackets") or []
                    if br:
                        max_lev = br[0].get("initialLeverage")
            except Exception:  # noqa: BLE001
                pass
            warn = ""
            if max_lev and int(cfg.leverage) > int(max_lev):
                warn = f"  ⚠ 配置杠杆 {cfg.leverage}x 超过上限 {max_lev}x"
            print(f"  {sym:12s} 价 {px:g} | step {f.step_size} minQty {f.min_qty:g} | "
                  f"minNotional {f.min_notional:g}U | 最大杠杆 {max_lev or '?'}x{warn}")
        except Exception as exc:  # noqa: BLE001
            print(f"  {sym:12s} 查询失败: {exc}")
    print("预检完成（未下任何订单）。")
    return 0


def _switch(target: str, *, dry_run: bool, yes: bool, force: bool) -> int:
    raw = _load_raw()
    bt = raw.setdefault("binance_trading", {})
    currently_paper = bool(bt.get("paper_mode"))
    if target == "live" and not currently_paper:
        print("当前已是实盘/测试网模式，无需切换。")
        return 0
    if target == "paper" and currently_paper:
        print("当前已是模拟盘模式，无需切换。")
        return 0

    defaults = LIVE_DEFAULTS if target == "live" else PAPER_DEFAULTS
    print(f"=== 切换为{'实盘' if target == 'live' else '模拟盘'} ===")
    for k, v in defaults.items():
        print(f"  {k}: {bt.get(k)!r} -> {v!r}")
    print("将归档并清空旧模式状态文件（paper_state/state/log、桥接映射、Self-Evolving 活跃局），经验卡与 token 账本保留。")
    if dry_run:
        print("[dry-run] 未修改任何文件。")
        return 0
    if not _check_can_switch(force):
        return 1
    if not yes:
        ans = input("确认执行？输入 YES 继续: ").strip()
        if ans != "YES":
            print("已取消。")
            return 1
    se_was_running = _port_open(8777)
    if se_was_running:
        try:
            from pa_agent.util import se_control

            print("检测到 Self-Evolving 运行中，先停止以便归档旧局…")
            se_control.stop_self_evolving()
            for _ in range(20):
                if not _port_open(8777):
                    break
                time.sleep(0.25)
        except Exception as exc:  # noqa: BLE001
            print(f"停止 Self-Evolving 失败（继续归档）：{exc}")
    tag = f"{'paper' if currently_paper else 'live'}_to_{target}"
    _archive_state(tag)
    bt.update(defaults)
    bt.setdefault("enabled", True)
    _save_raw(raw)
    try:
        from pa_agent.util import pnl_reset

        pnl_reset.reset_pnl()
        print("已建立新的盈亏统计基线（旧记录不再计入盈亏报表）。")
    except Exception as exc:  # noqa: BLE001
        print(f"盈亏基线重置失败（不影响切换）：{exc}")
    try:
        from pa_agent.util import se_control

        sync_res = se_control.sync_self_evolving_markets()
        print(sync_res.get("message", "已同步 Self-Evolving 市场"))
    except Exception as exc:  # noqa: BLE001
        print(f"Self-Evolving 市场同步失败（不影响切换）：{exc}")
    if se_was_running:
        try:
            from pa_agent.util import se_control

            se_res = se_control.start_self_evolving()
            if se_res.get("ok"):
                print("Self-Evolving 已自动重置并重启为全新局（不会平掉交易所持仓）。")
            else:
                print(f"Self-Evolving 重启失败：{se_res.get('message')}")
        except Exception as exc:  # noqa: BLE001
            print(f"Self-Evolving 重启失败：{exc}")
    print("已更新 config/settings.json。")
    if target == "live":
        print("\n后续步骤：")
        print("1. 启动 PA_Agent 和 Self-Evolving；")
        print("2. 在 PA_Agent「币安自动交易设置」填写实盘 API Key/Secret（仅合约交易权限，禁提币），点测试连接；")
        print("3. 运行预检: python -m pa_agent.util.switch_env preflight")
        print("4. 先下一笔最小单核对交易所端止损/止盈单，再逐步放开品种和风险参数。")
    else:
        print("已切回模拟盘（初始资金按设置中的 paper_initial_balance 重新开始）。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="PA Agent 实盘/模拟环境切换与预检")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p_pre = sub.add_parser("preflight")
    p_pre.add_argument("--env", choices=["live", "testnet"], default="live")
    for name in ("to-live", "to-paper"):
        p = sub.add_parser(name)
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--yes", action="store_true")
        p.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "preflight":
        return cmd_preflight(args.env)
    return _switch("live" if args.cmd == "to-live" else "paper",
                   dry_run=args.dry_run, yes=args.yes, force=args.force)


if __name__ == "__main__":
    raise SystemExit(main())
