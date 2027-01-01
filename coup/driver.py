"""把引擎和机器人接起来的小工具（自对弈、跑批测试都用它）。"""

from __future__ import annotations

import random
from typing import Callable, Iterable

from .bot import Bot, build_opponents
from .engine import Game


def auto_play(
    game: Game,
    bots: dict[int, Bot],
    *,
    max_steps: int = 100_000,
    on_step: Callable[[Game], None] | None = None,
) -> Game:
    decision = game.start()
    steps = 0
    while decision is not None:
        bot = bots[decision.actor]
        view = game.view(decision.actor)
        payload = game.decision_payload(decision, decision.actor)
        value = bot.decide(view, payload)
        decision = game.submit(value, decision.id)
        steps += 1
        if on_step is not None:
            on_step(game)
        if steps > max_steps:
            raise RuntimeError("对局未能在合理步数内结束，可能陷入死循环")
    return game


def bot_only_game(n_players: int = 4, level: str = "normal", seed: int | None = None) -> Game:
    rng = random.Random(seed)
    opponents = build_opponents(n_players, level, rng=rng)
    names = [name for name, _ in opponents]
    game = Game(names, bots=[True] * n_players, seed=seed)
    bots = {idx: bot for idx, (_, bot) in enumerate(opponents)}
    return auto_play(game, bots)


def tournament(
    games: int = 200, n_players: int = 4, levels: Iterable[str] = ("normal",), seed: int = 0
) -> dict[str, float]:
    """批量自对弈，返回各等级座位混合时的胜率（用于回归/平衡性体检）。"""
    levels = list(levels)
    rng = random.Random(seed)
    wins: dict[str, int] = {level: 0 for level in levels}
    plays: dict[str, int] = {level: 0 for level in levels}
    for i in range(games):
        seats = [levels[(i + k) % len(levels)] for k in range(n_players)]
        opponents = []
        for seat_level in seats:
            opponents.append(build_opponents(1, seat_level, rng=rng)[0])
        names = [name for name, _ in opponents]
        game = Game(names, bots=[True] * n_players, seed=seed + i)
        bots = {idx: bot for idx, (_, bot) in enumerate(opponents)}
        auto_play(game, bots)
        for idx, seat_level in enumerate(seats):
            plays[seat_level] += 1
            if game.winner == idx:
                wins[seat_level] += 1
    return {level: (wins[level] / plays[level] if plays[level] else 0.0) for level in levels}
