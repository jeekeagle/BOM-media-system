(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const form = $("#theory-form");
  const scenario = $("#scenario");
  const select = $("#theory-select");
  const submit = $("#submit-analysis");
  const result = $("#result-content");
  const state = $("#result-state");
  const theories = [];
  const chatHistory = [];
  let chatVersion = null;
  let chatPending = false;
  const HISTORY_KEY = "yxl-theory-analysis-history-v1";
  const history = loadHistory();
  let activeReport = null;

  function setCatalogStatus(text, online) {
    $("#catalog-status").textContent = text;
    $("#catalog-dot").classList.toggle("online", online);
  }
  async function loadCatalog() {
    try {
      const response = await fetch("/api/public-theories", { headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error(`目录服务返回 ${response.status}`);
      const data = await response.json();
      const entries = Array.isArray(data) ? data : data.items || data.theories || [];
      theories.splice(0, theories.length, ...entries);
      select.replaceChildren(new Option("请选择理论", ""));
      for (const theory of theories) {
        const option = new Option(theory.name || theory.title || theory.id, theory.id);
        select.add(option);
      }
      const chatSelect = $("#chat-theory");
      chatSelect.replaceChildren(new Option("请选择一个理论智能体", ""));
      for (const theory of theories) chatSelect.add(new Option(theory.name || theory.title || theory.id, theory.id));
      setCatalogStatus(`理论目录已连接 · ${theories.length} 个条目`, true);
      updateSubmit();
    } catch {
      select.replaceChildren(new Option("理论目录暂不可用", ""));
      setCatalogStatus("理论目录暂不可用", false);
    }
  }
  function updateSubmit() {
    const single = $('input[name="mode"]:checked').value === "single";
    $(".theory-select-label").hidden = !single;
    select.hidden = !single;
    select.disabled = !single || !theories.length;
    submit.disabled = single && !theories.length;
  }
  function addText(parent, tag, text, className) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    element.textContent = text;
    parent.append(element);
    return element;
  }
  function loadHistory() {
    try {
      const saved = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
      return Array.isArray(saved) ? saved.filter((item) => item && item.id && (item.report_markdown || item.markdown)) : [];
    } catch { return []; }
  }
  function renderMarkdown(container, markdown) {
    const source = typeof markdown === "string" ? markdown : "";
    if (!window.marked || !window.DOMPurify) {
      container.textContent = source;
      return;
    }
    const rendered = window.marked.parse(source, { gfm: true, breaks: false, async: false });
    container.innerHTML = window.DOMPurify.sanitize(rendered, {
      USE_PROFILES: { html: true },
      FORBID_TAGS: ["style", "iframe", "object", "embed", "form"],
      FORBID_ATTR: ["style"],
    });
    container.querySelectorAll('a[href]').forEach((link) => {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    });
  }
  function formatTheoryReply(markdown) {
    const source = typeof markdown === "string" ? markdown.trim() : "";
    if (!source || /^#{1,3}\s/m.test(source) || /```/.test(source)) return source;
    const paragraphs = source.split(/\n\s*\n/).map((paragraph) => paragraph.trim()).filter(Boolean);
    if (paragraphs.length < 2) return source;
    const headings = [
      { pattern: /^(?:核心机制|理论机制|机制解释|作用机制|核心观点)/, title: "核心机制" },
      { pattern: /^(?:具体场景|营销场景|应用场景|案例说明|情境示例)/, title: "场景解释" },
      { pattern: /^(?:适用边界|边界条件|限制条件|适用条件|需要说明)/, title: "边界与竞争解释" },
      { pattern: /^(?:实践含义|营销含义|研究含义|验证建议|可检验|可验证)/, title: "实践含义与验证" },
    ];
    let used = new Set();
    let title = "理论解读";
    const sections = paragraphs.map((paragraph, index) => {
      let text = paragraph.replace(/^(?:\*\*)?([^：\n]{1,18})(?:\*\*)?[：:]\s*/, (all, label) => {
        const heading = headings.find((item) => item.pattern.test(label));
        if (heading && !used.has(heading.title)) {
          used.add(heading.title);
          return `### ${heading.title}\n\n`;
        }
        return all;
      });
      const followUp = /^(?:追问|你更想|你希望|接下来)/.test(text);
      if (index === 0) title = "核心机制";
      if (followUp && !used.has("继续讨论")) {
        used.add("继续讨论");
        text = `### 继续讨论\n\n> ${text}`;
      } else if (!/^#{2,3}\s/m.test(text) && !used.has(headings[index]?.title)) {
        const fallback = ["场景解释", "边界与竞争解释", "实践含义与验证"][Math.min(index - 1, 2)];
        if (index > 0 && !used.has(fallback)) {
          used.add(fallback);
          text = `### ${fallback}\n\n${text}`;
        }
      }
      return text;
    });
    return `## ${title}\n\n${sections.join("\n\n")}`.trim();
  }
  function renderChat() {
    const list = $("#chat-messages");
    list.replaceChildren();
    list.setAttribute("aria-busy", String(chatPending));
    if (!chatHistory.length) {
      const empty = document.createElement("div");
      empty.className = "chat-empty";
      addText(empty, "span", "理", "chat-empty-mark").setAttribute("aria-hidden", "true");
      addText(empty, "b", "从一个问题开始");
      addText(empty, "p", "选择一个理论，然后围绕现象、机制或营销决策展开讨论。");
      list.append(empty, chatLoading());
      $("#chat-draft").hidden = true;
      return;
    }
    for (const message of chatHistory) {
      const bubble = document.createElement("article");
      bubble.className = `chat-message ${message.role}`;
      addText(bubble, "span", message.role === "user" ? "你" : $("#chat-theory").selectedOptions[0]?.textContent || "理论智能体", "chat-speaker");
      const contentWrap = document.createElement("div");
      contentWrap.className = "chat-content-wrap";
      const content = document.createElement("div");
      content.className = message.role === "assistant" ? "markdown-body chat-markdown" : "chat-user-content";
      if (message.role === "assistant") renderMarkdown(content, formatTheoryReply(message.content));
      else content.textContent = message.content;
      contentWrap.append(content);
      bubble.append(contentWrap);
      list.append(bubble);
    }
    if (chatPending) list.append(chatLoading());
    list.scrollTop = list.scrollHeight;
    $("#chat-draft").hidden = !chatHistory.some((item) => item.role === "user");
  }
  function chatLoading() {
    return addText(document.createElement("div"), "span", "正在组织理论分析…", "chat-loading");
  }
  function persistChat() {
    const id = $("#chat-theory").value;
    if (!id) return;
    try {
      const all = JSON.parse(localStorage.getItem("yxl-theory-chats-v1") || "{}");
      all[id] = { version: chatVersion, messages: chatHistory.slice(-11) };
      localStorage.setItem("yxl-theory-chats-v1", JSON.stringify(all));
    } catch { /* Conversation remains available in the open page. */ }
  }
  function recordMarkdown(record) { return record.report_markdown || record.markdown || ""; }
  function schemaLabel(schema) {
    if (!schema) return "";
    if (typeof schema === "string") return `报告协议 · ${schema}`;
    if (typeof schema === "object") {
      const version = schema.version || schema.schema_version;
      return version ? `标准报告 · ${version}` : "标准化报告结构";
    }
    return "标准化报告结构";
  }
  function saveHistory(record) {
    history.unshift(record);
    history.splice(30);
    try { localStorage.setItem(HISTORY_KEY, JSON.stringify(history)); } catch { /* Current result remains usable if browser storage is full. */ }
    renderHistory();
  }
  function renderHistory() {
    const body = $("#history-body");
    body.replaceChildren();
    $("#clear-history").hidden = !history.length;
    if (!history.length) {
      const row = document.createElement("tr"); row.className = "history-empty";
      const cell = addText(row, "td", "完成一次分析后，报告会保存在这里。"); cell.colSpan = 4; body.append(row); return;
    }
    for (const record of history) {
      const row = document.createElement("tr");
      addText(row, "td", record.question, "history-question");
      addText(row, "td", record.mode === "single" ? `指定理论 · ${record.theoryName || "单理论"}` : "五理论综合");
      addText(row, "td", new Date(record.createdAt).toLocaleString("zh-CN"));
      const actions = document.createElement("td");
      const open = addText(actions, "button", "查看报告", "history-open"); open.type = "button";
      open.addEventListener("click", () => showRecord(record));
      row.append(actions); body.append(row);
    }
  }
  function downloadMarkdown(record) {
    if (!record) return;
    const blob = new Blob([recordMarkdown(record)], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a"); anchor.href = url;
    anchor.download = `营小理-营销问题分析-${record.createdAt.slice(0, 10)}.md`;
    anchor.click(); URL.revokeObjectURL(url);
  }
  function showRecord(record) {
    activeReport = record;
    renderMarkdown(result, recordMarkdown(record));
    result.classList.add("is-preview");
    $("#result-title").textContent = record.question;
    const contract = $("#result-contract");
    contract.textContent = schemaLabel(record.report_schema);
    contract.hidden = !contract.textContent;
    $("#result-state").textContent = new Date(record.createdAt).toLocaleString("zh-CN");
    $("#open-report").disabled = false; $("#download-report").disabled = false;
    if (!$("#report-dialog").open) renderMarkdown($("#dialog-report"), recordMarkdown(record));
  }

  scenario.addEventListener("input", () => { $("#scenario-count").textContent = `${scenario.value.length} / 1800`; });
  document.querySelectorAll(".preset-chip").forEach((button) => button.addEventListener("click", () => {
    scenario.value = button.dataset.scenario;
    scenario.dispatchEvent(new Event("input", { bubbles: true }));
    scenario.focus();
  }));
  document.querySelectorAll('input[name="mode"]').forEach((radio) => radio.addEventListener("change", updateSubmit));
  document.querySelectorAll(".chat-quick").forEach((button) => button.addEventListener("click", () => {
    const input = $("#chat-input");
    input.value = button.dataset.question || "";
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  }));
  $("#chat-theory").addEventListener("change", () => {
    chatHistory.splice(0); chatVersion = null;
    try {
      const saved = JSON.parse(localStorage.getItem("yxl-theory-chats-v1") || "{}")[$("#chat-theory").value];
      if (saved && Array.isArray(saved.messages)) {
        chatHistory.push(...saved.messages);
        chatVersion = Number.isInteger(saved.version) ? saved.version : null;
      }
    } catch { /* Start a fresh conversation when local data is invalid. */ }
    $("#chat-version").textContent = chatVersion ? `已发布版本 v${chatVersion} · 本机保存` : "使用当前已发布版本";
    $("#chat-send").disabled = !$("#chat-theory").value;
    renderChat();
  });
  $("#chat-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const theoryId = $("#chat-theory").value;
    const input = $("#chat-input");
    const message = input.value.trim();
    if (!theoryId || !message || chatPending) return;
    const historySnapshot = chatHistory.slice(-10);
    chatHistory.push({ role: "user", content: message });
    input.value = "";
    chatPending = true;
    $("#chat-send").disabled = true;
    $("#chat-send").textContent = "思考中…";
    renderChat();
    $("#chat-messages").scrollTop = $("#chat-messages").scrollHeight;
    try {
      const response = await fetch(`/api/public-theory-chat/${encodeURIComponent(theoryId)}`, {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ history: historySnapshot, message, expected_version: chatVersion }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || data.message || `对话服务返回 ${response.status}`);
      if (!data.reply_markdown || !Number.isInteger(data.agent_version)) throw new Error("理论对话服务返回内容不完整。");
      chatVersion = data.agent_version;
      chatHistory.push({ role: "assistant", content: data.reply_markdown });
      $("#chat-version").textContent = `已发布版本 v${chatVersion} · 对话已保存`;
      persistChat();
      $("#draft-status").textContent = "";
    } catch (error) {
      chatHistory.pop();
      input.value = message;
      input.focus();
      $("#draft-status").textContent = error.message;
      $("#draft-status").classList.add("error");
    } finally {
      chatPending = false;
      $("#chat-send").disabled = !theoryId;
      $("#chat-send").textContent = "发送问题 →";
      renderChat();
    }
  });
  $("#chat-reset").addEventListener("click", () => {
    chatHistory.splice(0); chatVersion = null;
    try {
      const all = JSON.parse(localStorage.getItem("yxl-theory-chats-v1") || "{}");
      delete all[$("#chat-theory").value];
      localStorage.setItem("yxl-theory-chats-v1", JSON.stringify(all));
    } catch { /* Ignore unavailable local storage. */ }
    $("#chat-version").textContent = "新对话将使用当前已发布版本";
    $("#draft-status").textContent = "";
    renderChat();
  });
  $("#create-strategy-draft").addEventListener("click", async () => {
    const theoryId = $("#chat-theory").value;
    const question = [...chatHistory].reverse().find((item) => item.role === "user")?.content;
    if (!theoryId || !question) return;
    const button = $("#create-strategy-draft");
    button.disabled = true;
    $("#draft-status").textContent = "正在整理策略草稿…";
    $("#draft-status").classList.remove("error");
    try {
      const response = await fetch("/api/public-strategy-discussions", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ question, theory_ids: [theoryId] }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || data.message || `策略服务返回 ${response.status}`);
      if (!data.draft?.id) throw new Error("策略服务没有返回可追踪的草稿编号。");
      $("#draft-status").textContent = `草稿已生成：${data.draft.id}。请在数字人群模拟平台校验并确认后运行。`;
    } catch (error) {
      $("#draft-status").textContent = error.message;
      $("#draft-status").classList.add("error");
    } finally { button.disabled = false; }
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const mode = $('input[name="mode"]:checked').value;
    if (mode === "single" && !select.value) {
      select.focus();
      return;
    }
    submit.disabled = true;
    submit.innerHTML = '<span class="loader" aria-hidden="true"></span> 正在生成分析…';
    state.className = "result-state loading";
    state.textContent = "正在分析";
    result.replaceChildren();
    result.classList.remove("is-preview");
    addText(result, "p", "正在匹配理论视角并生成结构化分析，请稍候。", "result-empty");
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 150000);
    try {
      const payload = { scenario: scenario.value.trim(), theory_ids: mode === "single" ? [select.value] : [] };
      const response = await fetch("/api/public-theory-analysis", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(payload), signal: controller.signal,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || data.message || `分析服务返回 ${response.status}`);
      if (!data.report_markdown || !data.report_id || !data.created_at || !data.protocol_version) {
        throw new Error("分析服务返回的报告缺少标准协议字段，未保存不完整记录");
      }
      const createdAt = data.created_at;
      const record = {
        id: data.report_id, report_id: data.report_id, question: data.scenario || scenario.value.trim(),
        mode: data.mode === "single_theory" ? "single" : "multi",
        theoryName: theories.find((item) => item.id === select.value)?.name || "",
        createdAt,
        report_markdown: data.report_markdown,
        report_schema: data.protocol_version,
        report: data,
      };
      saveHistory(record);
      showRecord(record);
      state.className = "result-state";
      state.textContent = "分析完成";
    } catch (error) {
      state.className = "result-state error";
      state.textContent = "分析未完成";
      result.replaceChildren();
      addText(result, "p", error.name === "AbortError" ? "分析等待超时。你的问题已保留，请稍后重试。" : `${error.message}。你的问题已保留，请稍后重试。`, "result-error");
    } finally {
      clearTimeout(timeout);
      submit.disabled = false;
      submit.innerHTML = "生成理论分析 <span aria-hidden=\"true\">→</span>";
      updateSubmit();
    }
  });

  $("#download-report").addEventListener("click", () => downloadMarkdown(activeReport));
  $("#open-report").addEventListener("click", () => {
    if (!activeReport) return;
    renderMarkdown($("#dialog-report"), recordMarkdown(activeReport));
    $("#report-dialog").showModal();
  });
  $("#dialog-download").addEventListener("click", () => downloadMarkdown(activeReport));
  $("#close-report").addEventListener("click", () => $("#report-dialog").close());
  $("#clear-history").addEventListener("click", () => {
    history.splice(0);
    try { localStorage.removeItem(HISTORY_KEY); } catch { /* Ignore unavailable storage. */ }
    renderHistory();
  });

  loadCatalog();
  renderHistory();

  if (window.gsap && window.ScrollTrigger) {
    gsap.registerPlugin(ScrollTrigger);
    gsap.matchMedia().add("(prefers-reduced-motion: no-preference)", () => {
      gsap.from(".theory-hero-copy > *", {
        opacity: 0, y: 14, stagger: .07, duration: .48, ease: "power3.out",
        clearProps: "opacity,transform", delay: .08,
      });
      gsap.to(".theory-hero-stage", {
        scale: 1.13, yPercent: -6, ease: "none",
        scrollTrigger: { trigger: ".theory-hero", start: "top top", end: "70% top", scrub: true },
      });
      gsap.to(".theory-hero h1", {
        y: 20, ease: "none",
        scrollTrigger: { trigger: ".theory-hero", start: "top top", end: "55% top", scrub: true },
      });
      for (const [selector, trigger] of [
        [".theory-idea-copy", ".theory-idea"],
        [".theory-sequence article", ".theory-sequence"],
        [".capability", ".capability-grid"],
        [".capability-bridge", ".capability-bridge"],
        [".test-form", ".test-form"],
        [".test-result", ".test-result"],
      ]) {
        gsap.from(selector, {
          opacity: 0, y: 22, stagger: .065, duration: .62, ease: "power3.out",
          clearProps: "opacity,transform",
          scrollTrigger: { trigger, start: "top 86%", once: true },
        });
      }
      gsap.fromTo(".sequence-line i", { scaleX: 0 }, {
        scaleX: 1, ease: "none",
        scrollTrigger: { trigger: ".theory-sequence", start: "top 75%", end: "bottom 62%", scrub: true },
      });
    });
  }
})();
