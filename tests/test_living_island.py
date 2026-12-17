"""Milestone 3: the clock, tides, night, fog, lantern oil, the map and hints."""

from lanternfall import clock
from lanternfall.engine import Game, State
from lanternfall.loader import load_world

WORLD = load_world()


def new_game():
    g = Game(WORLD)
    g.start()
    return g


def wait_turns(g, n):
    for _ in range(n):
        g.handle("z")


# ------------------------------------------------------------------ clock

def test_clock_starts_mid_afternoon_on_a_falling_tide():
    m = clock.moment(WORLD.clock, 0)
    assert m.clock_time == "15:00"
    assert m.tide == "falling" and not m.night and not m.fog


def test_tide_cycle_low_then_high():
    # Low water 17:00 +/- 90 min; high water 20:00 +/- 60 min.
    at = lambda hhmm: clock.moment(WORLD.clock, (clock.Clock.minutes(hhmm) - 900) // 10)
    assert at("15:20").tide == "falling"
    assert at("15:30").tide == "low"
    assert at("18:30").tide == "low"
    assert at("18:40").tide == "rising"
    assert at("20:00").tide == "high"
    assert at("21:10").tide == "falling"
    assert at("23:00").tide == "low"


def test_night_and_fog_windows():
    at = lambda turns: clock.moment(WORLD.clock, turns)
    assert not at(29).night and at(30).night  # 19:50 vs 20:00
    assert not at(20).fog and at(21).fog  # 18:20 vs 18:30
    assert not clock.moment(WORLD.clock, 90).night  # 06:00


def test_time_command_costs_no_turn():
    g = new_game()
    out = g.handle("time")
    assert "3 o'clock in the afternoon" in out[0]
    assert g.state.turns == 0


def test_flags_follow_the_clock_and_saves():
    g = new_game()
    wait_turns(g, 3)
    assert "tide_low" in g.state.flags
    restored = State.from_json(g.state.to_json())
    assert restored.flags == g.state.flags


# ------------------------------------------------------------------ tides

def test_tide_pools_only_reachable_at_low_tide():
    g = new_game()
    g.handle("e, e")
    out = g.handle("wait until high tide")
    assert "The tide is in" in " ".join(out)
    g.handle("n")
    assert g.state.room == "shore"
    g.handle("wait until low tide")
    g.handle("n")
    assert g.state.room == "tidepools"


def test_wait_until_rejects_unknown_targets():
    g = new_game()
    assert "WAIT UNTIL" in g.handle("wait until teatime")[0]
    assert g.state.turns == 0


def test_wait_until_can_be_undone():
    g = new_game()
    g.handle("wait until night")
    assert "night" in g.state.flags
    g.handle("undo")
    assert g.state.turns == 0


# ------------------------------------------------------- night and lantern

def test_outdoors_is_dark_at_night_without_a_light():
    g = new_game()
    g.handle("e")
    g.handle("wait until night")
    assert "swallowed the island" in " ".join(g.handle("look"))


def test_lantern_burns_down_and_can_be_refilled():
    g = new_game()
    g.handle("x logbook, take key, e, open shed door, s, take oil, n, w")
    g.handle("take lantern, open drawer, take matches, light lantern")
    assert g.state.fuel["lantern"] == 59
    wait_turns(g, 48)
    assert g.state.fuel["lantern"] == 11
    out = g.handle("z")
    assert "needs oil soon" in " ".join(out)
    wait_turns(g, 9)
    out = g.handle("z")
    assert "goes out" in " ".join(out)
    assert "lantern_lit" not in g.state.flags
    assert "wick is dry" in g.handle("light lantern")[0]
    assert "top up" in g.handle("fill lantern with oil")[0]
    assert g.state.fuel["lantern"] == 150
    assert "glows" in g.handle("light lantern")[0]


# -------------------------------------------------------------- fog

def test_fog_changes_outdoor_descriptions():
    g = new_game()
    g.handle("e")
    g.handle("wait until fog")
    assert "smudge of window-glow" in " ".join(g.handle("look"))


# -------------------------------------------------------------- map

def test_map_fills_in_as_you_explore():
    g = new_game()
    first = g.handle("map")[0]
    assert ">Cottage <" in first and "Yard" not in first and "?" in first
    g.handle("e, e")
    later = g.map_text()
    assert "[Cottage ]---[  Yard  ]---> Shore  <" in later
    assert "Pools" not in later  # seen as an exit, not visited
    assert g.state.turns == 2  # MAP is free


def test_map_shows_tower_levels_separately():
    g = new_game()
    g.handle("take lantern, open drawer, take matches, light lantern, e, n, open door, n, u")
    m = g.map_text()
    assert m.startswith("MAP, LEVEL 1") and ">Watch rm<" in m and "Cottage" not in m


def test_status_carries_time_tide_and_map():
    s = new_game().status()
    assert s["time"] == "15:00" and s["tide"] == "falling"
    assert s["map"].startswith("MAP")


# -------------------------------------------------------------- hints

def test_hints_need_the_logbook():
    g = new_game()
    assert "need to have it" in g.handle("hint")[0]


def test_hints_nudge_then_answer_then_move_on():
    g = new_game()
    g.handle("take logbook")
    first = " ".join(g.handle("hint"))
    assert "tucked between its pages" in first
    second = " ".join(g.handle("hint"))
    assert "EXAMINE LOGBOOK" in second
    g.handle("examine logbook")
    assert "in the table" in " ".join(g.handle("hint"))
    assert g.state.turns == 2  # take, examine; hints are free


def test_hints_cover_the_whole_chapter():
    from tests.test_walkthrough import WALKTHROUGH

    g = Game(WORLD)
    g.start()
    g.handle("take logbook")
    for cmd in WALKTHROUGH:
        if g.state.finished:
            break
        assert "nothing more" not in " ".join(g.handle("hint"))
        g.handle(cmd)
    assert g.state.finished
