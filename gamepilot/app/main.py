import argparse
import json
import subprocess
import sys
from pathlib import Path

from gamepilot.app.decision.planner_llm import plan_goal
from gamepilot.app.decision.policy_selector import select_policy
from gamepilot.app.models.registry import RuntimeRegistry
from gamepilot.app.orchestrator import run
from gamepilot.app.perception.detector import create_detector
from gamepilot.app.perception.screen_capture import iter_video_frames
from gamepilot.app.perception.state_builder import build_state

MODEL_HOME = Path.home() / ".gamepilot" / "models"


def main() -> int:
    parser = argparse.ArgumentParser(prog="gamepilot")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("start")
    demo = sub.add_parser("demo")
    demo.add_argument("--video", required=True)
    demo.add_argument("--every", type=int, default=30)
    demo.add_argument("--max-frames", type=int, default=10)
    demo.add_argument("--detector", choices=["mock", "opencv", "yolo"], default="opencv")
    api_p = sub.add_parser("api")
    api_p.add_argument("--host", default="127.0.0.1", help="bind address (default: this PC only)")
    api_p.add_argument("--port", type=int, default=8000)
    guide_p = sub.add_parser("guide", help="start the read-only Guide and open it in the browser")
    guide_p.add_argument("--port", type=int, default=8000)
    guide_p.add_argument("--no-browser", action="store_true")
    guide_p.add_argument("--check", action="store_true", help="check the capture card only (no AI)")
    guide_p.add_argument("--device", type=int, default=None, help="with --check: device number")
    guide_p.add_argument("--save-frame", default=None, help="with --check: write one JPEG here")
    models = sub.add_parser("models")
    models_sub = models.add_subparsers(dest="models_cmd")
    models_sub.add_parser("list")
    dl = models_sub.add_parser("download")
    dl.add_argument("name", help="Hugging Face repo id, e.g. org/model")
    models_sub.add_parser("path")

    args = parser.parse_args()

    if args.cmd in (None, "start"):
        run()
    elif args.cmd == "demo":
        detector = create_detector(args.detector)
        runtime = RuntimeRegistry()
        timeline = []
        for frame_idx, frame in iter_video_frames(args.video, every=args.every, max_frames=args.max_frames):
            state = build_state(detector.detect(frame))
            goal = plan_goal(state)
            policy = select_policy(goal)
            action = runtime.predict(policy, state, goal)
            timeline.append({"frame": frame_idx, "state": state, "goal": goal, "policy": policy, "action": action})
        print(json.dumps(timeline, indent=2))
    elif args.cmd == "api":
        subprocess.run(
            [sys.executable, "-m", "uvicorn", "gamepilot.app.api.server:app", "--host", args.host, "--port", str(args.port)],
            check=False,
        )
    elif args.cmd == "guide" and args.check:
        from gamepilot.guide import hwcheck

        argv = []
        if args.device is not None:
            argv += ["--device", str(args.device)]
        if args.save_frame:
            argv += ["--save-frame", args.save_frame]
        return hwcheck.main(argv)
    elif args.cmd == "guide":
        import threading
        import webbrowser

        import uvicorn

        url = f"http://127.0.0.1:{args.port}/app#guide"
        if not args.no_browser:
            threading.Timer(1.5, webbrowser.open, args=(url,)).start()
        print(f"GamePilot Guide: {url}  (Ctrl+C to stop)")
        uvicorn.run("gamepilot.app.api.server:app", host="127.0.0.1", port=args.port, log_level="warning")
    elif args.cmd == "models":
        MODEL_HOME.mkdir(parents=True, exist_ok=True)
        if args.models_cmd == "list":
            models_found = sorted([p.name for p in MODEL_HOME.iterdir() if p.is_dir()])
            print(json.dumps({"models": models_found}, indent=2))
        elif args.models_cmd == "download":
            from huggingface_hub import snapshot_download

            local_dir = snapshot_download(repo_id=args.name, local_dir=str(MODEL_HOME / args.name.replace('/', '__')), local_dir_use_symlinks=False)
            print(json.dumps({"downloaded": args.name, "path": str(local_dir)}, indent=2))
        elif args.models_cmd == "path":
            print(str(MODEL_HOME))
    return 0
