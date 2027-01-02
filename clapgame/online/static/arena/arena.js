"use strict";

const $ = id => document.getElementById(id);
const e = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
const game = $("game");
const sheet = $("sheet");
let data, defaults = {}, viewKey, draft, category, lastError, alertTimer, removeTable;
let busy = false, version = 0, polling = false;
const own = () => data.state?.players.find(p => p.id === data.player_id);
const selected = () => data.state?.skills.find(s => s.skill_id === draft?.id);
const label = id => data.state?.resource_names?.[id] || id;
const supportsSelf = skill => skill.supports_self_damage || skill.skill_type === "伤害";
const seconds = n => Math.max(0, Math.ceil(n || 0));

function notify(text) {
  clearTimeout(alertTimer);
  const box = $("notice");
  (sheet.open ? sheet : document.body).append(box);
  box.textContent = text;
  box.hidden = !text;
  alertTimer = setTimeout(() => { box.hidden = true; }, 4500);
}

async function request(method, body) {
  const response = await fetch("/api/" + method, body ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  } : {});
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "请求失败");
  return result;
}

// POST 期间忽略先前发出的轮询，避免迟到的响应让已提交的牌重新可点。
async function send(method, body = {}) {
  if (busy) return;
  busy = true;
  version++;
  document.body.classList.add("busy");
  notify("");
  try {
    const result = await request(method, body);
    if (method === "action" && !result.error) castCard();
    lastError = null;
    if (method === "disconnect") defaults = data.server;
    sheet.close();
    applyState(result);
  } catch (err) {
    notify(err.message);
  } finally {
    document.body.classList.remove("busy");
    busy = false;
  }
}

async function poll() {
  if (busy || polling) return;
  const current = version;
  polling = true;
  try {
    const result = await request("state");
    if (current === version) applyState(result);
  } catch (err) {
    if (current === version) notify("无法刷新对局 · " + err.message);
  } finally {
    polling = false;
  }
}

function openSheet(title, html) {
  keepNotice();
  sheet.innerHTML = `<button class="close" aria-label="关闭">×</button>
    <h2 id="sheet-title" class="cg-center-text">${e(title)}</h2>${html}`;
  sheet.querySelector(".close").onclick = () => sheet.close();
  if (!sheet.open) sheet.showModal();
}
sheet.onclick = event => {
  if (event.target !== sheet) return;
  const r = sheet.getBoundingClientRect();
  if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom)
    sheet.close();
};
sheet.addEventListener("close", () => {
  if (sheet.contains($("notice"))) document.body.append($("notice"));
});
// 提示可临时显示在原生模态框中，替换模态框内容前移出提示。
function keepNotice() {
  const box = $("notice");
  if (box.parentElement !== document.body) {
    box.hidden = true;
    document.body.append(box);
  }
}
function buffInfo(buff) {
  if (!buff) return "";
  const info = buff.display || buff;
  return `<h3>${e(info.character)} · ${e(info.title)}</h3>${e(info.attributes_text)}
    ${(info.skills || []).map(s => `<p><b>${e(s.name)}</b>　${e(s.description)}</p>`).join("")}
    ${Object.entries(buff.state || {}).map(([k,v]) => e(k) + " " + e(v)).join("　")}`;
}
function resources(player, all = false) {
  const keys = new Set([...Object.keys(data.state.resource_names), ...Object.keys(player.resources)]);
  const items = [...keys].filter(key => all || player.resources[key]).map(key =>
    `<span class="item" title="${e(label(key))}">${inkMark(key)}<span>${e(label(key))}</span>
      <b>${e(player.resources[key] || 0)}</b></span>`);
  return items.join("") || '<small>暂无资源</small>';
}
function inspect(player) {
  openSheet(player.id + (player.id === data.player_id ? " · 我" : ""), `
    <p>${player.alive ? "存活" : "已阵亡"}　生命 ${player.hp} / ${player.max_hp}　复活次数 ${player.revive_count}</p>
    ${buffInfo(player.buff)}
    <h3>持有资源</h3><div class="inventory">${resources(player, player === own())}</div>`);
}

function showHistory() {
  const record = data.show_round_result_screen || data.phase === "playing" ? data.round_result : null;
  openSheet("对局战报", `${record ? `<h3>第 ${record.turn} 回合</h3>${roundDetails(record)}` : ""}
    <h3>对局动态</h3>${[...data.events].reverse().map(ev =>
      `<p><small>${e(ev.time)}</small>　${e(ev.text)}</p>`).join("") || "暂无记录"}
    ${data.plugins.map(p => `<h3>${e(p.name)}</h3><p>${e(p.description)}</p>`).join("")}`);
}
document.querySelector("nav").onclick = event => {
  const tool = event.target.closest("button")?.dataset.tool;
  if (tool === "history") showHistory();
  if (tool === "help") openSheet("牌桌玩法", `
    <h3>同时出招，最后存活者获胜</h3><p>每回合选一张招式牌，按需要设置用量和目标，点击「出招」。招式每回合均可选择，出招保密，所有存活玩家提交后同时揭晓。</p>
    <p>点头像查看资源和角色。选中攻击牌时，点头像选目标，点右上角的「详」查看资料。再次点击目标可取消。按 Esc 收回尚未打出的牌。</p>
    <h3>资源与攻防</h3><p>可以先买刀或充电，下回合再进攻。你的攻击也能抵消打向自己的攻击。每段剩余伤害扣 1 点生命。死亡后可尝试用「吃鱼」复活。</p>
    <p>点击招式名看消耗和效果。切换分类或使用「招式谱」查找全部技能。</p>
    <h3>本桌插件</h3>${data.plugins.map(p => `<p>${e(p.name)}　${e(p.description)}</p>`).join("") || "无"}`);
  if (tool === "leave") {
    openSheet("确定离席？", '<div class="buttons cg-center-row"><button class="primary" id="leave">确认退出</button></div>');
    $("leave").onclick = () => send("disconnect");
  }
};

function lobby() {
  if (!data.connected || data.phase === "closed") {
    game.innerHTML = `<form id="login" class="panel cg-center-text"><h1>水墨牌桌</h1>
      <p>联机对战</p>
      <div class="fields"><label>服务端<input required name="host" value="${e(defaults.host || "127.0.0.1")}"></label>
      <label>端口<input required name="port" type="number" min="1" max="65535" value="${e(defaults.port || 11451)}"></label></div>
      <label>玩家名<input name="name" maxlength="20" placeholder="留空自动分配" value="${e(defaults.name)}"></label>
      <button class="primary">连接服务端</button></form>`;
    $("login").onsubmit = event => {
      event.preventDefault();
      const fields = Object.fromEntries(new FormData(event.target));
      fields.port = Number(fields.port);
      defaults = fields;
      send("connect", fields);
    };
    return;
  }
  const ready = data.phase === "ready";
  const buff = data.state?.buff;
  if (data.phase === "time_zero" && buff?.active) return chooseBuff(buff);
  const title = data.phase === "time_zero" ? "即将开局" : ready && data.players.length >= 2 ? "准备开局" : "等待入席";
  game.innerHTML = `<section class="panel cg-center-text"><h1>${title}</h1>
    <p>已入席 ${data.players.length} / ${data.max_players}</p>
    <div class="seats cg-center-row">${data.players.map((id,i) =>
      `<div>${portrait(i)}<b>${e(id)}${id===data.player_id ? "（我）" : ""}</b>
      <small>${data.ready_players.includes(id) ? "已准备" : "已入席"}</small></div>`).join("")}</div>
    ${data.plugins.map(p => `<p>${e(p.name)} · ${e(p.description)}</p>`).join("")}
    ${ready && !data.ready_sent ? '<button class="primary" id="ready">准备</button>' : '<p>等待其他玩家…</p>'}</section>`;
  if ($("ready")) $("ready").onclick = () => send("ready");
}

function chooseBuff(buff) {
  const mine = buff.current_player === data.player_id;
  game.innerHTML = `<section class="panel wide cg-center-text"><h2>${mine ? "选择角色" : "等待 " + e(buff.current_player) + " 选择"}</h2>
    <p>${buff.order.map(id => e(id) + (buff.players[id]?.character ? " · " + e(buff.players[id].character) : "")).join(" → ")}</p>
    <div id="choices"></div><div id="buff-info"></div></section>`;
  if (!mine) return;
  setupList($("choices"), buff.options.map(buffChoice), id => {
    const choice = buff.options.find(b => b.buff_id === id);
    $("buff-info").innerHTML = buffInfo(choice) + '<button class="primary" id="choose">确认选择</button>';
    $("choose").onclick = () => send("buff_choose", {buff_id: id});
  });
}

function setupList(container, items, onPick) {
  container.innerHTML = '<input type="search" placeholder="输入名称或效果" aria-label="搜索"><div class="choices"></div>';
  const search = container.firstElementChild;
  const list = container.lastElementChild;
  const filters = createChoiceFilters(items, {}, update);
  container.insertBefore(filters.bar, list);
  function update() {
    const query = search.value.trim().toLowerCase();
    const matching = items.filter(item => filters.matches(item) &&
      [item.name, item.description, item.title, item.searchText].join(" ").toLowerCase().includes(query));
    list.innerHTML = matching.map(item =>
      `<button data-choice="${e(item.id)}" title="${e(item.description)}">${e(item.name)}<small>${e(item.title || item.group)}</small></button>`
    ).join("") || "<p>没有匹配项</p>";
  }
  search.oninput = update;
  list.onclick = event => {
    const button = event.target.closest("button");
    if (!button) return;
    list.querySelector(".active")?.classList.remove("active");
    button.classList.add("active");
    onPick(button.dataset.choice);
  };
  container.onkeydown = event => {
    const buttons = [...list.querySelectorAll("button")];
    if (event.key === "Enter" && event.target === search) buttons[0]?.click();
    if (!["ArrowUp","ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const idx = buttons.indexOf(document.activeElement);
    buttons[(idx + (event.key === "ArrowUp" ? -1 : 1) + buttons.length) % buttons.length]?.focus();
  };
  update();
}

// 出招区只根据服务器下发的元数据构建选项。校验与结算均交给引擎。
function available() {
  const player = own();
  return data.state.skills.filter(s => s.action_usable !== false &&
    (player.alive || s.usable_when_dead) &&
    (!s.skill_id.startsWith("buff:") || (player.buff && s.skill_id.startsWith("buff:" + player.buff.buff_id + ":"))));
}
const quick = ["buy_knife", "buy_fish", "buy_water", "buy_blade", "charge", "kill", "defend"];
const types = new Map([["购买基础资源","资源"], ["伤害","伤害"], ["其他","其他"]]);
const groupName = skill => types.get(skill.skill_type) || skill.skill_type;
function card(skill, index, total) {
  const type = groupName(skill);
  const size = skill.name.length > 3 ? "long" : "";
  const color = type === "伤害" ? "ruby" : type === "资源" ? "jade" : "blue";
  const offset = total > 8 ? 0 : (index - (total - 1) / 2);
  return `<button class="card ${color} ${size}" data-skill="${e(skill.skill_id)}" title="${e(skill.description)}"
    aria-label="${e(skill.name)}" aria-pressed="${draft?.id === skill.skill_id}"
    style="--rot:${offset * 1.65}deg;--lift:${offset * offset * 1.05}px">
    <i>${e(type[0])}</i><strong>${e(skill.name)}</strong>${inkMark(skill.skill_id)}
    <span class="flourish">◇</span></button>`;
}
function drawHand() {
  const skills = available();
  const common = quick.map(id => skills.find(s => s.skill_id === id)).filter(Boolean);
  const groups = new Map();
  if (common.length) groups.set("常用", common);
  for (const skill of skills) {
    const name = groupName(skill);
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(skill);
  }
  if (!groups.has(category)) category = groups.keys().next().value;
  const hand = groups.get(category) || [];
  $("filters").innerHTML = [...groups.keys()].map(name =>
    `<button data-group="${e(name)}" aria-pressed="${category === name}">${e(name)}</button>`).join("") +
    '<button id="search"><svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="7"/><path d="M15 15l6 6"/></svg>招式谱</button>';
  $("cards").innerHTML = hand.map((skill,i) => card(skill, i, hand.length)).join("") || "本回合无可用招式";
  $("cards").style.setProperty("--count", Math.min(8, hand.length));
  $("cards").scrollLeft = 0;
}

function play() {
  const player = own();
  if (!player) { game.textContent = "等待玩家资料…"; return; }
  game.innerHTML = `<div class="table">
    <section id="opponents" aria-label="玩家席位"></section>
    <div id="controls"><section id="move" class="cg-center-block cg-center-text" aria-label="本回合招式"></section>
      <div id="question" aria-live="polite" hidden></div></div>
    <svg id="aim" aria-hidden="true"></svg>
    <footer>
      <section class="hand"><div id="filters" class="cg-center-row"></div>
        <div id="cards" class="cg-center-row" aria-label="招式牌"></div></section>
      <section class="stock"><button id="stock" title="查看全部资源">我的资源 <span>＋</span></button>
        <div>${resources(player)}</div></section>
    </footer></div>`;
  removeTable = ClapUI.table($("opponents"), data.state.players, data.player_id, {onResize:drawAim});
  drawHand();
  renderMove();
  $("opponents").onscroll = drawAim;
}

function castCard() {
  const source = document.querySelector('.card[aria-pressed="true"]');
  if (!source || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const r = source.getBoundingClientRect();
  const fly = source.cloneNode(true);
  fly.tabIndex = -1;
  fly.setAttribute("aria-hidden", "true");
  Object.assign(fly.style, {position:"fixed", zIndex:10, pointerEvents:"none",
    top:r.top + "px", left:r.left + "px", width:source.offsetWidth + "px", height:source.offsetHeight + "px"});
  document.body.append(fly);
  const dx = (innerWidth - r.width) / 2 - r.left;
  const dy = innerHeight * 0.38 - r.top;
  const flight = fly.animate([
    {transform:"none"},
    {transform:`translate(${dx}px,${dy}px) scale(1.1)`, opacity:1, offset:0.65},
    {transform:`translate(${dx}px,${dy - 30}px) scale(0.75)`, opacity:0}
  ], {duration:430, easing:"ease-out"});
  flight.onfinish = () => fly.remove();
}

// 按当前可见席位的位置画指向线，多人局滚动后重新定位。
function drawAim() {
  const overlay = $("aim");
  if (!overlay) return;
  overlay.replaceChildren();
  if (!$("action") || matchMedia("(max-width:660px)").matches) return;
  const me = game.querySelector(".cg-mine").getBoundingClientRect();
  const start = me.left + me.width / 2;
  for (const target of game.querySelectorAll("#opponents .picked:not(.cg-mine)")) {
    const bounds = target.getBoundingClientRect();
    const x = bounds.left + bounds.width / 2;
    const y = bounds.bottom + 8;
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", `M${start} ${me.top} Q${start} ${y+36} ${x} ${y} m-6 9 l6 -9 6 9`);
    overlay.append(path);
  }
}
window.addEventListener("resize", drawAim);
window.addEventListener("scroll", drawAim);

function choose(id) {
  if (data.action_submitted || busy) return;
  draft = id ? {id, params: Object.create(null), targets: [], self: false} : null;
  if (id) {
    const skill = selected();
    if (category !== groupName(skill) && !(category === "常用" && quick.includes(id))) {
      category = groupName(skill);
      drawHand();
    }
  }
  for (const button of game.querySelectorAll(".card")) {
    button.setAttribute("aria-pressed", button.dataset.skill === id);
    if (button.dataset.skill === id) button.scrollIntoView({block:"nearest",inline:"nearest"});
  }
  renderMove();
}

function renderMove() {
  const skill = selected();
  const move = $("move");
  game.classList.toggle("submitted", data.action_submitted);
  if (data.action_submitted || !skill) {
    const waiting = data.action_confirmed ? "已出招，等待揭晓" : "正在出招…";
    const prompt = own().alive ? "请选择招式" : "已阵亡 · 观战中";
    move.innerHTML = `<div class="call cg-center-block" role="status"><h2 class="cg-center-row">${data.action_submitted ? waiting : prompt}</h2>
      <p>${data.action_submitted ? e(skill?.name || "") + "　所有人出招后同时结算" : own().alive ? "点击下方招式牌" : "有烤鱼时可尝试吃鱼复活"}</p></div>`;
    for (const button of game.querySelectorAll(".hand button")) button.disabled = !!data.action_submitted;
    syncTargets();
    return;
  }
  const fixed = Object.entries(skill.cost.fixed).map(([k,n]) => label(k) + " × " + n).join("、");
  move.innerHTML = `<form id="action" autocomplete="off">
    <div class="summary cg-center-row"><button type="button" id="detail" title="查看招式详情">${e(skill.name)} ⓘ</button>
      <span id="hint"></span>
      ${fixed ? `<span>消耗 ${e(fixed)}</span>` : ""}
      ${supportsSelf(skill) ? `<label title="${e(SELF_DAMAGE_HINT)}"><input type="checkbox" id="self" ${draft.self ? "checked":""}> 使用自伤</label>` : ""}
    </div>
    <div id="params" class="cg-center-row"></div>
    <div class="buttons cg-center-row"><button class="plain" id="cancel" type="button">取消</button>
      <button id="submit" class="primary">出招</button></div></form>`;
  $("detail").onclick = () => openSheet(skill.name,
    `<p>${e(skill.description)}</p><p>固定消耗　${e(fixed || "无")}</p>
    ${supportsSelf(skill) ? "<p>自伤　" + e(SELF_DAMAGE_HINT) + "</p>" : ""}`);
  if ($("self")) $("self").onchange = event => {
    draft.self = event.target.checked;
    syncTargets();
  };
  $("cancel").onclick = () => choose(null);
  appendSkillParamInputs($("params"), skill, draft.params);
  for (const input of $("params").querySelectorAll("input")) {
    input.classList.add("cg-center-text");
    const key = input.dataset.param;
    const row = input.parentNode;
    const resource = skill.cost.param_costs[key];
    const name = skill.cost.param_specs[key].label;
    const owned = resource ? own().resources[resource] || 0 : null;
    input.setAttribute("aria-label", name);
    row.title = name + (resource ? " · 持有 " + owned : "");
    row.firstChild.textContent = name.replace(/的使用量|（[^）]+）/g, "") + (resource ? " ×" + owned : "");
    for (const delta of [-1,1]) {
      const step = document.createElement("button");
      step.type = "button";
      step.textContent = delta > 0 ? "+" : "−";
      step.setAttribute("aria-label", (delta > 0 ? "增加" : "减少") + name);
      step.onclick = () => {
        if (delta === 1) input.stepUp(); else input.stepDown();
        input.dispatchEvent(new Event("input", {bubbles:true}));
      };
      input.insertAdjacentElement(delta > 0 ? "afterend" : "beforebegin", step);
    }
  }
  $("action").onsubmit = event => {
    event.preventDefault();
    if (busy || data.action_submitted) return;
    const rule = skill.target_rule;
    if (draft.targets.length < rule.min_targets && !(rule.default_all_others && !draft.targets.length))
      return notify("请在玩家牌上选足 " + rule.min_targets + " 个目标");
    send("action", {skill_id: draft.id, targets: draft.targets, params: draft.params, use_self_damage: draft.self});
  };
  syncTargets();
}

function syncTargets() {
  const skill = selected();
  const rule = skill?.target_rule;
  const targets = draft?.targets || [];
  const aiming = !!rule && rule.max_targets !== 0 && !data.action_submitted;
  for (const seat of game.querySelectorAll(".cg-seat")) {
    const isMe = seat.classList.contains("cg-mine");
    const canPick = aiming && !seat.classList.contains("fallen") && (isMe ? rule.allow_self : rule.allow_others);
    const index = targets.indexOf(seat.dataset.id);
    seat.classList.toggle("pickable", !!canPick);
    seat.classList.toggle("picked", canPick && index !== -1);
    seat.querySelector(".order").textContent = index < 0 ? "" : index + 1;
    const button = seat.querySelector(".cg-hero");
    button.title = (canPick ? "选取目标 · " : "查看详情 · ") + seat.dataset.id;
    if (canPick) button.setAttribute("aria-pressed", index !== -1); else button.removeAttribute("aria-pressed");
  }
  if (!$("hint")) return drawAim();
  let text = skill.description;
  if (aiming) {
    text = targets.length ? "目标　" + targets.join(" → ") :
      rule.default_all_others ? "点选目标，留空攻击所有对手" :
      rule.min_targets ? "点选玩家牌，至少选择 " + rule.min_targets + " 人" : "可点选玩家牌指定目标";
  }
  $("hint").textContent = (draft.self ? "自伤 · " : "") + text;
  $("hint").title = text;
  drawAim();
}

game.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button || !game.contains(button) || !$("move")) return;
  const seat = button.closest(".cg-seat");
  if (seat) {
    const id = seat.dataset.id;
    if (!seat.classList.contains("pickable") || button.classList.contains("cg-info"))
      return inspect(data.state.players.find(p => p.id === id));
    const max = selected().target_rule.max_targets;
    const targets = draft.targets;
    const index = targets.indexOf(id);
    if (index !== -1) targets.splice(index, 1);
    else if (max === 1) draft.targets = [id];
    else if (max != null && targets.length >= max) return notify("最多选择 " + max + " 人");
    else targets.push(id);
    syncTargets();
  } else if (button.id === "stock") inspect(own());
  else if (button.dataset.group) {
    if (!data.action_submitted) choose(null);
    category = button.dataset.group;
    drawHand();
  } else if (button.dataset.skill) {
    choose(button.dataset.skill === draft?.id ? null : button.dataset.skill);
  } else if (button.id === "search") {
    openSheet("招式谱", '<div id="choices"></div>');
    setupList($("choices"), available().map(skillChoice), id => {
      sheet.close();
      choose(id);
    });
    $("choices").querySelector("input").focus();
  }
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !$("sheet").open && !data.buff_question && $("action")) choose(null);
});

function roundDetails(record) {
  const r = record.result;
  const skills = record.state?.skills || data.state?.skills || [];
  const rows = Object.entries(r.actions).map(([id, action], index) => {
    const skill = skills.find(s => s.skill_id === action.skill_id);
    const targets = action.targets?.length ? " → " + action.targets.join("、") : "";
    return `<div class="reveal" style="--delay:${Math.min(index,8)*80}ms">
      ${inkMark(action.skill_id)}<span>${e(id)}</span><strong>${e(action.name)}</strong>
      <span>${action.use_self_damage ? "自伤" : ""}${e(targets)}${e(skillParamsText(skill, action.params))}</span></div>`;
  }).join("");
  const damage = Object.keys(r.hp_loss).filter(id => r.hp_loss[id] || r.final_damage[id]).map(id =>
    `<p class="damage">${e(id)}　生命 −${r.hp_loss[id]}　最终伤害 ${r.final_damage[id]}　各段 [${e(r.final_segments[id]?.join("、"))}]</p>`).join("");
  return rows +
    (damage || "<p>本回合无人受伤</p>") +
    r.revives.map(v => `<p>${e(v.player_id)} 复活 · 生命 ${v.hp_after}</p>`).join("") +
    (r.deaths.length ? `<p class="damage">阵亡　${e(r.deaths.join("、"))}</p>` : "") +
    `<details><summary>完整结算日志</summary><pre>${e(r.logs.join("\n"))}</pre></details>`;
}
function roundResult() {
  const record = data.round_result;
  game.innerHTML = `<section class="battle">
    <div id="showdown" aria-label="本回合出招与受击"></div>
    <div class="buttons cg-center-row"><small><span id="remaining"></span> 秒后自动继续</small>
      <button class="primary" id="next">继续</button></div></section>`;
  removeTable = ClapUI.table($("showdown"), record.state.players, data.player_id, {round:record});
  $("next").onclick = () => send("round_continue");
}
function matchResult() {
  const {winner, final_state, rounds} = data.last_match;
  const title = !winner ? "平局" : winner === data.player_id ? "胜利" : "惜败";
  game.innerHTML = `<section class="panel wide result cg-center-text"><h1>${title}</h1>
    <p>${winner ? "胜者 · " + e(winner) : "本局无人生还"}</p><div class="scroll">
    ${final_state.players.map(p => `<p><b>${e(p.id)}</b>　生命 ${p.hp} / ${p.max_hp}　复活次数 ${p.revive_count}
     　${p.resource_items.map(item => e(item.name) + " × " + item.amount).join("、")}</p>`).join("")}
    ${rounds.map(record => `<details><summary>第 ${record.turn} 回合</summary>${roundDetails(record)}</details>`).join("")}
    </div><button class="primary cg-center-block" id="rematch">继续</button></section>`;
  $("rematch").onclick = () => send("continue");
}

function applyState(next) {
  data = next;
  const state = data.state;
  const screen = data.show_round_result_screen ? "round" : data.show_result_screen ? "match" :
    data.connected && data.phase === "playing" ? "play" : "lobby";
  // 只在阶段或席位变化时更新界面，保留选牌、输入焦点、目标顺序和战报滚动位置。
  const key = screen === "round" ? JSON.stringify([screen, data.round_result.match_number, data.round_result.turn]) :
    JSON.stringify([screen, data.connected, data.phase, data.match_number, data.player_id,
      screen === "lobby" ? data.players : null, data.ready_sent, screen === "lobby" ? data.ready_players : null,
      state?.turn, state?.buff?.index,
      data.action_submitted, data.action_confirmed, data.round_result?.turn]);
  if (key !== viewKey) {
    removeTable?.();
    removeTable = null;
    keepNotice();
    sheet.close();
    document.querySelector('[data-tool="leave"]').hidden = !data.connected;
    const phase = $("phase");
    phase.textContent = screen === "play" ? `第 ${data.match_number} 局　·　第 ${state.turn} 回合` :
      screen === "round" ? `第 ${data.round_result.turn} 回合 · 结算` : screen === "match" ? "本局战绩" : "联机对战";
    game.classList.remove("submitted");
    if (screen !== "play") {
      draft = null;
      category = null;
    }
    if (screen === "round") roundResult();
    else if (screen === "match") matchResult();
    else if (screen === "play") play();
    else lobby();
    viewKey = key;
  }
  if (screen === "round") {
    const remaining = seconds(data.round_result_remaining);
    $("remaining").textContent = remaining;
    if (!remaining && !busy) send("round_continue");
  }
  if ($("question")) {
    const q = data.buff_question;
    if (q && sheet.open && q.player_id === data.player_id) sheet.close();
    $("move").hidden = !!q;
    ClapUI.question($("question"), q, data.player_id, answer => send("buff_answer", answer));
  }
  ClapUI.departures(data);
  if (data.error && data.error !== lastError) notify(data.error);
  lastError = data.error;
}

async function start() {
  paintLake($("lake"));
  try { defaults = await request("defaults"); } catch (err) { notify(err.message); }
  await poll();
  setInterval(poll, 420);
}
start();
