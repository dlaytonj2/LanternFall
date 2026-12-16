"""The auto-map: an ASCII sketch of the rooms you have found, one level at a time.

             [ Tower  ]
              ^  |
             [Tower ft]   [ Pools  ]
                 |            |
[Cottage ]---> Yard   <---[ Shore  ]

Rooms you have visited show their label; rooms you have only seen an exit to
show a question mark. Your room is marked >like this<.
"""

from __future__ import annotations

from .models import Room, World

CELL = 10  # width of "[ label  ]"
GAP = 3  # width of the "---" between cells
STEP = CELL + GAP
DELTAS = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}


def _coords(room: Room) -> tuple[int, int, int] | None:
    if room.map is None:
        return None
    x, y, *rest = room.map
    return x, y, rest[0] if rest else 0


def _label(rid: str, room: Room) -> str:
    return (room.map_label or room.name)[:8]


def render(world: World, here: str, visited: set[str]) -> str:
    rooms = world.rooms
    pos = {rid: c for rid, r in rooms.items() if (c := _coords(r)) is not None}
    if here not in pos:
        return "You can't make out where you are on the map."
    level = pos[here][2]

    # Visited rooms, plus rooms one step away from them (still unexplored).
    shown: dict[str, bool] = {}
    for rid in visited:
        if rid in pos and pos[rid][2] == level:
            shown[rid] = True
            for ex in rooms[rid].exits.values():
                if ex.to in pos and pos[ex.to][2] == level and ex.to not in visited:
                    shown.setdefault(ex.to, False)
    shown[here] = True

    xs = [pos[r][0] for r in shown]
    ys = [pos[r][1] for r in shown]
    x0, y0 = min(xs), min(ys)
    width = (max(xs) - x0 + 1) * STEP
    height = (max(ys) - y0 + 1) * 2
    grid = [[" "] * width for _ in range(height)]

    def put(row: int, col: int, text: str) -> None:
        for i, ch in enumerate(text):
            if 0 <= col + i < width:
                grid[row][col + i] = ch

    at = {(pos[r][0], pos[r][1]): r for r in shown}
    for rid, known in shown.items():
        x, y, _ = pos[rid]
        row, col = (y - y0) * 2, (x - x0) * STEP
        if not known:
            text = "[   ?    ]"
        elif rid == here:
            text = f">{_label(rid, rooms[rid]):^8}<"
        else:
            text = f"[{_label(rid, rooms[rid]):^8}]"
        put(row, col, text)
        if not known:
            continue
        exits = rooms[rid].exits
        for direction, (dx, dy) in DELTAS.items():
            ex = exits.get(direction)
            if ex is None or at.get((x + dx, y + dy)) != ex.to:
                continue
            if direction == "east":
                put(row, col + CELL, "-" * GAP)
            elif direction == "west":
                put(row, col - GAP, "-" * GAP)
            elif direction == "south":
                put(row + 1, col + CELL // 2 - 1, "|")
            elif direction == "north" and row > 0:
                put(row - 1, col + CELL // 2 - 1, "|")
        # Stairs: an up or down exit to a room on another level of the map.
        def other_level(direction: str) -> bool:
            ex = exits.get(direction)
            return ex is not None and ex.to in pos and pos[ex.to][2] != level

        if other_level("up"):
            put(row + 1, col + 1, "^")
        if other_level("down"):
            put(row + 1, col + CELL - 2, "v")

    lines = ["".join(r).rstrip() for r in grid]
    while lines and not lines[-1]:
        lines.pop()
    title = "MAP" if level == 0 else f"MAP, LEVEL {level}"
    legend = ">you<   ? unexplored   ^ stairs up   v stairs down"
    return "\n".join([title, "", *lines, "", legend])
