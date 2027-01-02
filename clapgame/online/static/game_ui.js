// 客户端共用的牌桌、血条、出招牌和回合外操作。插件只提供数据。
const ClapUI = (() => {
  "use strict";
  const escape = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[c]);
  const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

  function question(row, q, viewer, answer) {
    row.hidden = !q;
    if (!q) {
      row.replaceChildren();
      delete row.dataset.question;
      return;
    }
    const mine = viewer === q.player_id;
    const key = JSON.stringify([q.id, q.player_id, mine]);
    if (row.dataset.question !== key) {
      row.dataset.question = key;
      row.classList.add("cg-question");
      const text = mine ? q.prompt || `是否发动「${q.skill_name}」？` : `等待${q.player_id}进行操作……`;
      row.innerHTML = `<span>${escape(text)}</span><time></time>`;
      if (mine) {
        row.firstChild.title = q.description || "";
        const form = document.createElement("form");
        if (q.targets?.length) {
          const select = document.createElement("select");
          select.name = "target";
          select.setAttribute("aria-label", "技能目标");
          select.required = !!q.requires_target;
          select.add(new Option("选择目标", ""));
          for (const target of q.targets) select.add(new Option(target.label || target.id, target.id));
          form.append(select);
        }
        form.insertAdjacentHTML("beforeend",
          '<div class="cg-question-actions"><button type="submit">确认发动</button><button type="button">放弃</button></div>');
        form.onsubmit = event => {
          event.preventDefault();
          answer({question_id:q.id, use:true, target:new FormData(form).get("target") || null});
        };
        form.querySelector('button[type="button"]').onclick = () => answer({question_id:q.id, use:false});
        row.append(form);
      }
    }
    row.querySelector("time").textContent = Math.max(0, Math.ceil(q.remaining || 0)) + " 秒";
  }

  // 同一份事件快照会重复轮询。只提示新离席的玩家，多人一起离开时一起显示。
  let lastLeave, leaveTimer;
  function departures(data) {
    const leaves = data.events.filter(event => event.kind === "player_left");
    const latest = leaves.at(-1)?.id;
    if (!latest || latest === lastLeave) return;
    const fresh = leaves.slice(leaves.findIndex(event => event.id === lastLeave) + 1);
    lastLeave = latest;
    const box = document.getElementById("cg-notice") || document.createElement("div");
    box.id = "cg-notice";
    box.setAttribute("role", "status");
    box.textContent = [...box.textContent.split("\n").filter(Boolean), ...fresh.map(ev => ev.text)].join("\n");
    document.body.append(box);
    clearTimeout(leaveTimer);
    leaveTimer = setTimeout(() => box.remove(), 4000);
  }

  function health(player) {
    const ratio = player.hp / player.max_hp;
    return `<span class="cg-health" role="meter" aria-label="${escape(player.id)} 的生命值"
      aria-valuemin="0" aria-valuemax="${player.max_hp}" aria-valuenow="${player.hp}" style="--hp:${ratio}">
      <span>${player.hp} / ${player.max_hp}</span></span>`;
  }

  function seat(player, index, mine, interactive) {
    const name = escape(player.id);
    const tag = interactive ? "button" : "div";
    return `<div class="cg-seat ${mine ? "cg-mine" : ""} ${player.alive ? "" : "fallen"}" data-id="${name}">
      <${tag} class="cg-hero" title="${name}" aria-label="${name}">
        ${portrait(index)}<span class="cg-number">${mine ? "我" : index+1}</span>
        ${player.buff ? `<span class="cg-role">${escape(player.buff.character)}</span>` : ""}
        <span class="cg-revive" title="复活次数">${player.revive_count ? "↻ " + player.revive_count : ""}</span>
        <span class="cg-name">${name}</span>${health(player)}
      </${tag}>
      ${interactive ? `<button class="cg-info" title="查看详情" aria-label="查看${name}详情">详</button>` : ""}
      <span class="order"></span><span class="cg-impact"></span></div>`;
  }

  function playedCard(action, skill, names = {}, player, after) {
    const cost = skill?.cost;
    const amounts = [];
    for (const [key, n] of Object.entries(cost?.fixed || {})) {
      amounts.push(`${names[key] || key}×${n}`);
    }
    const params = action.params || {};
    for (const [key, n] of Object.entries(params)) {
      const label = cost?.param_specs?.[key]?.label || names[key] || key;
      if (n === 0 && cost?.param_costs?.[key] && Object.keys(cost.param_costs).length > 1) continue;
      amounts.push(`${label.replace(/的使用量|（[^）]+）/g, "")}×${n}`);
    }
    if (skill?.skill_type === "购买基础资源" && player && after) {
      for (const [key, amount] of Object.entries(after.resources)) {
        const gain = amount - (player.resources[key] || 0);
        if (gain > 0) amounts.push(`${names[key] || key} +${gain}`);
      }
    }
    const targets = action.use_self_damage ? "自伤" : action.targets?.length ? "→ " + action.targets.join("、") : "";
    const type = skill?.skill_type;
    const tone = type === "伤害" ? "ruby" : type === "购买基础资源" ? "jade" : "blue";
    const title = [action.name, ...amounts, targets].filter(Boolean).join(" · ");
    return `<div class="cg-card ${tone}" tabindex="0" title="${escape(title)}" aria-label="${escape(title)}">
      <strong>${inkMark(action.skill_id)}${escape(action.name)}</strong>
      ${amounts.length ? `<div class="cg-cost">${amounts.map(t => `<span>${escape(t)}</span>`).join("")}</div>` : ""}
      ${targets ? `<div class="cg-target">${escape(targets)}</div>` : ""}
    </div>`;
  }

  // 外圈为玩家，内圈为亮牌。按实际矩形间距缩放，在窄屏上给最小可读字号留足空间。
  function arrange(board, slots, reveal) {
    const count = slots.length;
    const width = board.clientWidth, height = board.clientHeight;
    if (!width || !height) return;
    const halfWidth = Math.min(width / 2, height * 1.2, Math.max(720, count*18 + 120)) - 13;
    const halfHeight = height / 2 - 13;
    function layout(size) {
      const radiusX = halfWidth - size * (reveal ? 1.66 : .5);
      const radiusY = halfHeight - size * (reveal ? 1.69 : .59);
      const boxes = [];
      for (const [i, slot] of slots.entries()) {
        const angle = i * 2 * Math.PI / count;
        const x = -Math.sin(angle), y = Math.cos(angle);
        const edge = Math.max(Math.abs(x), Math.abs(y));
        const cx = x * radiusX, cy = y * radiusY;
        const sx = reveal ? cx + size * 1.16 * x / edge : cx;
        const sy = reveal ? cy + size * 1.1 * y / edge : cy;
        boxes.push({node:slot.hero, x:sx, y:sy, w:size, h:size*1.18});
        if (slot.card) boxes.push({node:slot.card, x:cx, y:cy, w:size*1.14, h:size*.84});
      }
      return boxes;
    }
    function fits(boxes) {
      return boxes.every((a, i) => boxes.every((b, j) => j >= i ||
        Math.abs(a.x - b.x) >= (a.w + b.w)/2 + 4 || Math.abs(a.y - b.y) >= (a.h + b.h)/2 + 4));
    }
    let size = Math.floor(Math.min(164, halfHeight * (reveal ? .47 : .67), halfWidth * (reveal ? .44 : .68), 200 - count*8));
    size = Math.max(64, size);
    while (size > 64 && !fits(layout(size))) size = Math.max(64, size - 2);
    board.style.setProperty("--unit", size + "px");
    for (const box of layout(size)) {
      box.node.style.left = `calc(50% + ${box.x}px)`;
      box.node.style.top = `calc(50% + ${box.y}px)`;
    }
  }

  function table(root, players, me, {round, onResize} = {}) {
    const initial = round?.before_players?.length ? round.before_players : players;
    const index = Math.max(0, initial.findIndex(p => p.id === me));
    const ordered = initial.slice(index).concat(initial.slice(0, index));
    const board = document.createElement("div");
    board.className = "cg-board";
    const n = ordered.length;
    board.style.minWidth = (round ? 245 + n*32 : 100 + n*32) + "px";
    board.style.minHeight = (round ? 285 + n*30 : 106 + n*35) + "px";
    root.replaceChildren(board);
    const result = round?.result;
    const final = [...players, ...(result?.departed || [])];
    const slots = ordered.map(player => {
      board.insertAdjacentHTML("beforeend", seat(player, initial.indexOf(player), player.id === me, !round));
      const hero = board.lastElementChild;
      const action = result && Object.hasOwn(result.actions, player.id) && result.actions[player.id];
      let card;
      if (action) {
        const skill = round.state.skills.find(s => s.skill_id === action.skill_id);
        const after = final.find(p => p.id === player.id);
        board.insertAdjacentHTML("beforeend", playedCard(action, skill, round.state.resource_names, player, after));
        card = board.lastElementChild;
      }
      return {hero, card};
    });
    let previousOverflow;
    function layout() {
      arrange(board, slots, !!round);
      // 牌桌比容器宽时，初次显示和宽度变化后将自己的席位对准中线。
      // 仅高度变化时保留玩家手动滚动到的位置。
      const overflow = board.offsetWidth - root.clientWidth;
      if (overflow !== previousOverflow) {
        root.scrollLeft = overflow / 2;
        previousOverflow = overflow;
      }
    }
    const resize = new ResizeObserver(() => {
      layout();
      onResize?.();
    });
    resize.observe(root);
    resize.observe(board);
    layout();
    if (round) animateRound(board, slots, result, final);
    return () => resize.disconnect();
  }

  function impact(hero, text, kind) {
    if (!hero) return;
    hero.dataset.effect = kind;
    hero.querySelector(".cg-impact").textContent = text;
  }

  function drawStrike(layer, from, to, kind) {
    const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
    const rect = layer.getBoundingClientRect();
    const x = a.left + a.width/2 - rect.left, y = a.top + a.height/2 - rect.top;
    const dx = b.left - a.left, dy = b.top - a.top;
    const length = Math.hypot(dx, dy);
    const inset = length ? Math.min(.4, .5 / Math.max(Math.abs(dx)/b.width, Math.abs(dy)/b.height)) : 0;
    const path = document.createElementNS(layer.namespaceURI, "path");
    path.setAttribute("d", length ?
      `M${x+dx*inset} ${y+dy*inset} Q${x+dx*.5-dy*.10} ${y+dy*.5+dx*.10} ${x+dx*(1-inset)} ${y+dy*(1-inset)}` :
      `M${x-a.width*.34} ${y-a.height*.3} C${x+a.width} ${y-a.height*.7} ${x+a.width} ${y+a.height*.5} ${x} ${y}`);
    path.setAttribute("pathLength", "1");
    path.setAttribute("class", kind);
    path.setAttribute("marker-end", `url(#cg-${kind})`);
    layer.append(path);
  }

  async function animateRound(board, slots, r, final) {
    const heroes = new Map(slots.map(({hero}) => [hero.dataset.id, hero]));
    const loss = id => Object.hasOwn(r.hp_loss, id) ? r.hp_loss[id] : 0;
    const before = p => r.hp_before_damage?.[p.id] ?? (p.hp + loss(p.id));
    const motion = !reduced();
    const layer = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    layer.classList.add("cg-strikes");
    layer.setAttribute("aria-hidden", "true");
    layer.innerHTML = '<defs>' + ["attack", "reflect", "skill"].map(kind =>
      `<marker id="cg-${kind}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto">
        <path class="${kind}" d="M0 0L10 5 0 10 3 5Z"/></marker>`).join("") + '</defs>';
    board.append(layer);
    function showHp(p, hp) {
      const bar = heroes.get(p.id)?.querySelector(".cg-health");
      if (!bar) return;
      bar.style.setProperty("--hp", hp / p.max_hp);
      bar.setAttribute("aria-valuenow", hp);
      bar.firstElementChild.textContent = `${hp} / ${p.max_hp}`;
    }
    async function wave(events, kind) {
      if (!events.length || !motion || !board.isConnected) return;
      const labels = new Map();
      for (const {source, target, text} of events) {
        const from = heroes.get(source), to = heroes.get(target);
        if (!to) continue;
        if (from) {
          from.classList.add("cg-cast");
          drawStrike(layer, from, to, kind);
        }
        if (text) labels.set(to, [labels.get(to), text].filter(Boolean).join(" · "));
      }
      await pause(420);
      for (const [to, label] of labels) impact(to, label, kind);
      await pause(640);
      layer.querySelectorAll(":scope > path").forEach(path => path.remove());
      for (const hero of heroes.values()) {
        hero.classList.remove("cg-cast");
        impact(hero, "", "");
      }
    }
    if (motion) {
      await pause(780);
      if (!board.isConnected) return;
      for (const p of final) showHp(p, before(p));
      const attacks = (r.attacks || []).flatMap((attack, index) => {
        const self = attack.damage_type === "self";
        const targets = self && !attack.targets.length ? [attack.source] : attack.targets;
        return targets.map(target => {
          const hit = r.attack_hits?.find(h => h.attack_index === index && h.target === target);
          const value = hit?.amount ?? attack.segments.join("+");
          return {source:attack.source, target, text:(self ? "自伤 " : "来袭 ") + value};
        });
      });
      await wave(attacks, "attack");
      await wave(r.ui_events || [], "skill");
      const reflections = r.packets.filter(p => ["reflected", "suicide_redirect"].includes(p.origin));
      await wave(reflections.map(p => ({...p, text:p.origin === "reflected" ? "反弹" : "自伤转移"})), "reflect");
      if (!board.isConnected) return;
    }
    layer.remove();
    const targets = new Set((r.attacks || []).flatMap(attack => attack.targets));
    for (const hit of r.attack_hits || []) targets.add(hit.target);
    for (const p of final) {
      const hero = heroes.get(p.id);
      const drop = loss(p.id);
      if (drop) {
        impact(hero, `−${drop} 生命`, "hit");
      } else if (targets.has(p.id)) impact(hero, "未受伤", "safe");
    }
    if (motion && Object.keys(r.hp_loss).length) {
      await pause(320);
      if (!board.isConnected) return;
      for (const p of final) {
        if (loss(p.id)) showHp(p, before(p) - loss(p.id));
      }
      await pause(820);
    }
    for (const p of final) {
      const hero = heroes.get(p.id);
      if (!hero) continue;
      hero.classList.toggle("fallen", !p.alive);
      showHp(p, p.hp);
      hero.querySelector(".cg-revive").textContent = p.revive_count ? "↻ " + p.revive_count : "";
      if (r.revives.some(v => v.player_id === p.id)) impact(hero, "复活", "safe");
      else if (!p.alive && loss(p.id)) impact(hero, `−${loss(p.id)} · 阵亡`, "dead");
      if (r.departed?.some(v => v.id === p.id)) impact(hero, "已退出", "dead");
    }
  }

  return {question, departures, health, playedCard, table};
})();
