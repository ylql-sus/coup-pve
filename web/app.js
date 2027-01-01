/* 政变 · COUP — 前端 */
'use strict';

const $ = (sel) => document.querySelector(sel);

const ROLE_ZH = {};
const ROLE_EN = {};
const ROLE_ABILITY = {};
const ROLE_COPIES = {};

const ACTIONS = {
  income: { label: '收入', hint: '+1 金币', group: 'basic' },
  foreign_aid: { label: '外援', hint: '+2 金币 · 公爵可阻挡', group: 'basic' },
  coup: { label: '政变', hint: '−7 金币 · 目标必失 1 影响力', group: 'basic' },
  tax: { label: '征税', hint: '公爵 · +3 金币', group: 'role' },
  steal: { label: '偷取', hint: '队长 · 夺最多 2 金币', group: 'role' },
  assassinate: { label: '暗杀', hint: '刺客 · 付 3 金币，目标失 1 影响力', group: 'role' },
  exchange: { label: '交换', hint: '大使 · 抽 2 张，保留同样数量', group: 'role' },
};
const NEEDS_TARGET = new Set(['coup', 'steal', 'assassinate']);
const CLAIM_OF = { tax: 'duke', steal: 'captain', assassinate: 'assassin', exchange: 'ambassador' };

let S = null;
let ws = null;
let meta = null;
const ui = { decisionId: -1, step: null, keep: [], logShown: 0, gameId: null };

/* ───────────────────────────── 卡牌 DOM */

function makeCard() {
  const el = document.createElement('div');
  el.className = 'card';
  el.innerHTML = `
    <div class="card-inner">
      <div class="card-face card-back"><span class="crest">政</span></div>
      <div class="card-face card-front">
        <span class="cf-zh"></span>
        <span class="cf-en"></span>
        <span class="cf-ability"></span>
        <span class="cf-seal">废</span>
      </div>
    </div>`;
  return el;
}

function setCard(el, role, faceUp, dead) {
  const front = el.querySelector('.card-front');
  if (role) {
    el.dataset.role = role;
    front.querySelector('.cf-zh').textContent = ROLE_ZH[role] || role;
    front.querySelector('.cf-en').textContent = ROLE_EN[role] || role.toUpperCase();
    front.querySelector('.cf-ability').textContent = ROLE_ABILITY[role] || '';
  } else {
    delete el.dataset.role;
  }
  el.classList.toggle('flipped', !!faceUp);
  el.classList.toggle('dead', !!dead);
}

function updateCards(container, player, showHand) {
  for (let slot = 0; slot < 2; slot += 1) {
    const el = container.children[slot];
    if (!el) continue;
    const revealed = player.revealed[slot];
    if (revealed) {
      setCard(el, revealed, true, true);
      continue;
    }
    const handIndex = slot - player.revealed.length;
    if (handIndex < player.hand_count) {
      if (showHand && player.hand) setCard(el, player.hand[handIndex], true, false);
      else setCard(el, null, false, false);
    } else {
      setCard(el, null, false, false);
    }
  }
}

/* ───────────────────────────── 玩家面板 */

function buildPlayer(idx) {
  const el = document.createElement('div');
  el.className = 'player';
  el.dataset.idx = idx;
  el.innerHTML = `
    <div class="player-head">
      <span class="player-name"></span>
      <span class="coins"></span>
    </div>
    <div class="player-cards"></div>
    <div class="player-level"></div>`;
  const cards = el.querySelector('.player-cards');
  cards.appendChild(makeCard());
  cards.appendChild(makeCard());
  return el;
}

function levelText(idx) {
  const info = (S.bot_info || []).find((b) => b.idx === idx);
  if (!info) return '';
  const level = { easy: '温和', normal: '老练', hard: '阴狠' }[info.level] || info.level;
  return `${level} · ${info.blurb || ''}`;
}

function updatePlayer(el, p) {
  el.querySelector('.player-name').textContent = p.name;
  el.querySelector('.coins').textContent = `${p.coins} ◈`;
  el.querySelector('.coins').classList.toggle('warn', p.coins >= 7);
  el.querySelector('.player-level').textContent = levelText(p.idx);
  el.classList.toggle('dead', !p.alive);
  el.classList.toggle('active', !S.over && S.turn === p.idx && p.alive);
  el.classList.toggle('winner', !!S.over && S.winner === p.idx);
  el.classList.toggle('thinking', !!S.decision && S.decision.actor === p.idx);
  updateCards(el.querySelector('.player-cards'), p, !!S.over);
}

function renderOpponents() {
  const box = $('#opponent-row');
  const opps = S.players.filter((p) => p.idx !== S.viewer);
  if (box.children.length !== opps.length) {
    box.innerHTML = '';
    opps.forEach((p, i) => {
      const el = buildPlayer(p.idx);
      el.classList.add('deal');
      el.style.animationDelay = `${i * 70}ms`;
      box.appendChild(el);
    });
  }
  opps.forEach((p, i) => updatePlayer(box.children[i], p));
}

/* ───────────────────────────── 自己 */

function renderSelf() {
  const me = S.players[S.viewer];
  const coins = $('#self-coins');
  coins.textContent = `${me.coins} ◈`;
  coins.classList.toggle('warn', me.coins >= 7);
  $('#self-round').textContent = S.round ? `第 ${S.round} 回合` : '';
  const hint = $('#self-hint');
  if (!me.alive) hint.textContent = '你已出局，只能旁观';
  else if (S.decision && S.decision.kind === 'discard' && S.decision.actor === S.viewer)
    hint.textContent = '点击一张身份牌将其翻开';
  else if (S.decision && S.decision.kind === 'exchange' && S.decision.actor === S.viewer)
    hint.textContent = '选择要保留的身份牌';
  else if (me.coins >= 10) hint.textContent = '10 枚金币：必须发动政变';
  else if (me.coins >= 8) hint.textContent = '接近 10 枚会被强制政变';
  else hint.textContent = '';

  updateCards($('#me-cards'), me, true);
}

/* ───────────────────────────── 中央 */

function renderCenter() {
  $('#deck-count').textContent = S.deck_count;
  const banner = $('#turn-banner');
  const bystander = $('#bystander');
  let text = '等待开局';
  if (S.over) {
    text = S.winner === S.viewer ? '你笑到了最后' : '对局结束';
  } else {
    const actor = S.players[S.turn];
    text = actor.idx === S.viewer ? '轮到你' : `${actor.name} 的回合`;
  }
  banner.textContent = text;
  banner.classList.toggle('you', !S.over && S.turn === S.viewer);

  const me = S.players[S.viewer];
  bystander.classList.toggle('hidden', me.alive || S.over);
  bystander.textContent = me.alive ? '' : '你已出局 · 观战中';
}

/* ───────────────────────────── 日志 */

function P(idx) {
  const p = S.players[idx];
  return `<b class="p${idx % 6}">${p ? p.name : '?'}</b>`;
}

function targetText(target) {
  return target === null || target === undefined ? '' : ` → ${P(target)}`;
}

function logText(e) {
  switch (e.kind) {
    case 'turn':
      return `<div class="log-turn">第 ${e.round} 回合 · ${P(e.player)}</div>`;
    case 'declare': {
      const label = (ACTIONS[e.action.kind] || {}).label || e.action.kind;
      const claim = e.claim ? `宣称【<span class="log-role">${ROLE_ZH[e.claim]}</span>】· ` : '选择';
      return `${P(e.player)} ${claim}${label}${targetText(e.action.target)}`;
    }
    case 'pay':
      return `<span class="log-crit">${P(e.player)} 支付 ${e.amount} 金币</span>`;
    case 'gain': {
      const src = { income: '收入', foreign_aid: '外援', tax: '征税' }[e.source] || '';
      return `${P(e.player)} ${src} +${e.amount} 金币`;
    }
    case 'steal':
      return e.amount > 0
        ? `${P(e.player)} 从 ${P(e.target)} 处夺得 ${e.amount} 金币`
        : `${P(e.player)} 想偷 ${P(e.target)}，但对方身无分文`;
    case 'challenge':
      return `<span class="log-crit">${P(e.player)} 质疑 ${P(e.accused)} 的【${ROLE_ZH[e.role]}】</span>`;
    case 'proved':
      return `${P(e.player)} 亮出【<span class="log-role">${ROLE_ZH[e.role]}</span>】，质疑者自食其果`;
    case 'caught':
      return `<span class="log-crit">${P(e.player)} 拿不出【${ROLE_ZH[e.role]}】，被当场拆穿</span>`;
    case 'influence_lost':
      return `${P(e.player)} 翻开【<span class="log-role">${ROLE_ZH[e.role]}</span>】${e.eliminated ? ' · <span class="log-crit">出局</span>' : ''}`;
    case 'block':
      return `${P(e.player)} 宣称【<span class="log-role">${ROLE_ZH[e.role]}</span>】阻挡`;
    case 'block_holds':
      return `${P(e.player)} 的阻挡奏效，行动被化解`;
    case 'block_broken':
      return `${P(e.player)} 的阻挡被戳穿`;
    case 'action_failed':
      return `${P(e.player)} 的行动失败了`;
    case 'exchange':
      return `${P(e.player)} 与大使交换了手牌`;
    case 'game_over':
      return e.winner === null ? '对局结束' : `<span class="log-crit">${P(e.winner)} 成为最后的赢家</span>`;
    default:
      return '';
  }
}

function renderLog() {
  const box = $('#log');
  if (!S.log) return;
  const fresh = S.log.slice(ui.logShown);
  if (fresh.length === 0) return;
  fresh.forEach((e) => {
    const html = logText(e);
    if (!html) return;
    const div = document.createElement('div');
    div.className = 'log-line';
    div.innerHTML = html;
    box.appendChild(div);
  });
  ui.logShown = S.log.length;
  while (box.children.length > 160) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

/* ───────────────────────────── 身份速查 */

function renderRoles() {
  const box = $('#roles');
  if (box.dataset.ready !== '1') {
    box.innerHTML = Object.keys(ROLE_ZH)
      .map(
        (role) => `
        <div class="role-row" data-role="${role}">
          <span class="role-name">${ROLE_ZH[role]}</span>
          <span class="role-ability">${ROLE_ABILITY[role]}</span>
          <span class="role-count"></span>
        </div>`
      )
      .join('');
    box.dataset.ready = '1';
  }
  const revealed = {};
  S.players.forEach((p) => p.revealed.forEach((r) => (revealed[r] = (revealed[r] || 0) + 1)));
  const mine = {};
  const myHand = (S.players[S.viewer] || {}).hand || [];
  myHand.forEach((r) => (mine[r] = (mine[r] || 0) + 1));
  Object.keys(ROLE_ZH).forEach((role) => {
    const row = box.querySelector(`[data-role="${role}"] .role-count`);
    if (!row) return;
    const unseen = ROLE_COPIES[role] - (revealed[role] || 0);
    row.innerHTML = `${unseen}/${ROLE_COPIES[role]}<div class="dim">我 ${mine[role] || 0}</div>`;
  });
}

/* ───────────────────────────── 决策面板 */

function send(value) {
  if (!ws || ws.readyState !== WebSocket.OPEN || !S || !S.decision) return;
  ws.send(JSON.stringify({ type: 'respond', decision_id: S.decision.id, value }));
  ui.step = null;
  ui.keep = [];
}

function actionButtons(list, group) {
  return list
    .filter((a) => (ACTIONS[a.kind] || {}).group === group)
    .map((a) => {
      const info = ACTIONS[a.kind] || { label: a.kind, hint: '' };
      const claim = CLAIM_OF[a.kind];
      const tag = claim ? `【${ROLE_ZH[claim]}】` : '';
      return `<button class="btn" data-act="action" data-kind="${a.kind}">
        ${tag}${info.label}<small>${info.hint}</small></button>`;
    })
    .join('');
}

function renderDecision() {
  const box = $('#decision');
  const me = S.players[S.viewer];

  if (S.over) {
    box.classList.add('hidden');
    renderResult();
    return;
  }
  const d = S.decision;
  if (!d || !me.alive) {
    box.classList.add('hidden');
    renderResult();
    return;
  }
  if (d.actor !== S.viewer) {
    box.classList.add('hidden');
    return;
  }

  const opt = d.options || {};
  let html = '';

  if (d.kind === 'action') {
    const options = opt.options || [];
    if (ui.step && NEEDS_TARGET.has(ui.step)) {
      const info = ACTIONS[ui.step];
      const targets = options.filter((o) => o.kind === ui.step);
      html = `
        <div class="decision-title">${info.label} <span class="accent">选择目标</span></div>
        <div class="decision-sub">${info.hint}</div>
        <div class="target-row">
          ${targets
            .map(
              (o) => `<button class="btn" data-act="target" data-kind="${o.kind}" data-target="${o.target}">
                ${S.players[o.target].name}<small>${S.players[o.target].coins} ◈ · 影响力 ${S.players[o.target].influence}</small>
              </button>`
            )
            .join('')}
          <button class="btn btn-ghost" data-act="back">返回</button>
        </div>`;
    } else {
      const forced = opt.forced_coup;
      html = `
        <div class="decision-title">你的回合 <span class="accent">选择行动</span></div>
        <div class="decision-sub">${
          forced
            ? '你持有 10 枚以上金币，必须发动政变。'
            : '宣称身份不一定需要真牌 — 但被质疑就要付代价。'
        }</div>
        <div class="action-groups">
          ${forced ? '' : `<div><div class="group-label">一般行动</div><div class="group-buttons">${actionButtons(options, 'basic')}</div></div>`}
          ${forced ? '' : `<div><div class="group-label">角色行动</div><div class="group-buttons">${actionButtons(options, 'role')}</div></div>`}
          ${forced ? `<div class="group-buttons">${actionButtons(options, 'basic')}</div>` : ''}
        </div>`;
    }
  } else if (d.kind === 'challenge' || d.kind === 'challenge_block') {
    const who = S.players[opt.accused];
    const role = ROLE_ZH[opt.role] || opt.role;
    const what = d.kind === 'challenge'
      ? `${who.name} 宣称自己是【${role}】`
      : `${who.name} 宣称自己是【${role}】来阻挡`;
    html = `
      <div class="decision-title">是否 <span class="accent">质疑</span>？</div>
      <div class="decision-sub">${what}。质疑成功对方失去 1 点影响力；失败则你自己失去 1 点。</div>
      <div class="group-buttons">
        <button class="btn btn-danger" data-act="challenge" data-value="1">质疑<small>赌他在吹牛</small></button>
        <button class="btn" data-act="challenge" data-value="0">放过<small>不冒险</small></button>
      </div>`;
  } else if (d.kind === 'block') {
    const act = opt.action || {};
    const info = ACTIONS[act.kind] || { label: act.kind };
    const owner = S.players[opt.owner];
    const roles = opt.roles || [];
    html = `
      <div class="decision-title">${owner ? owner.name : '对手'} 的${info.label} <span class="accent">是否阻挡</span>？</div>
      <div class="decision-sub">你有 ${roles.map((r) => `【${ROLE_ZH[r]}】`).join(' 或 ')} 可以宣称；假阻挡有被质疑的风险。</div>
      <div class="group-buttons">
        ${roles
          .map(
            (r) => `<button class="btn" data-act="block" data-role="${r}">宣称【${ROLE_ZH[r]}】阻挡</button>`
          )
          .join('')}
        <button class="btn btn-ghost" data-act="block" data-role="">放弃阻挡</button>
      </div>`;
  } else if (d.kind === 'discard') {
    const cards = opt.cards || [];
    html = `
      <div class="decision-title">失去 1 点影响力 <span class="accent">选择翻开哪张牌</span></div>
      <div class="decision-sub">被翻开的身份牌不会再回来。</div>
      <div class="mini-cards">
        ${cards
          .map(
            (c, i) => `<div class="mini-card" data-act="discard" data-index="${i}">
              <div class="mc-zh">${ROLE_ZH[c] || c}</div>
              <div class="mc-ability">${ROLE_ABILITY[c] || ''}</div>
            </div>`
          )
          .join('')}
      </div>`;
  } else if (d.kind === 'exchange') {
    const cards = opt.cards || [];
    const keep = opt.keep || 1;
    html = `
      <div class="decision-title">大使交换 <span class="accent">保留 ${keep} 张</span></div>
      <div class="decision-sub">从 ${cards.length} 张中选出 ${keep} 张留在手里，其余洗回牌库。</div>
      <div class="mini-cards">
        ${cards
          .map(
            (c, i) => `<div class="mini-card ${ui.keep.includes(i) ? 'on' : ''}" data-act="keep" data-index="${i}">
              <div class="mc-zh">${ROLE_ZH[c] || c}</div>
              <div class="mc-ability">${ROLE_ABILITY[c] || ''}</div>
            </div>`
          )
          .join('')}
      </div>
      <div class="group-buttons">
        <button class="btn btn-gold" data-act="confirm-exchange" ${ui.keep.length === keep ? '' : 'disabled'}>
          确认保留<small>已选 ${ui.keep.length}/${keep}</small></button>
      </div>`;
  }

  box.innerHTML = html;
  box.classList.remove('hidden');
  markPickable();
}

function markPickable() {
  const d = S.decision;
  const pickable = d && d.actor === S.viewer && d.kind === 'discard';
  [...$('#me-cards').children].forEach((el, i) => {
    el.classList.toggle('pickable', !!pickable && i < S.players[S.viewer].hand_count);
  });
}

/* ───────────────────────────── 结算 */

function ensureResult() {
  let el = $('#result');
  if (!el) {
    el = document.createElement('div');
    el.id = 'result';
    el.className = 'result hidden';
    el.innerHTML = `
      <div class="result-card">
        <div class="result-kicker">COUP</div>
        <div class="result-name"></div>
        <div class="result-sub"></div>
        <button class="btn btn-gold" data-act="again">再来一局</button>
      </div>`;
    document.body.appendChild(el);
    el.addEventListener('click', (ev) => {
      if (ev.target.closest('[data-act="again"]')) newGame();
    });
  }
  return el;
}

function renderResult() {
  const el = ensureResult();
  if (!S.over) {
    el.classList.add('hidden');
    return;
  }
  const winner = S.winner === null ? null : S.players[S.winner];
  const mine = S.winner === S.viewer;
  el.querySelector('.result-name').textContent = mine ? '你赢了' : winner ? winner.name : '无人幸存';
  el.querySelector('.result-sub').textContent = mine
    ? '宫廷尽在掌中，其余人不过是你棋盘上的灰。'
    : winner
    ? `${winner.name} 保住了最后的宫廷影响力。`
    : '';
  el.classList.remove('hidden');
}

/* ───────────────────────────── 渲染总入口 */

function render() {
  if (!S) return;
  if (S.game_id !== ui.gameId) {
    ui.gameId = S.game_id;
    ui.logShown = 0;
    ui.decisionId = -1;
    ui.step = null;
    ui.keep = [];
    $('#log').innerHTML = '';
    $('#opponent-row').innerHTML = '';
    $('#result') && $('#result').classList.add('hidden');
  }
  if (S.decision && S.decision.id !== ui.decisionId) {
    ui.decisionId = S.decision.id;
    ui.step = null;
    ui.keep = [];
  }
  renderOpponents();
  renderSelf();
  renderCenter();
  renderLog();
  renderRoles();
  renderDecision();
}

/* ───────────────────────────── 交互 */

function toast(message) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove('show'), 2600);
}

document.addEventListener('click', (ev) => {
  const btn = ev.target.closest('[data-act]');
  if (!btn) return;
  const act = btn.dataset.act;
  if (act === 'action') {
    const kind = btn.dataset.kind;
    if (NEEDS_TARGET.has(kind)) {
      ui.step = kind;
      renderDecision();
    } else {
      send({ kind, target: null });
    }
  } else if (act === 'target') {
    send({ kind: btn.dataset.kind, target: Number(btn.dataset.target) });
  } else if (act === 'back') {
    ui.step = null;
    renderDecision();
  } else if (act === 'challenge') {
    send(btn.dataset.value === '1');
  } else if (act === 'block') {
    send(btn.dataset.role || null);
  } else if (act === 'discard') {
    send(Number(btn.dataset.index));
  } else if (act === 'keep') {
    const idx = Number(btn.dataset.index);
    const keep = S.decision.options.keep;
    if (ui.keep.includes(idx)) ui.keep = ui.keep.filter((i) => i !== idx);
    else {
      ui.keep.push(idx);
      if (ui.keep.length > keep) ui.keep.shift();
    }
    renderDecision();
  } else if (act === 'confirm-exchange') {
    if (ui.keep.length === (S.decision.options.keep || 1)) send([...ui.keep].sort((a, b) => a - b));
  }
});

$('#me-cards').addEventListener('click', (ev) => {
  if (!S || !S.decision || S.decision.kind !== 'discard' || S.decision.actor !== S.viewer) return;
  const card = ev.target.closest('.card');
  if (!card) return;
  const index = [...$('#me-cards').children].indexOf(card);
  if (index < S.players[S.viewer].hand_count) send(index);
});

$('#new-game').addEventListener('click', () => newGame());
$('#speed').addEventListener('change', () => {
  if (ws && ws.readyState === WebSocket.OPEN)
    ws.send(JSON.stringify({ type: 'speed', value: Number($('#speed').value) }));
});

function newGame() {
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    toast('尚未连接服务器');
    return;
  }
  $('#result') && $('#result').classList.add('hidden');
  ws.send(
    JSON.stringify({
      type: 'new_game',
      difficulty: $('#difficulty').value,
      opponents: Number($('#opponents').value),
      speed: Number($('#speed').value),
    })
  );
}

/* ───────────────────────────── 启动 */

async function boot() {
  try {
    meta = await (await fetch('/api/meta')).json();
  } catch (err) {
    toast('无法读取游戏元数据');
    return;
  }
  meta.roles.forEach((r) => {
    ROLE_ZH[r.id] = r.zh;
    ROLE_EN[r.id] = r.id.toUpperCase();
    ROLE_ABILITY[r.id] = r.ability;
    ROLE_COPIES[r.id] = r.copies;
  });
  const hand = $('#me-cards');
  if (hand.children.length === 0) {
    hand.appendChild(makeCard());
    hand.appendChild(makeCard());
  }
  ensureResult();
  connect();
}

function connect() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.addEventListener('open', () => newGame());
  ws.addEventListener('message', (ev) => {
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch (err) {
      return;
    }
    if (msg.type === 'state') {
      S = msg.state;
      render();
    } else if (msg.type === 'error') {
      toast(msg.message);
    }
  });
  ws.addEventListener('close', () => {
    toast('连接断开，正在重连…');
    setTimeout(connect, 1800);
  });
}

boot();
