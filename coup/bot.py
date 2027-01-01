"""PvE 机器人：读公开视图，做决策。

设计要点
--------
* 机器人只拿到 ``Game.view(自己的座位号)``，看不到任何隐藏信息（对手手牌是 ``None``），
  因此不可能作弊——这一点由 :mod:`tests.test_bot` 用一个"会爆炸的视图"验证。
* 信念来自 :class:`coup.belief.Belief`：对未知牌做加权抽样，得到"某人手里有某角色"的概率。
* 决策用期望值打分：金币按边际效用计价（接近 10 枚时金币几乎无用），
  影响力按局势计价（只剩 1 点时失去影响力代价极高）。
* 三档难度只改变样本量、噪声与质疑阈值，规则完全一致。
"""

from __future__ import annotations

import random
from typing import Any, Iterable

from .actions import Action, ActionKind
from .belief import Belief
from .cards import Role

ROLE_VALUE: dict[Role, float] = {
    Role.DUKE: 1.0,
    Role.CAPTAIN: 0.9,
    Role.ASSASSIN: 0.9,
    Role.CONTESSA: 0.8,
    Role.AMBASSADOR: 0.6,
}

LEVELS: dict[str, dict[str, float]] = {
    # samples: 信念抽样次数; noise: 决策噪声; bluff_prior: 对他人吹牛的先验;
    # challenge_bias: 质疑阈值倍数（越大越保守）; bluff_block: 估算对手假阻挡的概率
    "easy": {"samples": 60, "noise": 0.85, "bluff_prior": 0.35, "challenge_bias": 1.6, "bluff_block": 0.03},
    "normal": {"samples": 280, "noise": 0.25, "bluff_prior": 0.2, "challenge_bias": 1.0, "bluff_block": 0.08},
    "hard": {"samples": 900, "noise": 0.05, "bluff_prior": 0.16, "challenge_bias": 0.85, "bluff_block": 0.12},
}

PERSONALITIES: list[dict[str, Any]] = [
    {"name": "红衣主教", "aggression": 1.15, "caution": 0.9, "blurb": "攻击性极强，喜欢先手暗杀"},
    {"name": "铁面司库", "aggression": 0.8, "caution": 1.2, "blurb": "囤金币，靠政变收尾"},
    {"name": "影子经纪", "aggression": 1.0, "caution": 1.0, "blurb": "均衡，爱偷金币"},
    {"name": "象牙女伯", "aggression": 0.9, "caution": 1.15, "blurb": "防御大师，谨慎质疑"},
    {"name": "老练刺客", "aggression": 1.25, "caution": 0.85, "blurb": "凶狠，敢在边缘试探"},
]


class Bot:
    """一个只会看到公开信息的 AI 玩家。"""

    def __init__(
        self,
        name: str,
        level: str = "normal",
        *,
        rng: random.Random | None = None,
        personality: dict[str, Any] | None = None,
    ):
        self.name = name
        self.level = level if level in LEVELS else "normal"
        cfg = LEVELS[self.level]
        self.samples = int(cfg["samples"])
        self.noise = cfg["noise"]
        self.bluff_prior = cfg["bluff_prior"]
        self.challenge_bias = cfg["challenge_bias"]
        self.bluff_block = cfg["bluff_block"]
        self.rng = rng or random.Random()
        personality = personality or {}
        self.aggression = float(personality.get("aggression", 1.0))
        self.caution = float(personality.get("caution", 1.0))
        self.blurb = personality.get("blurb", "")

        self.view: dict[str, Any] = {}
        self.me: dict[str, Any] = {}
        self.my_hand: list[Role] = []
        self.belief: Belief = None  # type: ignore[assignment]

    # ------------------------------------------------------------------ 入口

    def decide(self, view: dict[str, Any], decision: dict[str, Any]) -> Any:
        self.view = view
        self.me = view["players"][view["viewer"]]
        self.my_hand = [Role(c) for c in (self.me["hand"] or [])]
        self.belief = Belief(
            view, rng=self.rng, samples=self.samples, bluff_prior=self.bluff_prior
        )
        kind = decision["kind"]
        options = decision.get("options") or {}
        if kind == "action":
            return self._pick_action(options)
        if kind in ("challenge", "challenge_block"):
            return self._wants_challenge(kind, options)
        if kind == "block":
            return self._pick_block(options)
        if kind == "discard":
            return self._pick_discard(options)
        if kind == "exchange":
            return self._pick_exchange(options)
        raise ValueError(f"未知决策类型: {kind}")

    # -------------------------------------------------------------- 通用工具

    def _opponents(self) -> list[dict[str, Any]]:
        return [p for p in self.view["players"] if p["idx"] != self.me["idx"] and p["alive"]]

    def _n_opponents(self) -> int:
        return max(1, len(self._opponents()))

    def _coin_utility(self, coins: int, gain: int) -> float:
        """金币的边际效用：0-6 枚很有用，7-9 枚一般（只能留着政变），10 枚会强制政变。"""
        total = 0.0
        for value in range(coins, coins + max(0, gain)):
            if value < 7:
                total += 0.5
            elif value < 10:
                total += 0.22
        return total

    def _my_infl_value(self) -> float:
        base = 5.5 if self.me["influence"] <= 1 else 3.1
        return base * self.caution

    def _target_value(self, target: dict[str, Any]) -> float:
        alive = [p for p in self.view["players"] if p["alive"]]
        value = 4.2 if target["influence"] <= 1 else 3.0
        richest = max(alive, key=lambda p: p["coins"])
        if target["idx"] == richest["idx"]:
            value += 0.5
        if len(alive) == 2:
            value += 1.2
        return value * self.aggression

    def _p_challenged(self, role: Role | None) -> float:
        """自己宣称 role 时被质疑的概率估计。"""
        if role is None:
            return 0.0
        holds = role in self.my_hand
        base = 0.09 if holds else 0.27
        if not holds and self.belief.unseen_copies(role) <= 0:
            base = 0.95  # 该角色已经全部现牌，宣称必然被拆穿
        return 1.0 - (1.0 - base) ** self._n_opponents()

    def _p_block(self, target_idx: int, roles: Iterable[Role]) -> float:
        """目标用这些角色之一阻挡的概率估计。"""
        p = 0.0
        for role in roles:
            p = max(p, self.belief.p_has(target_idx, role) * 0.85)
        return min(0.92, p + self.bluff_block)

    def _p_foreign_aid_blocked(self) -> float:
        p_none = 1.0
        for opp in self._opponents():
            p_block = min(0.9, self.belief.p_has(opp["idx"], Role.DUKE) * 0.8 + 0.04)
            p_none *= 1.0 - p_block
        return 1.0 - p_none

    def _card_value(self, role: Role, hand: list[Role]) -> float:
        value = ROLE_VALUE[role]
        if hand.count(role) > 1:
            value *= 0.45
        coins = self.me["coins"]
        opponents = self._opponents()
        if role is Role.DUKE and coins < 7:
            value += 0.25
        if role is Role.ASSASSIN and coins >= 3:
            value += 0.3
        if role is Role.CONTESSA and any(o["coins"] >= 3 for o in opponents):
            value += 0.35
        if role is Role.CAPTAIN and any(o["coins"] >= 1 for o in opponents):
            value += 0.15
        if role is Role.AMBASSADOR:
            value += 0.08
        for claim in self.view.get("claims", []):
            if claim["player"] == self.me["idx"] and claim["role"] == role.value and claim["proven"] is None:
                value += 0.2  # 留着继续合法宣称
                break
        return value

    def _hand_value(self, cards: Iterable[Role]) -> float:
        cards = list(cards)
        return sum(self._card_value(role, cards) for role in cards)

    def _best_keep(self, cards: list[Role], keep_n: int) -> list[Role]:
        ranked = sorted(cards, key=lambda r: self._card_value(r, cards), reverse=True)
        return ranked[:keep_n]

    # -------------------------------------------------------------- 行动决策

    def _pick_action(self, options: dict[str, Any]) -> dict[str, Any]:
        choices = options.get("options", [])
        if not choices:
            return {"kind": "income", "target": None}
        scores = [(self._score_action(c), c) for c in choices]
        if self.noise > 0:
            scores = [(s + self.rng.gauss(0, self.noise), c) for s, c in scores]
        scores.sort(key=lambda item: item[0], reverse=True)
        return dict(scores[0][1])

    def _score_action(self, action_dict: dict[str, Any]) -> float:
        action = Action.from_dict(action_dict)
        kind = action.kind
        coins = self.me["coins"]

        if kind is ActionKind.INCOME:
            return self._coin_utility(coins, 1)

        if kind is ActionKind.FOREIGN_AID:
            q_block = self._p_foreign_aid_blocked()
            return (1.0 - q_block) * self._coin_utility(coins, 2) + 0.05

        if kind is ActionKind.TAX:
            q = self._p_challenged(Role.DUKE)
            holds = Role.DUKE in self.my_hand
            gain = self._coin_utility(coins, 3)
            return (1.0 - q) * gain + q * (1.1 if holds else -self._my_infl_value())

        if kind is ActionKind.STEAL:
            target = self.view["players"][int(action.target)]
            amount = min(2, target["coins"])
            if amount <= 0:
                return -2.0
            q = self._p_challenged(Role.CAPTAIN)
            holds = Role.CAPTAIN in self.my_hand
            q_block = self._p_block(target["idx"], (Role.CAPTAIN, Role.AMBASSADOR))
            gain = amount * 0.55
            if target["coins"] >= 6:
                gain += 0.3  # 拖慢即将政变的对手
            return (1.0 - q) * ((1.0 - q_block) * gain) + q * (0.9 if holds else -self._my_infl_value())

        if kind is ActionKind.ASSASSINATE:
            target = self.view["players"][int(action.target)]
            cost = self._coin_utility(coins - 3, 3)
            q = self._p_challenged(Role.ASSASSIN)
            holds = Role.ASSASSIN in self.my_hand
            q_block = self._p_block(target["idx"], (Role.CONTESSA,))
            value = self._target_value(target)
            return -cost + (1.0 - q) * ((1.0 - q_block) * value) + q * (0.8 if holds else -self._my_infl_value())

        if kind is ActionKind.COUP:
            target = self.view["players"][int(action.target)]
            cost = self._coin_utility(coins - 7, 7)
            return -cost + self._target_value(target) + 0.4

        if kind is ActionKind.EXCHANGE:
            q = self._p_challenged(Role.AMBASSADOR)
            holds = Role.AMBASSADOR in self.my_hand
            gain = self._exchange_gain()
            return (1.0 - q) * gain + q * (0.5 if holds else -self._my_infl_value())

        return 0.0

    def _exchange_gain(self) -> float:
        hand = list(self.my_hand)
        keep_n = len(hand)
        current = self._hand_value(hand)
        pool = [role for role, count in self.belief.pool.items() for _ in range(count)]
        if len(pool) < 2 or keep_n == 0:
            return 0.0
        total = 0.0
        trials = 32
        for _ in range(trials):
            drawn = self.rng.sample(pool, 2)
            total += self._hand_value(self._best_keep(hand + drawn, keep_n))
        return total / trials - current

    # -------------------------------------------------------------- 质疑决策

    def _wants_challenge(self, kind: str, options: dict[str, Any]) -> bool:
        role = Role(options["role"])
        accused = int(options["accused"])
        action = Action.from_dict(options.get("action") or {"kind": "income"})
        p_bluff = 1.0 - self.belief.p_has(accused, role)

        if self.level == "easy":
            return self.rng.random() < max(0.0, p_bluff * 0.55)

        cost = self._my_infl_value()
        if kind == "challenge" and action.kind is ActionKind.ASSASSINATE and action.target == self.me["idx"]:
            cost *= 1.25  # 质疑失败还要承受暗杀
        their_infl = self.view["players"][accused]["influence"]
        gain = (2.0 if their_infl > 1 else 3.4) * self.aggression
        threshold = self.challenge_bias * cost / (cost + gain + 1e-9)
        return p_bluff > threshold

    # -------------------------------------------------------------- 阻挡决策

    def _pick_block(self, options: dict[str, Any]) -> str | None:
        action = Action.from_dict(options["action"])
        actor = int(options["owner"])
        roles = [Role(r) for r in options["roles"]]
        mine = [r for r in roles if r in self.my_hand]

        if action.kind is ActionKind.FOREIGN_AID:
            actor_coins = self.view["players"][actor]["coins"]
            if Role.DUKE in mine and (actor_coins >= 5 or self.level == "hard") and self.level != "easy":
                return Role.DUKE.value
            return None

        if action.kind is ActionKind.STEAL:
            saved = min(2, self.me["coins"]) * 0.55
        elif action.kind is ActionKind.ASSASSINATE:
            saved = self._my_infl_value()
        else:
            saved = 0.0
        if saved <= 0.01:
            return None

        if mine:
            best = max(mine, key=lambda r: self._card_value(r, self.my_hand))
            return best.value

        p_chal = (0.42 if action.kind is ActionKind.ASSASSINATE else 0.3) * self.challenge_bias
        p_chal = min(0.95, p_chal)
        ev_block = -p_chal * (self._my_infl_value() + saved)
        ev_pass = -saved
        if self.level == "easy":
            return roles[0].value if self.rng.random() < 0.25 else None
        return roles[0].value if ev_block > ev_pass + 0.05 else None

    # ---------------------------------------------------------- 弃牌 / 交换

    def _pick_discard(self, options: dict[str, Any]) -> int:
        cards = [Role(c) for c in options["cards"]]
        values = [self._card_value(role, cards) for role in cards]
        order = sorted(range(len(cards)), key=lambda i: values[i] + self.rng.random() * 0.08)
        return order[0]

    def _pick_exchange(self, options: dict[str, Any]) -> list[int]:
        cards = [Role(c) for c in options["cards"]]
        keep_n = int(options["keep"])
        ranked = sorted(
            range(len(cards)),
            key=lambda i: self._card_value(cards[i], cards) + self.rng.random() * 0.08,
            reverse=True,
        )
        return sorted(ranked[:keep_n])


def build_opponents(count: int, level: str, rng: random.Random | None = None) -> list[tuple[str, Bot]]:
    """生成 count 个机器人对手（名字 + 实例）。"""
    rng = rng or random.Random()
    personalities = PERSONALITIES[:]
    rng.shuffle(personalities)
    bots: list[tuple[str, Bot]] = []
    for i in range(count):
        personality = personalities[i % len(personalities)]
        name = personality["name"]
        if count > len(PERSONALITIES) and i >= len(PERSONALITIES):
            name = f"{personality['name']}{i // len(PERSONALITIES) + 1}"
        bots.append((name, Bot(name, level, rng=rng, personality=personality)))
    return bots
