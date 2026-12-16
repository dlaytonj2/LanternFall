"""The game engine: owns the game state and every rule.

`Game.handle(line)` takes one typed line and returns the text to show.
Nothing here knows about terminals, web sockets or AI models, so the same
engine runs in the CLI, the web server and the tests.
"""

from __future__ import annotations

import base64
import copy
import json
import zlib
from dataclasses import asdict, dataclass, field
from typing import Protocol

from .models import HERE, NOWHERE, PLAYER, Item, Rule, World
from .parser import Command, ParseError, parse, split_commands

SAVE_VERSION = 1
UNDO_LIMIT = 50

HELP_TEXT = """\
Type short commands such as LOOK, TAKE LANTERN, GO NORTH (or just N),
EXAMINE LOGBOOK, OPEN DOOR WITH KEY. You can chain them: TAKE KEY, N, LOOK.
Other commands: INVENTORY (I), SCORE, WAIT (Z), UNDO, SAVE [name],
RESTORE [name or code], SAVE CODE, VERBOSE, BRIEF, HELP, QUIT."""


@dataclass
class State:
    room: str
    locations: dict[str, str]
    flags: set[str] = field(default_factory=set)
    visited: set[str] = field(default_factory=set)
    score: int = 0
    turns: int = 0
    verbose: bool = True
    finished: bool = False
    last_noun: str | None = None

    def to_json(self) -> str:
        data = asdict(self)
        data["flags"] = sorted(self.flags)
        data["visited"] = sorted(self.visited)
        return json.dumps({"v": SAVE_VERSION, "state": data}, separators=(",", ":"))

    @classmethod
    def from_json(cls, text: str) -> "State":
        payload = json.loads(text)
        if payload.get("v") != SAVE_VERSION:
            raise ValueError("save is from a different version of the game")
        data = payload["state"]
        data["flags"] = set(data["flags"])
        data["visited"] = set(data["visited"])
        return cls(**data)


def encode_save_code(state: State) -> str:
    return base64.urlsafe_b64encode(zlib.compress(state.to_json().encode(), 9)).decode()


def decode_save_code(code: str) -> State:
    return State.from_json(zlib.decompress(base64.urlsafe_b64decode(code.encode())).decode())


class SaveStore(Protocol):
    def save(self, name: str, data: str) -> None: ...
    def load(self, name: str) -> str | None: ...


class Interpreter(Protocol):
    """Turns a sentence the classic parser failed on into a command string.

    The AI assist (milestone 4) implements this. It must answer with a
    command the classic parser understands, or None.
    """

    def translate(self, line: str, context: dict) -> str | None: ...


class MemorySaveStore:
    def __init__(self) -> None:
        self.slots: dict[str, str] = {}

    def save(self, name: str, data: str) -> None:
        self.slots[name] = data

    def load(self, name: str) -> str | None:
        return self.slots.get(name)


class Game:
    def __init__(
        self,
        world: World,
        saves: SaveStore | None = None,
        interpreter: Interpreter | None = None,
    ) -> None:
        self.world = world
        self.saves = saves or MemorySaveStore()
        self.interpreter = interpreter
        self.state = State(
            room=world.start,
            locations={iid: item.location for iid, item in world.items.items()},
        )
        self._undo: list[State] = []
        self.quit_requested = False
        self.last_ok = True  # False when the last line ended in an error

    # ------------------------------------------------------------------ API

    def start(self) -> list[str]:
        return [self.world.intro.strip(), "", *self._describe_room(force=True)]

    def resume(self, state: State) -> list[str]:
        """Continue a saved game, e.g. when a browser reconnects."""
        self.state = state
        self._undo.clear()
        return ["(Welcome back, keeper.)", "", *self._describe_room(force=True)]

    def status(self) -> dict:
        st = self.state
        return {
            "room": self.world.rooms[st.room].name,
            "score": st.score,
            "max_score": self.world.max_score,
            "turns": st.turns,
            "finished": st.finished,
        }

    def handle(self, line: str) -> list[str]:
        """Run one typed line (possibly several chained commands)."""
        if self.state.finished:
            return ["The chapter is over. RESTORE a save, or QUIT."]
        out: list[str] = []
        for part in split_commands(line) or [""]:
            reply, ok = self._handle_one(part)
            self.last_ok = ok
            out.extend(reply)
            if not ok or self.state.finished or self.quit_requested:
                break
        return out

    # ------------------------------------------------------------ dispatch

    def _handle_one(self, text: str) -> tuple[list[str], bool]:
        meta = self._meta(text)
        if meta is not None:
            return meta, True
        try:
            cmd = parse(text)
        except ParseError as err:
            return self._fallback(text, str(err))
        snapshot = copy.deepcopy(self.state)
        try:
            reply = self._execute(cmd)
        except _Unknown as err:
            self.state = snapshot
            return self._fallback(text, str(err))
        except _Refusal as err:
            self.state = snapshot
            return [str(err)], False
        self._undo.append(snapshot)
        del self._undo[:-UNDO_LIMIT]
        self.state.turns += 1
        return reply, True

    def _fallback(self, text: str, error: str) -> tuple[list[str], bool]:
        if self.interpreter is not None:
            context = {
                "room": self.world.rooms[self.state.room].name,
                "visible": [self.world.items[i].name for i in self._visible()],
                "exits": sorted(self.world.rooms[self.state.room].exits),
            }
            translated = self.interpreter.translate(text, context)
            if translated and translated.strip().lower() != text.strip().lower():
                snapshot = copy.deepcopy(self.state)
                try:
                    reply = self._execute(parse(translated))
                except (ParseError, _Unknown, _Refusal):
                    self.state = snapshot
                else:
                    self._undo.append(snapshot)
                    self.state.turns += 1
                    return [f"({translated.upper()})", *reply], True
        return [error], False

    def _meta(self, text: str) -> list[str] | None:
        words = text.lower().split()
        if not words:
            return None
        head, arg = words[0], " ".join(words[1:])
        if head in ("help", "?", "hint"):
            return [HELP_TEXT]
        if head in ("score",):
            return [self._score_line()]
        if head == "verbose":
            self.state.verbose = True
            return ["Full room descriptions from now on."]
        if head == "brief":
            self.state.verbose = False
            return ["Short descriptions for rooms you have already seen."]
        if head == "undo":
            if not self._undo:
                return ["There is nothing to undo."]
            self.state = self._undo.pop()
            return ["Undone.", *self._describe_room(force=True)]
        if head == "save":
            if arg == "code":
                return ["Your save code (paste it after RESTORE to continue anywhere):",
                        encode_save_code(self.state)]
            name = arg or "quicksave"
            self.saves.save(name, self.state.to_json())
            return [f"Saved as \"{name}\"."]
        if head in ("restore", "load"):
            return self._restore(arg or "quicksave", text.split(maxsplit=1)[1:])
        if head in ("quit", "q"):
            self.quit_requested = True
            return [self._score_line(), "Goodbye, keeper."]
        return None

    def _restore(self, name: str, raw: list[str]) -> list[str]:
        data = self.saves.load(name)
        try:
            state = State.from_json(data) if data else decode_save_code(raw[0].strip())
        except Exception:
            return [f"There is no save called \"{name}\"."]
        self._undo.append(self.state)
        self.state = state
        return ["Restored.", *self._describe_room(force=True)]

    # -------------------------------------------------------------- actions

    def _execute(self, cmd: Command) -> list[str]:
        if cmd.verb == "go":
            return self._go(cmd.direction)

        obj = self._resolve(cmd.obj) if cmd.obj else None
        iobj = self._resolve(cmd.iobj) if cmd.iobj else None
        if obj:
            self.state.last_noun = obj

        rule_reply = self._apply_rules(cmd.verb, obj, iobj)
        if rule_reply is not None:
            return rule_reply

        builtin = getattr(self, f"_do_{cmd.verb}", None)
        if builtin is not None:
            return builtin(obj, iobj)
        if obj is None:
            raise _Refusal(f"What do you want to {cmd.verb}?")
        raise _Refusal(f"You can't {cmd.verb} the {self.world.items[obj].name} like that.")

    def _apply_rules(self, verb: str, obj: str | None, iobj: str | None) -> list[str] | None:
        first_fail: str | None = None
        for rule in self.world.rules:
            if verb not in rule.verbs or rule.object != obj:
                continue
            if rule.once and rule.once in self.state.flags:
                continue
            if not self._with_matches(rule, iobj):
                continue
            if self._requires_met(rule):
                return self._fire(rule)
            first_fail = first_fail or rule.fail
        return [first_fail] if first_fail else None

    def _with_matches(self, rule: Rule, iobj: str | None) -> bool:
        if rule.with_ is None:
            return iobj is None
        if iobj is not None:
            return iobj == rule.with_
        # "light lantern" works when the player is carrying the matches.
        return self.state.locations.get(rule.with_) == PLAYER

    def _requires_met(self, rule: Rule) -> bool:
        req, st = rule.requires, self.state
        visible = set(self._visible())
        return (
            all(st.locations[i] == PLAYER for i in req.has)
            and all(i in visible for i in req.present)
            and all(f in st.flags for f in req.flags)
            and not any(f in st.flags for f in req.not_flags)
            and (req.room is None or req.room == st.room)
        )

    def _fire(self, rule: Rule) -> list[str]:
        eff, st = rule.effects, self.state
        st.flags.update(eff.set)
        st.flags.difference_update(eff.clear)
        if rule.once:
            st.flags.add(rule.once)
        for item, dest in eff.move.items():
            st.locations[item] = st.room if dest == HERE else dest
        st.score += eff.score
        out = [_flow(rule.message)]
        if eff.end:
            st.finished = True
            out += ["", "*** End of chapter one ***", self._score_line()]
        return out

    def _go(self, direction: str | None) -> list[str]:
        room = self.world.rooms[self.state.room]
        ex = room.exits.get(direction or "")
        if ex is None:
            raise _Refusal("You can't go that way.")
        if ex.requires and ex.requires not in self.state.flags:
            raise _Refusal(ex.blocked)
        self.state.room = ex.to
        return self._describe_room()

    def _do_look(self, obj, iobj) -> list[str]:
        if obj:
            return self._do_examine(obj, iobj)
        return self._describe_room(force=True)

    def _do_examine(self, obj, iobj) -> list[str]:
        if obj is None:
            return self._describe_room(force=True)
        item = self.world.items[obj]
        for flag, text in item.description_when.items():
            if flag in self.state.flags:
                return [_flow(text)]
        return [_flow(item.description)]

    _do_read = _do_examine

    def _do_search(self, obj, iobj) -> list[str]:
        if obj is None:
            return ["You poke around but find nothing new."]
        return [f"You find nothing else in the {self.world.items[obj].name}."]

    def _do_inventory(self, obj, iobj) -> list[str]:
        carried = [self.world.items[i].name for i, loc in self.state.locations.items() if loc == PLAYER]
        if not carried:
            return ["You are carrying nothing but the cold."]
        return ["You are carrying:", *(f"  {_a(name)}" for name in carried)]

    def _do_take(self, obj, iobj) -> list[str]:
        if obj is None:
            raise _Refusal("What do you want to take?")
        item = self.world.items[obj]
        if self.state.locations[obj] == PLAYER:
            return ["You already have it."]
        if not item.takeable:
            raise _Refusal(item.fixed)
        self.state.locations[obj] = PLAYER
        return ["Taken."]

    def _do_drop(self, obj, iobj) -> list[str]:
        if obj is None:
            raise _Refusal("What do you want to drop?")
        if self.state.locations[obj] != PLAYER:
            raise _Refusal("You aren't carrying that.")
        self.state.locations[obj] = self.state.room
        return ["Dropped."]

    def _do_wait(self, obj, iobj) -> list[str]:
        return ["Time passes. Somewhere below, the sea breathes in and out."]

    def _do_listen(self, obj, iobj) -> list[str]:
        return ["Wind, surf, and the far-off complaint of gulls."]

    # ------------------------------------------------------------- helpers

    def _has_light(self) -> bool:
        for iid, item in self.world.items.items():
            if item.light_when and item.light_when in self.state.flags:
                if self.state.locations[iid] in (PLAYER, self.state.room):
                    return True
        return False

    def _room_lit(self) -> bool:
        return not self.world.rooms[self.state.room].dark or self._has_light()

    def _visible(self) -> list[str]:
        here = self.state.room
        lit = self._room_lit()
        return [
            iid for iid, loc in self.state.locations.items()
            if loc == PLAYER or (lit and loc == here)
        ]

    def _resolve(self, words: list[str]) -> str:
        if words in (["it"], ["them"]):
            if self.state.last_noun and self.state.last_noun in self._visible():
                return self.state.last_noun
            raise _Refusal("I'm not sure what you mean by \"it\".")
        phrase = " ".join(words)

        def matches(item: Item) -> bool:
            for alias in item.words():
                alias_words = alias.split()
                if phrase == alias or all(w in alias_words for w in words):
                    return True
            return False

        visible = [i for i in self._visible() if matches(self.world.items[i])]
        if len(visible) == 1:
            return visible[0]
        if len(visible) > 1:
            names = " or the ".join(self.world.items[i].name for i in visible)
            raise _Refusal(f"Do you mean the {names}?")
        if any(matches(item) for item in self.world.items.values()):
            if not self._room_lit():
                raise _Refusal("It's too dark to see anything like that.")
            raise _Refusal(f"You don't see any {phrase} here.")
        unknown = next(
            (w for w in words if not any(w in a.split() for it in self.world.items.values() for a in it.words())),
            phrase,
        )
        raise _Unknown(f"I don't know the word \"{unknown}\".")

    def _describe_room(self, force: bool = False) -> list[str]:
        st = self.state
        room = self.world.rooms[st.room]
        first_visit = st.room not in st.visited
        st.visited.add(st.room)
        if not self._room_lit():
            return [room.name.upper(), "It is pitch dark. You can hear your own breathing echo off stone."]
        out = [room.name.upper()]
        if force or first_visit or st.verbose:
            out.append(_flow(room.description))
        items = [
            self.world.items[i].name for i, loc in st.locations.items()
            if loc == st.room and not self.world.items[i].scenery
        ]
        if items:
            out.append("You can see " + _join([_a(n) for n in items]) + " here.")
        return out

    def _score_line(self) -> str:
        st = self.state
        return f"Your score is {st.score} of {self.world.max_score}, in {st.turns} turns."


class _Refusal(Exception):
    """A sensible command that can't be done; costs no turn."""


class _Unknown(Exception):
    """A word the game doesn't know; the AI assist may get a chance."""


def _flow(text: str) -> str:
    """Join YAML's hard-wrapped lines so the screen can wrap to its own width."""
    paragraphs = [" ".join(line.strip() for line in para.splitlines()) for para in text.strip().split("\n\n")]
    return "\n\n".join(paragraphs)


def _a(name: str) -> str:
    if name.endswith("s") and not name.endswith("ss"):
        return f"some {name}"
    return ("an " if name[0] in "aeiou" else "a ") + name


def _join(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]
