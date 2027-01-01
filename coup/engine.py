"""政变（Coup）规则引擎。

引擎是一个由"决策"驱动的状态机：内部回合流程写成生成器，
每次需要某个玩家做决定时 `yield` 一个 :class:`Decision`，
外部（人类、AI、测试）通过 :meth:`Game.submit` 送回答案。

这样挑战窗口、阻挡窗口、弃牌、交换等交错流程可以按顺序自然书写，
而调用方只需要一个循环：读 pending -> 决定 -> submit。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Generator, Iterable, Sequence

from .actions import (
    ASSASSINATION_COST,
    BLOCK_BY_ANYONE,
    BLOCKERS,
    CLAIM,
    COUP_COST,
    FORCED_COUP_THRESHOLD,
    Action,
    ActionKind,
)
from .cards import Role, full_deck


class IllegalMove(Exception):
    """提交的决策不合法（例如没有该角色、目标已出局）。"""


class _GameOver(Exception):
    def __init__(self, winner: int | None):
        super().__init__("game over")
        self.winner = winner


@dataclass
class Player:
    idx: int
    name: str
    is_bot: bool = False
    coins: int = 2
    hand: list[Role] = field(default_factory=list)
    revealed: list[Role] = field(default_factory=list)

    @property
    def alive(self) -> bool:
        return len(self.hand) > 0

    @property
    def influence(self) -> int:
        return len(self.hand)


@dataclass
class Decision:
    """等待某个玩家回答的一步。"""

    id: int
    kind: str  # action | challenge | block | challenge_block | discard | exchange
    actor: int
    options: dict[str, Any] = field(default_factory=dict)


class Game:
    MAX_PLAYERS = 6
    MIN_PLAYERS = 2

    def __init__(
        self,
        names: Sequence[str],
        *,
        bots: Sequence[bool] | None = None,
        seed: int | None = None,
    ):
        if not self.MIN_PLAYERS <= len(names) <= self.MAX_PLAYERS:
            raise ValueError(f"玩家数量必须在 {self.MIN_PLAYERS}-{self.MAX_PLAYERS} 之间")
        self.rng = random.Random(seed)
        bots = list(bots) if bots is not None else [False] * len(names)
        self.players = [Player(i, name, is_bot=bots[i]) for i, name in enumerate(names)]

        deck = full_deck()
        self.rng.shuffle(deck)
        for player in self.players:
            player.hand = [deck.pop(), deck.pop()]
        self.deck = deck

        self.turn = 0
        self.round = 0
        self.log: list[dict[str, Any]] = []
        self.claims: list[dict[str, Any]] = []
        self.winner: int | None = None
        self.over = False
        self._pending: Decision | None = None
        self._gen: Generator[Decision, Any, None] | None = None
        self._decision_seq = 0

    # ------------------------------------------------------------------ 驱动

    @property
    def pending(self) -> Decision | None:
        return self._pending

    def start(self) -> Decision | None:
        if self._gen is None:
            self._gen = self._main()
        return self._advance(None)

    def submit(self, value: Any, decision_id: int | None = None) -> Decision | None:
        decision = self._pending
        if decision is None:
            raise IllegalMove("当前没有等待中的决策")
        if decision_id is not None and decision_id != decision.id:
            raise IllegalMove(f"决策已过期: {decision_id} != {decision.id}")
        value = self._validate(decision, value)
        return self._advance(value)

    def validate(self, decision: Decision, value: Any) -> Any:
        """只校验不推进，供交互层在提交前检查玩家输入。"""
        return self._validate(decision, value)

    def _advance(self, value: Any) -> Decision | None:
        assert self._gen is not None
        try:
            self._pending = self._gen.send(value)
        except _GameOver as exc:
            self.winner = exc.winner
            self.over = True
            self._pending = None
            self._log({"kind": "game_over", "winner": self.winner})
        except StopIteration:
            self.over = True
            self._pending = None
        return self._pending

    def _ask(self, kind: str, actor: int, **options: Any):
        """生成器：请求 actor 做决定，返回经过校验的答案。"""
        self._decision_seq += 1
        return (yield Decision(self._decision_seq, kind, actor, options))

    # ------------------------------------------------------------------ 校验

    def _validate(self, decision: Decision, value: Any) -> Any:
        kind = decision.kind
        actor = self.players[decision.actor]
        if kind == "action":
            try:
                action = Action.from_dict(value)
            except (ValueError, KeyError) as exc:
                raise IllegalMove(str(exc)) from exc
            if action not in self.legal_actions(actor):
                raise IllegalMove(f"非法行动: {value!r}")
            return action
        if kind in ("challenge", "challenge_block"):
            return bool(value)
        if kind == "block":
            if value in (None, False, "", "none"):
                return None
            role = Role(value)
            if role.value not in decision.options["roles"]:
                raise IllegalMove(f"该行动不能被 {role.value} 阻挡")
            return role
        if kind == "discard":
            idx = int(value)
            if not 0 <= idx < len(actor.hand):
                raise IllegalMove(f"弃牌索引越界: {idx}")
            return idx
        if kind == "exchange":
            if not isinstance(value, (list, tuple)):
                raise IllegalMove("交换需要给出保留的牌索引列表")
            idxs = [int(v) for v in value]
            keep_n = decision.options["keep"]
            if len(idxs) != keep_n or len(set(idxs)) != keep_n:
                raise IllegalMove(f"必须保留 {keep_n} 张牌")
            if any(not 0 <= i < len(decision.options["cards"]) for i in idxs):
                raise IllegalMove("交换索引越界")
            return idxs
        raise IllegalMove(f"未知的决策类型: {kind}")

    def legal_actions(self, player: Player) -> list[Action]:
        targets = [p.idx for p in self.players if p.alive and p.idx != player.idx]
        if player.coins >= FORCED_COUP_THRESHOLD:
            # 持有 10 枚以上金币时必须发动政变
            return [Action(ActionKind.COUP, t) for t in targets]

        actions = [Action(ActionKind.INCOME), Action(ActionKind.FOREIGN_AID)]
        if player.coins >= COUP_COST:
            actions += [Action(ActionKind.COUP, t) for t in targets]
        actions.append(Action(ActionKind.TAX))
        if player.coins >= ASSASSINATION_COST:
            actions += [Action(ActionKind.ASSASSINATE, t) for t in targets]
        actions += [Action(ActionKind.STEAL, t) for t in targets]
        actions.append(Action(ActionKind.EXCHANGE))
        return actions

    # ------------------------------------------------------------------ 主循环

    def _main(self):
        while True:
            self._check_winner()
            player = self.players[self.turn]
            if player.alive:
                yield from self._play_turn(player)
            self.turn = (self.turn + 1) % len(self.players)

    def _play_turn(self, actor: Player):
        self.round += 1
        self._log({"kind": "turn", "player": actor.idx})

        legal = self.legal_actions(actor)
        action = yield from self._ask(
            "action",
            actor.idx,
            options=[a.to_dict() for a in legal],
            forced_coup=actor.coins >= FORCED_COUP_THRESHOLD,
        )
        assert isinstance(action, Action)
        claim = CLAIM.get(action.kind)
        self._log(
            {
                "kind": "declare",
                "player": actor.idx,
                "action": action.to_dict(),
                "claim": claim.value if claim else None,
            }
        )

        if action.cost:
            actor.coins -= action.cost
            self._log({"kind": "pay", "player": actor.idx, "amount": action.cost})

        ok = True
        if claim is not None:
            self._record_claim(actor.idx, claim, "action")
            challenger = yield from self._challenge_window(
                role=claim, accused=actor.idx, action=action, start=actor.idx + 1
            )
            if challenger is not None:
                proved = yield from self._settle_challenge(claim, actor.idx, challenger)
                if not proved:
                    ok = False
                    self._log({"kind": "action_failed", "player": actor.idx, "action": action.to_dict()})

        if ok and action.has_blockers():
            blocker = yield from self._block_window(action, actor)
            if blocker is not None:
                block_role, blocker_idx = blocker
                self._record_claim(blocker_idx, block_role, "block")
                self._log(
                    {
                        "kind": "block",
                        "player": blocker_idx,
                        "role": block_role.value,
                        "action": action.to_dict(),
                    }
                )
                challenger = yield from self._challenge_window(
                    role=block_role,
                    accused=blocker_idx,
                    action=action,
                    start=actor.idx,
                    kind="challenge_block",
                )
                if challenger is None:
                    ok = False
                    self._log({"kind": "block_holds", "player": blocker_idx, "role": block_role.value})
                else:
                    proved = yield from self._settle_challenge(block_role, blocker_idx, challenger)
                    if proved:
                        ok = False
                        self._log({"kind": "block_holds", "player": blocker_idx, "role": block_role.value})
                    else:
                        self._log({"kind": "block_broken", "player": blocker_idx})

        if ok:
            yield from self._apply(actor, action)

    def _settle_challenge(self, role: Role, accused_idx: int, challenger_idx: int) -> Generator[Decision, Any, bool]:
        """返回 True 表示被质疑者确实持有该角色。"""
        accused = self.players[accused_idx]
        if role in accused.hand:
            accused.hand.remove(role)
            self.deck.append(role)
            self.rng.shuffle(self.deck)
            if self.deck:
                accused.hand.append(self.deck.pop())
            self._log({"kind": "proved", "player": accused_idx, "role": role.value})
            self._mark_claim(accused_idx, role, proven=True)
            yield from self._lose_influence(self.players[challenger_idx], "failed_challenge")
            return True
        self._log({"kind": "caught", "player": accused_idx, "role": role.value})
        self._mark_claim(accused_idx, role, proven=False)
        yield from self._lose_influence(accused, "bluff_caught")
        return False

    def _challenge_window(
        self,
        *,
        role: Role,
        accused: int,
        action: Action,
        start: int,
        kind: str = "challenge",
    ) -> Generator[Decision, Any, int | None]:
        for player in self._seat_order(start):
            if not player.alive or player.idx == accused:
                continue
            wants = yield from self._ask(
                kind,
                player.idx,
                role=role.value,
                accused=accused,
                action=action.to_dict(),
            )
            if wants:
                self._log({"kind": "challenge", "player": player.idx, "accused": accused, "role": role.value})
                return player.idx
        return None

    def _block_window(
        self, action: Action, actor: Player
    ) -> Generator[Decision, Any, tuple[Role, int] | None]:
        roles = BLOCKERS[action.kind]
        if action.kind in BLOCK_BY_ANYONE:
            candidates = [p for p in self._seat_order(actor.idx + 1) if p.alive and p.idx != actor.idx]
        else:
            target = self.players[int(action.target)]
            candidates = [target] if target.alive else []
        for player in candidates:
            role = yield from self._ask(
                "block",
                player.idx,
                action=action.to_dict(),
                roles=[r.value for r in roles],
                owner=actor.idx,
            )
            if role is not None:
                return role, player.idx
        return None

    def _apply(self, actor: Player, action: Action):
        kind = action.kind
        if kind is ActionKind.INCOME:
            actor.coins += 1
            self._log({"kind": "gain", "player": actor.idx, "amount": 1, "source": "income"})
        elif kind is ActionKind.FOREIGN_AID:
            actor.coins += 2
            self._log({"kind": "gain", "player": actor.idx, "amount": 2, "source": "foreign_aid"})
        elif kind is ActionKind.TAX:
            actor.coins += 3
            self._log({"kind": "gain", "player": actor.idx, "amount": 3, "source": "tax"})
        elif kind is ActionKind.COUP:
            yield from self._lose_influence(self.players[int(action.target)], "coup")
        elif kind is ActionKind.ASSASSINATE:
            yield from self._lose_influence(self.players[int(action.target)], "assassinate")
        elif kind is ActionKind.STEAL:
            target = self.players[int(action.target)]
            amount = min(2, target.coins)
            target.coins -= amount
            actor.coins += amount
            self._log({"kind": "steal", "player": actor.idx, "target": target.idx, "amount": amount})
        elif kind is ActionKind.EXCHANGE:
            draw_n = min(2, len(self.deck))
            drawn = [self.deck.pop() for _ in range(draw_n)]
            pool = actor.hand + drawn
            keep_n = len(actor.hand)
            keep = yield from self._ask(
                "exchange",
                actor.idx,
                cards=[c.value for c in pool],
                keep=keep_n,
            )
            kept = [pool[i] for i in keep]
            returned = [c for i, c in enumerate(pool) if i not in set(keep)]
            self.deck.extend(returned)
            self.rng.shuffle(self.deck)
            actor.hand = kept
            self._log({"kind": "exchange", "player": actor.idx, "kept": [c.value for c in kept]})
        else:  # pragma: no cover - 枚举已覆盖
            raise IllegalMove(f"未知行动 {kind}")

    def _lose_influence(self, player: Player, reason: str):
        if not player.hand:
            return
        if len(player.hand) == 1:
            idx = 0
        else:
            idx = yield from self._ask(
                "discard",
                player.idx,
                cards=[c.value for c in player.hand],
                reason=reason,
            )
        card = player.hand.pop(int(idx))
        player.revealed.append(card)
        eliminated = not player.alive
        if eliminated:
            player.coins = 0
        self._log(
            {
                "kind": "influence_lost",
                "player": player.idx,
                "role": card.value,
                "reason": reason,
                "eliminated": eliminated,
            }
        )
        self._check_winner()

    # ------------------------------------------------------------------ 查询

    def _alive(self) -> list[Player]:
        return [p for p in self.players if p.alive]

    def _check_winner(self) -> None:
        alive = self._alive()
        if len(alive) <= 1:
            raise _GameOver(alive[0].idx if alive else None)

    def _seat_order(self, start: int) -> list[Player]:
        n = len(self.players)
        return [self.players[(start + k) % n] for k in range(n)]

    def _log(self, entry: dict[str, Any]) -> None:
        entry = dict(entry)
        entry["round"] = self.round
        self.log.append(entry)

    def _record_claim(self, player: int, role: Role, kind: str) -> None:
        self.claims.append(
            {"player": player, "role": role.value, "kind": kind, "turn": self.round, "proven": None}
        )

    def _mark_claim(self, player: int, role: Role, *, proven: bool) -> None:
        for claim in reversed(self.claims):
            if claim["player"] == player and claim["role"] == role.value and claim["proven"] is None:
                claim["proven"] = proven
                return

    # --------------------------------------------------------------- 视图

    def decision_payload(self, decision: Decision, viewer: int | None) -> dict[str, Any]:
        payload = {"id": decision.id, "kind": decision.kind, "actor": decision.actor}
        if viewer is not None and viewer == decision.actor:
            payload["options"] = decision.options
        return payload

    def view(self, viewer: int | None = None) -> dict[str, Any]:
        players = []
        for p in self.players:
            show_hand = self.over or viewer == p.idx
            players.append(
                {
                    "idx": p.idx,
                    "name": p.name,
                    "coins": p.coins,
                    "hand_count": len(p.hand),
                    "influence": p.influence,
                    "hand": [r.value for r in p.hand] if show_hand else None,
                    "revealed": [r.value for r in p.revealed],
                    "alive": p.alive,
                    "is_bot": p.is_bot,
                }
            )
        return {
            "viewer": viewer,
            "round": self.round,
            "turn": self.turn,
            "over": self.over,
            "winner": self.winner,
            "deck_count": len(self.deck),
            "players": players,
            "decision": self.decision_payload(self._pending, viewer) if self._pending else None,
            "log": self.log[-80:],
            "claims": [dict(c) for c in self.claims],
        }
