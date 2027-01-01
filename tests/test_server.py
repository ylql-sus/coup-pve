"""服务端测试：静态资源、元数据与完整的 WebSocket 对局流程。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from coup.server import app


def _policy(decision: dict) -> object:
    kind = decision["kind"]
    if kind == "action":
        return dict(decision["options"]["options"][0])
    if kind in ("challenge", "challenge_block"):
        return False
    if kind == "block":
        return None
    if kind == "discard":
        return 0
    if kind == "exchange":
        return list(range(decision["options"]["keep"]))
    return False


def test_index_and_meta():
    client = TestClient(app)
    index = client.get("/")
    assert index.status_code == 200
    assert "政变" in index.text
    meta = client.get("/api/meta").json()
    assert len(meta["roles"]) == 5
    assert {r["id"] for r in meta["roles"]} == {"duke", "assassin", "captain", "ambassador", "contessa"}
    assert set(meta["levels"]) == {"easy", "normal", "hard"}
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_websocket_plays_a_full_game():
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            ws.send_json({"type": "new_game", "difficulty": "hard", "opponents": 2, "speed": 20})
            state = None
            for _ in range(6000):
                message = ws.receive_json()
                if message["type"] != "state":
                    continue
                state = message["state"]
                if state["over"]:
                    break
                decision = state.get("decision")
                if decision and decision["actor"] == state["viewer"]:
                    ws.send_json(
                        {
                            "type": "respond",
                            "decision_id": decision["id"],
                            "value": _policy(decision),
                        }
                    )
            assert state is not None
            assert state["over"] is True
            assert state["winner"] is not None
            assert state["game_id"] == 1
            for player in state["players"]:
                assert player["hand"] is not None  # 结算后全部亮牌


def test_websocket_rejects_illegal_response():
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "new_game", "difficulty": "easy", "opponents": 2, "speed": 20})
            for _ in range(200):
                message = ws.receive_json()
                if message["type"] != "state":
                    continue
                state = message["state"]
                decision = state.get("decision")
                if decision and decision["actor"] == state["viewer"] and decision["kind"] == "action":
                    ws.send_json(
                        {"type": "respond", "decision_id": decision["id"], "value": {"kind": "coup", "target": 1}}
                    )
                    # 非法输入只应收到错误提示，对局状态不应推进
                    error = None
                    for _ in range(12):
                        msg = ws.receive_json()
                        if msg["type"] == "error":
                            error = msg
                            break
                    assert error is not None
                    assert "非法行动" in error["message"]
                    break
            else:  # pragma: no cover
                raise AssertionError("没有等到玩家的行动决策")
