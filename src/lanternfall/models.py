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
    exits: dict[str, Exit] = Field(default_factory=dict)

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
    description_when: dict[str, str] = Field(default_factory=dict)

    def words(self) -> list[str]:
        return [self.name.lower(), *(a.lower() for a in self.aliases)]


class Requires(_Strict):
    has: list[str] = Field(default_factory=list)  # items carried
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


class World(_Strict):
    title: str
    intro: str
    start: str
    max_score: int
    rooms: dict[str, Room]
    items: dict[str, Item]
    rules: list[Rule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_references(self) -> "World":
        rooms, items = set(self.rooms), set(self.items)
        places = rooms | {PLAYER, NOWHERE}
        errors: list[str] = []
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
            for ref in rule.requires.has + rule.requires.present:
                if ref not in items:
                    errors.append(f"{where}: requires unknown item {ref!r}")
            if rule.requires.room and rule.requires.room not in rooms:
                errors.append(f"{where}: unknown room {rule.requires.room!r}")
            for ref, dest in rule.effects.move.items():
                if ref not in items:
                    errors.append(f"{where}: moves unknown item {ref!r}")
                if dest not in places | {HERE}:
                    errors.append(f"{where}: moves {ref!r} to unknown place {dest!r}")
        if errors:
            raise ValueError("world has errors:\n  " + "\n  ".join(errors))
        return self
