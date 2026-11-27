"""Command-line interface for OSphere.

Examples
--------
    python main.py                      # talk to it (faster-whisper)
    python main.py --text "open firefox"
    python main.py --text "create a folder called Projects" --dry-run
    python main.py --demo --dry-run     # scripted walkthrough, no side effects
    python main.py --list-intents
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from osphere import __version__
from osphere.commands.registry import CommandSpec
from osphere.config import Config
from osphere.feedback import help_text
from osphere.intents import Intent
from osphere.pipeline import OSpherePipeline, TurnResult
from osphere.stt.whisper_engine import TextTranscriber, build_transcriber

DEMO_PHRASES = [
    "open firefox",
    "open google.com",
    "what is the date",
    "where am i",
    "create a folder called Projects",
    "list files in Projects",
    "take a screenshot",
    "volume up",
    "delete Projects",
    "shutdown",
    "اعرض الملفات",
    "اعمل فولدر اسمه Demo",
    "كم الساعة",
    "افتح جوجل",
    "ابحث عن python",
    "open frobnitz",
]


def _utf8_console() -> None:
    """Keep Arabic/emoji output from crashing on legacy Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="osphere",
        description="OSphere - control Ubuntu with your voice.",
    )
    parser.add_argument("--text", metavar="SENTENCE", help="Run one text command instead of listening.")
    parser.add_argument("--demo", action="store_true", help="Run a scripted set of example commands (dry run).")
    parser.add_argument("--dry-run", "-n", action="store_true", help="Print the command instead of executing it.")
    parser.add_argument("--yes", "-y", action="store_true", help="Auto-confirm dangerous commands.")
    parser.add_argument("--no-confirm", action="store_true", help="Never ask for confirmation.")
    parser.add_argument("--stt", choices=("whisper", "text"), help="Speech engine (text = type instead of talking).")
    parser.add_argument("--model", help="Whisper model size: tiny, base, small, medium, large-v3.")
    parser.add_argument("--language", help="Force a language code, e.g. en or ar.")
    parser.add_argument("--speak", action="store_true", help="Read answers aloud with espeak-ng.")
    parser.add_argument("--sandbox", help="Folder that file commands are restricted to.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--serve", action="store_true", help="Run the local web dashboard instead of the REPL.")
    parser.add_argument("--host", default="127.0.0.1", help="Dashboard bind address (default: loopback only).")
    parser.add_argument("--port", type=int, default=8765, help="Dashboard port (0 picks a free one).")
    parser.add_argument("--open", action="store_true", help="Open the dashboard in your browser.")
    parser.add_argument("--list-intents", action="store_true", help="Show the supported intents and exits.")
    parser.add_argument("--version", action="version", version=f"OSphere {__version__}")
    return parser


def config_from_args(args: argparse.Namespace) -> Config:
    updates: dict[str, object] = {}
    if args.sandbox:
        updates["sandbox_dir"] = Path(args.sandbox).expanduser()
    if args.dry_run or args.demo:
        updates["dry_run"] = True
    if args.stt:
        updates["stt_engine"] = args.stt
    if args.model:
        updates["whisper_model"] = args.model
    if args.language:
        updates["language"] = args.language
    if args.speak:
        updates["speak"] = True
    if args.yes or args.no_confirm:
        updates["require_confirmation"] = False
    return replace(Config.from_env(), **updates)


def make_confirm(args: argparse.Namespace):
    if args.yes or args.no_confirm:
        return lambda _spec: True

    def ask(spec: CommandSpec) -> bool:
        if not sys.stdin.isatty():
            print(f"⚠️  Refusing without confirmation: {spec.description}.")
            return False
        answer = input(f"⚠️  {spec.description}. This cannot be undone. Continue? [y/N] ")
        return answer.strip().lower() in {"y", "yes"}

    return ask


def print_turn(turn: TurnResult, as_json: bool) -> None:
    if as_json:
        print(json.dumps(turn.to_dict(), ensure_ascii=False, indent=2))
        return
    print(turn.message)
    # The dry-run message already shows the command; avoid printing it twice.
    if turn.spec and not turn.cancelled and not (turn.result and turn.result.dry_run):
        print(f"    $ {turn.spec.preview}")


def exit_code(turn: TurnResult) -> int:
    if turn.cancelled or turn.error:
        return 1
    if turn.result is not None and not turn.result.ok:
        return 1
    return 0


def run_once(args: argparse.Namespace, config: Config) -> int:
    pipeline = OSpherePipeline(config=config, confirm=make_confirm(args))
    if config.stt_engine == "text":
        pipeline.transcriber = TextTranscriber(args.text or "")
    turn = pipeline.handle_text(args.text or "")
    print_turn(turn, args.json)
    return exit_code(turn)


def run_demo(args: argparse.Namespace, config: Config) -> int:
    # The demo always runs dry, so auto-confirming shows the full command flow.
    pipeline = OSpherePipeline(config=config, confirm=lambda _spec: True)
    worst = 0
    for phrase in DEMO_PHRASES:
        print(f"\n🗣  you> {phrase}")
        turn = pipeline.handle_text(phrase)
        print_turn(turn, args.json)
        worst = max(worst, exit_code(turn))
    return worst


def run_text_repl(args: argparse.Namespace, config: Config) -> int:
    pipeline = OSpherePipeline(config=config, confirm=make_confirm(args))
    pipeline.transcriber = TextTranscriber("")
    print("OSphere text mode. Type a command, or 'help' / 'exit'.")
    while True:
        try:
            line = input("🗣  you> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if line.strip().lower() in {"exit", "quit", "bye"}:
            return 0
        if not line.strip():
            continue
        turn = pipeline.handle_text(line)
        print_turn(turn, args.json)


def run_voice(args: argparse.Namespace, config: Config) -> int:
    pipeline = OSpherePipeline(config=config, confirm=make_confirm(args))
    pipeline.transcriber = build_transcriber(config)
    print("OSphere is listening. Speak a command (Ctrl+C to quit).")
    last = 0
    while True:
        try:
            turn = pipeline.handle_voice()
        except KeyboardInterrupt:
            print("\nBye.")
            return last
        print(f"\n🗣  you> {turn.transcript or '(nothing heard)'}")
        print_turn(turn, args.json)
        last = exit_code(turn)


def run_dashboard(args: argparse.Namespace, config: Config) -> int:
    import time
    import webbrowser

    from osphere.web.server import DashboardServer

    try:
        server = DashboardServer(config=config, host=args.host, port=args.port)
    except OSError as exc:
        print(f"Could not start the dashboard on {args.host}:{args.port}: {exc}")
        print("Try another port, e.g. --port 8888.")
        return 1

    server.start()
    # flush: the banner must appear even when stdout is piped to a log file
    print(f"OSphere dashboard: {server.url}", flush=True)
    if config.dry_run:
        print("Mode: dry run (commands are shown, never executed).", flush=True)
    else:
        print("Mode: live (commands are executed on this machine).", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    if args.open:
        webbrowser.open(server.url)

    try:
        while server.is_running:
            time.sleep(0.25)
    except KeyboardInterrupt:
        print("\nBye.")
    finally:
        server.stop()
    return 0


def list_intents() -> None:
    print("OSphere intents:\n")
    for intent in Intent:
        print(f"  {intent.value}")
    print()
    print(help_text())


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_intents:
        list_intents()
        return 0

    config = config_from_args(args)

    if args.serve:
        return run_dashboard(args, config)
    if args.demo:
        return run_demo(args, config)
    if args.text is not None:
        return run_once(args, config)
    if config.stt_engine == "text" or not sys.stdin.isatty():
        return run_text_repl(args, config)
    return run_voice(args, config)
