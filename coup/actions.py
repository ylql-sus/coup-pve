"""行动定义与规则常量。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from .cards import Role


class ActionKind(str, Enum):
    INCOME = "income"
    FOREIGN_AID = "foreign_aid"
    COUP = "coup"
    TAX = "tax"
    ASSASSINATE = "assassinate"
    STEAL = "steal"
    EXCHANGE = "exchange"


#: 角色行动需要宣称的身份，一般行动为 None。
CLAIM: dict[ActionKind, Role] = {
    ActionKind.TAX: Role.DUKE,
    ActionKind.ASSASSINATE: Role.ASSASSIN,
    ActionKind.STEAL: Role.CAPTAIN,
    ActionKind.EXCHANGE: Role.AMBASSADOR,
}

#: 每种可被阻挡的行动，能用来阻挡的角色。
BLOCKERS: dict[ActionKind, tuple[Role, ...]] = {
    ActionKind.FOREIGN_AID: (Role.DUKE,),
    ActionKind.ASSASSINATE: (Role.CONTESSA,),
    ActionKind.STEAL: (Role.CAPTAIN, Role.AMBASSADOR),
}

#: 任何玩家（不限于行动目标）都可以阻挡的行动。
BLOCK_BY_ANYONE: frozenset[ActionKind] = frozenset({ActionKind.FOREIGN_AID})

COST: dict[ActionKind, int] = {
    ActionKind.ASSASSINATE: 3,
    ActionKind.COUP: 7,
}

NEEDS_TARGET: frozenset[ActionKind] = frozenset(
    {ActionKind.COUP, ActionKind.ASSASSINATE, ActionKind.STEAL}
)

COUP_COST = 7
ASSASSINATION_COST = 3
FORCED_COUP_THRESHOLD = 10

ACTION_ZH: dict[ActionKind, str] = {
    ActionKind.INCOME: "收入",
    ActionKind.FOREIGN_AID: "外援",
    ActionKind.COUP: "政变",
    ActionKind.TAX: "征税",
    ActionKind.ASSASSINATE: "暗杀",
    ActionKind.STEAL: "偷取",
    ActionKind.EXCHANGE: "交换",
}


@dataclass(frozen=True, order=True)
class Action:
    kind: ActionKind
    target: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind.value, "target": self.target}

    @classmethod
    def from_dict(cls, data: Any) -> "Action":
        if isinstance(data, Action):
            return data
        if not isinstance(data, dict) or "kind" not in data:
            raise ValueError(f"无法解析的行动: {data!r}")
        kind = ActionKind(data["kind"])
        target = data.get("target")
        if target is not None:
            target = int(target)
        return cls(kind, target)

    @property
    def claim(self) -> Role | None:
        return CLAIM.get(self.kind)

    @property
    def cost(self) -> int:
        return COST.get(self.kind, 0)

    def has_blockers(self) -> bool:
        return self.kind in BLOCKERS
