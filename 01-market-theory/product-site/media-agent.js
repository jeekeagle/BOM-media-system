const form = document.querySelector("#media-agent-form");
const submit = form?.querySelector('[type="submit"]');
const status = document.querySelector("#ma-status");
const results = document.querySelector("#ma-results");
const tabs = document.querySelector("#ma-result-tabs");
const frame = document.querySelector("#ma-preview-frame");
const previewTitle = document.querySelector("#ma-preview-title");
const previewStage = document.querySelector("#ma-preview-stage");
const empty = document.querySelector("#ma-preview-empty");
const typeInfo = {
  brief: ["情境简报", "准备"],
  decision_sheet: ["实践记录单", "实践"],
  theory_card: ["理论证据卡", "实践"],
  test_prompt: ["独立迁移测试", "测试"],
  debrief_template: ["学习复盘页", "复盘"],
};
let currentMedia = [];
const PREVIEW_WIDTH = 980;

function setStatus(message, kind = "") {
  status.textContent = message;
  status.dataset.state = kind;
}

function showMedia(item, button, index) {
  tabs.querySelectorAll("button").forEach((tab) => {
    tab.setAttribute("aria-selected", String(tab === button));
  });
  frame.srcdoc = item.html.replace(
    "</head>",
    `<style>html{overflow-x:hidden}body{min-height:100vh}@media(max-width:900px){html{width:${PREVIEW_WIDTH}px;margin:0 auto}body{width:${PREVIEW_WIDTH}px;margin:0 auto}}</style></head>`,
  );
  frame.hidden = false;
  empty.hidden = true;
  previewTitle.textContent = item.content?.title || typeInfo[item.media_type]?.[0] || "教学介质";
  previewStage.textContent = `${typeInfo[item.media_type]?.[1] || item.stage || "课堂"} · ${String(index + 1).padStart(2, "0")} / ${currentMedia.length}`;
  let link = document.querySelector("#ma-download");
  if (!link) {
    link = document.createElement("a");
    link.id = "ma-download";
    link.className = "ma-download";
    link.textContent = "下载 HTML ↓";
    document.querySelector(".ma-preview-label").append(link);
  }
  const blob = new Blob([item.html], { type: "text/html;charset=utf-8" });
  if (link.dataset.url) URL.revokeObjectURL(link.dataset.url);
  link.dataset.url = URL.createObjectURL(blob);
  link.href = link.dataset.url;
  link.download = (
    `${String(index + 1).padStart(2, "0")}-${typeInfo[item.media_type]?.[0] || "教学介质"}-${item.content?.title || "内容"}`
      .replace(/[\\/:*?"<>|]/g, "-").slice(0, 48) + ".html"
  );
}

function render(items, source) {
  currentMedia = items.filter((item) => typeof item.html === "string" && item.html.length);
  tabs.replaceChildren();
  currentMedia.forEach((item, index) => {
    const info = typeInfo[item.media_type] || ["课堂介质", item.stage || "课堂"];
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ma-result-tab";
    button.setAttribute("aria-selected", "false");
    button.setAttribute("aria-label", `${info[0]}，${info[1]}阶段`);
    const number = document.createElement("span");
    number.textContent = String(index + 1).padStart(2, "0");
    const title = document.createElement("strong");
    title.textContent = info[0];
    const stage = document.createElement("small");
    stage.textContent = info[1];
    button.append(number, title, stage);
    button.addEventListener("click", () => showMedia(item, button, index));
    tabs.append(button);
  });
  if (!currentMedia.length) throw new Error("生成服务没有返回可展示的 HTML 介质。");
  document.querySelector("#ma-source").textContent = source || "本次生成";
  document.querySelector("#ma-results-title").textContent = `已生成 ${currentMedia.length} 件教学介质`;
  results.hidden = false;
  showMedia(currentMedia[0], tabs.querySelector("button"), 0);
}

const designInput = form.elements.design;
document.querySelector("#ma-input-count").textContent = `${designInput.value.length} / 1600`;
designInput.addEventListener("input", () => {
  document.querySelector("#ma-input-count").textContent = `${designInput.value.length} / 1600`;
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!form.reportValidity()) return;
  const payload = Object.fromEntries(new FormData(form));
  for (const key of Object.keys(payload)) payload[key] = payload[key].trim();
  const goalLength = [...payload.goal].length;
  if (goalLength < 8 || goalLength > 240) {
    setStatus("教学目标请控制在 240 字以内。", "error");
    form.elements.goal.focus();
    return;
  }
  submit.disabled = true;
  submit.querySelector("span").textContent = "正在生成…";
  setStatus("正在组织课堂阶段并生成 HTML 介质，请稍候。", "loading");
  try {
    const response = await fetch("/api/demo/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || "生成暂时不可用，请稍后重试。");
    render(body.media || [], body.source_summary);
    setStatus("生成完成。可切换预览并下载单件 HTML。", "success");
    results.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    setStatus(error.message || "连接生成服务失败，请稍后重试。", "error");
  } finally {
    submit.disabled = false;
    submit.querySelector("span").textContent = "生成教学介质";
  }
});

document.querySelector("#ma-back").addEventListener("click", () => {
  results.hidden = true;
  form.scrollIntoView({ behavior: "smooth", block: "center" });
  form.elements.topic.focus({ preventScroll: true });
});

window.addEventListener("pagehide", () => {
  document.querySelectorAll("#ma-download").forEach((link) => {
    if (link.dataset.url) URL.revokeObjectURL(link.dataset.url);
  });
});
