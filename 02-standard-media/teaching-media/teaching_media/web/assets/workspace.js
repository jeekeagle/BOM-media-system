const find = (id) => document.getElementById(id);
const stages = {
  prepare: "准备",
  practice: "实践",
  test: "测试",
  close: "结束",
};
const mediaTypes = {
  brief: "任务简报",
  theory_card: "理论与证据卡",
  decision_sheet: "决策工作表",
  test_prompt: "测试任务",
  debrief_template: "复盘模板",
};
const generationSources = { template: "模板生成", model: "模型生成", teacher: "教师修订" };
const testModes = { formative: "形成性测试", independent: "独立测评" };
const feedbackTimes = { after_test_closed: "本场测试结束后", after_submission: "学生提交后" };
const displayModes = { inline: "节点内嵌", on_demand: "学生按需打开" };
const workspaceKey = "teaching-media.workspace";
const newId = () => crypto.randomUUID();

function make(tag, { text, ...props } = {}, ...children) {
  const element = Object.assign(document.createElement(tag), props);
  if (text !== undefined) element.textContent = text;
  element.append(...children);
  return element;
}

function field(text, control) {
  return make("label", {}, text, control);
}

function select(options, value, change) {
  const control = make("select", { onchange: change });
  fillSelect(control, options, value);
  return control;
}

function fillSelect(control, options, value) {
  control.replaceChildren(...Object.entries(options).map(
    ([key, text]) => make("option", { value: key, text }),
  ));
  if (value !== undefined) control.value = value;
}

function button(text, action, className = "text-button") {
  return make("button", { text, type: "button", onclick: action, className });
}

function input(value, maxLength, oninput, rows = 0) {
  const control = make(rows ? "textarea" : "input", { value, required: true, maxLength, oninput });
  if (rows) control.rows = rows;
  return control;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const detail = data.detail;
    const message = Array.isArray(detail)
      ? detail.map(({ loc, msg }) => `${loc.slice(1).join(" / ")}：${msg}`).join("；")
      : detail;
    throw new Error(message || `请求失败（${response.status}）`);
  }
  return data;
}

function message(element, text, error = false) {
  element.textContent = text;
  element.hidden = !text;
  element.toggleAttribute("data-error", error);
}

let busy = false;
async function run(control, task, output = find("notice")) {
  if (busy) return;
  busy = true;
  control?.setAttribute("aria-busy", "true");
  message(output, "");
  try {
    await task();
  } catch (error) {
    message(output, error.message, true);
  } finally {
    busy = false;
    control?.removeAttribute("aria-busy");
  }
}

let lesson;
let draft;
let release;
let activeMedia;
let activeStep = "design";
let dirty = false;
const placements = new Map();
const runs = new Map();

function showStep(step, focus = false) {
  activeStep = step;
  for (const link of document.querySelectorAll("nav [data-step]")) {
    const active = step === link.dataset.step;
    find(link.dataset.step).hidden = !active;
    if (active) link.setAttribute("aria-current", "step");
    else link.removeAttribute("aria-current");
  }
  if (focus) find(`${step}-title`).focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

for (const link of document.querySelectorAll("nav [data-step]")) {
  link.addEventListener("click", () => {
    if (!busy) {
      message(find("notice"), "");
      showStep(link.dataset.step, true);
      saveWorkspace();
    }
  });
}

function newNode(stage = "prepare", title = "", design = "") {
  return { id: newId(), stage, title, design, goal_ids: [], source_ids: [] };
}

function exampleLesson() {
  const goals = [
    { id: "group-evidence", description: "能引用分组证据解释套餐价格与服务权益的取舍。" },
    { id: "controlled-test", description: "能设计只改变一个条件的方案比较，并说明需要固定的条件。" },
  ];
  const sources = [
    { id: "market-brief", title: "客户访谈与成本约束", excerpt: "模拟访谈发现，预算敏感组优先考虑价格，保障偏好组更看重响应时间。任何方案都需要覆盖服务成本。访谈只用于提出假设。" },
    { id: "comparison", title: "分组模拟反馈", excerpt: "教学预置数据：预算敏感组 12 人中有 8 人选择基础套餐，保障偏好组 10 人中有 7 人选择保障套餐。两款套餐的价格和响应时间均不同。" },
    { id: "transfer", title: "迁移测试资料", excerpt: "另一项订阅服务收到两组合意向反馈，每组各 15 人。入门用户 9 人选方案甲，企业用户 10 人选方案乙。方案同时调整了订阅费和服务时段。" },
  ];
  const nodes = [
    newNode("prepare", "进入新品定价任务", "你是新品负责人。选择一个目标人群和初始套餐，说明你的定价判断与预期反应。"),
    newNode("practice", "从反馈设计复测", "先解释两个目标人群选择的差异，再设计一轮复测。记录要调整的条件、固定项和预计看到的结果。"),
    newNode("test", "形成性练习：核对证据", "根据分组反馈说明一个你想修订的套餐决定，并标明使用的数据。"),
    newNode("test", "独立迁移：订阅服务定价", "阅读新的订阅服务资料，选择优先比较的条件，提交分组证据及你的验证计划。"),
    newNode("close", "复盘本次实验", "回看第一次判断、模拟反馈和修订方案，说明哪条证据改变了你的判断，以及什么还需要验证。"),
  ];
  for (const [index, source] of [sources[0], sources[1], sources[1], sources[2], sources[1]].entries()) {
    nodes[index].goal_ids = goals.map(({ id }) => id);
    nodes[index].source_ids = [source.id];
  }
  Object.assign(nodes[2], { test_mode: "formative", allow_hints: true });
  Object.assign(nodes[3], { test_mode: "independent", feedback_release: "after_test_closed" });
  return { title: "新品套餐定价与复测", goals, sources, nodes };
}

function reset(useExample) {
  if (busy) return;
  if ((dirty || draft) && !window.confirm("替换当前工作台内容？已保存的草稿和发布版本仍可通过 API 访问。")) return;
  const next = useExample ? exampleLesson() : {
    title: "",
    goals: [{ id: newId(), description: "" }],
    sources: [],
    nodes: [newNode()],
  };
  if (!useExample) next.nodes[0].goal_ids = [next.goals[0].id];
  draft = release = activeMedia = null;
  placements.clear();
  runs.clear();
  message(find("notice"), "");
  loadDesign(next);
  showStep("design");
  updateNavigation();
  saveWorkspace();
}

function loadDesign(next) {
  lesson = next;
  dirty = false;
  find("lesson-title").value = lesson.title;
  renderDesign(undefined, next.sources[0]?.id);
}

function saveWorkspace() {
  try {
    if (!draft) {
      sessionStorage.removeItem(workspaceKey);
      return;
    }
    sessionStorage.setItem(workspaceKey, JSON.stringify({
      draftId: draft.id,
      releaseId: release?.id,
      step: activeStep,
      mediaId: activeMedia,
      placements: Object.fromEntries(placements),
      publishedNode: find("published-node").value,
      testNode: find("test-node").value,
      attempts: Object.fromEntries(
        [...runs].filter(([, run]) => run.attempt).map(([id, run]) => [id, run.attempt.id]),
      ),
    }));
  } catch {
    // The workspace remains usable when browser storage is disabled.
  }
}

async function restoreWorkspace() {
  let saved;
  try {
    saved = JSON.parse(sessionStorage.getItem(workspaceKey));
  } catch {
    // Start with the example when no readable session state is available.
  }
  if (!saved?.draftId) return;

  const [loadedDraft, loadedRelease] = await Promise.all([
    api(`/v1/drafts/${saved.draftId}`),
    saved.releaseId ? api(`/v1/releases/${saved.releaseId}`) : null,
  ]);
  draft = loadedDraft;
  release = loadedRelease;
  loadDesign(structuredClone(draft.lesson));
  for (const item of draft.media) {
    const placement = saved.placements?.[item.id];
    if (placement) placements.set(item.id, placement);
  }
  activeMedia = draft.media.find(({ id }) => id === saved.mediaId)?.id || draft.media[0].id;
  renderCandidates();
  updateNavigation();

  if (release) {
    for (const node of release.lesson.nodes) {
      const id = saved.attempts?.[node.id];
      if (node.stage === "test" && id) runs.set(node.id, { attempt: { id } });
    }
    setupRehearsal(saved.publishedNode, saved.testNode);
  }
  const step = saved.step === "rehearsal" && release ? "rehearsal"
    : saved.step === "design" ? "design" : "media";
  showStep(step);
  if (release) await Promise.all([loadPublished(), syncTestStatus()]);
}

function updateNavigation() {
  document.querySelector('[data-step="media"]').disabled = !draft;
  document.querySelector('[data-step="rehearsal"]').disabled = !release;
}

function updateModel(object, key, value) {
  object[key] = value;
  dirty = true;
}

function removeReference(collection, key, id) {
  updateModel(lesson, collection, lesson[collection].filter((item) => item.id !== id));
  for (const node of lesson.nodes) node[key] = node[key].filter((ref) => ref !== id);
  renderDesign();
}

function toggleReference(node, key, id, checked, checkbox) {
  if (checked && node[key].length >= 6) {
    checkbox.checked = false;
    message(find("notice"), "每个节点最多关联 6 项目标或资料。", true);
    return;
  }
  updateModel(node, key, checked ? [...node[key], id] : node[key].filter((ref) => ref !== id));
}

function references(node, key, items, title, textKey) {
  const choices = make("div", { className: "references" });
  for (const [index, item] of items.entries()) {
    const control = make("input", { type: "checkbox", checked: node[key].includes(item.id) });
    control.onchange = () => toggleReference(node, key, item.id, control.checked, control);
    const label = make("span", { text: item[textKey] || `${title} ${index + 1}` });
    label.dataset.ref = item.id;
    choices.append(make("label", {}, label, control));
  }
  if (!items.length) choices.append(make("span", { className: "muted", text: "尚未添加资料" }));
  return make("fieldset", {}, make("legend", { text: title }), choices);
}

function renameReference(id, name, fallback) {
  for (const label of find("nodes").querySelectorAll("[data-ref]")) {
    if (label.dataset.ref === id) label.textContent = name || fallback;
  }
}

function renderDesign(openId, openSourceId) {
  const open = new Set([...find("lesson-form").querySelectorAll("details[open]")].map(({ id }) => id));
  find("goals").replaceChildren(...lesson.goals.map((goal, index) => {
    const editor = input(goal.description, 240, (event) => {
      updateModel(goal, "description", event.target.value);
      renameReference(goal.id, goal.description, `关联教学目标 ${index + 1}`);
    }, 2);
    const remove = button("移除", () => removeReference("goals", "goal_ids", goal.id));
    remove.disabled = lesson.goals.length === 1;
    return make("div", { className: "compact" }, field(`教学目标 ${index + 1}`, editor), remove);
  }));
  find("sources").replaceChildren(...lesson.sources.map((source, index) => {
    const id = `source-${source.id}`;
    const fallback = `资料 ${index + 1}`;
    const summary = make("summary", {}, make("span", { text: source.title.trim() || fallback }));
    const title = input(source.title, 240, (event) => {
      updateModel(source, "title", event.target.value);
      renameReference(source.id, source.title, `关联教学资料 ${index + 1}`);
      summary.firstElementChild.textContent = source.title.trim() || fallback;
    });
    return make("details", { id, className: "source-box", open: open.has(id) || source.id === openSourceId },
      summary,
      make("div", { className: "detail-body" },
        field("资料名称", title),
        field("可公开摘录", input(source.excerpt, 3000, (event) => updateModel(source, "excerpt", event.target.value), 3)),
        button("移除资料", () => removeReference("sources", "source_ids", source.id))),
    );
  }));
  find("nodes").replaceChildren(...lesson.nodes.map((node, index) => {
    const id = `node-${node.id}`;
    const label = () => node.title.trim() || `节点 ${index + 1}`;
    const summaryTitle = make("span", { text: label() });
    const summary = make("summary", {}, make("span", { className: "stage-tag", text: stages[node.stage] }), summaryTitle);
    const details = make("details", { id, className: "node-box", open: open.has(id) || node.id === openId }, summary);
    const body = make("div", { className: "detail-body" });
    const title = input(node.title, 240, (event) => {
      updateModel(node, "title", event.target.value);
      summaryTitle.textContent = label();
    });
    const stage = select(stages, node.stage, (event) => {
      updateModel(node, "stage", event.target.value);
      node.test_mode = node.stage === "test" ? "independent" : undefined;
      node.allow_hints = node.feedback_release = undefined;
      renderDesign(node.id);
    });
    body.append(make("div", { className: "node-fields" }, field("节点名称", title), field("教学阶段", stage)),
      field("任务与教学设计", input(node.design, 3000, (event) => updateModel(node, "design", event.target.value), 3)),
      references(node, "goal_ids", lesson.goals, "关联教学目标", "description"),
      references(node, "source_ids", lesson.sources, "关联教学资料", "title"),
    );
    if (node.stage === "test") {
      const mode = select(testModes, node.test_mode, (event) => {
        updateModel(node, "test_mode", event.target.value);
        node.allow_hints = node.feedback_release = undefined;
        renderDesign(node.id);
      });
      const releaseTime = select(feedbackTimes, feedbackTiming(node), (event) => {
        updateModel(node, "feedback_release", event.target.value);
      });
      body.append(make("div", { className: "node-fields" }, field("测试模式", mode), field("反馈开放时机", releaseTime)));
      if (node.test_mode === "formative") {
        const hints = make("input", { type: "checkbox", checked: !!node.allow_hints });
        hints.onchange = () => updateModel(node, "allow_hints", hints.checked);
        body.append(make("div", { className: "references" }, field("允许根据证据信号提供提示", hints)));
      }
    }
    const remove = button("移除节点", () => {
      updateModel(lesson, "nodes", lesson.nodes.filter((item) => item.id !== node.id));
      renderDesign();
    });
    remove.disabled = lesson.nodes.length === 1;
    body.append(remove);
    details.append(body);
    return details;
  }));
  find("add-goal").disabled = lesson.goals.length >= 8;
  find("add-source").disabled = lesson.sources.length >= 10;
  find("add-node").disabled = lesson.nodes.length >= 8;
}

find("lesson-title").oninput = (event) => updateModel(lesson, "title", event.target.value);
find("load-example").onclick = () => reset(true);
find("new-lesson").onclick = () => {
  reset(false);
  if (!lesson.title) find("nodes").querySelector("details").open = true;
};
find("add-goal").onclick = () => {
  updateModel(lesson, "goals", [...lesson.goals, { id: newId(), description: "" }]);
  renderDesign();
  find("goals").lastElementChild.querySelector("textarea").focus();
};
find("add-source").onclick = () => {
  const source = { id: newId(), title: "", excerpt: "" };
  updateModel(lesson, "sources", [...lesson.sources, source]);
  renderDesign(undefined, source.id);
  find(`source-${source.id}`).querySelector("input").focus();
};
find("add-node").onclick = () => {
  const node = newNode();
  updateModel(lesson, "nodes", [...lesson.nodes, node]);
  renderDesign(node.id);
  find(`node-${node.id}`).querySelector("input").focus();
};

find("lesson-form").addEventListener("invalid", (event) => {
  const details = event.target.closest("details");
  if (details) details.open = true;
}, true);

find("lesson-form").onsubmit = (event) => {
  event.preventDefault();
  run(event.submitter, async () => {
    const missing = lesson.nodes.find((node) => !node.goal_ids.length);
    if (missing) {
      find(`node-${missing.id}`).open = true;
      throw new Error(`请为“${missing.title}”关联至少一项教学目标。`);
    }
    draft = await api("/v1/drafts", lesson);
    release = null;
    runs.clear();
    activeMedia = draft.media[0].id;
    placements.clear();
    dirty = false;
    updateNavigation();
    renderCandidates();
    showStep("media", true);
    saveWorkspace();
  });
};

function canPlace(media, from, target) {
  return from.stage === target.stage
    && (target.stage !== "test" || from.id === target.id)
    && media.goal_ids.every((id) => target.goal_ids.includes(id))
    && media.source_ids.every((id) => target.source_ids.includes(id));
}

function updatePlacementCount() {
  const used = [...placements.values()].filter((item) => item.selected).length;
  find("placement-count").textContent = `已选 ${used} 项`;
  find("publish").disabled = used === 0;
}

function renderCandidates() {
  find("candidate-summary").textContent = `${draft.lesson.title} · ${draft.media.length} 项候选`;
  const nodes = draft.lesson.nodes;
  find("candidates").replaceChildren(...draft.media.map((media) => {
    const from = nodes.find((node) => node.id === media.recommended_node_id);
    if (!placements.has(media.id)) {
      placements.set(media.id, { selected: false, node_id: from.id, display: media.media_type === "theory_card" ? "on_demand" : "inline" });
    }
    const placement = placements.get(media.id);
    const current = media.id === activeMedia;
    const preview = button("预览", () => {
      if (busy) return;
      activeMedia = media.id;
      updateCandidatePreview();
      saveWorkspace();
      if (getComputedStyle(find("return-candidate")).display !== "none") {
        const heading = find("preview-title");
        heading.focus({ preventScroll: true });
        heading.scrollIntoView({ block: "start" });
      }
    }, "secondary");
    preview.id = `preview-${media.id}`;
    preview.setAttribute("aria-pressed", String(current));
    preview.setAttribute("aria-label", `预览${media.content.title}（${from.title}）`);
    const use = make("input", { type: "checkbox", checked: placement.selected });
    use.onchange = () => {
      placement.selected = use.checked;
      updatePlacementCount();
      saveWorkspace();
    };
    const available = Object.fromEntries(nodes.filter(
      (node) => canPlace(media, from, node),
    ).map((node) => [node.id, node.title]));
    const type = mediaTypes[media.media_type];
    const scope = [stages[from.stage], type === media.content.title ? "" : type, generationSources[media.generated_by]]
      .filter(Boolean).join(" · ");
    const selection = field("选用此介质", use);
    selection.className = "check";
    return make("article", { className: `panel candidate${current ? " selected" : ""}` },
      make("div", { className: "section-bar" }, make("h3", { text: media.content.title }), preview),
      make("p", { className: "muted candidate-meta", text: scope }),
      make("p", { className: "recommendation", text: `建议：${media.recommendation}` }),
      selection,
      make("div", { className: "placement" },
        field("放置节点", select(available, placement.node_id, (event) => {
          placement.node_id = event.target.value;
          saveWorkspace();
        })),
        field("展示方式", select(displayModes, placement.display, (event) => {
          placement.display = event.target.value;
          saveWorkspace();
        })),
      ),
    );
  }));
  updateCandidatePreview();
  updatePlacementCount();
}

function updateCandidatePreview() {
  for (const card of find("candidates").children) {
    const control = card.querySelector("[aria-pressed]");
    const selected = control.id === `preview-${activeMedia}`;
    card.classList.toggle("selected", selected);
    control.setAttribute("aria-pressed", String(selected));
  }
  const frame = find("draft-preview");
  const url = mediaPreview(draft.id, activeMedia);
  if (frame.getAttribute("src") !== url) frame.src = url;
}

find("return-candidate").onclick = () => find(`preview-${activeMedia}`)?.focus();

function mediaPreview(draftId, mediaId) {
  return `/v1/drafts/${draftId}/media/${mediaId}.html`;
}

function adoptReplacement(next, originalId) {
  const index = draft.media.findIndex(({ id }) => id === originalId);
  const previous = placements.get(originalId);
  placements.delete(originalId);
  draft = next;
  activeMedia = next.media[index].id;
  if (previous) placements.set(activeMedia, previous);
  renderCandidates();
  saveWorkspace();
}

const comparison = find("comparison");
const discardRegeneration = find("discard-regeneration");
const acceptRegeneration = find("accept-regeneration");
let proposedReplacement;

find("regenerate-media").onclick = (event) => {
  if (busy) return;
  const original = draft.media.find(({ id }) => id === activeMedia);
  const draftId = draft.id;
  const index = draft.media.indexOf(original);
  const status = find("comparison-status");
  proposedReplacement = null;
  find("comparison-versions").hidden = true;
  find("comparison-impact").hidden = true;
  discardRegeneration.disabled = acceptRegeneration.disabled = true;
  comparison.showModal();
  run(event.currentTarget, async () => {
    message(status, "正在为这项介质生成新版本…");
    try {
      const next = await api(`/v1/drafts/${draftId}/media/${original.id}/regenerations`, {});
      proposedReplacement = { draft: next, originalId: original.id };
      find("comparison-original-title").textContent = `原版本 · ${generationSources[original.generated_by]}`;
      find("comparison-original").src = mediaPreview(draftId, original.id);
      find("comparison-new").src = mediaPreview(next.id, next.media[index].id);
      find("comparison-versions").hidden = false;
      find("comparison-impact").hidden = false;
      acceptRegeneration.disabled = false;
      message(status, "");
    } finally {
      discardRegeneration.disabled = false;
      discardRegeneration.focus();
    }
  }, status);
};
comparison.addEventListener("cancel", (event) => {
  if (busy) event.preventDefault();
});
comparison.addEventListener("close", () => {
  proposedReplacement = null;
  find("comparison-original").removeAttribute("src");
  find("comparison-new").removeAttribute("src");
  find("regenerate-media").focus();
});
discardRegeneration.onclick = () => comparison.close();
acceptRegeneration.onclick = () => {
  if (busy || !proposedReplacement) return;
  adoptReplacement(proposedReplacement.draft, proposedReplacement.originalId);
  comparison.close();
  message(find("notice"), "已采用新版本，原放置设置已保留。");
};

function addParagraph(value = "") {
  const container = find("edit-paragraphs");
  if (container.children.length >= 9) return;
  const editor = input(value, 3400, null, 3);
  const remove = button("移除", () => {
    if (container.children.length > 1) {
      editor.closest(".compact").remove();
      find("add-paragraph").disabled = false;
    }
  });
  container.append(make("div", { className: "compact" }, field("正文段落", editor), remove));
  find("add-paragraph").disabled = container.children.length >= 9;
}

find("edit-media").onclick = () => {
  if (busy) return;
  const media = draft.media.find((item) => item.id === activeMedia);
  find("edit-title").value = media.content.title;
  find("edit-paragraphs").replaceChildren();
  media.content.paragraphs.forEach(addParagraph);
  message(find("edit-error"), "");
  find("editor").showModal();
};
find("add-paragraph").onclick = () => addParagraph();
find("cancel-edit").onclick = () => find("editor").close();
find("edit-form").onsubmit = (event) => {
  event.preventDefault();
  run(event.submitter, async () => {
    const originalId = activeMedia;
    const next = await api(`/v1/drafts/${draft.id}/media/${originalId}/revisions`, {
      title: find("edit-title").value,
      paragraphs: [...find("edit-paragraphs").querySelectorAll("textarea")].map(({ value }) => value),
    });
    adoptReplacement(next, originalId);
    find("editor").close();
    message(find("notice"), "已保存介质的新版本。");
  }, find("edit-error"));
};

find("publish").onclick = (event) => run(event.currentTarget, async () => {
  const selected = [...placements.entries()].filter(([, item]) => item.selected);
  release = await api("/v1/releases", {
    draft_id: draft.id,
    placements: selected.map(([media_id, { node_id, display }]) => ({ media_id, node_id, display })),
  });
  runs.clear();
  updateNavigation();
  setupRehearsal();
  showStep("rehearsal", true);
  saveWorkspace();
  await loadPublished();
});

function feedbackTiming(node) {
  return node.feedback_release || (node.test_mode === "independent" ? "after_test_closed" : "after_submission");
}

function setupRehearsal(publishedNode, testNode) {
  find("release-summary").textContent = `${release.lesson.title} · 已发布 ${release.placements.length} 项介质`;
  find("release-summary").title = `发布版本 ${release.id}`;
  const nodes = release.lesson.nodes;
  fillSelect(find("published-node"), Object.fromEntries(nodes.map(({ id, title }) => [id, title])),
    nodes.some(({ id }) => id === publishedNode) ? publishedNode : release.placements[0].node_id);
  const testNodes = nodes.filter((node) => node.stage === "test");
  fillSelect(find("test-node"), Object.fromEntries(testNodes.map(({ id, title }) => [id, title])),
    testNodes.some(({ id }) => id === testNode) ? testNode : undefined);
  find("test-controls").hidden = !testNodes.length;
  if (testNodes.length) showTest();
  else {
    message(find("decision"), "本次发布没有测试节点。");
    find("process-preview").hidden = true;
  }
}

async function loadPublished() {
  const node = find("published-node").value;
  const list = find("published-list");
  const frame = find("published-preview");
  list.replaceChildren();
  frame.hidden = true;
  const media = await api(`/v1/releases/${release.id}/nodes/${node}/media`);
  if (find("published-node").value !== node) return;
  for (const item of media) {
    list.append(button(`${item.title} · ${displayModes[item.display]}`, () => {
      frame.src = item.html_url;
      frame.hidden = false;
    }, "secondary"));
  }
  if (!media.length) list.append(make("p", { className: "muted", text: "此节点没有放置介质。" }));
}
find("published-node").onchange = () => {
  saveWorkspace();
  loadPublished().catch((error) => message(find("notice"), error.message, true));
};

function currentRun() {
  const id = find("test-node").value;
  if (!runs.has(id)) runs.set(id, { closed: false, submitted: false });
  return runs.get(id);
}

function showTest() {
  const node = release.lesson.nodes.find((item) => item.id === find("test-node").value);
  find("test-node").dataset.previous = node.id;
  const current = currentRun();
  find("test-policy").textContent = `${testModes[node.test_mode]} · ${feedbackTimes[feedbackTiming(node)]}开放反馈${current.closed ? " · 已结束" : ""}`;
  find("start-attempt").disabled = current.closed;
  find("start-attempt").textContent = current.attempt ? "创建新的模拟作答" : "创建模拟作答";
  find("simulate").hidden = !current.attempt;
  find("answer").value = current.answer || "";
  find("answer").readOnly = current.closed || current.submitted;
  find("answer").placeholder = current.submitted ? "作答已锁定" : "";
  find("signal").value = current.signal || "";
  find("signal").disabled = current.closed || current.submitted;
  find("request-help").disabled = current.closed || current.submitted;
  find("submit-answer").disabled = current.closed || current.submitted;
  find("close-test").disabled = current.closed;
  const frame = find("process-preview");
  const source = current.decision?.media?.generated_by;
  message(find("decision"), source
    ? `${current.decision.reason}（${generationSources[source]}）`
    : current.decision?.reason || "");
  if (current.decision?.status === "ready") {
    frame.src = `${eventPath(current)}/${current.decision.event_id}/media.html`;
    frame.hidden = false;
  } else {
    frame.hidden = true;
    frame.removeAttribute("src");
  }
}

find("test-node").onchange = (event) => {
  if (busy) {
    event.target.value = event.target.dataset.previous;
    return;
  }
  showTest();
  saveWorkspace();
  run(event.currentTarget, syncTestStatus);
};
find("answer").oninput = (event) => { currentRun().answer = event.target.value; };
find("signal").onchange = (event) => { currentRun().signal = event.target.value; };
find("start-attempt").onclick = (event) => run(event.currentTarget, async () => {
  const node_id = find("test-node").value;
  const attempt = await api("/v1/attempts", { release_id: release.id, node_id });
  runs.set(node_id, { closed: false, submitted: false, attempt });
  saveWorkspace();
  showTest();
});

function eventPath(current) {
  return `/v1/attempts/${current.attempt.id}/events`;
}

async function sendTestEvent(kind) {
  const current = currentRun();
  const fields = { kind, signal: current.signal || null };
  if (kind === "submitted") fields.answer = current.answer;
  const body = JSON.stringify(fields);
  if (current.retry?.fingerprint !== body) current.retry = { fingerprint: body, id: newId() };
  try {
    current.decision = await api(eventPath(current), { event_id: current.retry.id, ...fields });
  } catch (error) {
    if (kind !== "submitted") throw error;
    // The request can commit before a network failure prevents delivery of its response.
    try {
      await syncTestStatus();
    } catch {
      throw error;
    }
    if (!current.submitted) throw error;
    current.retry = null;
    return;
  }
  current.retry = null;
  if (kind === "submitted") {
    current.submitted = true;
    current.submissionId = current.decision.event_id;
    current.answer = fields.answer;
    current.signal = fields.signal;
  }
  showTest();
}

find("request-help").onclick = (event) => run(event.currentTarget, () => sendTestEvent("help_requested"));
find("simulate").onsubmit = (event) => {
  event.preventDefault();
  run(event.submitter, () => sendTestEvent("submitted"));
};

async function syncTestStatus() {
  const nodeId = find("test-node").value;
  if (!nodeId) return;
  const current = currentRun();
  const status = current.attempt
    ? await api(`/v1/attempts/${current.attempt.id}`)
    : await api(`/v1/releases/${release.id}/nodes/${nodeId}/test-run`);
  current.closed = status.closed;
  current.submitted = Boolean(status.submitted_event_id);
  if (current.submitted && current.submissionId !== status.submitted_event_id) {
    current.answer = "";
    current.signal = "";
    current.decision = null;
    current.submissionId = status.submitted_event_id;
  }
  showTest();
  if (current.submitted) {
    current.decision = await api(`${eventPath(current)}/${status.submitted_event_id}`);
    showTest();
  }
}

find("close-test").onclick = (event) => {
  if (busy || !window.confirm("结束此发布版本的当前测试节点？已提交的延迟反馈将开放，未提交的尝试将截止。")) return;
  run(event.currentTarget, async () => {
    await api(`/v1/releases/${release.id}/nodes/${find("test-node").value}/close`, {});
    currentRun().closed = true;
    showTest();
    await syncTestStatus();
  });
};
find("refresh-feedback").onclick = (event) => run(event.currentTarget, syncTestStatus);

const workspace = document.querySelector("main");
workspace.inert = true;
loadDesign(exampleLesson());
run(null, restoreWorkspace).finally(() => { workspace.inert = false; });
