"""The classic parser: turns a typed line into Command objects.

It knows verbs, directions and grammar words, but not the world's nouns.
Noun phrases are returned as word lists for the engine to resolve against
what the player can see.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import DIRECTIONS

DIRECTION_WORDS = {d: d for d in DIRECTIONS} | {
    "n": "north", "s": "south", "e": "east", "w": "west",
    "ne": "northeast", "nw": "northwest", "se": "southeast", "sw": "southwest",
    "u": "up", "d": "down", "upstairs": "up", "downstairs": "down",
    "inside": "in", "outside": "out",
}

# Phrase -> canonical verb. Longer phrases are tried first.
VERB_PHRASES = {
    "look": "look", "l": "look",
    "look at": "examine", "examine": "examine", "x": "examine",
    "inspect": "examine", "check": "examine", "study": "examine",
    "read": "read",
    "look in": "search", "look under": "search", "search": "search",
    "rummage": "search", "dig": "search",
    "inventory": "inventory", "inv": "inventory", "i": "inventory",
    "take": "take", "get": "take", "grab": "take", "pick up": "take",
    "drop": "drop", "put down": "drop", "discard": "drop",
    "go": "go", "walk": "go", "run": "go", "head": "go",
    "climb": "climb", "enter": "enter", "leave": "exit", "exit": "exit",
    "open": "open", "unlock": "open", "close": "close", "shut": "close",
    "light": "light", "ignite": "light", "burn": "light", "kindle": "light",
    "turn on": "light", "switch on": "light", "strike": "light",
    "extinguish": "extinguish", "snuff": "extinguish", "put out": "extinguish",
    "blow out": "extinguish", "turn off": "extinguish",
    "wind": "wind", "crank": "wind", "turn": "wind",
    "pour": "pour", "fill": "fill", "refill": "fill",
    "use": "use", "push": "push", "press": "push", "pull": "pull",
    "listen": "listen", "listen to": "listen",
    "talk to": "talk", "talk": "talk", "speak to": "talk",
    "wait": "wait", "z": "wait",
}

ARTICLES = {"the", "a", "an", "some", "my", "that", "this"}
PREPOSITIONS = ("with", "using", "into", "in", "onto", "on", "to", "at", "from", "under")
SPLITTERS = re.compile(r"\s*(?:[.,;]|\bthen\b|\band then\b)\s*")


@dataclass
class Command:
    verb: str
    obj: list[str] = field(default_factory=list)
    prep: str | None = None
    iobj: list[str] = field(default_factory=list)
    direction: str | None = None


class ParseError(Exception):
    """The line could not be understood. `word` is set for unknown verbs."""

    def __init__(self, message: str, word: str | None = None):
        super().__init__(message)
        self.word = word


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def split_commands(line: str) -> list[str]:
    """'take key, go east then look' -> three command strings."""
    return [part for part in SPLITTERS.split(line.strip()) if part]


def _match_verb(tokens: list[str]) -> tuple[str | None, int]:
    for size in (2, 1):
        phrase = " ".join(tokens[:size])
        if len(tokens) >= size and phrase in VERB_PHRASES:
            return VERB_PHRASES[phrase], size
    return None, 0


def parse(text: str) -> Command:
    tokens = tokenize(text)
    if not tokens:
        raise ParseError("I beg your pardon?")

    if tokens[0] in DIRECTION_WORDS and len(tokens) == 1:
        return Command("go", direction=DIRECTION_WORDS[tokens[0]])

    verb, used = _match_verb(tokens)
    if verb is None:
        raise ParseError(f"I don't know the verb \"{tokens[0]}\".", word=tokens[0])
    rest = [t for t in tokens[used:] if t not in ARTICLES]

    if verb in ("go", "climb", "enter", "exit"):
        dirs = [DIRECTION_WORDS[t] for t in rest if t in DIRECTION_WORDS]
        if dirs:
            return Command("go", direction=dirs[0])
        if verb == "go":
            raise ParseError("Which way? (north, south, east, west, up, down...)")
        if verb == "enter" and not rest:
            return Command("go", direction="in")
        if verb == "exit" and not rest:
            return Command("go", direction="out")
        if verb == "climb" and not rest:
            return Command("go", direction="up")

    cmd = Command(verb)
    for i, tok in enumerate(rest):
        if tok in PREPOSITIONS and i > 0:
            cmd.obj, cmd.prep, cmd.iobj = rest[:i], tok, rest[i + 1:]
            break
    else:
        cmd.obj = [t for t in rest if t not in PREPOSITIONS]

    # "fill lamp with oil" means the same as "pour oil into lamp".
    if cmd.verb == "fill" and cmd.iobj:
        cmd = Command("pour", obj=cmd.iobj, prep="into", iobj=cmd.obj)
    return cmd
