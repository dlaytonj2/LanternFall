from lanternfall.engine import Game, decode_save_code, encode_save_code
from lanternfall.loader import load_world


def new_game():
    g = Game(load_world())
    g.start()
    return g


def test_undo_restores_previous_state():
    g = new_game()
    g.handle("take lantern")
    g.handle("undo")
    assert g.state.locations["lantern"] == "cottage"


def test_save_and_restore_slot():
    g = new_game()
    g.handle("take lantern")
    g.handle("save mine")
    g.handle("drop lantern")
    g.handle("restore mine")
    assert g.state.locations["lantern"] == "player"


def test_save_code_round_trip():
    g = new_game()
    g.handle("take lantern, e")
    code = encode_save_code(g.state)
    assert decode_save_code(code) == g.state
    g2 = new_game()
    g2.handle(f"restore {code}")
    assert g2.state.room == "yard"


def test_it_refers_to_last_noun():
    g = new_game()
    g.handle("examine lantern")
    assert g.handle("take it") == ["Taken."]


def test_unknown_noun_and_invisible_noun():
    g = new_game()
    assert "don't know the word" in g.handle("take banana")[0]
    assert "don't see any" in g.handle("take crank")[0]


def test_refusals_cost_no_turn():
    g = new_game()
    g.handle("west")
    assert g.state.turns == 0


class FakeInterpreter:
    def translate(self, line, context):
        return "take lantern" if "lantern" in line else None


def test_interpreter_used_when_parser_fails():
    g = Game(load_world(), interpreter=FakeInterpreter())
    g.start()
    out = g.handle("kindly scoop up that old lantern")
    assert out[0] == "(TAKE LANTERN)"
    assert g.state.locations["lantern"] == "player"
