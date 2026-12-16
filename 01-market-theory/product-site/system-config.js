(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const state = { config: null, catalog: [], dirty: false, agents: [], agentHistory: [] };
  const loginForm = $("#login-form");

  async function request(path, method = "GET", body) {
    const response = await fetch(path, {
      method,
      headers: {
        Accept: "application/json",
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = typeof data.detail === "string" ? data.detail : data.message;
      throw new Error(detail || `服务返回 ${response.status}`);
    }
    return data;
  }
  function message(selector, text, error = false) {
    const node = $(selector); node.textContent = text; node.classList.toggle("error", error);
  }
  function markDirty() {
    state.dirty = true;
    message("#save-message", "有未保存的系统更改");
  }
  function setStatus(valueSelector, noteSelector, value, note, ready) {
    const valueNode = $(valueSelector), noteNode = $(noteSelector);
    valueNode.textContent = value; noteNode.textContent = note;
    noteNode.classList.toggle("is-ready", ready);
    noteNode.classList.toggle("is-pending", !ready);
  }
  function renderTheories() {
    const query = $("#theory-search").value.trim().toLocaleLowerCase();
    const list = $("#theory-list");
    list.replaceChildren();
    const filtered = state.catalog.filter((item) => `${item.name} ${item.category} ${item.id}`.toLocaleLowerCase().includes(query));
    for (const item of filtered) {
      const row = document.createElement("article"); row.className = "theory-row";
      const main = document.createElement("div"); main.className = "theory-row-main";
      const title = document.createElement("h3"); title.textContent = item.name; main.append(title);
      const meta = document.createElement("div"); meta.className = "theory-row-meta";
      const category = document.createElement("span"); category.className = "theory-tag"; category.textContent = item.category; meta.append(category);
      const prompt = document.createElement("span");
      prompt.className = item.prompt_present ? "prompt-ok" : "prompt-missing";
      prompt.textContent = item.prompt_present ? "提示词已导入" : "提示词缺失";
      meta.append(prompt); main.append(meta);
      const toggle = document.createElement("input"); toggle.type = "checkbox"; toggle.className = "switch";
      toggle.checked = item.enabled; toggle.setAttribute("aria-label", `${item.name}启用状态`);
      toggle.addEventListener("change", () => {
        item.enabled = toggle.checked; updateTheoryCount(); markDirty();
      });
      row.append(main, toggle); list.append(row);
    }
    updateTheoryCount();
  }
  function updateTheoryCount() {
    const enabled = state.catalog.filter((item) => item.enabled).length;
    $("#theory-selection").textContent = `已启用 ${enabled} / ${state.catalog.length} 个理论`;
    $("#select-all").textContent = enabled === state.catalog.length ? "全部停用" : "全部启用";
  }
  function applyConfig(config) {
    state.config = config;
    const p = config.provider;
    $("#provider-url").value = p.url || "";
    $("#provider-model").value = p.model || "";
    $("#provider-key").value = "";
    $("#key-status").textContent = p.key_configured ? "当前进程已配置密钥" : "尚未配置模型密钥";
    $("#auto-limit").value = config.auto_theory_limit;
    for (const checkbox of document.querySelectorAll("[data-feature]")) {
      checkbox.checked = Boolean(config.features[checkbox.dataset.feature]);
    }
    setStatus("#catalog-count", "#catalog-state", config.catalog_count, "理论目录已载入", config.catalog_count > 0);
    const prompt = config.prompt_integrity;
    setStatus("#prompt-count", "#prompt-state", `${prompt.present} / ${prompt.expected}`, prompt.missing?.length ? `缺少 ${prompt.missing.length} 项` : "文件完整", prompt.all_nonempty && !prompt.missing?.length);
    setStatus("#model-state", "#model-name", p.key_configured ? "已配置" : "待配置", p.model || "模型名称未设置", Boolean(p.key_configured));
  }
  async function refresh() {
    const [config, catalog] = await Promise.all([
      request("/api/admin/system-config"), request("/api/admin/catalog"),
    ]);
    applyConfig(config);
    state.catalog = catalog.theories || [];
    renderTheories();
    await loadAgents();
    const population = (catalog.platforms || []).find((item) => item.id === "digital-population");
    const media = catalog.media || {};
    setStatus("#population-state", "#population-note",
      population?.status === "available" ? "可用" : "未连接",
      population?.status === "available" ? "数字人群平台已注册" : "检查数字人群连接配置",
      population?.status === "available");
    setStatus("#media-state", "#media-note",
      media.status === "available" ? "已接入" : "待配置",
      media.status === "available" ? "教学介质服务在线" : "适配器尚未配置",
      media.status === "available");
    $("#prompt-integrity").textContent = config.prompt_integrity.all_nonempty
      ? "66 份提示词文件可读取 · 内容保持只读" : "提示词目录存在缺失或空文件";
    $("#login-panel").hidden = true;
    $("#config-app").hidden = false;
    message("#login-message", "");
    message("#save-message", "系统配置已载入");
    state.dirty = false;
  }
  function agentBody() {
    return {
      name: $("#agent-name").value.trim(), essence: $("#agent-essence").value.trim(),
      content: $("#agent-content").value, prompt: $("#agent-prompt").value,
      change_note: $("#agent-note").value.trim() || "编辑草稿",
    };
  }
  function setAgentEditor(version) {
    $("#agent-name").value = version.name || "";
    $("#agent-essence").value = version.essence || "";
    $("#agent-content").value = version.content || "";
    $("#agent-prompt").value = version.prompt || "";
  }
  async function loadAgents(selectedId) {
    const data = await request("/api/admin/agents");
    state.agents = data.items || [];
    const select = $("#agent-select");
    select.replaceChildren();
    for (const item of state.agents) select.add(new Option(`${item.id.startsWith("workflow.") ? "流程 · " : ""}${item.published.name}`, item.id));
    if (selectedId) select.value = selectedId;
    await loadAgent(select.value);
  }
  async function loadAgent(id) {
    if (!id) return;
    const item = state.agents.find((entry) => entry.id === id);
    if (!item) return;
    const history = await request(`/api/admin/agents/${encodeURIComponent(id)}/versions`);
    state.agentHistory = history.items || [];
    const historySelect = $("#agent-history");
    historySelect.replaceChildren();
    for (const version of state.agentHistory) historySelect.add(new Option(`v${version.version} · ${version.status} · ${version.change_note}`, version.version));
    setAgentEditor(item.draft || item.published);
    $("#agent-version-state").textContent = `线上版本 v${item.published.version}${item.draft ? ` · 草稿 v${item.draft.version}` : ""}`;
  }
  async function saveAgentDraft() {
    const id = $("#agent-select").value;
    try {
      await request(`/api/admin/agents/${encodeURIComponent(id)}/draft`, "PUT", agentBody());
      await loadAgents(id);
      $("#agent-message").textContent = "草稿已保存；线上版本未改变。";
    } catch (error) { $("#agent-message").textContent = error.message; }
  }
  async function publishAgent() {
    const id = $("#agent-select").value;
    try {
      const draft = await request(`/api/admin/agents/${encodeURIComponent(id)}/draft`, "PUT", agentBody());
      await request(`/api/admin/agents/${encodeURIComponent(id)}/publish`, "POST", { version: draft.version });
      await loadAgents(id);
      $("#agent-message").textContent = "新版本已发布，后续请求将使用该版本。";
    } catch (error) { $("#agent-message").textContent = error.message; }
  }
  async function save() {
    const updated = {
      provider_url: $("#provider-url").value.trim(),
      provider_model: $("#provider-model").value.trim(),
      provider_key: null,
      clear_provider_key: false,
      enabled_theory_ids: state.catalog.filter((item) => item.enabled).map((item) => item.id),
      auto_theory_limit: Number($("#auto-limit").value),
      features: Object.fromEntries([...document.querySelectorAll("[data-feature]")]
        .map((input) => [input.dataset.feature, input.checked])),
    };
    $("#save-config").disabled = true;
    message("#save-message", "正在应用配置…");
    try {
      const config = await request("/api/admin/system-config", "PUT", updated);
      applyConfig(config);
      $("#provider-key").value = "";
      state.dirty = false;
      message("#save-message", "配置已保存并应用到后端服务");
    } catch (error) {
      message("#save-message", error.message, true);
    } finally { $("#save-config").disabled = false; }
  }

  loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    message("#login-message", "正在加载系统配置…");
    try { await refresh(); }
    catch (error) {
      message("#login-message", error.message, true);
    }
  });
  $("#save-config").addEventListener("click", save);
  $("#agent-select").addEventListener("change", () => loadAgent($("#agent-select").value));
  $("#agent-history").addEventListener("change", (event) => {
    const version = state.agentHistory.find((entry) => String(entry.version) === event.target.value);
    if (version) setAgentEditor(version);
  });
  $("#agent-save").addEventListener("click", saveAgentDraft);
  $("#agent-publish").addEventListener("click", publishAgent);
  $("#agent-restore").addEventListener("click", async () => {
    const id = $("#agent-select").value, version = $("#agent-history").value;
    try {
      await request(`/api/admin/agents/${encodeURIComponent(id)}/versions/${version}/restore`, "POST", {});
      await loadAgents(id);
      $("#agent-message").textContent = `v${version} 已复制为新草稿，可编辑后发布。`;
    } catch (error) { $("#agent-message").textContent = error.message; }
  });
  $("#model-form").addEventListener("submit", (event) => { event.preventDefault(); save(); });
  $("#theory-search").addEventListener("input", renderTheories);
  $("#select-all").addEventListener("click", () => {
    const enable = state.catalog.some((item) => !item.enabled);
    state.catalog.forEach((item) => { item.enabled = enable; });
    renderTheories(); markDirty();
  });
  $("#auto-limit").addEventListener("input", markDirty);
  document.querySelectorAll("[data-feature]").forEach((input) => input.addEventListener("change", markDirty));
  $("#provider-url").addEventListener("input", markDirty);
  $("#provider-model").addEventListener("input", markDirty);
  $("#provider-key").addEventListener("input", markDirty);
  $("#test-provider").addEventListener("click", async () => {
    if (state.dirty) {
      message("#model-message", "请先保存模型设置，再测试连接。", true);
      return;
    }
    message("#model-message", "正在请求模型服务…");
    try {
      const result = await request("/api/admin/system-config/test", "POST", {});
      message("#model-message", `连接成功 · ${result.model}`);
    } catch (error) { message("#model-message", error.message, true); }
  });
  document.querySelectorAll(".config-tab").forEach((tab) => tab.addEventListener("click", () => {
    document.querySelectorAll(".config-tab").forEach((item) => item.classList.toggle("is-active", item === tab));
    document.querySelectorAll(".config-section").forEach((section) => {
      section.classList.toggle("is-visible", section.id === `tab-${tab.dataset.tab}`);
    });
  }));
  $("#sign-out").addEventListener("click", () => {
    state.config = null; state.catalog = [];
    $("#config-app").hidden = true; $("#login-panel").hidden = false;
    message("#login-message", "已退出配置。");
  });
  window.addEventListener("beforeunload", (event) => {
    if (state.dirty) { event.preventDefault(); event.returnValue = ""; }
  });
})();
