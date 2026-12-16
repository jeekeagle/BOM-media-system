(() => {
  "use strict";
  const el = id => document.getElementById(id);
  const room = location.pathname.match(/^\/student\/strategy\/([A-Za-z0-9_.-]+)\/strategy\.html$/)?.[1];
  const api = room ? `/api/student/rooms/${room}/strategy` : "/v1";
  const storage = `yxl-strategy-v1:${api}`;
  const sample = {
    schema_version: "1.0", template_ref: "pricing.reference_price@1", theory_ids: ["theory.10"],
    hypothesis: "在实付价相同的情况下，展示更高的参考价会提升购买意向。",
    primary_metric_id: "purchase_intent", price_minor: 6900, reference_price_minor: 9900
  };
  let draft, preflight, runId, pending;
  let busy = false;
  let liveRegion = el("status");
  const buttons = [...document.querySelectorAll("button")];
  if (room) {
    el("back").href = `/#/student/${room}`;
    el("back").textContent = "← 返回课堂";
  } else if (location.pathname === "/strategy.html") {
    el("back").hidden = true;
  }
  el("strategy-json").value = JSON.stringify(sample, null, 2);
  if (!sessionStorage.getItem(`${storage}:entered`)) {
    document.body.classList.add("is-first");
    sessionStorage.setItem(`${storage}:entered`, "1");
  }

  function setMode(mode, focus = false) {
    el("modes").dataset.mode = mode;
    for (const name of ["discuss", "import"]) {
      const selected = name === mode;
      const tab = el(`mode-${name}`);
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      el(name).hidden = !selected;
      if (selected && focus) tab.focus();
    }
  }
  for (const mode of ["discuss", "import"]) {
    el(`mode-${mode}`).addEventListener("click", () => setMode(mode));
  }
  el("modes").addEventListener("keydown", event => {
    const active = el("modes").dataset.mode || "discuss";
    const modes = {Home: "discuss", End: "import",
      ArrowLeft: active === "discuss" ? "import" : "discuss",
      ArrowRight: active === "discuss" ? "import" : "discuss"};
    if (Object.hasOwn(modes, event.key)) {
      event.preventDefault();
      setMode(modes[event.key], true);
    }
  });

  function showHistory(open) {
    el("history").hidden = !open;
    el("history-toggle").setAttribute("aria-expanded", String(open));
    if (open) el("strategy-id").focus();
  }
  el("history-toggle").addEventListener("click", () => showHistory(el("history").hidden));

  function status(text, error = false) {
    liveRegion.textContent = text;
    liveRegion.toggleAttribute("data-error", error);
  }

  async function request(path, body, options = {}) {
    const {post = body !== undefined, key} = options;
    const headers = {};
    const token = !room && sessionStorage.getItem("yxl-expert-ui-v1-token");
    if (token) headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (key) headers["Idempotency-Key"] = key;
    const response = await fetch(`${api}${path}`, {
      method: post ? "POST" : "GET", headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(135_000)
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const problem = data.detail && !Array.isArray(data.detail) && typeof data.detail === "object"
        ? data.detail : data;
      const fields = Array.isArray(problem.details)
        ? problem.details.map(item => `${item.path} ${item.message}`).join("\n") : "";
      const message = problem.message || (typeof data.detail === "string" ? data.detail : `请求失败（${response.status}）`);
      const error = new Error(fields ? `${message}\n${fields}` : message);
      error.code = problem.code;
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function gate() {
    for (const button of buttons) button.disabled = busy;
    const edited = draft && el("strategy-json").value !== formatted(draft);
    if (edited) el("confirm").disabled = true;
    el("confirm").hidden = draft?.state !== "draft";
    el("validate").hidden = draft?.state !== "confirmed" || Boolean(runId || pending);
    el("start").hidden = Boolean(runId) || !(pending || preflight?.valid);
    el("start").textContent = pending ? "重试同一次模拟提交" : "开始数字人群模拟";
    el("check").hidden = !runId || !el("feedback").hidden;
    const step = !el("feedback").hidden ? "feedback" : draft?.state === "confirmed" ? "simulation"
      : draft ? "preview" : "design";
    document.querySelectorAll("[data-step]").forEach(item => {
      if (item.dataset.step === step) item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
    });
    el("stage").textContent = !draft ? "预设策略" : pending ? "待重试提交" : runId
      ? (!el("feedback").hidden ? "反馈已生成" : "已提交模拟")
      : preflight?.valid ? "预检通过" : draft.state === "confirmed" ? "已锁定"
        : edited ? "JSON 待校验" : "待确认";
  }

  async function action(work, trigger) {
    if (busy) return;
    busy = true;
    const inExperiment = trigger?.closest(".experiment");
    liveRegion = el(inExperiment ? "experiment-status" : "status");
    for (const id of ["status", "experiment-status"]) {
      el(id).textContent = "";
      el(id).removeAttribute("data-error");
    }
    trigger?.setAttribute("data-working", "");
    gate();
    try { await work(); }
    catch (error) { status(error.message, true); }
    finally {
      trigger?.removeAttribute("data-working");
      liveRegion = el("status");
      busy = false;
      gate();
    }
  }

  function remember() {
    sessionStorage.setItem(storage, JSON.stringify({id: draft.id, runId, pending}));
  }

  const formatted = record => JSON.stringify(JSON.parse(record.strategy_json), null, 2);

  const currency = new Intl.NumberFormat("zh-CN", {
    style: "currency", currency: "CNY", minimumFractionDigits: 0, maximumFractionDigits: 2
  });
  function renderExposure(variants) {
    const exposure = el("exposure");
    exposure.replaceChildren();
    for (const variant of variants) {
      const panel = document.createElement("article");
      panel.className = "variant";
      const label = document.createElement("h3");
      label.textContent = variant.id === "a" ? "A 组 · 对照" : "B 组 · 实验";
      const price = document.createElement("strong");
      price.className = "price";
      price.textContent = currency.format(variant.price_minor / 100);
      const unit = document.createElement("span");
      unit.className = "price-unit";
      unit.textContent = " / 月";
      price.append(unit);
      const anchor = document.createElement("p");
      anchor.className = "anchor";
      anchor.textContent = variant.reference_price_minor === null
        ? "不展示参考价" : `参考价 ${currency.format(variant.reference_price_minor / 100)} / 月`;
      panel.append(label, price, anchor);
      exposure.append(panel);
    }
  }
  renderExposure([
    {id: "a", price_minor: sample.price_minor, reference_price_minor: null},
    {id: "b", price_minor: sample.price_minor, reference_price_minor: sample.reference_price_minor}
  ]);
  function showDraft(record) {
    draft = record;
    el("strategy-id").value = record.id;
    el("strategy-json").value = formatted(record);
    el("hypothesis").textContent = record.strategy.hypothesis;
    renderExposure(record.exposure);
    el("version-detail").textContent = record.id + (record.parent_strategy_id ? `\n上一版 ${record.parent_strategy_id}` : "");
    el("version").hidden = false;
  }

  function useDraft(record, saved = {}) {
    runId = saved.runId;
    pending = saved.pending;
    preflight = null;
    for (const id of ["run", "preflight", "run-id"]) {
      el(id).textContent = "";
      el(id).hidden = true;
    }
    el("feedback").hidden = true;
    el("reply").hidden = true;
    showDraft(record);
    remember();
  }

  const strategyPath = () => `/strategies/${draft.id}`;
  const studyPath = () => room ? strategyPath() : `/studies/${draft.study_id}`;

  async function restoreRun() {
    if (!runId && !pending && draft.state === "confirmed") {
      const {items} = await request(`${strategyPath()}/runs`);
      runId = items[0]?.id;
      remember();
    }
    if (runId) await poll(1);
  }

  function form(id, fn) {
    el(id).addEventListener("submit", event => {
      event.preventDefault();
      void action(fn, event.submitter);
    });
  }
  const button = (id, fn) => el(id).addEventListener("click", event => void action(fn, event.currentTarget));
  el("strategy-json").addEventListener("input", () => {
    gate();
    if (draft && draft.state === "draft" && el("strategy-json").value !== formatted(draft)) {
      status("文本已修改。请重新读取并校验，再确认新版本。");
    }
  });

  form("discuss", async () => {
    status("正在分析理论并生成候选策略…");
    const result = await request("/strategy-discussions", {
      question: el("question").value.trim(),
      theory_ids: el("theories").value.split(/[,，]/).map(value => value.trim()).filter(Boolean),
      parent_strategy_id: draft?.id
    });
    useDraft(result.draft);
    el("reply").textContent = result.reply;
    el("reply").hidden = false;
    status("候选策略已生成，请核对假设和两组曝光内容。");
  });
  async function loadJSON(text) {
    useDraft(await request("/strategies", {
      strategy_json: text, parent_strategy_id: draft?.id
    }));
    status("策略字符串已通过校验。");
  }
  form("import", () => loadJSON(el("strategy-json").value));
  button("preset", () => loadJSON(JSON.stringify(sample)));
  form("load", async () => {
    const id = el("strategy-id").value.trim();
    if (!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/.test(id)) throw new Error("策略 ID 格式有误。");
    const saved = JSON.parse(sessionStorage.getItem(storage) || "{}");
    useDraft(await request(`/strategies/${id}`), saved.id === id ? saved : {});
    showHistory(false);
    status("策略已读取。");
    await restoreRun();
  });
  button("confirm", async () => {
    showDraft(await request(`${strategyPath()}/confirm`, {strategy_digest: draft.strategy_digest}));
    status("策略与研究配置已锁定，请进行预检。");
  });
  button("validate", async () => {
    preflight = await request(`${studyPath()}/validate`, undefined, {post: true});
    el("preflight").textContent = preflight.valid
      ? `预检通过，预计 ${preflight.expected_units} 个模拟单位。${draft.simulation_note}`
      : preflight.errors.map(item => `${item.path} ${item.message}`).join("；");
    el("preflight").hidden = false;
    status(preflight.valid ? "" : "研究预检未通过。", !preflight.valid);
  });

  async function poll(attempts) {
    const path = room ? `${strategyPath()}/runs/${runId}` : `/runs/${runId}`;
    for (let i = 0; i < attempts; i++) {
      const run = await request(path);
      el("run-id").textContent = `运行 ID ${runId}`;
      el("run-id").hidden = false;
      el("run").textContent = `模拟进度 ${run.completed_units}/${run.expected_units}`;
      el("run").hidden = false;
      if (["failed", "cancelled"].includes(run.status)) {
        status(`模拟${run.status === "failed" ? "失败" : "已取消"}${run.error_code ? `（${run.error_code}）` : ""}。`, true);
        return;
      }
      if (["succeeded", "partially_succeeded"].includes(run.status)) {
        const data = await request(`${strategyPath()}/feedback/${runId}`);
        const metric = data.primary_comparison;
        const delta = metric?.value_b_minus_a;
        el("delta").hidden = delta == null;
        if (delta != null) el("delta").textContent = `${delta > 0 ? "+" : ""}${delta.toFixed(2)} 分`;
        el("comparison").textContent = delta != null
          ? `模拟购买意向差值（B−A） · 有效样本 A ${metric.n_a}，B ${metric.n_b}`
          : "有效答卷不足，无法计算本轮差值。";
        el("limits").textContent = data.simulation_note;
        el("reflection").textContent = data.reflection_prompt;
        el("run").hidden = true;
        el("preflight").hidden = true;
        el("feedback").hidden = false;
        status(run.status === "succeeded" ? "" : "模拟部分完成，请查看有效样本。");
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 750));
    }
    status("模拟仍在运行，可以稍后刷新进度。");
  }

  button("start", async () => {
    if (!pending) {
      pending = {
        key: `strategy-${crypto.randomUUID()}`,
        body: {preflight_id: preflight.preflight_id, max_simulation_credits: preflight.estimated_credits}
      };
      remember();
    }
    status("正在提交模拟…");
    el("run").textContent = "正在提交模拟…";
    el("run").hidden = false;
    try {
      const result = await request(`${studyPath()}/runs`, pending.body, {key: pending.key});
      runId = result.id;
      pending = null;
      remember();
    } catch (error) {
      if (error.code === "STALE_PREFLIGHT") {
        pending = null;
        preflight = null;
        remember();
        el("preflight").textContent = "上次预检已失效，请重新预检。";
      }
      el("run").hidden = true;
      throw error;
    }
    await poll(20);
  });
  button("check", () => poll(1));
  gate();
  void action(async () => {
    if (room) {
      const {items} = await request("/strategies");
      for (const record of items) {
        const option = document.createElement("option");
        option.value = record.id;
        option.label = record.strategy?.hypothesis || "";
        el("recent-strategies").append(option);
      }
    }
    const saved = JSON.parse(sessionStorage.getItem(storage) || "{}");
    if (saved.id) {
      try {
        useDraft(await request(`/strategies/${saved.id}`), saved);
      } catch (error) {
        if (error.status !== 404) throw error;
        sessionStorage.removeItem(storage);
        return;
      }
      await restoreRun();
    } else {
      await request("/strategy-templates");
    }
  });
})();
