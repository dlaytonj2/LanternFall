"""Play Lanternfall in a terminal: `python -m lanternfall`."""

from __future__ import annotations

import argparse
import sys
import textwrap
import time

from .assist import make_interpreter
from .engine import Game
from .loader import load_world
from .saves import FileSaveStore
from .settings import Settings

PROMPT = "\n> "


def _emit(lines: list[str], settings: Settings) -> None:
    for line in lines:
        # Wrap prose to 72 columns, but leave drawings (the map) exactly as drawn.
        text = "\n".join(
            p if not p or "  " in p else textwrap.fill(p, 72) for p in line.split("\n")
        )
        if settings.teletype and sys.stdout.isatty():
            for ch in text + "\n":
                sys.stdout.write(ch)
                sys.stdout.flush()
                time.sleep(1 / settings.teletype_cps)
        else:
            print(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lanternfall", description=__doc__)
    ap.add_argument("--world", help="path to a world YAML file")
    ap.add_argument("--saves", default="~/.lanternfall/saves", help="save folder")
    ap.add_argument("--fast", action="store_true", help="turn off the teletype effect")
    ap.add_argument("--no-ai", action="store_true", help="turn off the AI assist")
    args = ap.parse_args(argv)

    settings = Settings(ai_assist=not args.no_ai, teletype=not args.fast)
    interpreter = make_interpreter(settings.ai_assist)
    game = Game(load_world(args.world), saves=FileSaveStore(args.saves), interpreter=interpreter)
    _emit(game.start(), settings)
    while not game.quit_requested:
        try:
            line = input(PROMPT)
        except (EOFError, KeyboardInterrupt):
            print()
            break
        _emit(game.handle(line), settings)
    return 0
