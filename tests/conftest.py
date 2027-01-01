"""共享测试夹具。"""

from __future__ import annotations

from coup.actions import Action
from coup.cards import Role
from coup.engine import Game


def make_game(
    hands: list[list[Role]],
    *,
    coins: list[int] | None = None,
    deck: list[Role] | None = None,
    names: list[str] | None = None,
    seed: int = 0,
) -> Game:
    """构造一个手牌、金币、牌库都被钉死对局，便于精确断言。"""
    names = names or [f"P{i}" for i in range(len(hands))]
    game = Game(names, seed=seed)
    for player, hand in zip(game.players, hands):
        player.hand = list(hand)
    if coins is not None:
        for player, amount in zip(game.players, coins):
            player.coins = amount
    game.deck = list(deck) if deck is not None else [Role.DUKE] * 7
    return game


def act(kind: str, target: int | None = None) -> Action:
    return Action.from_dict({"kind": kind, "target": target})
