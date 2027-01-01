"""机器人测试：合法性、信息隔离、信念模型与难度梯度。"""

from __future__ import annotations

import random

from coup.belief import Belief
from coup.bot import Bot, build_opponents
from coup.driver import auto_play, tournament
from coup.engine import Game
from coup.cards import Role
from tests.conftest import make_game


class SpyBot(Bot):
    """记录自己看到的视图，用来验证信息隔离。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.views = []

    def decide(self, view, decision):
        self.views.append((view, dict(decision)))
        return super().decide(view, decision)


def test_bots_only_see_public_information():
    rng = random.Random(11)
    opponents = build_opponents(4, "hard", rng=rng)
    spies = [SpyBot(bot.name, "hard", rng=rng) for _, bot in opponents]
    game = Game([spy.name for spy in spies], bots=[True] * 4, seed=11)
    auto_play(game, {i: spy for i, spy in enumerate(spies)})

    checked = 0
    for idx, spy in enumerate(spies):
        for view, decision in spy.views:
            assert view["viewer"] == idx
            for player in view["players"]:
                if player["idx"] == idx:
                    assert player["hand"] is not None
                else:
                    assert player["hand"] is None, "机器人不应看到对手手牌"
            if decision["actor"] != idx:
                assert "options" not in decision
            else:
                assert "options" in decision
            checked += 1
    assert checked > 20


def test_bots_play_legal_moves_at_every_level():
    for level in ("easy", "normal", "hard"):
        for seed in range(6):
            rng = random.Random(seed)
            opponents = build_opponents(4, level, rng=rng)
            game = Game([name for name, _ in opponents], bots=[True] * 4, seed=seed)
            bots = {i: bot for i, (_, bot) in enumerate(opponents)}
            auto_play(game, bots)
            assert game.over and game.winner is not None
            # 最后只能有一个赢家，且牌的总数守恒
            revealed = sum(len(p.revealed) for p in game.players)
            hands = sum(len(p.hand) for p in game.players)
            assert 1 <= hands <= 2  # 只剩赢家的手牌
            assert revealed + hands + len(game.deck) == 15  # 牌数守恒


def test_belief_probs_are_sane():
    game = make_game(
        [[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA], [Role.DUKE, Role.CAPTAIN]]
    )
    game.start()
    view = game.view(0)
    belief = Belief(view, rng=random.Random(0), samples=200)
    for idx in (1, 2):
        probs = belief.hand_probs(idx)
        assert set(probs) == set(Role)
        assert all(0.0 <= p <= 2.0 for p in probs.values())
        assert sum(probs.values()) == 2.0 or abs(sum(probs.values()) - 2.0) < 0.25
    # 每个角色被持有的期望总张数不会超过牌库里的张数
    for role in Role:
        total = sum(belief.expected_copies(i, role) for i in (1, 2))
        assert total <= belief.unseen_copies(role) + 1e-6


def test_belief_excludes_fully_accounted_roles():
    game = make_game([[Role.DUKE, Role.DUKE], [Role.CAPTAIN, Role.AMBASSADOR]])
    game.players[1].revealed = [Role.DUKE]  # 3 张公爵全部有主
    game.deck = [Role.ASSASSIN, Role.ASSASSIN, Role.CONTESSA]
    game.start()
    view = game.view(0)
    belief = Belief(view, rng=random.Random(0), samples=300)
    assert belief.unseen_copies(Role.DUKE) == 0
    assert belief.p_has(1, Role.DUKE) == 0.0
    # 对手只剩两张手牌，其中一张必然是队长或大使
    p = belief.p_has(1, Role.CAPTAIN)
    assert 0.2 < p < 1.0


def test_belief_uses_claims_as_evidence():
    game = make_game(
        [[Role.DUKE, Role.CAPTAIN], [Role.ASSASSIN, Role.CONTESSA]],
        deck=[Role.DUKE, Role.DUKE, Role.CAPTAIN, Role.ASSASSIN, Role.CONTESSA],
    )
    game.start()
    before = Belief(game.view(0), rng=random.Random(0), samples=400)
    p_before = before.p_has(1, Role.ASSASSIN)
    # 1 号公开宣称自己是刺客（未被质疑）
    game.claims.append({"player": 1, "role": "assassin", "kind": "action", "turn": 1, "proven": None})
    after = Belief(game.view(0), rng=random.Random(0), samples=400)
    assert after.p_has(1, Role.ASSASSIN) > p_before + 0.1


def test_bot_challenges_impossible_claim():
    """对手宣称的角色已经全部现牌时，机器人必须质疑。"""
    game = make_game([[Role.DUKE, Role.DUKE], [Role.CAPTAIN, Role.AMBASSADOR]])
    game.players[1].revealed = [Role.DUKE]
    game.players[1].hand = [Role.CAPTAIN]
    game.players[1].coins = 2
    game.deck = [Role.ASSASSIN, Role.CONTESSA, Role.AMBASSADOR]
    bot = Bot("测试", "hard", rng=random.Random(0))
    view = game.view(0)
    decision = {
        "id": 1,
        "kind": "challenge",
        "actor": 0,
        "options": {"role": "duke", "accused": 1, "action": {"kind": "tax", "target": None}},
    }
    assert bot.decide(view, decision) is True


def test_hard_bots_beat_easy_bots():
    rates = tournament(games=36, levels=("easy", "hard"), seed=5)
    assert rates["hard"] > rates["easy"] + 0.1
