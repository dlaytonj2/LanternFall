import pytest
from fastapi.testclient import TestClient

from lanternfall.web.app import create_app

PLAYER = "test-player-0001"


class FakeInterpreter:
    enabled = True

    def translate(self, line, context):
        return "take lantern" if "lamp" in line else None


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "test.db", interpreter_factory=FakeInterpreter))


def receive_text(ws):
    msg = ws.receive_json()
    assert msg["type"] == "output"
    return msg, "\n".join(msg["lines"])


def test_index_page_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "LANTERNFALL" in r.text
    assert client.get("/static/app.js").status_code == 200


def test_ibm_pc_fonts_served(client):
    for name in ("Web437_IBM_MDA.woff", "Web437_IBM_VGA_9x16.woff"):
        r = client.get(f"/static/fonts/{name}")
        assert r.status_code == 200
        assert r.content[:4] == b"wOFF"


def test_new_player_gets_intro_and_can_play(client):
    with client.websocket_connect(f"/ws?player={PLAYER}") as ws:
        msg, text = receive_text(ws)
        assert "Chapter One" in text
        assert msg["status"]["room"] == "Keeper's Cottage"
        ws.send_json({"type": "command", "text": "take lantern"})
        msg, text = receive_text(ws)
        assert text == "Taken." and msg["error"] is False
        ws.send_json({"type": "command", "text": "west"})
        msg, _ = receive_text(ws)
        assert msg["error"] is True


def test_autosave_resumes_on_reconnect(client):
    with client.websocket_connect(f"/ws?player={PLAYER}") as ws:
        receive_text(ws)
        ws.send_json({"type": "command", "text": "take lantern, e"})
        receive_text(ws)
    with client.websocket_connect(f"/ws?player={PLAYER}") as ws:
        msg, text = receive_text(ws)
        assert "Welcome back" in text
        assert msg["status"]["room"] == "Windy Yard"
        assert msg["status"]["turns"] == 2


def test_save_slots_persist_per_player(client):
    with client.websocket_connect(f"/ws?player={PLAYER}") as ws:
        receive_text(ws)
        ws.send_json({"type": "command", "text": "take lantern"})
        receive_text(ws)
        ws.send_json({"type": "command", "text": "save first"})
        receive_text(ws)
        ws.send_json({"type": "new_game"})
        msg, _ = receive_text(ws)
        assert msg["status"]["turns"] == 0
        ws.send_json({"type": "command", "text": "restore first"})
        msg, text = receive_text(ws)
        assert "Restored" in text and msg["status"]["turns"] == 1
    with client.websocket_connect("/ws?player=someone-else-0002") as ws:
        receive_text(ws)
        ws.send_json({"type": "command", "text": "restore first"})
        _, text = receive_text(ws)
        assert "no save" in text


def test_bad_player_id_rejected(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?player=x") as ws:
            ws.receive_json()


def test_assist_translates_and_can_be_switched_off(client):
    with client.websocket_connect(f"/ws?player={PLAYER}") as ws:
        msg, _ = receive_text(ws)
        assert msg["status"]["assist"] is True
        ws.send_json({"type": "command", "text": "please grab the old lamp"})
        _, text = receive_text(ws)
        assert text.startswith("(TAKE LANTERN)")
        ws.send_json({"type": "settings", "assist": False})
        status = ws.receive_json()
        assert status["type"] == "status" and status["status"]["assist"] is False
        ws.send_json({"type": "command", "text": "please grab the old lamp"})
        msg, text = receive_text(ws)
        assert "(TAKE" not in text and msg["error"] is True
