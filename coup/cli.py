"""命令行模式：在终端里和 AI 打一局政变。

    python -m coup.cli --opponents 3 --level hard
"""

from __future__ import annotations

import argparse
import random
import sys
from typing import Any

from .actions import ACTION_ZH, Action
from .bot import LEVELS, Bot, build_opponents
from .cards import ROLE_ABILITY_ZH, ROLE_ZH, Role
from .engine import Decision, Game, IllegalMove

HUMAN = 0


def role_text(role: Role | str) -> str:
    role = Role(role) if isinstance(role, str) else role
    return f"{ROLE_ZH[role]}"


def show_board(game: Game) -> None:
    print("\n" + "═" * 64)
    for player in game.players:
        if player.idx == HUMAN:
            me = " ← 你"
            hand = " ".join(role_text(c) for c in player.hand) or "—"
        else:
            me = ""
            hand = " ".join("□" for _ in player.hand) or "—"
        revealed = " ".join(role_text(c) for c in player.revealed) or ""
        dead = " 出局" if not player.alive else ""
        print(f"  {player.name:<8} 金币 {player.coins:>2} │ 手牌 {hand:<24} │ 已翻开 {revealed}{dead}{me}")
    print(f"  牌库剩余 {len(game.deck)} 张")
    print("═" * 64)


def show_log(game: Game, limit: int = 8) -> None:
    for entry in game.log[-limit:]:
        print("   · " + describe(game, entry))


def describe(game: Game, entry: dict[str, Any]) -> str:
    def name(idx: int) -> str:
        return game.players[idx].name

    kind = entry["kind"]
    if kind == "turn":
        return f"—— {name(entry['player'])} 的回合 ——"
    if kind == "declare":
        claim = f"宣称{role_text(entry['claim'])} · " if entry.get("claim") else ""
        target = f" → {name(entry['action']['target'])}" if entry["action"].get("target") is not None else ""
        return f"{name(entry['player'])} {claim}{ACTION_ZH[entry['action']['kind']]}{target}"
    if kind == "pay":
        return f"{name(entry['player'])} 支付 {entry['amount']} 金币"
    if kind == "gain":
        return f"{name(entry['player'])} 获得 {entry['amount']} 金币"
    if kind == "steal":
        return f"{name(entry['player'])} 从 {name(entry['target'])} 处夺得 {entry['amount']} 金币"
    if kind == "challenge":
        return f"{name(entry['player'])} 质疑 {name(entry['accused'])} 的{role_text(entry['role'])}"
    if kind == "proved":
        return f"{name(entry['player'])} 亮出{role_text(entry['role'])}，质疑失败"
    if kind == "caught":
        return f"{name(entry['player'])} 拿不出{role_text(entry['role'])}，被拆穿"
    if kind == "influence_lost":
        return f"{name(entry['player'])} 翻开{role_text(entry['role'])}" + ("（出局）" if entry["eliminated"] else "")
    if kind == "block":
        return f"{name(entry['player'])} 宣称{role_text(entry['role'])}阻挡"
    if kind == "block_holds":
        return f"{name(entry['player'])} 的阻挡成功"
    if kind == "block_broken":
        return f"{name(entry['player'])} 的阻挡被戳穿"
    if kind == "action_failed":
        return f"{name(entry['player'])} 的行动失败"
    if kind == "exchange":
        return f"{name(entry['player'])} 交换了手牌"
    if kind == "game_over":
        return "对局结束" if entry["winner"] is None else f"{name(entry['winner'])} 获胜！"
    return kind


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        print()
        sys.exit(0)


def ask_action(game: Game, decision: Decision) -> Action:
    options = decision.options["options"]
    print("\n可选行动：")
    for i, option in enumerate(options, 1):
        action = Action.from_dict(option)
        target = ""
        if option.get("target") is not None:
            target = f" → {game.players[option['target']].name}"
        cost = f"费用 {action.cost} 金币" if action.cost else "免费"
        print(f"  {i}. {ACTION_ZH[action.kind]}{target}（{cost}）")
    while True:
        raw = ask("选择一个行动 [序号]: ")
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return Action.from_dict(options[int(raw) - 1])
        print("  输入无效，请重试。")


def player_decision(game: Game, decision: Decision) -> Any:
    kind = decision.kind
    if kind == "action":
        return ask_action(game, decision)
    if kind in ("challenge", "challenge_block"):
        accused = game.players[decision.options["accused"]].name
        role = role_text(decision.options["role"])
        answer = ask(f"\n{accused} 宣称自己是{role}。要质疑吗？[y/N]: ").lower()
        return answer.startswith("y")
    if kind == "block":
        roles = [Role(r) for r in decision.options["roles"]]
        owner = game.players[decision.options["owner"]].name
        print(f"\n{owner} 对你发动了行动。可以宣称：{'、'.join(role_text(r) for r in roles)}")
        raw = ask("阻挡？[y/N]: ").lower()
        if not raw.startswith("y"):
            return None
        return roles[0].value
    if kind == "discard":
        cards = [Role(c) for c in decision.options["cards"]]
        print("\n你要失去 1 点影响力，翻开一张牌：")
        for i, card in enumerate(cards, 1):
            print(f"  {i}. {role_text(card)} — {ROLE_ABILITY_ZH[card]}")
        while True:
            raw = ask("选择 [序号]: ")
            if raw.isdigit() and 1 <= int(raw) <= len(cards):
                return int(raw) - 1
            print("  输入无效，请重试。")
    if kind == "exchange":
        cards = [Role(c) for c in decision.options["cards"]]
        keep = decision.options["keep"]
        print(f"\n大使交换：从下列 {len(cards)} 张中保留 {keep} 张")
        for i, card in enumerate(cards, 1):
            print(f"  {i}. {role_text(card)} — {ROLE_ABILITY_ZH[card]}")
        while True:
            raw = ask(f"保留哪 {keep} 张 [例如 1,3]: ")
            try:
                picks = sorted({int(part) - 1 for part in raw.replace(" ", "").split(",") if part})
            except ValueError:
                picks = []
            if len(picks) == keep and all(0 <= p < len(cards) for p in picks):
                return picks
            print("  输入无效，请重试。")
    return False


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="政变 · 命令行 PvE")
    parser.add_argument("--opponents", type=int, default=3, help="AI 对手数量（1-5）")
    parser.add_argument("--level", default="normal", choices=list(LEVELS), help="AI 难度")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args(argv)

    rng = random.Random(args.seed)
    opponents = build_opponents(args.opponents, args.level, rng=rng)
    names = ["你"] + [name for name, _ in opponents]
    game = Game(names, bots=[False] + [True] * args.opponents, seed=args.seed)
    bots: dict[int, Bot] = {idx + 1: bot for idx, (_, bot) in enumerate(opponents)}

    print("政变 · COUP — 你是「你」，其余座位由 AI 控制。")
    print("角色：", "、".join(f"{ROLE_ZH[r]}（{ROLE_ABILITY_ZH[r]}）" for r in Role))

    decision = game.start()
    seen = 0
    while decision is not None:
        if len(game.log) > seen:
            if decision.actor == HUMAN:
                show_log(game, limit=len(game.log) - seen if len(game.log) - seen < 12 else 12)
            seen = len(game.log)
        if decision.actor == HUMAN:
            show_board(game)
            value = player_decision(game, decision)
        else:
            bot = bots[decision.actor]
            value = bot.decide(game.view(decision.actor), game.decision_payload(decision, decision.actor))
        try:
            decision = game.submit(value, decision.id)
        except IllegalMove as exc:
            print(f"  非法操作：{exc}")

    show_board(game)
    winner = game.players[game.winner] if game.winner is not None else None
    print("\n" + ("你赢了！" if game.winner == HUMAN else f"{winner.name} 获胜。" if winner else "无人幸存。"))


if __name__ == "__main__":
    main()
