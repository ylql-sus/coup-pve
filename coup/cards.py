"""角色牌定义。Coup 共 15 张牌，每种角色 3 张。"""

from __future__ import annotations

from enum import Enum


class Role(str, Enum):
    DUKE = "duke"
    ASSASSIN = "assassin"
    CAPTAIN = "captain"
    AMBASSADOR = "ambassador"
    CONTESSA = "contessa"


ROLE_ZH: dict[Role, str] = {
    Role.DUKE: "公爵",
    Role.ASSASSIN: "刺客",
    Role.CAPTAIN: "队长",
    Role.AMBASSADOR: "大使",
    Role.CONTESSA: "女伯爵",
}

ROLE_TITLE_ZH: dict[Role, str] = {
    Role.DUKE: "DUKE",
    Role.ASSASSIN: "ASSASSIN",
    Role.CAPTAIN: "CAPTAIN",
    Role.AMBASSADOR: "AMBASSADOR",
    Role.CONTESSA: "CONTESSA",
}

ROLE_ABILITY_ZH: dict[Role, str] = {
    Role.DUKE: "征税 +3 · 可阻挡外援",
    Role.ASSASSIN: "暗杀：付 3，目标失去影响力",
    Role.CAPTAIN: "偷取：夺取 2 金币 · 可阻挡偷取",
    Role.AMBASSADOR: "交换手牌 · 可阻挡偷取",
    Role.CONTESSA: "可阻挡暗杀",
}

COPIES_PER_ROLE = 3


def full_deck() -> list[Role]:
    return [role for role in Role for _ in range(COPIES_PER_ROLE)]
