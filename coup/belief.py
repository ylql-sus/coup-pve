"""对手手牌的信念模型。

机器人看不到对手的牌，只能看到公开信息：已亮出的牌、每人手牌数量、
以及每一次身份宣称（是否被质疑、有没有被拆穿）。

做法是对"未知牌如何分配到各家手中"做带权重的随机抽样：
一个分配的可信度 = 各玩家宣称行为在该分配下的似然。
如果某玩家宣称过某角色而分配里他并没有这张牌，就乘一个较低的
"吹牛先验"概率；如果他被质疑并且被拆穿，则他几乎不可能持有该角色。
把所有样本按可信度加权平均，就得到每人持有各角色的概率。
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict

from .cards import COPIES_PER_ROLE, Role

ALL_ROLES: list[Role] = list(Role)


class Belief:
    def __init__(
        self,
        view: dict,
        *,
        rng: random.Random | None = None,
        samples: int = 400,
        bluff_prior: float = 0.16,
    ):
        self.view = view
        self.me: int = view["viewer"]
        self.rng = rng or random.Random()
        self.samples = max(1, samples)
        self.bluff_prior = bluff_prior

        self.pool = self._build_pool()
        self.slots = [
            (p["idx"], slot)
            for p in view["players"]
            if p["alive"] and p["idx"] != self.me
            for slot in range(p["hand_count"])
        ]
        self.claims = [c for c in view.get("claims", []) if c["player"] != self.me]
        self._marginals: dict[int, dict[Role, float]] | None = None

    # ------------------------------------------------------------ 内部实现

    def _build_pool(self) -> Counter:
        pool: Counter = Counter({r: COPIES_PER_ROLE for r in ALL_ROLES})
        for player in self.view["players"]:
            for revealed in player["revealed"]:
                pool[Role(revealed)] -= 1
            if player["idx"] == self.me:
                for card in player["hand"] or []:
                    pool[Role(card)] -= 1
        return Counter({r: n for r, n in pool.items() if n > 0})

    def _log_weight(self, hands: dict[int, list[Role]]) -> float:
        weight = 1.0
        for claim in self.claims:
            role = Role(claim["role"])
            proven = claim["proven"]
            if proven is True:
                # 已亮牌并洗回牌库，对当前手牌没有信息量
                continue
            holds = role in hands.get(claim["player"], ())
            if proven is False:
                # 被拆穿过：他现在几乎不可能还持有这个角色
                weight *= 0.05 if holds else 1.0
            else:
                weight *= 1.0 if holds else self.bluff_prior
        return weight

    def _run(self) -> dict[int, dict[Role, float]]:
        if self._marginals is not None:
            return self._marginals
        cards: list[Role] = [role for role, count in self.pool.items() for _ in range(count)]
        acc: dict[int, dict[Role, float]] = defaultdict(lambda: defaultdict(float))
        total = 0.0
        if not self.slots:
            self._marginals = {}
            return self._marginals
        for _ in range(self.samples):
            self.rng.shuffle(cards)
            hands: dict[int, list[Role]] = defaultdict(list)
            for pos, (idx, _slot) in enumerate(self.slots):
                hands[idx].append(cards[pos] if pos < len(cards) else cards[pos % len(cards)])
            weight = self._log_weight(hands)
            total += weight
            for idx, held in hands.items():
                for role in held:
                    acc[idx][role] += weight
        if total <= 0:
            total = 1.0
        self._marginals = {
            idx: {role: acc[idx][role] / total for role in ALL_ROLES} for idx in acc
        }
        return self._marginals

    # -------------------------------------------------------------- 对外接口

    def expected_copies(self, player_idx: int, role: Role) -> float:
        return self._run().get(player_idx, {}).get(role, 0.0)

    def p_has(self, player_idx: int, role: Role) -> float:
        """该玩家手中至少有一张 role 的概率（用期望张数近似，上限 1）。"""
        return min(1.0, self.expected_copies(player_idx, role))

    def hand_probs(self, player_idx: int) -> dict[Role, float]:
        return dict(self._run().get(player_idx, {}))

    def p_any_holds(self, role: Role, *, exclude: tuple[int, ...] = ()) -> float:
        """除自己与 exclude 之外，至少有一名玩家持有 role 的概率。"""
        p_none = 1.0
        for player in self.view["players"]:
            if player["idx"] == self.me or player["idx"] in exclude or not player["alive"]:
                continue
            p_none *= 1.0 - self.p_has(player["idx"], role)
        return 1.0 - p_none

    def unseen_copies(self, role: Role) -> int:
        """自己视角下，牌库 + 对手手里还有多少张该角色（已知信息，不是概率）。"""
        return self.pool.get(role, 0)
