"""政变 · PvE —— 与 AI 对战的吹牛卡牌游戏。"""

from .actions import ACTION_ZH, Action, ActionKind
from .bot import Bot, build_opponents
from .cards import ROLE_ABILITY_ZH, ROLE_ZH, Role
from .engine import Decision, Game, IllegalMove

__all__ = [
    "ACTION_ZH",
    "Action",
    "ActionKind",
    "Bot",
    "Decision",
    "Game",
    "IllegalMove",
    "ROLE_ABILITY_ZH",
    "ROLE_ZH",
    "Role",
    "build_opponents",
]

__version__ = "1.0.0"
