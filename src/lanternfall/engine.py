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

from . import clock as clockmod
from .mapper import render as render_map
from .models import HERE, NOWHERE, PLAYER, Item, Requires, Rule, World
from .parser import Command, ParseError, parse, split_commands

SAVE_VERSION = 1
UNDO_LIMIT = 50

HELP_TEXT = """\
Type short commands such as LOOK, TAKE LANTERN, GO NORTH (or just N),
EXAMINE LOGBOOK, OPEN DOOR WITH KEY. You can chain them: TAKE KEY, N, LOOK.
Other commands: INVENTORY (I), MAP, TIME, HINT, SCORE, WAIT (Z),
WAIT UNTIL LOW TIDE (or HIGH TIDE, NIGHT, DAY), UNDO, SAVE [name],
RESTORE [name or code], SAVE CODE, VERBOSE, BRIEF, ASSIST ON/OFF, HELP, QUIT.
You can also type whole sentences; AI assist turns them into commands."""

WAIT_TARGETS = {
    "low tide": "tide_low", "low water": "tide_low", "low": "tide_low",
    "high tide": "tide_high", "high water": "tide_high", "high": "tide_high",
    "night": "night", "dark": "night", "nightfall": "night", "dusk": "night",
    "day": "day", "dawn": "day", "morning": "day", "daylight": "day", "light": "day",
    "fog": "fog", "clear": "clear", "the fog clears": "clear", "fog clears": "clear",
}
MAX_WAIT_TURNS = 72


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
    fuel: dict[str, int] = field(default_factory=dict)
    hints_seen: dict[str, int] = field(default_factory=dict)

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
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in data.items() if k in known})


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
            fuel={iid: item.fuel.start for iid, item in world.items.items() if item.fuel},
        )
        self._sync_clock()
        self._undo: list[State] = []
        self.quit_requested = False
        self.last_ok = True  # False when the last line ended in an error

    # ------------------------------------------------------------------ API

    def start(self) -> list[str]:
        return [self.world.intro.strip(), "", *self._describe_room(force=True)]

    def resume(self, state: State) -> list[str]:
        """Continue a saved game, e.g. when a browser reconnects."""
        self.state = state
        for iid, item in self.world.items.items():
            if item.fuel:
                state.fuel.setdefault(iid, item.fuel.start)
        self._sync_clock()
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
            "time": self.moment.clock_time,
            "tide": self.moment.tide,
            "night": self.moment.night,
            "fog": self.moment.fog,
            "map": self.map_text(),
            "assist": self.assist_on,
        }

    @property
    def moment(self) -> clockmod.Moment:
        return clockmod.moment(self.world.clock, self.state.turns)

    def map_text(self) -> str:
        return render_map(self.world, self.state.room, self.state.visited)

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
        return reply + self._advance(), True

    def _fallback(self, text: str, error: str) -> tuple[list[str], bool]:
        if self.assist_on:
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
                except (ParseError, _Unknown):
                    self.state = snapshot
                except _Refusal as refusal:
                    # Understood, but it can't be done: say why, as for typed commands.
                    self.state = snapshot
                    return [f"({translated.upper()})", str(refusal)], False
                else:
                    self._undo.append(snapshot)
                    return [f"({translated.upper()})", *reply, *self._advance()], True
        return [error], False

    def _meta(self, text: str) -> list[str] | None:
        words = text.lower().split()
        if not words:
            return None
        head, arg = words[0], " ".join(words[1:])
        if head in ("help", "?"):
            return [HELP_TEXT]
        if head in ("assist", "ai"):
            return self._assist(arg)
        if head in ("hint", "hints", "stuck"):
            return self._hint()
        if head in ("map", "m") and not arg:
            return [self.map_text()]
        if head in ("time", "tide", "clock", "watch") and not arg:
            return [clockmod.describe(self.moment)]
        if head in ("wait", "z") and arg:
            return self._wait_until(arg)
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
            if self._requires_met(rule.requires):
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

    def _requires_met(self, req: Requires) -> bool:
        st = self.state
        visible = set(self._visible())
        return (
            all(st.locations[i] == PLAYER for i in req.has)
            and not any(st.locations[i] == PLAYER for i in req.lacks)
            and all(st.fuel.get(i, 0) > 0 for i in req.fueled)
            and all(st.fuel.get(i, 0) <= 0 for i in req.empty)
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
        for item in eff.refuel:
            st.fuel[item] = self.world.items[item].fuel.max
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
        room = self.world.rooms[self.state.room]
        needs_light = room.dark or (room.outdoor and "night" in self.state.flags)
        return not needs_light or self._has_light()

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
            if room.outdoor:
                return [room.name.upper(), "Night has swallowed the island. You can't see your own hands."]
            return [room.name.upper(), "It is pitch dark. You can hear your own breathing echo off stone."]
        out = [room.name.upper()]
        if force or first_visit or st.verbose:
            text = room.description
            if room.outdoor and "fog" in st.flags and room.fog_description:
                text = room.fog_description
            elif room.outdoor and "night" in st.flags and room.night_description:
                text = room.night_description
            out.append(_flow(text))
        items = [
            self.world.items[i].name for i, loc in st.locations.items()
            if loc == st.room and not self.world.items[i].scenery
        ]
        if items:
            out.append("You can see " + _join([_a(n) for n in items]) + " here.")
        return out

    # ---------------------------------------------------------------- time

    def _sync_clock(self) -> set[str]:
        """Replace the clock's flags with the current ones; return new ones."""
        now = self.moment.flags
        before = self.state.flags & clockmod.CLOCK_FLAGS
        self.state.flags -= clockmod.CLOCK_FLAGS
        self.state.flags |= now
        return now - before

    def _advance(self) -> list[str]:
        """One turn passes: lights burn, the clock moves, the world reacts."""
        st = self.state
        st.turns += 1
        out: list[str] = []
        was_lit = self._room_lit()
        for iid, item in self.world.items.items():
            fuel = item.fuel
            if not fuel or not item.light_when or item.light_when not in st.flags:
                continue
            st.fuel[iid] = max(0, st.fuel.get(iid, 0) - 1)
            carried = st.locations[iid] in (PLAYER, st.room)
            if st.fuel[iid] == fuel.low and carried:
                out.append(fuel.low_message)
            if st.fuel[iid] == 0:
                st.flags.discard(item.light_when)
                if carried:
                    out.append(fuel.out_message)
        for flag in sorted(self._sync_clock()):
            msg = self.world.clock_messages.get(flag)
            # You only notice the tide turning if you can see the sea.
            outdoors = self.world.rooms[st.room].outdoor
            if msg and (outdoors or not flag.startswith("tide")):
                out.append(_flow(msg))
        if was_lit and not self._room_lit():
            out.append("It is now too dark to see.")
        return [""] + out if out else []

    def _wait_until(self, arg: str) -> list[str]:
        words = arg.removeprefix("until ").removeprefix("for ").removeprefix("till ").strip()
        words = words.removeprefix("the ").removesuffix(" comes").strip()
        flag = WAIT_TARGETS.get(words)
        if flag is None:
            return ["You can WAIT UNTIL LOW TIDE, HIGH TIDE, NIGHT, DAY or FOG CLEARS."]
        if flag in self.state.flags:
            return ["No need to wait; it already is."]
        self._undo.append(copy.deepcopy(self.state))
        out = ["You settle down to wait."]
        for _ in range(MAX_WAIT_TURNS):
            out += [line for line in self._advance() if line]
            if flag in self.state.flags or self.state.finished:
                break
        else:
            out.append("You give up waiting.")
        return out + [clockmod.describe(self.moment)]

    @property
    def assist_on(self) -> bool:
        return self.interpreter is not None and getattr(self.interpreter, "enabled", True)

    def _assist(self, arg: str) -> list[str]:
        if self.interpreter is None or not hasattr(self.interpreter, "enabled"):
            return ["AI assist isn't available in this game."]
        if arg in ("on", "off"):
            self.interpreter.enabled = arg == "on"
        state = "on" if self.assist_on else "off"
        return [f"AI assist is {state}. When I don't understand a sentence, "
                "Claude suggests a plain command instead (shown in brackets). "
                "Type ASSIST ON or ASSIST OFF to change it."]

    # --------------------------------------------------------------- hints

    def _hint(self) -> list[str]:
        book = self.world.hint_item
        if book and self.state.locations.get(book) != PLAYER:
            name = self.world.items[book].name
            return [f"Your notes are all in the {name}. You'd need to have it with you."]
        for i, hint in enumerate(self.world.hints):
            if self._requires_met(hint.when):
                seen = self.state.hints_seen.get(str(i), 0)
                self.state.hints_seen[str(i)] = seen + 1
                if seen == 0:
                    return ["You thumb the logbook open to a page in your own hand:",
                            f'"{_flow(hint.nudge)}"', "(Type HINT again for a plainer clue.)"]
                return ["Underneath, underlined twice:", f'"{_flow(hint.answer)}"']
        return ["The logbook has nothing more to tell you tonight."]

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
