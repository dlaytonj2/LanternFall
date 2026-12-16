# Lanternfall

A retro text adventure for the web, nostalgic but modern. You are the last
keeper on the fog-bound island of Vell, and every lamp on the coast has gone
dark. Relight them.

Plan: see the project plan doc (milestones 1 to 5).

## Status

- **Milestone 1: engine in a terminal.** Chapter one ("The Home Light") is
  playable end to end: 9 locations, the classic parser, saves and undo.
- **Milestone 2: on the web.** FastAPI server, CRT terminal page with four
  themes, teletype text, command history, autosave in SQLite, phone layout.
- **Milestone 3: the living island.** A game clock (ten minutes a turn) with
  tides, fog, day and night; tide pools you can only reach at low water; a
  lantern that burns oil; an ASCII auto-map; and logbook hints.

## Play

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
lanternfall            # or: python -m lanternfall
lanternfall --fast     # no teletype effect
lanternfall-web        # then open http://127.0.0.1:8000
```

The web version autosaves after every command to `~/.lanternfall/lanternfall.db`
(change it with `--db` or `LANTERNFALL_DB`). Your browser keeps a random player
id, so reopening the page picks up where you left off. MENU has themes, the screen font (IBM MDA, IBM VGA or a modern one),
effects, text size and NEW GAME. Up and down arrows step through past commands; any key
or tap skips the teletype.

Commands: `LOOK`, `TAKE LANTERN`, `N`/`GO NORTH`, `EXAMINE LOGBOOK`,
`OPEN DOOR WITH KEY`, `INVENTORY`, `MAP`, `TIME`, `HINT`,
`WAIT UNTIL LOW TIDE` (or `HIGH TIDE`, `NIGHT`, `DAY`), `SCORE`, `UNDO`, `SAVE [name]`,
`RESTORE [name or code]`, `SAVE CODE`, `VERBOSE`, `BRIEF`, `HELP`, `QUIT`.
Chain commands with commas or "then": `take key, n then look`.

## Tests

```bash
pytest
```

`tests/test_walkthrough.py` plays the whole chapter, so every puzzle stays
solvable after each change.

## Layout

| Path | What it is |
| --- | --- |
| `src/lanternfall/models.py` | Pydantic schema for the world, with reference checks |
| `src/lanternfall/parser.py` | Classic verb/noun parser: synonyms, directions, prepositions, chaining |
| `src/lanternfall/engine.py` | Game state, rules, darkness, saves, undo, AI fallback hook |
| `src/lanternfall/content/world.yaml` | Chapter one: rooms, items and puzzle rules |
| `src/lanternfall/clock.py` | Game time: tides, night and fog, all derived from the turn count |
| `src/lanternfall/mapper.py` | The ASCII auto-map, one level at a time |
| `src/lanternfall/cli.py` | Terminal front end with teletype effect |
| `src/lanternfall/web/app.py` | FastAPI app: page, `/ws` WebSocket game sessions |
| `src/lanternfall/web/store.py` | SQLite autosaves and named save slots per player |
| `src/lanternfall/web/static/` | The CRT terminal page (HTML, CSS, JavaScript; no build step) |

## Writing content

Rooms, items and puzzles live in `world.yaml`. A puzzle is a rule:

```yaml
- verbs: [open]
  object: shed_door
  with: brass_key          # optional; implied if the player carries it
  requires: {not_flags: [shed_open]}
  effects: {set: [shed_open], score: 5}
  message: The padlock drops open.
```

The loader rejects unknown rooms, items and directions at startup.

## AI assist

On by default. The engine calls an `Interpreter` only when the classic parser
fails, and the interpreter may only return a command the classic parser
understands, so the AI never decides outcomes. The Claude-backed interpreter
lands in milestone 4; until then the hook is unused. Turn it off with
`--no-ai`.

## Credits

The IBM MDA and VGA screen fonts are from the
[Ultimate Oldschool PC Font Pack](https://int10h.org/oldschool-pc-fonts/) by
VileR, licensed under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The font files
and their licence are in `src/lanternfall/web/static/fonts/`.
