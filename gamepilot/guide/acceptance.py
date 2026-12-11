"""Guide acceptance check: ask N questions on a real (or demo) source and report.

    python -m gamepilot.guide.acceptance --source uvc:0 --platform ps5 --game gta_vi \\
        --route ollama --model qwen2.5vl:7b
    python -m gamepilot.guide.acceptance --source fixture --route ollabridge_cloud \\
        --model free-fast --cloud-consent

Uses the same GuideManager as the app: provider check at start, fresh frame per
question, read-only. Prints a JSON report (route, served model, latency p50/p95,
answers). Frames are not saved unless you pass --save-frames DIR (local
development only: lets you, or a local Claude Code session, look at what the
Guide saw for each question). Keys come from the usual GAMEPILOT_* variables.
Cloud routes need --cloud-consent (screenshots leave this PC). Each question is
one request to the chosen provider, plus about two for the start-up check.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

from .api import KEY_ENV, _ollabridge_key
from .models import GuideError
from .providers import CLOUD_ROUTES, ROUTES
from .session import GuideManager, SessionSettings

DEFAULT_QUESTIONS = (
    "What is my current objective, and which way should I go on the minimap?",
    "What do you see on screen right now?",
    "Is there an interesting place to explore nearby?",
)


def parse_source(text: str) -> dict:
    kind, _, arg = text.partition(":")
    if kind == "fixture":
        return {"kind": "fixture", "scene": arg or "north_east"}
    if kind == "uvc":
        return {"kind": "uvc", "device_index": int(arg or 0)}
    if kind == "screen":
        return {"kind": "screen", "monitor": int(arg or 1)}
    if kind == "window" and arg:
        return {"kind": "window", "title": arg}
    raise SystemExit(
        f"unknown source {text!r}: use fixture[:scene], uvc:<index>, screen:<n> or window:<title>"
    )


def percentile(values: list[int], q: float) -> int | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, round(q * (len(s) - 1)))]


def run(args: argparse.Namespace) -> dict:
    source = parse_source(args.source)
    platform_id = "demo" if source["kind"] == "fixture" else args.platform
    cloud = args.route in CLOUD_ROUTES
    provider = {
        "route": args.route,
        "model": args.model,
        "base_url": args.base_url,
        "cloud_consent": bool(args.cloud_consent),
        # OllaBridge Cloud: the same sign-in as the app (env key, else the PC's
        # paired device from "Sign in with OllaBridge"); others: their env key.
        "api_key": (
            _ollabridge_key()
            if args.route == "ollabridge_cloud"
            else os.environ.get(KEY_ENV.get(args.route, ""), "")
        ),
    }
    settings = SessionSettings(
        platform_id=platform_id,
        game_id=args.game,
        spoiler_policy=args.spoilers,
        strict_local=not cloud,
        source=source,
        provider=provider,
    )
    questions = (list(args.question) or list(DEFAULT_QUESTIONS))[: args.max_questions]
    report: dict = {
        "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "source": source,
        "platform": platform_id,
        "game": args.game,
        "route": args.route,
        "model": args.model,
        "card": args.card or None,
        "answers": [],
    }
    mgr = GuideManager()
    t0 = time.monotonic()
    try:
        status = mgr.start(settings)
    except GuideError as e:
        report["start_error"] = {"code": e.code, "message": e.message}
        return report
    report["start_s"] = round(time.monotonic() - t0, 2)
    report["fixture"] = bool(status["source"]["fixture"])
    report["capture_health"] = status["source"]["health"]
    save_dir = Path(args.save_frames) if args.save_frames else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)
    try:
        for i, q in enumerate(questions, 1):
            if save_dir:  # the picture right before the question (fresh grab)
                jpeg, _meta = mgr.preview_jpeg()
                (save_dir / f"q{i:02d}.jpg").write_bytes(jpeg)
            try:
                a = mgr.ask(q)
                report["answers"].append(
                    {
                        "question": q,
                        "answer": a.answer,
                        "observed": a.observed,
                        "unknowns": a.unknowns,
                        "ask_user_to_show": a.ask_user_to_show,
                        "served_model": a.served_model,
                        "frame_age_s": a.frame_age_s,
                        "latency_ms": a.latency_ms,
                    }
                )
            except GuideError as e:
                report["answers"].append({"question": q, "error": e.code, "message": e.message})
    finally:
        mgr.stop()
    totals = [a["latency_ms"]["total"] for a in report["answers"] if "latency_ms" in a]
    report["summary"] = {
        "asked": len(questions),
        "answered": len(totals),
        "errors": len(questions) - len(totals),
        "latency_ms_p50": int(statistics.median(totals)) if totals else None,
        "latency_ms_p95": percentile(totals, 0.95),
        "served_models": sorted(
            {a["served_model"] for a in report["answers"] if a.get("served_model")}
        ),
    }
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument(
        "--source",
        default="fixture",
        help="fixture[:scene] | uvc:<index> | screen:<n> | window:<title>",
    )
    p.add_argument("--platform", default="ps5")
    p.add_argument("--game", default="gta_vi")
    p.add_argument("--spoilers", default="hints", choices=("none", "hints", "full"))
    p.add_argument("--route", default="mock", choices=ROUTES)
    p.add_argument("--model", default="")
    p.add_argument("--base-url", default="")
    p.add_argument(
        "--cloud-consent", action="store_true", help="allow sending frames to a cloud AI"
    )
    p.add_argument("--question", action="append", default=[], help="repeatable")
    p.add_argument("--max-questions", type=int, default=3)
    p.add_argument("--card", default="", help="record the capture card model, e.g. 'Elgato HD60 X'")
    p.add_argument(
        "--save-frames",
        default="",
        help="local dev only: save the frame for each question as qNN.jpg in this folder",
    )
    args = p.parse_args(argv)
    if args.route in CLOUD_ROUTES and not args.cloud_consent:
        print("cloud routes need --cloud-consent (frames leave this PC)", file=sys.stderr)
        return 2
    report = run(args)
    print(json.dumps(report, indent=2))
    return 0 if report.get("answers") and not report["summary"]["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
