#!/usr/bin/env python3
"""Claude Code statusline: model name + rate-limit usage, styled to match
Claude Code's own understated terminal UI (dim secondary text, restrained
color used only for warning-level usage, thin subtle progress bars).

Invoked by claude/settings.json's statusLine.command
("python3 ~/.claude/statusline.py"). Python 3 stdlib only: the native Claude
Code binary embeds Bun but does not let scripts run on it, and node is not
guaranteed on every machine, while python3 is already required by Dotbot to
install these dotfiles at all.

Also writes ~/.claude/statusline.snapshot.json, which agent_usage_reporter
falls back to when it cannot read Claude's usage live.
"""
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone

DIM = "\x1b[2m"
RESET = "\x1b[0m"
SNAPSHOT_PATH = os.path.join(os.path.expanduser("~"), ".claude", "statusline.snapshot.json")


def js_round(x):
    """Math.round: halves round up, unlike Python's round-half-to-even."""
    return math.floor(x + 0.5)


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# Original hierarchy: the data (bar fill + percentage) is plain default
# foreground - readable but not colorful; color appears only as a
# warning (yellow >=70% used, red >=90% used). Decoration stays dim.
def warn_color(pct):
    if pct >= 90:
        return "\x1b[31m"
    if pct >= 70:
        return "\x1b[33m"
    return ""


# resets_at is documented as a Unix epoch number, but tolerate an ISO-8601
# string too (and fall back to "now" rather than erroring on an unrecognized
# shape). Returns seconds.
def to_epoch_seconds(v):
    if is_number(v):
        return v
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return time.time()


def remaining(epoch_seconds):
    seconds = max(0, math.floor(epoch_seconds - time.time()))
    if seconds >= 86400:
        return f"{seconds // 86400}d{seconds % 86400 // 3600}h"
    return f"{seconds // 3600}h{seconds % 3600 // 60}m"


# Progress bar: rounded-block pair - filled segments colored, empty
# counterparts dimmed. Medium weight, chosen by the user over thin
# lines (unreadable) and solid blocks (too heavy).
def bar(pct, color):
    width = 5
    filled = min(width, max(0, js_round(pct / 100 * width)))
    if pct > 0 and filled == 0:
        filled = 1
    return color + "▰" * filled + RESET + DIM + "▱" * (width - filled) + RESET


# Shows REMAINING (not used): the bar drains as the window is consumed,
# and the number is what is left. Warning colors still key off usage.
def window(data, label):
    if not data or data.get("used_percentage") is None or data.get("resets_at") is None:
        return None
    pct = js_round(data["used_percentage"])
    rem = 100 - pct
    c = warn_color(pct)
    return (
        DIM + f"{label} " + RESET
        + bar(rem, c) + " "
        + c + f"{rem}% remain" + RESET
        + DIM + f" ↻ {remaining(to_epoch_seconds(data['resets_at']))}" + RESET
    )


# Pace projection for the 7-day window, in the spirit of codexbar
# (github.com/steipete/codexbar): given how much of the window has elapsed
# and how much quota that burned, linearly extrapolate to the reset. This
# script only ever sees one snapshot, so it is the simple linear projection
# rather than codexbar's weighted historical curve.
def pace_part(data):
    if not data or data.get("used_percentage") is None or data.get("resets_at") is None:
        return None
    pct = data["used_percentage"]
    window_secs = 7 * 86400
    elapsed = time.time() - (to_epoch_seconds(data["resets_at"]) - window_secs)

    # Too little of the window has passed for a sane projection, or usage
    # is still at 0 (nothing to extrapolate from) - show nothing.
    if not (elapsed > 3600 and pct > 0):
        return None

    projected = pct * window_secs / elapsed
    if projected >= 100:
        days = math.floor((elapsed * (100 / pct) - elapsed) / 86400)
        return f"\x1b[31m⚡ {days}d to exhaust{RESET}"

    left = js_round(100 - projected)
    # Tight means remaining <=10%. Under a linear projection an absolute
    # "days of buffer" threshold reduces to a fixed percentage anyway.
    if projected >= 90:
        return f"\x1b[33m⚡ {left}% left at reset, tight{RESET}"
    return DIM + f"⚡ {left}% left at reset" + RESET


# Current input tokens, including cache reads/writes but excluding output.
# Show usage only: model-window percentages do not predict auto-compaction.
def ctx_part(data):
    usage = (data.get("context_window") or {}).get("current_usage")
    text = "--"
    if isinstance(usage, dict):
        values = [usage.get(k) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
        if all(is_number(v) and math.isfinite(v) and v >= 0 for v in values):
            total = sum(values)
            text = str(total) if total < 1000 else re.sub(r"\.0$", "", f"{total / 1000:.1f}") + "k"
    return DIM + "ctx " + RESET + text


# Model name, with the reasoning effort level appended dim when present
# (effort is absent when the model has no effort parameter).
def model_part(data):
    model = (data.get("model") or {}).get("display_name") or ""
    level = (data.get("effort") or {}).get("level") or ""
    if not model:
        return ""
    return model + DIM + " · " + level + RESET if level else model


def render(data):
    rate_limits = data.get("rate_limits") or {}
    parts = [
        model_part(data),
        ctx_part(data),
        window(rate_limits.get("five_hour"), "5h"),
        window(rate_limits.get("seven_day"), "7d"),
        pace_part(rate_limits.get("seven_day")),
    ]
    return (DIM + " │ " + RESET).join(p for p in parts if p)


def write_snapshot(data):
    snapshot = {
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "model": data.get("model"),
        "effort": data.get("effort"),
        "context_window": data.get("context_window"),
        "rate_limits": data.get("rate_limits"),
    }
    os.makedirs(os.path.dirname(SNAPSHOT_PATH), exist_ok=True)
    tmp = f"{SNAPSHOT_PATH}.{os.getpid()}.tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, SNAPSHOT_PATH)


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("statusline input is not a JSON object")
        write_snapshot(data)
        # Claude may run this under a C locale; write UTF-8 regardless.
        sys.stdout.buffer.write(render(data).encode("utf-8") + b"\n")
    except Exception as exc:
        if os.environ.get("STATUSLINE_DEBUG"):
            print(exc, file=sys.stderr)


if __name__ == "__main__":
    main()
