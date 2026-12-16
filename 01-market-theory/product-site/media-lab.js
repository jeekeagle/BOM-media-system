const form = document.querySelector("#media-lab-form");
const submit = document.querySelector("#media-generate");
const status = document.querySelector("#media-lab-status");
const rail = document.querySelector("#media-rail");
const preview = document.querySelector("#media-preview");
const empty = document.querySelector(".empty-preview");
const actions = document.querySelector("#toolbar-actions");
const presentation = document.querySelector("#presentation-dialog");
const presentationFrame = document.querySelector("#presentation-frame");
const presentationTitle = document.querySelector("#presentation-title");
const presentButton = document.querySelector("#present-media");
const closePresentation = document.querySelector("#close-presentation");
const downloadButton = document.querySelector("#download-media");
const designInput = form.elements.design;
const goalInput = form.elements.goal;
const typeInfo = {
  brief: ["情境简报", "准备"],
  decision_sheet: ["决策记录单", "实践"],
  theory_card: ["理论证据卡", "实践"],
  test_prompt: ["独立迁移测试", "测试"],
  debrief_template: ["学习复盘页", "复盘"],
};
let media = [];
const PREVIEW_WIDTH = 1180;
let selected = 0;
let downloadUrl = "";
let presentationOpener = null;

function setStatus(message, kind = "") {
  status.textContent = message;
  status.dataset.state = kind;
}

function setCount() {
  document.querySelector("#input-count").textContent = designInput.value.length + " / 1600";
}
setCount();
designInput.addEventListener("input", setCount);

function safeFilename(item, index) {
  const info = typeInfo[item.media_type] || ["课堂介质", item.stage || "课堂"];
  const title = item.content?.title || info[0];
  return (String(index + 1).padStart(2, "0") + "-" + info[0] + "-" + title)
    .replace(/[\\/:*?"<>|]/g, "-").slice(0, 80) + ".html";
}

function updateDownload() {
  const item = media[selected];
  if (!item) return;
  if (downloadUrl) URL.revokeObjectURL(downloadUrl);
  downloadUrl = URL.createObjectURL(new Blob([item.html], { type: "text/html;charset=utf-8" }));
  downloadButton.onclick = () => {
    const anchor = document.createElement("a");
    anchor.href = downloadUrl;
    anchor.download = safeFilename(item, selected);
    anchor.click();
  };
}

function selectMedia(index, focus = false) {
  const item = media[index];
  if (!item) return;
  selected = index;
  const info = typeInfo[item.media_type] || ["课堂介质", item.stage || "课堂"];
  rail.querySelectorAll(".media-choice").forEach((button, buttonIndex) => {
    const active = buttonIndex === index;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    if (active && focus) button.focus({ preventScroll: true });
  });
  document.querySelector("#preview-name").textContent = item.content?.title || info[0];
  document.querySelector("#preview-stage").textContent = info[1] + "阶段";
  document.querySelector("#media-counter").textContent = String(index + 1).padStart(2, "0") + " / " + String(media.length).padStart(2, "0");
  preview.srcdoc = item.html.replace(
    "</head>",
    `<style>html{overflow-x:hidden}body{min-height:100vh}@media(max-width:1050px){html{width:${PREVIEW_WIDTH}px;margin:0 auto}body{width:${PREVIEW_WIDTH}px;margin:0 auto}}</style></head>`,
  );
  preview.hidden = false;
  empty.hidden = true;
  preview.animate?.([{ opacity: .45, transform: "translateY(7px)" }, { opacity: 1, transform: "none" }], { duration: 500, easing: "cubic-bezier(.16,1,.3,1)" });
  updateDownload();
}

function render(items, source) {
  media = items.filter((item) => typeof item.html === "string" && item.html.length);
  if (!media.length) throw new Error("生成服务没有返回可展示的 HTML 介质。");
  rail.replaceChildren();
  media.forEach((item, index) => {
    const info = typeInfo[item.media_type] || ["课堂介质", item.stage || "课堂"];
    const button = document.createElement("button");
    button.type = "button";
    button.className = "media-choice";
    button.setAttribute("aria-selected", "false");
    button.setAttribute("role", "tab");
    const number = document.createElement("span");
    number.className = "choice-index";
    number.textContent = String(index + 1).padStart(2, "0");
    const body = document.createElement("span");
    body.className = "choice-body";
    const title = document.createElement("strong");
    title.className = "choice-title";
    title.textContent = info[0];
    const stage = document.createElement("span");
    stage.className = "choice-stage";
    stage.textContent = info[1];
    body.append(title, stage);
    const mark = document.createElement("span");
    mark.className = "choice-mark";
    mark.textContent = "→";
    button.append(number, body, mark);
    button.addEventListener("click", () => selectMedia(index));
    button.addEventListener("keydown", (event) => {
      if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      const next = (index + (["ArrowDown", "ArrowRight"].includes(event.key) ? 1 : -1) + media.length) % media.length;
      selectMedia(next, true);
    });
    rail.append(button);
  });
  document.querySelector("#output-subtitle").textContent = "已生成 " + media.length + " 件，可逐件审阅";
  document.querySelector("#source-label").textContent = "内容来源：" + (source || "本次生成");
  actions.hidden = false;
  selectMedia(0);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!form.reportValidity()) return;
  const payload = Object.fromEntries(new FormData(form));
  for (const key of Object.keys(payload)) payload[key] = payload[key].trim();
  const goalLength = [...payload.goal].length;
  if (goalLength < 8 || goalLength > 240) {
    setStatus("教学目标请控制在 8 至 240 字之间。", "error");
    goalInput.focus();
    return;
  }
  submit.disabled = true;
  submit.querySelector(".button-label").textContent = "正在生成介质…";
  setStatus("正在组织课堂阶段并生成 HTML 介质，请稍候。", "loading");
  try {
    const response = await fetch("/api/demo/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || "生成服务暂时不可用，请稍后重试。");
    render(body.media || [], body.source_summary);
    setStatus("生成完成。可逐件预览、全屏演示或下载 HTML。", "success");
  } catch (error) {
    setStatus(error.message || "连接生成服务失败，请稍后重试。", "error");
  } finally {
    submit.disabled = false;
    submit.querySelector(".button-label").textContent = "生成整套教学介质";
  }
});

presentButton.addEventListener("click", () => {
  const item = media[selected];
  if (!item) return;
  presentationOpener = presentButton;
  presentationTitle.textContent = item.content?.title || "教学介质";
  presentationFrame.srcdoc = item.html;
  presentation.showModal();
  closePresentation.focus();
});
closePresentation.addEventListener("click", () => presentation.close());
presentation.addEventListener("click", (event) => {
  if (event.target === presentation) presentation.close();
});
presentation.addEventListener("close", () => {
  presentationFrame.removeAttribute("srcdoc");
  presentationOpener?.focus();
});
window.addEventListener("beforeunload", () => {
  if (downloadUrl) URL.revokeObjectURL(downloadUrl);
});
