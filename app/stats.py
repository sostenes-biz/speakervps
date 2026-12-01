"""Usage aggregation and the server-rendered SVG chart for the console."""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from app import db

TZ = ZoneInfo(os.getenv("DISPLAY_TZ", "America/Sao_Paulo"))
PERIODS = {7: "7 dias", 30: "30 dias", 90: "90 dias"}


def _key_filter(key_id: int | None) -> tuple[str, tuple]:
    return ("AND key_id = ?", (key_id,)) if key_id else ("", ())


def summary(days: int, key_id: int | None = None) -> dict:
    since = time.time() - days * 86400
    where, args = _key_filter(key_id)
    with db.read() as conn:
        row = conn.execute(
            f"""SELECT COUNT(*) AS requests,
                       COALESCE(SUM(status = 200), 0) AS ok,
                       COALESCE(SUM(status != 200), 0) AS errors,
                       COALESCE(SUM(CASE WHEN status = 200 THEN audio_seconds END), 0) AS audio_seconds,
                       AVG(CASE WHEN status = 200 THEN processing_seconds END) AS avg_processing
                FROM usage WHERE ts >= ? {where}""",
            (since, *args),
        ).fetchone()
    return dict(row)


def daily(days: int, key_id: int | None = None) -> list[dict]:
    """One entry per local calendar day, oldest first, including empty days."""
    today = datetime.now(TZ).date()
    start_day = today - timedelta(days=days - 1)
    since = datetime.combine(start_day, datetime.min.time(), TZ).timestamp()
    where, args = _key_filter(key_id)
    with db.read() as conn:
        rows = conn.execute(
            f"""SELECT CAST(ts / 3600 AS INTEGER) AS hour, COUNT(*) AS requests,
                       COALESCE(SUM(CASE WHEN status = 200 THEN audio_seconds END), 0) AS audio_seconds
                FROM usage WHERE ts >= ? {where} GROUP BY hour""",
            (since, *args),
        ).fetchall()
    buckets = {start_day + timedelta(days=i): {"requests": 0, "audio_seconds": 0.0} for i in range(days)}
    for r in rows:
        day = datetime.fromtimestamp(r["hour"] * 3600, TZ).date()
        if day in buckets:
            buckets[day]["requests"] += r["requests"]
            buckets[day]["audio_seconds"] += r["audio_seconds"]
    return [{"day": d, **v} for d, v in sorted(buckets.items())]


def keys_with_usage(days: int) -> list[dict]:
    since = time.time() - days * 86400
    with db.read() as conn:
        rows = conn.execute(
            """SELECT k.*,
                      COUNT(u.id) AS requests,
                      COALESCE(SUM(u.status != 200), 0) AS errors,
                      COALESCE(SUM(CASE WHEN u.status = 200 THEN u.audio_seconds END), 0) AS audio_seconds
               FROM api_keys k LEFT JOIN usage u ON u.key_id = k.id AND u.ts >= ?
               GROUP BY k.id
               ORDER BY k.revoked_at IS NOT NULL, k.created_at DESC""",
            (since,),
        ).fetchall()
    return [dict(r) for r in rows]


def fmt_minutes(seconds: float) -> str:
    minutes = (seconds or 0) / 60
    if minutes >= 100:
        return f"{minutes:,.0f}".replace(",", ".")
    return f"{minutes:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_int(value) -> str:
    return f"{int(value or 0):,}".replace(",", ".")


def fmt_ts(ts: float | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, TZ).strftime("%d/%m/%Y %H:%M")


def chart_svg(series: list[dict]) -> Markup:
    """Bar chart of transcribed minutes per day, as inline SVG (no inline styles: CSP-safe)."""
    width, height, pad_top, pad_bottom = 1000, 220, 16, 1
    n = len(series)
    peak = max((d["audio_seconds"] for d in series), default=0) / 60
    scale_max = peak if peak > 0 else 1
    slot = width / max(n, 1)
    bar_w = max(slot * 0.62, 2)
    plot_h = height - pad_top - pad_bottom
    parts = [
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Minutos transcritos por dia" preserveAspectRatio="none">',
        f'<line class="chart-axis" x1="0" y1="{height - pad_bottom}" x2="{width}" y2="{height - pad_bottom}"/>',
    ]
    for i, d in enumerate(series):
        minutes = d["audio_seconds"] / 60
        h = 0 if minutes == 0 else max(plot_h * minutes / scale_max, 2)
        x = i * slot + (slot - bar_w) / 2
        y = height - pad_bottom - h
        label = f'{d["day"].strftime("%d/%m")}: {fmt_minutes(d["audio_seconds"])} min, {d["requests"]} requisições'
        parts.append(
            f'<g class="chart-bar"><rect class="chart-hit" x="{i * slot:.1f}" y="0" width="{slot:.1f}" height="{height}"/>'
            f'<rect class="chart-fill" x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" rx="2"/>'
            f"<title>{escape(label)}</title></g>"
        )
    parts.append("</svg>")
    if n:
        labels = [series[i]["day"].strftime("%d/%m") for i in sorted({0, n // 2, n - 1})]
        parts.append('<div class="chart-labels" aria-hidden="true">' + "".join(f"<span>{lb}</span>" for lb in labels) + "</div>")
    return Markup("".join(parts))
