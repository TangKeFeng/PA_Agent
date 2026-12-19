"""SMTP 邮箱通知模块（配置在 settings.json 的 email 段）。"""
from __future__ import annotations

import logging
import os
import smtplib
import ssl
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
    try:
        with _connect(cfg) as server:
            server.send_message(msg, from_addr=from_addr, to_addrs=to_addrs)
        logger.info("邮件通知已发送: '%s' -> %d 人", msg["Subject"], len(to_addrs))
        return True, f"邮件已发送给 {len(to_addrs)} 个收件人"
    except Exception as exc:  # noqa: BLE001
        logger.error("发送邮件失败: %s", exc)
        return False, f"发送失败：{exc}"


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
    settings: "Settings | None" = None,
) -> bool:
    if not email_is_active(settings):
        return False
    text_content, html_content = _build_order_content(
        decision_inner=decision_inner,
        stage2_full=stage2_full,
        symbol=symbol,
        timeframe=timeframe,
    )
    ok, _ = send_email_raw(
        f"下单信号 — {symbol} {timeframe}",
        text_content,
        html_content=html_content,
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
