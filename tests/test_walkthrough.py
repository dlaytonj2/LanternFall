"""Play chapter one start to finish, so every puzzle stays solvable."""

from lanternfall.engine import Game
from lanternfall.loader import load_world

WALKTHROUGH = [
    "examine logbook", "take key", "take lantern",
    "open drawer", "take matches", "light lantern",
    "e", "open shed door with key", "s", "take oil", "n",
    "east", "search kelp", "take crank",
    "n", "read float", "s", "w",
    "north", "open door", "n", "up", "wind clockwork", "u",
    "pour oil into lamp", "light lamp with matches",
]


def play(commands):
    game = Game(load_world())
    game.start()
    transcript = []
    for cmd in commands:
        transcript.append((cmd, game.handle(cmd)))
    return game, transcript


def test_full_walkthrough_wins_with_max_score():
    game, transcript = play(WALKTHROUGH)
    assert game.state.finished, transcript[-1]
    assert game.state.score == game.world.max_score == 50
    assert any("End of chapter one" in line for line in transcript[-1][1])


def test_chained_commands_on_one_line():
    game = Game(load_world())
    game.start()
    out = game.handle("x logbook, take key then take lantern")
    assert game.state.locations["brass_key"] == "player"
    assert game.state.locations["lantern"] == "player"
    assert out.count("Taken.") == 2


def test_tower_is_dark_without_lantern():
    game, _ = play(["e", "n", "open door", "n"])
    assert game.state.room == "tower_base"
    assert "pitch dark" in " ".join(game.handle("look"))


def test_lamp_will_not_turn_until_clockwork_wound():
    cmds = WALKTHROUGH[:WALKTHROUGH.index("wind clockwork")] + ["u", "fill lamp with oil", "light lamp"]
    game, transcript = play(cmds)
    assert not game.state.finished
    assert "clockwork below must be wound" in " ".join(transcript[-1][1])


def test_shed_is_locked_without_key():
    game, transcript = play(["e", "s"])
    assert game.state.room == "yard"
    assert "padlock" in transcript[-1][1][0]
