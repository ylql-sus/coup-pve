"""规则引擎测试：逐条覆盖政变的规则细节。"""

from __future__ import annotations

import pytest

from coup.cards import Role
from coup.engine import Game, IllegalMove
from tests.conftest import act, make_game


def test_setup_deals_two_cards_and_two_coins():
    game = Game(["A", "B", "C"], seed=42)
    for player in game.players:
        assert len(player.hand) == 2
        assert player.coins == 2
        assert player.influence == 2
        assert player.alive
    assert len(game.deck) == 15 - 6


def test_income_is_safe_and_gives_one_coin():
    game = make_game([[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA]])
    decision = game.start()
    assert decision is not None and decision.kind == "action" and decision.actor == 0
    nxt = game.submit(act("income"))
    assert game.players[0].coins == 3
    # 收入不可质疑：直接轮到下一位
    assert nxt is not None and nxt.kind == "action" and nxt.actor == 1


def test_foreign_aid_can_be_blocked_by_any_player():
    game = make_game(
        [[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA], [Role.DUKE, Role.AMBASSADOR]]
    )
    game.start()
    decision = game.submit(act("foreign_aid"))
    assert decision.kind == "block" and decision.actor == 1
    decision = game.submit(None)  # 1 号不阻挡
    assert decision.kind == "block" and decision.actor == 2
    decision = game.submit("duke")  # 2 号宣称公爵阻挡
    assert decision.kind == "challenge_block"
    decision = game.submit(True)  # 0 号质疑阻挡
    # 2 号真的有公爵：质疑者掉影响力
    assert decision.kind == "discard" and decision.actor == 0
    decision = game.submit(0)
    assert game.players[0].coins == 2  # 外援失败
    assert game.players[0].influence == 1
    assert decision.kind == "action" and decision.actor == 1


def test_tax_successful_challenge_costs_challenger():
    game = make_game([[Role.DUKE, Role.CONTESSA], [Role.CAPTAIN, Role.AMBASSADOR]])
    game.start()
    decision = game.submit(act("tax"))
    assert decision.kind == "challenge" and decision.actor == 1
    assert decision.options["role"] == "duke"
    decision = game.submit(True)
    # 质疑失败：挑战者要弃一张牌
    assert decision.kind == "discard" and decision.actor == 1
    game.submit(0)
    assert game.players[0].coins == 5  # 征税依然成立
    assert game.players[1].influence == 1
    assert game.claims[0]["proven"] is True
    # 亮牌后洗回牌库再抽一张，手牌数量不变
    assert len(game.players[0].hand) == 2


def test_bluff_caught_loses_influence_and_action():
    game = make_game([[Role.CAPTAIN, Role.CONTESSA], [Role.DUKE, Role.AMBASSADOR]])
    game.start()
    game.submit(act("tax"))  # 没有公爵却宣称公爵
    decision = game.submit(True)
    assert decision.kind == "discard" and decision.actor == 0
    game.submit(0)
    assert game.players[0].coins == 2
    assert game.players[0].influence == 1
    assert game.claims[0]["proven"] is False


def test_steal_blocked_by_target_captain():
    game = make_game([[Role.CAPTAIN, Role.DUKE], [Role.CAPTAIN, Role.AMBASSADOR]])
    game.start()
    decision = game.submit(act("steal", 1))  # 宣称队长
    assert decision.kind == "challenge" and decision.actor == 1
    decision = game.submit(False)  # 不质疑
    assert decision.kind == "block" and decision.actor == 1
    decision = game.submit("captain")  # 目标用队长阻挡
    assert decision.kind == "challenge_block" and decision.actor == 0
    game.submit(False)  # 不质疑阻挡
    assert game.players[0].coins == 2 and game.players[1].coins == 2


def test_steal_cannot_take_more_than_available():
    game = make_game([[Role.CAPTAIN, Role.DUKE], [Role.DUKE, Role.AMBASSADOR]], coins=[2, 1])
    game.start()
    game.submit(act("steal", 1))
    game.submit(False)  # 不质疑
    game.submit(None)  # 不阻挡
    assert game.players[0].coins == 3
    assert game.players[1].coins == 0


def test_assassination_contessa_block_and_challenge_of_block():
    game = make_game([[Role.ASSASSIN, Role.DUKE], [Role.CONTESSA, Role.CAPTAIN]], coins=[3, 2])
    game.start()
    decision = game.submit(act("assassinate", 1))
    assert decision.kind == "challenge"
    assert game.players[0].coins == 0  # 先付 3 金币
    decision = game.submit(False)  # 不质疑刺客
    assert decision.kind == "block" and decision.actor == 1
    decision = game.submit("contessa")
    assert decision.kind == "challenge_block" and decision.actor == 0
    decision = game.submit(True)  # 行动者质疑阻挡
    assert decision.kind == "discard" and decision.actor == 0  # 女伯爵是真的
    game.submit(0)
    assert game.players[0].influence == 1
    assert game.players[1].influence == 2  # 暗杀被挡下
    assert game.players[0].coins == 0  # 已付的金币不退


def test_failed_block_challenge_lets_action_through():
    game = make_game([[Role.ASSASSIN, Role.DUKE], [Role.DUKE, Role.CAPTAIN]], coins=[3, 2])
    game.start()
    game.submit(act("assassinate", 1))
    game.submit(False)  # 不质疑刺客
    decision = game.submit("contessa")  # 假称女伯爵
    assert decision.kind == "challenge_block" and decision.actor == 0
    decision = game.submit(True)  # 戳穿
    assert decision.kind == "discard" and decision.actor == 1
    game.submit(0)
    # 阻挡无效，暗杀继续结算：目标再失去 1 点影响力 -> 出局
    assert not game.players[1].alive
    assert game.winner == 0
    assert game.over


def test_coup_is_unblockable_and_costs_seven():
    game = make_game([[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA]], coins=[7, 2])
    game.start()
    decision = game.submit(act("coup", 1))
    assert decision.kind == "discard" and decision.actor == 1
    game.submit(0)
    assert game.players[0].coins == 0
    assert game.players[1].influence == 1


def test_forced_coup_at_ten_coins():
    game = make_game([[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA]], coins=[10, 2])
    decision = game.start()
    assert decision.options["forced_coup"] is True
    assert {o["kind"] for o in decision.options["options"]} == {"coup"}


def test_illegal_moves_are_rejected():
    game = make_game([[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA]], coins=[2, 2])
    game.start()
    with pytest.raises(IllegalMove):
        game.submit(act("coup", 1))  # 金币不够
    with pytest.raises(IllegalMove):
        game.submit(act("assassinate", 1))  # 金币不够
    with pytest.raises(IllegalMove):
        game.submit(act("steal", 0))  # 不能偷自己
    with pytest.raises(IllegalMove):
        game.submit(act("steal", 5))  # 不存在的玩家
    with pytest.raises(IllegalMove):
        game.submit("garbage")
    # 正确的行动仍然可以提交
    assert game.submit(act("income")) is not None


def test_exchange_returns_cards_to_deck():
    game = make_game(
        [[Role.AMBASSADOR, Role.DUKE], [Role.CAPTAIN, Role.CONTESSA]],
        deck=[Role.ASSASSIN, Role.DUKE, Role.DUKE, Role.DUKE, Role.DUKE],
    )
    deck_size = len(game.deck)
    game.start()
    decision = game.submit(act("exchange"))
    assert decision.kind == "challenge"
    decision = game.submit(False)  # 没人质疑
    assert decision.kind == "exchange" and decision.actor == 0
    assert decision.options["keep"] == 2
    assert len(decision.options["cards"]) == 4
    game.submit([0, 1])
    assert len(game.players[0].hand) == 2
    assert len(game.deck) == deck_size


def test_eliminated_player_returns_coins_and_stops_acting():
    game = make_game(
        [[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA], [Role.DUKE, Role.DUKE]],
        coins=[7, 5, 2],
    )
    game.start()
    decision = game.submit(act("coup", 1))
    assert decision.kind == "discard" and decision.actor == 1
    decision = game.submit(0)
    assert game.players[1].influence == 1
    assert game.players[1].coins == 5
    assert decision.kind == "action" and decision.actor == 1  # 1 号还有影响力，继续行动

    game.submit(act("income"))  # 1 号收入
    game.submit(act("income"))  # 2 号收入，轮回 0 号
    game.players[0].coins = 7
    decision = game.pending
    assert decision.kind == "action" and decision.actor == 0
    decision = game.submit(act("coup", 1))  # 1 号只剩一张牌，自动翻开
    assert not game.players[1].alive
    assert game.players[1].coins == 0
    assert decision.kind == "action" and decision.actor == 2


def test_view_hides_hidden_cards():
    game = make_game([[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA]])
    game.start()
    view = game.view(0)
    assert view["players"][0]["hand"] == ["duke", "captain"]
    assert view["players"][1]["hand"] is None
    assert view["players"][1]["hand_count"] == 2
    other = game.view(1)
    assert other["players"][0]["hand"] is None
    # 只有行动者能看到选项
    assert "options" in view["decision"]
    assert "options" not in other["decision"]


def test_final_view_reveals_everything():
    game = make_game([[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA]], coins=[7, 2])
    game.start()
    game.submit(act("coup", 1))
    game.submit(0)
    steps = 0
    while not game.over and steps < 300:
        decision = game.pending
        assert decision is not None
        if decision.kind == "action":
            if game.players[decision.actor].coins >= 7:
                target = next(p.idx for p in game.players if p.alive and p.idx != decision.actor)
                game.submit(act("coup", target))
            else:
                game.submit(act("income"))
        elif decision.kind == "discard":
            game.submit(0)
        elif decision.kind == "block":
            game.submit(None)
        elif decision.kind == "exchange":
            game.submit(list(range(decision.options["keep"])))
        else:
            game.submit(False)
        steps += 1
    assert game.over
    view = game.view(0)
    assert all(p["hand"] is not None for p in view["players"])
    assert view["winner"] is not None


def test_game_rejects_bad_player_count():
    with pytest.raises(ValueError):
        Game(["solo"])
    with pytest.raises(ValueError):
        Game([f"P{i}" for i in range(7)])


def test_full_turn_cycle_reaches_action_decision():
    game = make_game(
        [[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA], [Role.AMBASSADOR, Role.DUKE]]
    )
    decision = game.start()
    actors: list[int] = []
    for _ in range(30):
        if decision is None:
            break
        if decision.kind != "action":
            game.submit(None if decision.kind == "block" else False)
            decision = game.pending
            continue
        actors.append(decision.actor)
        if len(actors) >= 3:
            break
        decision = game.submit(act("income"))
    assert actors == [0, 1, 2]
