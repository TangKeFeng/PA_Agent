"""SMTP 邮箱通知模块（配置在 settings.json 的 email 段）。"""
from __future__ import annotations

import logging
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from html import escape
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pa_agent.config.settings import Settings

logger = logging.getLogger(__name__)
_REQUEST_TIMEOUT_S = 20


def _email_config_dict(settings: "Settings | None" = None) -> dict[str, Any]:
    if settings is not None:
        return settings.email.model_dump()
    from pa_agent.config.paths import SETTINGS_JSON_PATH
    from pa_agent.config.settings import load_settings

    return load_settings(SETTINGS_JSON_PATH).email.model_dump()


def _resolve_password(cfg: dict[str, Any]) -> str:
    pwd = str(cfg.get("password") or "").strip()
    if not pwd:
        pwd = (os.environ.get("PA_SMTP_PASSWORD") or "").strip()
    return pwd


def _parse_addrs(raw: str) -> list[str]:
    return [a.strip() for a in str(raw or "").replace("，", ",").replace(";", ",").split(",") if a.strip()]


def email_is_active(settings: "Settings | None" = None) -> bool:
    cfg = _email_config_dict(settings)
    if not cfg.get("enabled", False):
        return False
    if not str(cfg.get("smtp_host") or "").strip():
        return False
    if not _parse_addrs(cfg.get("to_addrs") or ""):
        return False
    if not str(cfg.get("username") or "").strip():
        return False
    return bool(_resolve_password(cfg))


def _connect(cfg: dict[str, Any], timeout: float = _REQUEST_TIMEOUT_S):
    host = str(cfg.get("smtp_host") or "").strip()
    port = int(cfg.get("smtp_port") or (465 if cfg.get("use_ssl", True) else 587))
    use_ssl = bool(cfg.get("use_ssl", True))
    use_starttls = bool(cfg.get("use_starttls", False)) and not use_ssl
    if use_ssl:
        ctx = ssl.create_default_context()
        server = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx)
    else:
        server = smtplib.SMTP(host, port, timeout=timeout)
        if use_starttls:
            server.starttls(context=ssl.create_default_context())
    server.ehlo()
    username = str(cfg.get("username") or "").strip()
    password = _resolve_password(cfg)
    if username and password:
        server.login(username, password)
    return server


def send_email_raw(
    subject: str,
    text_content: str,
    *,
    html_content: str | None = None,
    settings: "Settings | None" = None,
) -> tuple[bool, str]:
    cfg = _email_config_dict(settings)
    if not email_is_active(settings):
        return False, "邮箱通知未启用或配置不完整（需要 SMTP 主机、用户名/授权码、收件人）"
    to_addrs = _parse_addrs(cfg.get("to_addrs") or "")
    from_addr = str(cfg.get("from_addr") or cfg.get("username") or "").strip()
    msg = EmailMessage()
    prefix = str(cfg.get("subject_prefix") or "").strip()
    msg["Subject"] = (f"{prefix} {subject}".strip() if prefix and not subject.startswith(prefix) else subject)
    msg["From"] = from_addr
    msg["To"] = ", ".join(to_addrs)
    msg.set_content(text_content or "")
    if html_content:
        msg.add_alternative(html_content, subtype="html")
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            with _connect(cfg) as server:
                server.send_message(msg, from_addr=from_addr, to_addrs=to_addrs)
            logger.info("邮件通知已发送: '%s' -> %d 人", msg["Subject"], len(to_addrs))
            return True, f"邮件已发送给 {len(to_addrs)} 个收件人"
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < 2:
                logger.warning("发送邮件失败（第 %d 次），准备重试: %s", attempt + 1, exc)
                time.sleep(1.5 * (attempt + 1))
    logger.error("发送邮件失败: %s", last_exc)
    return False, f"发送失败：{last_exc}"


def _fmt(value: Any, default: str = "—") -> str:
    if value is None or value == "":
        return default
    return str(value)


def _truncate(text: str, max_len: int = 600) -> str:
    return text if len(text) <= max_len else text[:max_len] + "…"


def _build_order_content(
    *,
    decision_inner: dict,
    stage2_full: dict,
    symbol: str,
    timeframe: str,
    current_price: Any = None,
) -> tuple[str, str]:
    dec = decision_inner or {}
    ncp: dict = (stage2_full or {}).get("next_cycle_prediction") or {}
    order_type = _fmt(dec.get("order_type"))
    order_dir = _fmt(dec.get("order_direction"))
    entry = _fmt(dec.get("entry_price"))
    stop = _fmt(dec.get("stop_loss_price"))
    tp1 = _fmt(dec.get("take_profit_price"))
    tp2 = _fmt(dec.get("take_profit_price_2"))
    conf = _fmt(dec.get("trade_confidence"))
    win_rate = _fmt(dec.get("estimated_win_rate"))
    reasoning = _truncate((dec.get("reasoning") or "").strip(), 800)
    watch_points = dec.get("watch_points") or []
    probs: dict = ncp.get("probabilities") or {}
    if probs:
        best = max(probs, key=lambda k: probs[k])
        ncp_line = f"{best}（概率 {probs[best]}）"
    else:
        ncp_line = _fmt(ncp.get("cycle"))
    ncp_reason = _truncate((ncp.get("reasoning") or "").strip(), 500)

    text_lines = [
        f"品种：{symbol}　周期：{timeframe}",
        f"当前价格：{_fmt(current_price)}",
        f"下单类型：{order_type}　方向：{order_dir}",
        f"入场：{entry}　止损：{stop}　TP1：{tp1}　TP2：{tp2}",
        f"交易置信度：{conf}　预估胜率：{win_rate}",
    ]
    if reasoning:
        text_lines += ["", "决策理由：", reasoning]
    if ncp_line:
        text_lines += ["", f"下一周期预期：{ncp_line}"]
    if ncp_reason:
        text_lines.append(ncp_reason)
    if watch_points:
        text_lines += ["", "关注点："] + [f"• {_fmt(w)}" for w in watch_points[:6]]

    html_lines = [
        "<h3>PA Agent 下单信号</h3>",
        f"<p><b>品种</b>：{escape(str(symbol))}　<b>周期</b>：{escape(str(timeframe))}<br>",
        f"<b>当前价格</b>：{escape(_fmt(current_price))}<br>",
        f"<b>下单类型</b>：{escape(order_type)}　<b>方向</b>：{escape(order_dir)}<br>",
        f"<b>入场</b>：{escape(entry)}　<b>止损</b>：{escape(stop)}　<b>TP1</b>：{escape(tp1)}　<b>TP2</b>：{escape(tp2)}<br>",
        f"<b>交易置信度</b>：{escape(conf)}　<b>预估胜率</b>：{escape(win_rate)}</p>",
    ]
    if reasoning:
        html_lines += ["<hr>", f"<p><b>决策理由</b><br>{escape(reasoning).replace(chr(10), '<br>')}</p>"]
    if ncp_line:
        html_lines += ["<hr>", f"<p><b>下一周期预期</b>：{escape(str(ncp_line))}"]
        if ncp_reason:
            html_lines.append(f"<br>{escape(ncp_reason).replace(chr(10), '<br>')}")
        html_lines.append("</p>")
    if watch_points:
        items = "<br>".join(f"• {escape(_fmt(w))}" for w in watch_points[:6])
        html_lines += ["<hr>", f"<p><b>关注点</b><br>{items}</p>"]
    return "\n".join(text_lines), "\n".join(html_lines)


def send_order_signal(
    *,
    decision_inner: dict,
    stage2_full: dict,
    symbol: str,
    timeframe: str,
    current_price: Any = None,
    settings: "Settings | None" = None,
) -> bool:
    if not email_is_active(settings):
        return False
    text_content, html_content = _build_order_content(
        decision_inner=decision_inner,
        stage2_full=stage2_full,
        symbol=symbol,
        timeframe=timeframe,
        current_price=current_price,
    )
    ok, _ = send_email_raw(
        f"下单信号 — {symbol} {timeframe}",
        text_content,
        html_content=html_content,
        settings=settings,
    )
    return ok


def _cancel_reason_cn(reason: Any) -> str:
    raw = str(reason or "").strip()
    return {
        "pending_canceled": "引擎撤单",
        "superseded_by_new_signal": "新信号替换",
        "episode_done": "本轮结束",
        "finalize": "收尾清理",
    }.get(raw, raw or "—")


def send_trade_events(events: list[dict[str, Any]], settings: "Settings | None" = None) -> bool:
    """把同一批次的委托/撤单事件合并成一封邮件。"""
    evs = [e for e in (events or []) if isinstance(e, dict)]
    if not evs or not email_is_active(settings):
        return False

    symbols: list[str] = []
    for e in evs:
        sym = str(e.get("symbol") or "")
        if sym and sym not in symbols:
            symbols.append(sym)
    if len(evs) == 1:
        e = evs[0]
        kind = "cancel" if str(e.get("kind")) == "cancel" else "order"
        tag = "撤单提醒" if kind == "cancel" else "委托提醒"
        subject = f"{tag} — {_fmt(e.get('symbol'), '')} {_fmt(e.get('timeframe'), '')}".strip()
    else:
        summary = "、".join(symbols[:4]) + (" 等" if len(symbols) > 4 else "")
        subject = f"委托变动 — {len(evs)} 条（{summary}）"

    text_lines = [f"Self-Evolving 实盘桥接 · 委托变动（{len(evs)} 条）", ""]
    html_lines = [f"<h3>委托变动（{len(evs)} 条）</h3>", "<p>来源：Self-Evolving 实盘桥接</p>"]
    for i, e in enumerate(evs, 1):
        kind = "cancel" if str(e.get("kind")) == "cancel" else "order"
        symbol = _fmt(e.get("symbol"))
        timeframe = _fmt(e.get("timeframe"))
        cur = _fmt(e.get("current_price"))
        direction = _fmt(e.get("direction"))
        order_type = _fmt(e.get("order_type"))
        entry = _fmt(e.get("entry"))
        stop = _fmt(e.get("stop_loss"))
        tp1 = _fmt(e.get("tp1"))
        tp2 = _fmt(e.get("tp2"))
        qty = _fmt(e.get("quantity"))
        lev = _fmt(e.get("leverage"))
        msg = _truncate(str(e.get("message") or "").strip(), 300)
        tid = _fmt(e.get("trade_id"), "")
        if kind == "cancel":
            title = f"{i}. {symbol} {timeframe} · 撤单"
            reason = _cancel_reason_cn(e.get("reason"))
            body = [
                f"原委托：{order_type} · {direction}",
                f"当前价格：{cur}",
                f"入场：{entry}　数量：{qty}",
                f"撤单原因：{reason}",
            ]
            if tid:
                body.append(f"交易号：{tid}")
            if msg:
                body.append(f"结果：{msg}")
            html_body = [
                f"<p><b>原委托</b>：{escape(order_type)} · {escape(direction)}<br>",
                f"<b>当前价格</b>：{escape(cur)}<br>",
                f"<b>入场</b>：{escape(entry)}　<b>数量</b>：{escape(qty)}<br>",
                f"<b>撤单原因</b>：{escape(reason)}"
                + (f"<br><b>交易号</b>：{escape(tid)}" if tid else "")
                + (f"<br><b>结果</b>：{escape(msg)}" if msg else "")
                + "</p>",
            ]
        else:
            title = f"{i}. {symbol} {timeframe} · 委托已提交"
            body = [
                f"委托：{order_type} · {direction}",
                f"当前价格：{cur}",
                f"入场：{entry}　数量：{qty}　杠杆：{lev}x",
                f"止损：{stop}　TP1：{tp1}　TP2：{tp2}",
            ]
            if tid:
                body.append(f"交易号：{tid}")
            if msg:
                body.append(f"结果：{msg}")
            html_body = [
                f"<p><b>委托</b>：{escape(order_type)} · {escape(direction)}<br>",
                f"<b>当前价格</b>：{escape(cur)}<br>",
                f"<b>入场</b>：{escape(entry)}　<b>数量</b>：{escape(qty)}　<b>杠杆</b>：{escape(lev)}x<br>",
                f"<b>止损</b>：{escape(stop)}　<b>TP1</b>：{escape(tp1)}　<b>TP2</b>：{escape(tp2)}"
                + (f"<br><b>交易号</b>：{escape(tid)}" if tid else "")
                + (f"<br><b>结果</b>：{escape(msg)}" if msg else "")
                + "</p>",
            ]
        text_lines.append(title)
        text_lines += [f"   {line}" for line in body]
        text_lines.append("")
        html_lines += [f"<h4>{escape(title)}</h4>"] + html_body

    ok, _ = send_email_raw(
        subject,
        "\n".join(text_lines).strip(),
        html_content="\n".join(html_lines),
        settings=settings,
    )
    return ok


def send_exit_signal(
    *,
    symbol: str,
    timeframe: str,
    side: str,
    outcome: str,
    entry: Any,
    exit_price: Any,
    stop_loss: Any = None,
    tp1: Any = None,
    tp2: Any = None,
    net_R: Any = None,
    half_exit: bool = False,
    half_closed_before: bool = False,
    current_price: Any = None,
    settings: "Settings | None" = None,
) -> bool:
    """止盈 / 止损 / 平仓提醒邮件。"""
    if not email_is_active(settings):
        return False
    if current_price is None or current_price == "":
        current_price = exit_price
    side_cn = "多单" if str(side).lower() in ("buy", "long", "做多", "多单") else "空单"
    label = "TP1 半仓止盈" if half_exit else (str(outcome or "平仓"))
    if half_exit or "止盈" in label:
        tag = "止盈提醒"
    elif "止损" in label:
        tag = "止损提醒"
    else:
        tag = "平仓提醒"
    subject = f"{tag}（{label}）— {symbol} {timeframe}".strip()
    r_text = f"{float(net_R):+.2f} R" if isinstance(net_R, (int, float)) else _fmt(net_R)
    lines = [
        f"品种：{symbol}　周期：{timeframe}　方向：{side_cn}",
        f"当前价格：{_fmt(current_price)}",
        f"触发结果：{label}",
        f"入场：{_fmt(entry)}　触发价：{_fmt(exit_price)}",
        f"止损：{_fmt(stop_loss)}　TP1：{_fmt(tp1)}　TP2：{_fmt(tp2)}",
        f"估算盈亏：{r_text}",
    ]
    if half_exit:
        lines.append(f"TP1 已平半仓；剩余半仓继续按原止损 {_fmt(stop_loss)} / TP2 {_fmt(tp2)} 跟踪。")
    elif half_closed_before:
        lines.append("本单此前已触发 TP1 半仓止盈，本条为剩余半仓平仓结果。")
    html_lines = [
        f"<h3>{escape(tag)}</h3>",
        f"<p><b>品种</b>：{escape(str(symbol))}　<b>周期</b>：{escape(str(timeframe))}　<b>方向</b>：{escape(side_cn)}<br>",
        f"<b>当前价格</b>：{escape(_fmt(current_price))}<br>",
        f"<b>触发结果</b>：{escape(label)}<br>",
        f"<b>入场</b>：{escape(_fmt(entry))}　<b>触发价</b>：{escape(_fmt(exit_price))}<br>",
        f"<b>止损</b>：{escape(_fmt(stop_loss))}　<b>TP1</b>：{escape(_fmt(tp1))}　<b>TP2</b>：{escape(_fmt(tp2))}<br>",
        f"<b>估算盈亏</b>：{escape(r_text)}</p>",
    ]
    if half_exit:
        html_lines.append(f"<p>TP1 已平半仓；剩余半仓继续按原止损 {escape(_fmt(stop_loss))} / TP2 {escape(_fmt(tp2))} 跟踪。</p>")
    elif half_closed_before:
        html_lines.append("<p>本单此前已触发 TP1 半仓止盈，本条为剩余半仓平仓结果。</p>")
    ok, _ = send_email_raw(
        subject,
        "\n".join(lines),
        html_content="\n".join(html_lines),
        settings=settings,
    )
    return ok


def send_test_email(settings: "Settings | None" = None) -> tuple[bool, str]:
    return send_email_raw(
        "邮箱通知测试",
        "这是一条来自 PA Agent 的邮箱通知测试消息。若收到说明 SMTP 配置可用。",
        html_content="<p>这是一条来自 <b>PA Agent</b> 的邮箱通知测试消息。若收到说明 SMTP 配置可用。</p>",
        settings=settings,
    )
