import pytest

from lanternfall.parser import ParseError, parse, split_commands


def test_single_letter_direction():
    assert parse("n").direction == "north"
    assert parse("go up").direction == "up"
    assert parse("climb stairs up").direction == "up"


def test_verb_synonyms_and_articles():
    cmd = parse("pick up the brass key")
    assert cmd.verb == "take" and cmd.obj == ["brass", "key"]
    assert parse("x lantern").verb == "examine"
    assert parse("look at the radio").verb == "examine"


def test_prepositions():
    cmd = parse("open door with key")
    assert (cmd.verb, cmd.obj, cmd.prep, cmd.iobj) == ("open", ["door"], "with", ["key"])


def test_fill_is_rewritten_as_pour():
    cmd = parse("fill lamp with oil")
    assert (cmd.verb, cmd.obj, cmd.iobj) == ("pour", ["oil"], ["lamp"])


def test_unknown_verb_reports_the_word():
    with pytest.raises(ParseError) as err:
        parse("xyzzy lantern")
    assert err.value.word == "xyzzy"


def test_split_commands():
    assert split_commands("take key, n then look.") == ["take key", "n", "look"]
