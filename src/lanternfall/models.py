"""Pydantic models for the world data loaded from YAML.

The engine owns all rules; these models only describe the world. Everything
is validated at load time so a typo in a room id fails fast, not mid-game.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Special item locations.
PLAYER = "player"
NOWHERE = "nowhere"
HERE = "here"  # only valid inside rule effects: the player's current room

DIRECTIONS = (
    "north", "south", "east", "west",
    "northeast", "northwest", "southeast", "southwest",
    "up", "down", "in", "out",
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Exit(_Strict):
    to: str
    requires: str | None = None  # flag that must be set to pass
    blocked: str = "You can't go that way right now."


class Room(_Strict):
    name: str
    description: str
    dark: bool = False
    outdoor: bool = False  # dark at night without a light; changed by fog
    fog_description: str | None = None
    night_description: str | None = None
    map: tuple[int, int] | tuple[int, int, int] | None = None  # x, y[, level]
    map_label: str | None = None  # short name for the auto-map (<= 9 chars)
    exits: dict[str, Exit] = Field(default_factory=dict)

    @field_validator("map_label")
    @classmethod
    def _short_label(cls, value):
        if value is not None and len(value) > 9:
            raise ValueError("map_label must be 9 characters or fewer")
        return value

    @field_validator("exits", mode="before")
    @classmethod
    def _expand_exits(cls, value: dict) -> dict:
        # Allow the short form `north: yard` as well as the full mapping.
        out = {}
        for direction, target in (value or {}).items():
            if direction not in DIRECTIONS:
                raise ValueError(f"unknown direction {direction!r}")
            out[direction] = {"to": target} if isinstance(target, str) else target
        return out


class Item(_Strict):
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str
    location: str = NOWHERE
    takeable: bool = True
    scenery: bool = False  # examinable, but not listed in room descriptions
    fixed: str = "That stays where it is."
    light_when: str | None = None  # flag that makes this item a light source
    fuel: "Fuel | None" = None  # burns down while light_when is set
    description_when: dict[str, str] = Field(default_factory=dict)

    def words(self) -> list[str]:
        return [self.name.lower(), *(a.lower() for a in self.aliases)]


class Fuel(_Strict):
    start: int  # turns of light at the start of the game
    max: int  # turns of light when full
    low: int = 10  # warn when this many turns are left
    low_message: str = "Your light is guttering. It needs more oil soon."
    out_message: str = "Your light sputters and goes out."


class Requires(_Strict):
    has: list[str] = Field(default_factory=list)  # items carried
    lacks: list[str] = Field(default_factory=list)  # items not carried
    fueled: list[str] = Field(default_factory=list)  # items with fuel left
    empty: list[str] = Field(default_factory=list)  # items with no fuel left
    present: list[str] = Field(default_factory=list)  # carried or in the room
    flags: list[str] = Field(default_factory=list)
    not_flags: list[str] = Field(default_factory=list)
    room: str | None = None


class Effects(_Strict):
    set: list[str] = Field(default_factory=list)
    clear: list[str] = Field(default_factory=list)
    move: dict[str, str] = Field(default_factory=dict)  # item -> location
    score: int = 0
    end: bool = False
    refuel: list[str] = Field(default_factory=list)  # items filled to their max fuel


class Rule(_Strict):
    """A puzzle rule: when the player does VERB to OBJECT (WITH something)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    verbs: list[str]
    object: str | None = None
    with_: str | None = Field(default=None, alias="with")
    requires: Requires = Field(default_factory=Requires)
    effects: Effects = Field(default_factory=Effects)
    message: str
    fail: str | None = None  # shown when verb and object match but requires fails
    once: str | None = None  # flag set on success; rule never fires again

    @field_validator("verbs", mode="before")
    @classmethod
    def _one_or_many(cls, value):
        return [value] if isinstance(value, str) else value


class Clock(_Strict):
    """Game time. Every turn moves the clock on; tides, night and fog follow it."""

    start: str = "15:00"  # HH:MM at the first turn
    minutes_per_turn: int = 10
    tide_period: int = 360  # minutes from one low tide to the next
    low_tide_at: str = "17:00"  # one moment of dead low water
    low_window: int = 90  # minutes either side of low water when it counts as low
    high_window: int = 60  # minutes either side of high water when it counts as high
    night: tuple[str, str] = ("20:00", "06:00")
    fog: list[tuple[str, str]] = Field(default_factory=list)  # [start, end) windows

    @staticmethod
    def minutes(hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)


class Hint(_Strict):
    """A logbook hint. The first whose conditions hold is shown, gentle first."""

    when: Requires = Field(default_factory=Requires)
    nudge: str
    answer: str


class World(_Strict):
    title: str
    intro: str
    start: str
    max_score: int
    rooms: dict[str, Room]
    items: dict[str, Item]
    rules: list[Rule] = Field(default_factory=list)
    clock: Clock = Field(default_factory=Clock)
    hints: list[Hint] = Field(default_factory=list)
    hint_item: str | None = None  # item the player must carry to read hints
    clock_messages: dict[str, str] = Field(default_factory=dict)  # flag -> message when it starts

    @model_validator(mode="after")
    def _check_references(self) -> "World":
        rooms, items = set(self.rooms), set(self.items)
        places = rooms | {PLAYER, NOWHERE}
        errors: list[str] = []
        items_fuel = {iid: item.fuel for iid, item in self.items.items()}
        if self.start not in rooms:
            errors.append(f"start room {self.start!r} does not exist")
        for rid, room in self.rooms.items():
            for d, ex in room.exits.items():
                if ex.to not in rooms:
                    errors.append(f"room {rid!r} exit {d} -> unknown room {ex.to!r}")
        for iid, item in self.items.items():
            if item.location not in places:
                errors.append(f"item {iid!r} starts in unknown place {item.location!r}")
        for i, rule in enumerate(self.rules):
            where = f"rule {i} ({'/'.join(rule.verbs)} {rule.object or ''})"
            for ref in filter(None, [rule.object, rule.with_]):
                if ref not in items:
                    errors.append(f"{where}: unknown item {ref!r}")
            req = rule.requires
            for ref in req.has + req.present + req.lacks + req.fueled + req.empty:
                if ref not in items:
                    errors.append(f"{where}: requires unknown item {ref!r}")
            if rule.requires.room and rule.requires.room not in rooms:
                errors.append(f"{where}: unknown room {rule.requires.room!r}")
            for ref, dest in rule.effects.move.items():
                if ref not in items:
                    errors.append(f"{where}: moves unknown item {ref!r}")
                if dest not in places | {HERE}:
                    errors.append(f"{where}: moves {ref!r} to unknown place {dest!r}")
            for ref in rule.effects.refuel:
                if ref not in items or items_fuel.get(ref) is None:
                    errors.append(f"{where}: refuels {ref!r}, which has no fuel")
        if self.hint_item and self.hint_item not in items:
            errors.append(f"hint_item {self.hint_item!r} does not exist")
        if errors:
            raise ValueError("world has errors:\n  " + "\n  ".join(errors))
        return self

Item.model_rebuild()
