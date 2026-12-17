"""AI assist: Claude rephrases commands the classic parser can't read.

The model never decides what happens. It may only answer with one command
built from the game's own verbs, the objects in view and the exits here,
or with UNKNOWN. The engine then parses and runs that command exactly as if
the player had typed it, so every rule, puzzle and refusal still applies.

Works without credentials: if the `anthropic` package is missing or no key
or `ant auth login` profile is found, assist switches itself off quietly.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from .parser import DIRECTION_WORDS, VERB_PHRASES, ParseError, parse

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
CALL_LIMIT = 60  # per game session
TIMEOUT_S = 20.0

SYSTEM = """\
You translate a player's free-form input into one command for a classic \
1980s-style text adventure parser.

Answer with exactly one line: either a command, or the word UNKNOWN.

Rules for the command:
- Use only verbs from the VERBS list and only nouns from the VISIBLE list \
(you may shorten a noun to one of its words, such as "key" for "brass key").
- For movement use GO plus a direction from EXITS, or just the direction.
- Use at most one preposition: WITH, INTO, ON or AT.
- Never invent objects, never combine several actions, never add commentary.
- If the input is chatter, a question, an action outside the game, or \
cannot be expressed with these verbs and nouns, answer UNKNOWN.

Examples:
input: could you pick up that old lamp | VISIBLE: tin lantern | answer: take lantern
input: head on up the stairs | EXITS: up, down | answer: up
input: jimmy the shed open using the little key | VISIBLE: shed door, brass key | answer: open shed door with key
input: what is the meaning of life | answer: UNKNOWN"""

VERBS = sorted({v for v in VERB_PHRASES.values()} | {"go"})


class ClaudeInterpreter:
    """The engine's Interpreter, backed by the Claude API."""

    def __init__(
        self,
        client=None,
        *,
        model: str = MODEL,
        call_limit: int = CALL_LIMIT,
        miss_log: str | Path | None = None,
    ) -> None:
        self.model = model
        self.call_limit = call_limit
        self.calls = 0
        self.enabled = True
        self.miss_log = Path(miss_log).expanduser() if miss_log else None
        self._client = client
        self._client_failed = False

    # The engine calls this only after the classic parser has failed.
    def translate(self, line: str, context: dict) -> str | None:
        line = line.strip()
        answer: str | None = None
        if self.enabled and line and self.calls < self.call_limit:
            client = self._get_client()
            if client is not None:
                self.calls += 1
                answer = self._ask(client, line, context)
        self._log_miss(line, context, answer)
        return answer

    # ---------------------------------------------------------------- client

    def _get_client(self):
        if self._client is not None or self._client_failed:
            return self._client
        try:
            import anthropic

            self._client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=1)
        except Exception as err:  # package missing or no credentials
            log.info("AI assist unavailable: %s", err)
            self._client_failed = True
        return self._client

    def _ask(self, client, line: str, context: dict) -> str | None:
        prompt = (
            f"VERBS: {', '.join(VERBS)}\n"
            f"VISIBLE: {', '.join(context.get('visible') or []) or 'nothing'}\n"
            f"EXITS: {', '.join(context.get('exits') or []) or 'none'}\n"
            f"ROOM: {context.get('room', '')}\n\n"
            f"input: {line[:200]}"
        )
        try:
            response = client.beta.messages.create(
                model=self.model,
                max_tokens=2000,
                system=SYSTEM,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[{"role": "user", "content": prompt}],
            )
        except Exception as err:
            log.warning("AI assist call failed: %s", err)
            if _is_auth_error(err):
                self._client_failed, self._client = True, None
            return None
        if response.stop_reason == "refusal":
            return None
        text = "".join(b.text for b in response.content if b.type == "text")
        return clean_answer(text)

    # ------------------------------------------------------------- miss log

    def _log_miss(self, line: str, context: dict, answer: str | None) -> None:
        """Record what the classic parser missed, to grow its vocabulary."""
        if self.miss_log is None:
            return
        try:
            self.miss_log.parent.mkdir(parents=True, exist_ok=True)
            entry = {"t": round(time.time()), "input": line, "room": context.get("room"), "ai": answer}
            with self.miss_log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as err:
            log.debug("could not write miss log: %s", err)


def clean_answer(text: str) -> str | None:
    """Keep only a single command the classic parser accepts."""
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    if not lines:
        return None
    answer = re.sub(r"^(answer|command)\s*:\s*", "", lines[-1], flags=re.I).strip(" .\"'`")
    if not answer or answer.upper() == "UNKNOWN" or len(answer) > 80:
        return None
    if any(sep in answer for sep in (",", ";", " then ")):
        return None
    if answer.lower().split()[0] in DIRECTION_WORDS:
        answer = answer.lower()
    try:
        parse(answer)
    except ParseError:
        return None
    return answer.lower()


def _is_auth_error(err: Exception) -> bool:
    try:
        import anthropic

        return isinstance(err, (anthropic.AuthenticationError, anthropic.PermissionDeniedError))
    except ImportError:
        return False


def make_interpreter(enabled: bool = True, miss_log: str | Path | None = "~/.lanternfall/misses.jsonl"):
    """The interpreter both front ends use; None when assist is off."""
    if not enabled:
        return None
    return ClaudeInterpreter(miss_log=miss_log)
