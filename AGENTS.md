# AGENTS.md

给未来的自己和自动化代理的项目笔记。按需更新。

## 这是什么

`coup-pve`：政变（Coup）人机对战。纯 Python 后端（FastAPI + WebSocket）+ 原生 JS 前端。
没有构建步骤，没有数据库，一个 WebSocket 连接就是一局。

## 常用命令

```bash
python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"
pytest                                   # 全部测试（约 15 秒）
python -m coup.server --port 12000       # 起服务
python -m coup.cli --opponents 3         # 终端模式
python -c "from coup.driver import tournament; print(tournament(100, 4, ('easy','normal','hard')))"
```

## 架构要点

* **引擎是生成器状态机**（`coup/engine.py`）。回合流程写成生成器，
  每次需要玩家做决定就 `yield Decision`，外部用 `game.submit(value, decision.id)` 推进。
  嵌套流程（挑战窗口 → 阻挡窗口 → 结算 → 弃牌）因此可以按规则顺序线性书写。
  改动流程时保持这个形态，不要退化成回调或状态枚举。
* **`_ask(kind, actor, **options)` 的关键字坑**：`options` 里的键不能叫 `actor`
  （会和位置参数冲突），所以阻挡决策里行动者叫 `owner`。
* **决策种类**：`action` / `challenge` / `challenge_block` / `block` / `discard` / `exchange`。
  新增一种决策需要同时更新：`Game._validate`、`Server._fallback`、
  `web/app.js` 的 `renderDecision()` 与点击处理、`Bot.decide()`。
* **信息隔离是契约**：`Game.view(viewer)` 只给自己的手牌，别人的 `hand` 是 `None`。
  机器人只能看到 `view`，`tests/test_bot.py::test_bots_only_see_public_information` 守着这条线。
  不要为了"让 AI 更聪明"给 `view` 加隐藏字段。
* **游戏结束用异常**：`_lose_influence` 里只剩一人时抛 `_GameOver`，
  被 `_advance` 捕获后设置 `winner` / `over`。所以影响力结算之后的日志可能不会执行。
* 前端所有状态都来自 `{"type": "state"}` 消息，`game_id` 变化即重开一局；
  卡牌 DOM 是稳定复用（每名玩家固定 2 个 `.card` 槽位）才能有翻转动画。

## 约定

* 代码注释与文档用中文，标识符用英文。
* 钱与影响力的收益计算集中在 `coup/bot.py` 的几个 `_coin_utility` / `_my_infl_value` / `_target_value`，
  调平衡就动这三处，别在 `_score_action` 里散落魔法数。
* 难度只改 `LEVELS` 里的四个旋钮（samples / noise / bluff_prior / challenge_bias），规则不允许按难度分叉。

## 踩过的坑

* HTML 里 `id="opponents"` 同时用在 `<select>` 和玩家行容器上，
  `document.querySelector` 命中了 `<select>`，玩家面板全被塞进下拉框里（不可见）。
  现在玩家行容器叫 `#opponent-row`。改动 DOM id 前先 grep 一遍。
* 前端 `ui.keep`（交换时保留的牌）是"点一下选中、再点取消"，自动化点击器如果重复点同一张会来回切换。
* TestClient 的 WebSocket 会先收到 `hello`，再收到一串 `state`；错误消息与 `state` 广播是交错的，
  测试里不要假设下一条消息就是错误。
