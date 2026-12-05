#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Check delegation quotas and record provider cooldowns."""

from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


logger = logging.getLogger("quota_status")
GOOGLE_GROUPS = {
    "google_gemini": "Gemini Models",
    "google_claude": "Claude and GPT models",
}
PROVIDERS = (*GOOGLE_GROUPS, "codex", "claude_code")
SECRET_PATTERN = re.compile(r"token|secret|password|api[_-]?key|bearer|authorization", re.I)
ISO_TIMESTAMP = re.compile(
    r"\b(?P<timestamp>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?"
    r"(?:Z|[+-]\d{2}:?\d{2})?)\b(?:\s*\((?P<zone>[^()\s]+)\))?"
)
RESET_TIME = re.compile(
    r"\bresets\s+(?:(?P<month>[a-z]{3})\s+(?P<day>\d{1,2}),\s*)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?:\s*(?P<meridiem>[ap]m))?"
    r"\b(?:\s*\((?P<zone>[^()\s]+)\))?",
    re.I,
)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


class ProbeError(Exception):
    """A safe reason code for a failed live quota check."""


class StateError(Exception):
    """A safe reason code for a refused state operation."""


class IsoFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        return datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds")


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error(redact(message))


def redact(text: str) -> str:
    return "[redacted]" if SECRET_PATTERN.search(text) else text


def timestamp(value: datetime) -> str:
    return value.isoformat(timespec="seconds" if not value.microsecond else "microseconds")


def parse_timestamp(value: str, zone_name: str | None = None) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        return parsed
    return parsed.replace(tzinfo=ZoneInfo(zone_name)) if zone_name else parsed.astimezone()


def message_reset(message: str, now: datetime) -> datetime | None:
    for match in ISO_TIMESTAMP.finditer(message):
        try:
            return parse_timestamp(match["timestamp"], match["zone"])
        except (ValueError, OverflowError, ZoneInfoNotFoundError):
            continue

    match = RESET_TIME.search(message)
    if match is None:
        return None
    hour = int(match["hour"])
    meridiem = match["meridiem"]
    if meridiem:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridiem.lower() == "pm" else 0)
    elif match["minute"] is None:
        return None

    try:
        zone = ZoneInfo(match["zone"]) if match["zone"] else None
        local_now = now.astimezone(zone)
        wall_time = datetime(
            local_now.year,
            MONTHS.index(match["month"].lower()) + 1 if match["month"] else local_now.month,
            int(match["day"]) if match["day"] else local_now.day,
            hour,
            int(match["minute"] or 0),
        )
        reset = wall_time.astimezone() if zone is None else wall_time.replace(tzinfo=zone)
        if match["month"]:
            if reset <= now - timedelta(days=1):
                wall_time = wall_time.replace(year=wall_time.year + 1)
            else:
                return reset
        elif reset <= now:
            wall_time += timedelta(days=1)
        else:
            return reset
        return wall_time.astimezone() if zone is None else wall_time.replace(tzinfo=zone)
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None


def default_state_path() -> Path:
    override = os.environ.get("AI_QUOTA_STATE_FILE")
    if override:
        return Path(override)
    state_home = os.environ.get("XDG_STATE_HOME")
    base = Path(state_home) if state_home else Path.home() / ".local" / "state"
    return base / "ai-workflow" / "quota-cooldowns.json"


def refuse_symlink(path: Path) -> None:
    if path.is_symlink():
        raise StateError("symlink")


def read_state(path: Path, run_id: str, *, writing: bool = False) -> dict:
    try:
        refuse_symlink(path)
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, StateError) as error:
        if writing:
            raise
        reason = str(error) if isinstance(error, StateError) else type(error).__name__
        logger.warning("state_unreadable run_id=%s reason=%s", run_id, reason)
        return {}
    except (ValueError, RecursionError):
        logger.warning("state_corrupt run_id=%s reason=invalid_json writing=%s", run_id, writing)
        return {}

    try:
        if type(state["version"]) is not int or state["version"] != 1:
            raise ValueError
        cooldowns = {}
        for provider, entry in state["cooldowns"].items():
            if provider not in PROVIDERS or not isinstance(entry, dict):
                raise ValueError
            cooldowns[provider] = {
                "resets_at": timestamp(parse_timestamp(entry["resets_at"])),
                "recorded_at": timestamp(parse_timestamp(entry["recorded_at"])),
                "reason": redact(entry["reason"]),
                "source": redact(entry["source"]),
            }
        return cooldowns
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        logger.warning("state_corrupt run_id=%s reason=invalid_schema writing=%s", run_id, writing)
        return {}


@contextmanager
def state_update(path: Path):
    """Serialize read-modify-write across processes using a stable lock file."""
    refuse_symlink(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lease = path.with_name(path.name + ".lease")
    refuse_symlink(lease)
    fd = os.open(lease, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def write_state(path: Path, cooldowns: dict) -> None:
    fd, temporary_name = tempfile.mkstemp(dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"version": 1, "cooldowns": cooldowns}, stream)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        refuse_symlink(path)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def active_cooldown(cooldowns: dict, provider: str) -> dict | None:
    entry = cooldowns.get(provider)
    if entry and datetime.now(timezone.utc) < parse_timestamp(entry["resets_at"]):
        return {**entry, "available": False, "status": "cooldown", "source": "cooldown_state"}
    return None


def resolve_binary(command: str, env_name: str) -> str:
    override = os.environ.get(env_name)
    binary = str(Path(override).absolute()) if override else shutil.which(command)
    if not binary or not Path(binary).is_file():
        raise ProbeError(f"{command}_not_found")
    return binary


def finite_number(value) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))


def read_google(timeout: float) -> list:
    agy = resolve_binary("agy", "AI_QUOTA_AGY_BIN")
    try:
        result = subprocess.run(
            [agy, "-p", "/usage", "--output-format", "json"],
            env={**os.environ, "AGY_CLI_DISABLE_AUTO_UPDATE": "1"},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ProbeError("agy_timeout") from None
    except OSError:
        raise ProbeError("agy_start_failed") from None
    if result.returncode != 0:
        raise ProbeError(f"agy_exit_{result.returncode}")
    try:
        payload = json.loads(result.stdout)
    except (ValueError, RecursionError):
        raise ProbeError("agy_invalid_json") from None
    try:
        groups = payload["command"]["data"]["groups"]
        if isinstance(groups, list) and all(isinstance(group, dict) for group in groups):
            return groups
    except (KeyError, TypeError):
        raise ProbeError("agy_missing_groups") from None
    raise ProbeError("agy_missing_groups")


def google_status(groups: list, name: str) -> dict:
    group = next((group for group in groups if group.get("name") == name), None)
    if group is None:
        raise ProbeError("agy_missing_group")
    buckets = group.get("buckets")
    if not isinstance(buckets, list) or not buckets:
        raise ProbeError("agy_missing_buckets")
    projected, exhausted_resets = [], []
    try:
        for bucket in buckets:
            fraction = bucket["remaining_fraction"]
            if not finite_number(fraction):
                raise ValueError
            reset = parse_timestamp(bucket["reset_time"])
            projected.append({
                "id": redact(bucket["id"]),
                "window": redact(bucket["window"]),
                "remaining_fraction": fraction,
                "reset_time": bucket["reset_time"],
            })
            if fraction <= 0:
                exhausted_resets.append((reset.astimezone(timezone.utc), bucket["reset_time"]))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise ProbeError("agy_invalid_bucket") from None
    available = not exhausted_resets
    result = {
        "available": available,
        "status": "ok" if available else "exhausted",
        "min_remaining_fraction": min(bucket["remaining_fraction"] for bucket in projected),
        "buckets": projected,
    }
    if exhausted_resets:
        result["resets_at"] = max(exhausted_resets, key=lambda candidate: candidate[0])[1]
    return result


def read_rpc_reply(stream, request_id: int) -> dict:
    for line in stream:
        try:
            response = json.loads(line)
        except (ValueError, RecursionError):
            raise ProbeError("codex_invalid_json") from None
        if not isinstance(response, dict):
            raise ProbeError("codex_unexpected_reply")
        if response.get("id") != request_id or "method" in response:
            continue
        if "error" in response:
            raise ProbeError(f"codex_rpc_error_{request_id}")
        result = response.get("result")
        if not isinstance(result, dict):
            raise ProbeError("codex_unexpected_reply")
        return result
    raise ProbeError("codex_rpc_eof")


def exchange_codex(process: subprocess.Popen, replies: queue.Queue) -> None:
    def send(method: str, params: dict, request_id: int | None = None) -> None:
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            request["id"] = request_id
        process.stdin.write((json.dumps(request) + "\n").encode("utf-8"))

    try:
        # Keep buffering on the reader thread so closing the raw pipe cannot
        # wait on a buffered readline lock during timeout cleanup.
        stream = io.BufferedReader(process.stdout)
        send("initialize", {"clientInfo": {"name": "quota-status", "version": "1.0"}}, 1)
        read_rpc_reply(stream, 1)
        send("initialized", {})
        send("account/rateLimits/read", {}, 2)
        replies.put(read_rpc_reply(stream, 2))
    except ProbeError as error:
        replies.put(error)
    except (OSError, ValueError):
        replies.put(ProbeError("codex_rpc_io_failed"))


def read_codex(timeout: float) -> dict:
    codex = resolve_binary("codex", "AI_QUOTA_CODEX_BIN")
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(
            [codex, "app-server", "--disable", "multi_agent", "--disable", "multi_agent_v2"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
        )
    except OSError:
        raise ProbeError("codex_start_failed") from None
    replies = queue.Queue()
    reader = threading.Thread(target=exchange_codex, args=(process, replies), daemon=True)
    try:
        reader.start()
        remaining = max(0, deadline - time.monotonic())
        try:
            result = replies.get(timeout=min(remaining, threading.TIMEOUT_MAX))
        except queue.Empty:
            raise ProbeError("codex_timeout") from None
        if time.monotonic() >= deadline:
            raise ProbeError("codex_timeout")
        if isinstance(result, ProbeError):
            raise result
        return result
    finally:
        process.stdin.close()
        try:
            process.terminate()
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            process.stdout.close()


def codex_status(result: dict) -> dict:
    ordinary = result.get("ordinaryUsageAllowed")
    limits = result.get("rateLimits")
    if type(ordinary) is not bool or not isinstance(limits, dict):
        raise ProbeError("codex_unexpected_limits")
    reached = limits.get("rateLimitReachedType")
    spend = limits.get("spendControlReached")
    credits = limits.get("credits")
    plan = limits.get("planType")
    if (
        (reached is not None and not isinstance(reached, str))
        or (spend is not None and type(spend) is not bool)
        or (plan is not None and not isinstance(plan, str))
        or (credits is not None and not isinstance(credits, dict))
    ):
        raise ProbeError("codex_unexpected_limits")
    credits = credits or {}
    has_credits, unlimited = credits.get("hasCredits"), credits.get("unlimited")
    if any(value is not None and type(value) is not bool for value in (has_credits, unlimited)):
        raise ProbeError("codex_unexpected_limits")

    windows = {}
    resets, exhausted_resets = [], []
    try:
        for name in ("primary", "secondary"):
            window = limits.get(name)
            if window is None:
                windows[name] = None
                continue
            used = window["usedPercent"]
            reset = window.get("resetsAt")
            if not finite_number(used) or (reset is not None and type(reset) is not int):
                raise ValueError
            windows[name] = used
            if reset is not None:
                resets.append(reset)
                if used >= 100:
                    exhausted_resets.append(reset)
        available = ordinary and reached is None and spend is not True
        candidates = exhausted_resets or resets
        reset_at = datetime.fromtimestamp(max(candidates)).astimezone() if not available and candidates else None
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError):
        raise ProbeError("codex_unexpected_window") from None
    return {
        "available": available,
        "status": "ok" if available else "exhausted",
        "source": "codex_app_server",
        "ordinary_usage_allowed": ordinary,
        "primary_used_percent": windows["primary"],
        "secondary_used_percent": windows["secondary"],
        "resets_at": timestamp(reset_at) if reset_at else None,
        "plan_type": redact(plan) if plan is not None else None,
        "has_credits": has_credits,
        "unlimited_credits": unlimited,
        "rate_limit_reached_type": redact(reached) if reached is not None else None,
    }


def probe(providers: list[str], timeout: float, cooldowns: dict, run_id: str) -> dict:
    start = time.monotonic()
    live_error = None
    if providers[0] in GOOGLE_GROUPS:
        try:
            groups = read_google(timeout)
        except ProbeError as error:
            live_error = str(error)

    results = {}
    for provider in providers:
        error_reason = live_error
        try:
            if error_reason is not None:
                raise ProbeError(error_reason)
            if provider in GOOGLE_GROUPS:
                result = google_status(groups, GOOGLE_GROUPS[provider])
            elif provider == "codex":
                result = codex_status(read_codex(timeout))
            else:
                result = active_cooldown(cooldowns, provider) or {
                    "available": True, "status": "ok", "source": "cooldown_state",
                }
        except ProbeError as error:
            error_reason = str(error)
            result = active_cooldown(cooldowns, provider)
            if result is not None:
                result["live_probe_error"] = error_reason
            else:
                result = {"available": None, "status": "unknown", "reason": error_reason}
        logger.log(
            logging.WARNING if error_reason else logging.INFO,
            "checked run_id=%s provider=%s status=%s elapsed_ms=%d resets_at=%s reason=%s",
            run_id, provider, result["status"], elapsed_ms(start), result.get("resets_at"), error_reason,
        )
        results[provider] = result
    return results


def elapsed_ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def check(args, run_id: str, start: float) -> dict:
    cooldowns = read_state(args.state_file, run_id)
    batches = [[provider for provider in args.providers if provider in GOOGLE_GROUPS]]
    batches.extend([provider] for provider in args.providers if provider not in GOOGLE_GROUPS)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [
            pool.submit(probe, batch, args.timeout, cooldowns, run_id)
            for batch in batches if batch
        ]
        results = {}
        for future in concurrent.futures.as_completed(futures):
            results.update(future.result())
    return {
        "checked_at": timestamp(datetime.now().astimezone()),
        "elapsed_ms": elapsed_ms(start),
        "providers": {provider: results[provider] for provider in args.providers},
    }


def positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a finite positive number") from None
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("expected a finite positive number")
    return number


def parse_providers(value: str) -> list[str]:
    providers = []
    for name in value.split(","):
        name = name.strip()
        if name == "google":
            providers.extend(GOOGLE_GROUPS)
        elif name in PROVIDERS:
            providers.append(name)
        else:
            raise argparse.ArgumentTypeError("unknown provider")
    return list(dict.fromkeys(providers))


def parse_resets_at(value: str) -> datetime:
    try:
        return parse_timestamp(value)
    except (ValueError, OverflowError):
        raise argparse.ArgumentTypeError("expected an ISO 8601 timestamp") from None


def parse_args(argv: list[str] | None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help")):
        argv = ["check", *argv]
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="check quota availability (default)")
    check_parser.add_argument("--providers", type=parse_providers, default=PROVIDERS)
    check_parser.add_argument("--timeout", type=positive_float, default=15.0)
    record = commands.add_parser("record-exhausted", help="record a quota reset timestamp")
    record.add_argument("--provider", choices=PROVIDERS, required=True)
    record.add_argument("--resets-at", type=parse_resets_at)
    record.add_argument("--message")
    record.add_argument("--ttl-minutes", type=positive_float, default=15.0)
    record.add_argument("--reason")
    clear = commands.add_parser("clear", help="remove one or all cooldowns")
    target = clear.add_mutually_exclusive_group(required=True)
    target.add_argument("--provider", choices=PROVIDERS)
    target.add_argument("--all", action="store_true")
    for command in (check_parser, record, clear):
        command.add_argument("--state-file", type=Path)
        command.add_argument("--pretty", action="store_true")
        command.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    args.state_file = args.state_file or default_state_path()
    if args.command == "record-exhausted":
        now = datetime.now(timezone.utc)
        reset, source = args.resets_at, "explicit"
        if reset is None:
            reset, source = message_reset(args.message or "", now), "message"
        if reset is None:
            source = "fallback_ttl"
            try:
                reset = (now + timedelta(minutes=args.ttl_minutes)).astimezone()
            except OverflowError:
                record.error("--ttl-minutes produces an out-of-range timestamp")
        args.entry = {
            "resets_at": timestamp(reset),
            "recorded_at": timestamp(now.astimezone()),
            "reason": redact(args.reason if args.reason is not None else "usage_limit_reached"),
            "source": source,
        }
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    handler = logging.StreamHandler()
    handler.setFormatter(IsoFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.WARNING if args.quiet else logging.INFO)
    run_id = uuid.uuid4().hex[:12]
    start = time.monotonic()
    targets = ",".join(args.providers) if args.command == "check" else args.provider or "all"
    logger.info(
        "start run_id=%s command=%s providers=%s state_file=%s timeout=%s",
        run_id, args.command, targets, json.dumps(redact(str(args.state_file))), getattr(args, "timeout", None),
    )
    if args.command == "check":
        output = check(args, run_id, start)
        statuses = [entry["status"] for entry in output["providers"].values()]
        logger.info(
            "done run_id=%s count=%d ok=%d exhausted=%d cooldown=%d unknown=%d elapsed_ms=%d",
            run_id, len(statuses), statuses.count("ok"), statuses.count("exhausted"),
            statuses.count("cooldown"), statuses.count("unknown"), elapsed_ms(start),
        )
    else:
        try:
            with state_update(args.state_file):
                cooldowns = read_state(args.state_file, run_id, writing=True)
                if args.command == "record-exhausted":
                    cooldowns[args.provider] = args.entry
                    output = {"provider": args.provider, **args.entry}
                    count = 1
                    if args.entry["source"] == "fallback_ttl":
                        logger.warning(
                            "reset_fallback run_id=%s provider=%s reason=missing_reset_time ttl_minutes=%s",
                            run_id, args.provider, args.ttl_minutes,
                        )
                else:
                    cleared = list(cooldowns) if args.all else [args.provider] if args.provider in cooldowns else []
                    for provider in cleared:
                        del cooldowns[provider]
                    output = {"cleared": cleared}
                    count = len(cleared)
                write_state(args.state_file, cooldowns)
        except (OSError, StateError) as error:
            reason = str(error) if isinstance(error, StateError) else type(error).__name__
            logger.error("state_update_failed run_id=%s reason=%s elapsed_ms=%d", run_id, reason, elapsed_ms(start))
            return 1
        if args.command == "record-exhausted":
            logger.info(
                "recorded run_id=%s provider=%s resets_at=%s source=%s",
                run_id, args.provider, args.entry["resets_at"], args.entry["source"],
            )
        logger.info("done run_id=%s count=%d elapsed_ms=%d", run_id, count, elapsed_ms(start))
    print(json.dumps(output, ensure_ascii=True, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
