"""HTTP + WebSocket 服务：把引擎、机器人和网页界面接起来。

一个 WebSocket 连接 = 一局 PvE 对局。服务端在后台协程里推进对局：
轮到机器人时按节奏延迟后自行决策，轮到人类时等待浏览器发来的回应。
"""

from __future__ import annotations

import argparse
import asyncio
import random
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .actions import ACTION_ZH, Action, ActionKind
from .bot import LEVELS, PERSONALITIES, Bot, build_opponents
from .cards import COPIES_PER_ROLE, ROLE_ABILITY_ZH, ROLE_ZH, Role
from .engine import Decision, Game, IllegalMove

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
HUMAN_NAME = "你"

app = FastAPI(title="政变 · COUP PvE")
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/meta")
async def meta() -> JSONResponse:
    return JSONResponse(
        {
            "roles": [
                {
                    "id": role.value,
                    "zh": ROLE_ZH[role],
                    "ability": ROLE_ABILITY_ZH[role],
                    "copies": COPIES_PER_ROLE,
                }
                for role in Role
            ],
            "actions": {kind.value: ACTION_ZH[kind] for kind in ActionKind},
            "levels": list(LEVELS),
            "personalities": PERSONALITIES,
        }
    )


@app.get("/api/bots/{level}")
async def bots_preview(level: str) -> JSONResponse:
    bots = build_opponents(4, level, rng=random.Random(0))
    return JSONResponse([{"name": name, "blurb": bot.blurb, "level": bot.level} for name, bot in bots])


class Session:
    """一局对局的服务端状态。"""

    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.game: Game | None = None
        self.bots: dict[int, Bot] = {}
        self.human_idx = 0
        self.speed = 1.0
        self.game_id = 0
        self._future: asyncio.Future | None = None
        self._task: asyncio.Task | None = None
        self._send_lock = asyncio.Lock()
        self._closed = False

    # ------------------------------------------------------------ 发送状态

    async def send(self, payload: dict[str, Any]) -> None:
        if self._closed:
            return
        async with self._send_lock:
            try:
                await self.ws.send_json(payload)
            except Exception:  # 浏览器已断开
                self._closed = True

    async def broadcast(self) -> None:
        if self.game is None:
            return
        state = self.game.view(self.human_idx)
        state["game_id"] = self.game_id
        state["speed"] = self.speed
        state["bot_info"] = [
            {"idx": idx, "name": bot.name, "level": bot.level, "blurb": bot.blurb}
            for idx, bot in self.bots.items()
        ]
        await self.send({"type": "state", "state": state})

    # ------------------------------------------------------------ 生命周期

    async def new_game(self, config: dict[str, Any]) -> None:
        await self.stop()
        level = str(config.get("difficulty", "normal"))
        if level not in LEVELS:
            level = "normal"
        n_bots = max(1, min(5, int(config.get("opponents", 3))))
        self.speed = float(config.get("speed", 1.0) or 1.0)
        rng = random.Random()
        opponents = build_opponents(n_bots, level, rng=rng)
        names = [HUMAN_NAME] + [name for name, _ in opponents]
        self.game = Game(names, bots=[False] + [True] * n_bots)
        self.bots = {idx + 1: bot for idx, (_, bot) in enumerate(opponents)}
        self.human_idx = 0
        self.game_id += 1
        self._closed = False
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    # ------------------------------------------------------------ 主循环

    def _pace(self, decision: Decision) -> float:
        base = 0.85 if decision.kind == "action" else 0.32
        return max(0.02, base / max(0.1, self.speed))

    def _fallback(self, decision: Decision) -> Any:
        kind = decision.kind
        if kind == "action":
            options = decision.options.get("options") or [{"kind": "income", "target": None}]
            return dict(options[0])
        if kind == "block":
            return None
        if kind == "discard":
            return 0
        if kind == "exchange":
            return list(range(decision.options.get("keep", 1)))
        return False

    async def _run(self) -> None:
        assert self.game is not None
        try:
            decision = self.game.start()
            await self.broadcast()
            while decision is not None:
                if decision.actor == self.human_idx and self.game.players[self.human_idx].alive:
                    self._future = asyncio.get_running_loop().create_future()
                    await self.broadcast()
                    try:
                        value = await asyncio.wait_for(self._future, timeout=900)
                    except asyncio.TimeoutError:
                        value = self._fallback(decision)
                else:
                    await asyncio.sleep(self._pace(decision))
                    bot = self.bots.get(decision.actor)
                    if bot is None:
                        value = self._fallback(decision)
                    else:
                        view = self.game.view(decision.actor)
                        payload = self.game.decision_payload(decision, decision.actor)
                        value = bot.decide(view, payload)
                try:
                    decision = self.game.submit(value, decision.id)
                except IllegalMove:
                    decision = self.game.submit(self._fallback(decision), decision.id)
                await self.broadcast()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - 兜底，避免界面卡死
            await self.send({"type": "error", "message": f"对局异常: {exc!r}"})

    # ------------------------------------------------------------ 客户端消息

    async def handle(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "new_game":
            await self.new_game(message)
            return
        if kind == "speed":
            self.speed = float(message.get("value", 1.0) or 1.0)
            await self.broadcast()
            return
        if kind == "respond":
            await self._respond(message)
            return
        await self.send({"type": "error", "message": f"未知消息类型: {kind}"})

    async def _respond(self, message: dict[str, Any]) -> None:
        if self.game is None or self._future is None or self._future.done():
            await self.send({"type": "error", "message": "当前没有等待你的操作"})
            return
        decision = self.game.pending
        if decision is None:
            await self.send({"type": "error", "message": "对局已结束"})
            return
        try:
            value = self.game.validate(decision, message.get("value"))
        except (IllegalMove, ValueError) as exc:
            await self.send({"type": "error", "message": str(exc)})
            return
        if self._future is not None and not self._future.done():
            self._future.set_result(value)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    session = Session(ws)
    await session.send({"type": "hello", "human": HUMAN_NAME})
    try:
        while True:
            message = await ws.receive_json()
            await session.handle(message)
    except WebSocketDisconnect:
        pass
    except Exception:  # pragma: no cover
        pass
    finally:
        session._closed = True
        await session.stop()


def main() -> None:
    import os

    import uvicorn

    parser = argparse.ArgumentParser(description="政变 · COUP PvE 服务端")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    uvicorn.run("coup.server:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
