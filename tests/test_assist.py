"""Milestone 4: the Claude-backed AI assist, tested without the network."""

import json
from types import SimpleNamespace

from lanternfall.assist import ClaudeInterpreter, clean_answer, make_interpreter
from lanternfall.engine import Game
from lanternfall.loader import load_world

WORLD = load_world()


class FakeMessages:
    def __init__(self, answers, stop_reason="end_turn", error=None):
        self.answers = list(answers)
        self.stop_reason = stop_reason
        self.error = error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        text = self.answers.pop(0)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        )


def fake_client(*answers, **kw):
    messages = FakeMessages(answers, **kw)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def game_with(interpreter):
    g = Game(WORLD, interpreter=interpreter)
    g.start()
    return g


# ------------------------------------------------------------ clean_answer

def test_clean_answer_accepts_plain_commands():
    assert clean_answer("take lantern") == "take lantern"
    assert clean_answer("Answer: OPEN SHED DOOR WITH KEY.") == "open shed door with key"
    assert clean_answer("  N  ") == "n"


def test_clean_answer_rejects_unknown_chains_and_junk():
    assert clean_answer("UNKNOWN") is None
    assert clean_answer("take key, go north") is None
    assert clean_answer("teleport to the moon") is None
    assert clean_answer("") is None


# ------------------------------------------------------------- interpreter

def test_sentence_becomes_a_command_and_takes_a_turn():
    client, messages = fake_client("take lantern")
    g = game_with(ClaudeInterpreter(client))
    out = g.handle("could you scoop up that dented old lamp thing")
    assert out[0] == "(TAKE LANTERN)" and out[1] == "Taken."
    assert g.state.locations["lantern"] == "player"
    assert g.state.turns == 1
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert "tin lantern" in call["messages"][0]["content"]
    assert call["fallbacks"] == "default"


def test_classic_commands_never_call_the_model():
    client, messages = fake_client()
    g = game_with(ClaudeInterpreter(client))
    g.handle("take lantern, e, look")
    assert messages.calls == []


def test_model_cannot_invent_objects():
    client, _ = fake_client("take golden crown")
    g = game_with(ClaudeInterpreter(client))
    out = g.handle("pocket the shiny crown jewels")
    assert "don't know" in out[0]
    assert g.state.turns == 0


def test_translated_command_that_fails_explains_why():
    client, _ = fake_client("go west")
    g = game_with(ClaudeInterpreter(client))
    out = g.handle("wander off into the westerly gloom")
    assert out == ["(GO WEST)", "You can't go that way."]
    assert g.state.turns == 0


def test_refusals_and_unknown_answers_fall_back_to_the_parser_error():
    client, _ = fake_client("UNKNOWN")
    g = game_with(ClaudeInterpreter(client))
    assert "don't know the verb" in g.handle("ponder the meaning of fog")[0]
    client, _ = fake_client("take lantern", stop_reason="refusal")
    g = game_with(ClaudeInterpreter(client))
    assert "don't know the verb" in g.handle("ponder the lantern")[0]


def test_call_limit():
    client, messages = fake_client(*["UNKNOWN"] * 5)
    interp = ClaudeInterpreter(client, call_limit=2)
    g = game_with(interp)
    for _ in range(4):
        g.handle("ponder deeply")
    assert len(messages.calls) == 2


def test_api_errors_are_quiet():
    client, _ = fake_client(error=RuntimeError("network down"))
    g = game_with(ClaudeInterpreter(client))
    assert "don't know the verb" in g.handle("ponder deeply")[0]


def test_assist_command_toggles():
    client, messages = fake_client("take lantern")
    g = game_with(ClaudeInterpreter(client))
    assert "AI assist is off" in g.handle("assist off")[0]
    assert g.status()["assist"] is False
    g.handle("could you scoop up the lamp")
    assert messages.calls == []
    assert "AI assist is on" in g.handle("assist on")[0]
    assert g.handle("could you scoop up the lamp")[0] == "(TAKE LANTERN)"


def test_assist_off_flag_gives_no_interpreter():
    assert make_interpreter(False) is None
    g = game_with(None)
    assert "isn't available" in g.handle("assist")[0]


def test_misses_are_logged(tmp_path):
    log = tmp_path / "misses.jsonl"
    client, _ = fake_client("take lantern")
    g = game_with(ClaudeInterpreter(client, miss_log=log))
    g.handle("could you scoop up the lamp")
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["input"] == "could you scoop up the lamp"
    assert entry["ai"] == "take lantern" and entry["room"] == "Keeper's Cottage"


def test_no_credentials_means_no_assist(monkeypatch, tmp_path):
    import anthropic

    def boom(*a, **k):
        raise anthropic.AnthropicError("no credentials")

    monkeypatch.setattr(anthropic, "Anthropic", boom)
    g = game_with(ClaudeInterpreter(miss_log=None))
    assert "don't know the verb" in g.handle("ponder deeply")[0]
