const SELF_DAMAGE_HINT = "勾选后由你承受这次攻击。若所选目标中有人使用“反转”，则由其中排在最前的一人替你承受。";

// 两个前端都只对当前玩家可选的技能或角色进行筛选。
function skillChoice(skill) {
  return {
    id: skill.skill_id, name: skill.name, group: skill.skill_type || "其他",
    description: skill.description
  };
}

// 单机和联机从同一份技能声明生成输入项与出招摘要。
function appendSkillParamInputs(container, skill, params) {
  var specs = skill.cost.param_specs;
  Object.keys(specs).forEach(function (key) {
    var spec = specs[key];
    if (params[key] == null) { params[key] = spec.minimum; }
    var label = document.createElement("label");
    label.className = "inline";
    label.textContent = spec.label;
    var input = document.createElement("input");
    input.className = "param-input";
    input.dataset.param = key;
    input.type = "number";
    input.required = true;
    input.min = String(spec.minimum);
    if (spec.maximum != null) { input.max = String(spec.maximum); }
    input.value = String(params[key]);
    input.addEventListener("input", function () {
      params[key] = input.value === "" ? "" : input.valueAsNumber;
    });
    label.appendChild(input);
    container.appendChild(label);
  });
}

function skillParamsText(skill, params) {
  var specs = skill ? skill.cost.param_specs : {};
  var pieces = [];
  Object.keys(params || {}).forEach(function (key) {
    if (params[key] && specs[key]) { pieces.push(specs[key].label + " " + params[key]); }
  });
  return pieces.length ? " · " + pieces.join("、") : "";
}

function buffChoice(buff) {
  var skills = buff.skills || [];
  var effects = skills.map(function (skill) { return skill.text; });
  return {
    id: buff.buff_id, name: buff.character, title: buff.title,
    group: buff.pack === "base" ? "基础角色" : buff.pack || "其他",
    faction: (buff.attributes || {})["阵营"],
    tags: skills.map(function (skill) { return skill.tag; }).filter(Boolean),
    searchText: buff.full_text,
    description: [buff.attributes_text].concat(effects).filter(Boolean).join("\n")
  };
}

function createChoiceFilters(items, active, onChange) {
  var bar = document.createElement("div");
  bar.className = "choice-filters";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "筛选");
  var controls = [];

  function hasValue(field, value) {
    return Array.isArray(field) ? field.includes(value) : field === value;
  }

  function addFilter(key, label) {
    var values = new Set(items.flatMap(function (item) { return item[key]; }).filter(Boolean));
    if (!values.has(active[key])) { active[key] = ""; }
    if (!values.size) { return; }
    if (values.size === 1) {
      var only = values.values().next().value;
      if (items.every(function (item) { return hasValue(item[key], only); })) { return; }
    }
    var select = document.createElement("select");
    select.setAttribute("aria-label", "按" + label + "筛选");
    select.add(new Option("全部" + label, ""));
    values.forEach(function (value) { select.add(new Option(value, value)); });
    select.value = active[key];
    select.addEventListener("change", function () {
      active[key] = select.value;
      update();
      onChange();
    });
    controls.push({ key: key, select: select });
    bar.appendChild(select);
  }

  if (items.length && items[0].tags) {
    addFilter("group", "包");
    addFilter("faction", "阵营");
    addFilter("tags", "标签");
  } else {
    addFilter("group", "类型");
  }
  var clear = document.createElement("button");
  clear.type = "button";
  clear.textContent = "重置";
  clear.setAttribute("aria-label", "重置筛选");
  clear.addEventListener("click", function () {
    reset();
    onChange();
  });
  bar.appendChild(clear);
  bar.hidden = !controls.length;

  function update() {
    controls.forEach(function (control) {
      control.select.classList.toggle("filtered", !!active[control.key]);
    });
    clear.disabled = !controls.some(function (control) { return active[control.key]; });
  }

  function reset() {
    controls.forEach(function (control) {
      active[control.key] = "";
      control.select.value = "";
    });
    update();
  }

  function matches(item) {
    return controls.every(function (control) {
      var value = active[control.key];
      return !value || hasValue(item[control.key], value);
    });
  }

  update();
  return { bar: bar, matches: matches, reset: reset };
}
