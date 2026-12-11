"""Check the capture card on its own, before any AI is involved.

    gamepilot guide --check            (or: python -m gamepilot.guide.hwcheck)
    gamepilot guide --check --device 1 --seconds 5 --save-frame .dev-data/check.jpg

Lists the video devices, opens the best capture card (or ``--device``) for a few
seconds through the same code the Guide uses, and prints what it saw: backend,
resolution, frames per second, black or frozen picture, with a fix for each
problem. The card is released at the end. No network, no AI. ``--save-frame``
writes one JPEG for you to look at (local development only; nothing is saved
otherwise).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from .frames import UVCFrameSource, encode_jpeg, list_video_devices
from .models import GuideError

TIPS = {
    "black": "Black picture: turn the PS5 on, check the HDMI cable goes into the card's "
    "HDMI IN, and turn HDCP off (PS5: Settings > System > HDMI > Enable HDCP).",
    "frozen": "Frozen picture: move in the game; if it stays frozen, replug the card's USB.",
    "low_fps": "Low frame rate: use a USB 3 port on the PC (blue or marked SS) for the card.",
    "small": "Low resolution: set the PS5 to 1080p (Settings > Screen and Video > Resolution) "
    "and turn HDR off if colours look washed out.",
}


def run(
    device: int | None = None,
    seconds: float = 3.0,
    save_frame: str | None = None,
    devices=None,
    source_factory=UVCFrameSource,
) -> dict[str, Any]:
    found = devices if devices is not None else list_video_devices()
    report: dict[str, Any] = {"devices": found, "ok": False, "problems": [], "tips": []}
    if device is None:
        cards = [d for d in found if d.get("likely_capture_card")]
        if not cards:
            report["problems"].append("no capture card found by name")
            report["tips"].append(
                "Plug the card's USB into this PC, close Elgato 4K Capture Utility and OBS, "
                "then run the check again. If your card has an unusual name, pass "
                "--device N with its number from the list above."
            )
            return report
        device = int(cards[0]["index"])
    report["device"] = device
    name = next((d.get("name") for d in found if d.get("index") == device), f"device {device}")
    report["device_name"] = name
    src = source_factory(device)
    try:
        t0 = time.monotonic()
        src.open()
        report["open_ms"] = int((time.monotonic() - t0) * 1000)
        report["backend"] = getattr(src, "backend", None)
        seen, last = 0, None
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            f = src.latest(fresh=False)
            if f.timestamp != last:
                seen, last = seen + 1, f.timestamp
            time.sleep(0.005)
        frame = src.latest(fresh=False)
        health = src.health()
        report.update(
            width=frame.width,
            height=frame.height,
            fps=round(seen / seconds, 1),
            health=health,
        )
        if save_frame:
            Path(save_frame).parent.mkdir(parents=True, exist_ok=True)
            Path(save_frame).write_bytes(encode_jpeg(frame.rgb, 85))
            report["saved_frame"] = save_frame
        problems = list(health.get("problems") or [])
        if any("black" in p for p in problems):
            report["tips"].append(TIPS["black"])
        if any("frozen" in p for p in problems):
            report["tips"].append(TIPS["frozen"])
        if report["fps"] < 15:
            problems.append(f"only {report['fps']} frames per second")
            report["tips"].append(TIPS["low_fps"])
        if frame.width < 1280:
            problems.append(f"resolution {frame.width}x{frame.height}")
            report["tips"].append(TIPS["small"])
        report["problems"] = problems
        report["ok"] = not problems
    except GuideError as e:
        report["problems"].append(f"{e.code}: {e.message}")
    finally:
        src.close()
    return report


def _print(report: dict[str, Any]) -> None:
    print("Video devices:")
    for d in report["devices"]:
        mark = "  <- capture card" if d.get("likely_capture_card") else ""
        print(f"  [{d['index']}] {d['name']}{mark}")
    if "device" in report:
        print(f"\nChecked [{report['device']}] {report.get('device_name')}")
    if "width" in report:
        print(
            f"  picture {report['width']}x{report['height']}, {report['fps']} fps, "
            f"opened in {report['open_ms']} ms via {report.get('backend')}"
        )
    if report.get("saved_frame"):
        print(f"  saved one frame to {report['saved_frame']}")
    print("\nResult:", "READY - the Guide can see your game." if report["ok"] else "NOT READY")
    for p in report["problems"]:
        print("  problem:", p)
    for t in report["tips"]:
        print("  fix:", t)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gamepilot guide --check", description=__doc__.split("\n")[0])
    ap.add_argument("--device", type=int, default=None, help="device number from the list")
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--save-frame", default=None, help="write one JPEG here (local dev only)")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    a = ap.parse_args(argv)
    report = run(a.device, max(1.0, a.seconds), a.save_frame)
    if a.json:
        print(json.dumps({k: v for k, v in report.items() if k != "health"}, indent=2))
    else:
        _print(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
