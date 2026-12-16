const menuButton = document.querySelector(".menu-toggle");
const navigation = document.querySelector(".site-nav");
const mobileLayout = window.matchMedia("(max-width: 660px)");

function setMenu(open) {
  menuButton.setAttribute("aria-expanded", String(open));
  menuButton.setAttribute("aria-label", open ? "关闭导航" : "打开导航");
  navigation.classList.toggle("is-open", open);
}

menuButton.addEventListener("click", () => {
  setMenu(menuButton.getAttribute("aria-expanded") === "false");
});

document.querySelector(".site-header").addEventListener("keydown", (event) => {
  if (event.key === "Escape" && menuButton.getAttribute("aria-expanded") === "true") {
    setMenu(false);
    menuButton.focus();
  }
});

navigation.addEventListener("click", (event) => {
  if (event.target.closest("a")) setMenu(false);
});
mobileLayout.addEventListener("change", () => setMenu(false));

const detailContent = {
  people: {
    title: "数字人群模拟",
    points: [
      ["研究设计", "按预算和保障需求等维度分层，指定每组材料、问题和比较条件。"],
      ["分组报告", "保留选择、有效回答数、人群与方案版本、模拟来源及条件。"],
      ["证据边界", "模拟用于预试与筛选假设。真实销量、愿付价格和因果效应需要外部证据。"],
    ],
  },
  theory: {
    title: "理论专家扮演",
    points: [
      ["咨询时机", "首轮反馈后，学生按教师设定调用理论支持。"],
      ["分析结果", "列出竞争解释、机制、适用条件、预测和复测建议。"],
      ["复测评价", "教师核对学生的预测、对照条件和改变判断的依据。理论目录待学术审核。"],
    ],
  },
  media: {
    title: "成套教学介质",
    points: [
      ["备课与发布", "教师按教学节点审阅简报、工作表、理论卡、迁移任务和复盘模板。"],
      ["练习与测评", "练习可提供提示。独立测评使用统一材料，工作台根据锁定答卷生成反馈，按测试规则开放。"],
      ["来源与版本", "工作台记录发布版本，区分模板生成、模型生成和教师修订。课堂联动由宿主负责。"],
    ],
  },
};

const detailDialog = document.querySelector("#detail-dialog");
let detailOpener;

for (const button of document.querySelectorAll("[data-detail]")) {
  button.addEventListener("click", () => {
    const content = detailContent[button.dataset.detail];
    detailOpener = button;
    document.querySelector("#detail-title").textContent = content.title;
    const points = content.points.map(([label, value]) => {
      const item = document.createElement("div");
      const term = document.createElement("dt");
      const detail = document.createElement("dd");
      term.textContent = label;
      detail.textContent = value;
      item.append(term, detail);
      return item;
    });
    document.querySelector("#detail-points").replaceChildren(...points);
    detailDialog?.showModal();
  });
}

detailDialog?.querySelector(".dialog-close")?.addEventListener("click", () => detailDialog.close());
detailDialog?.addEventListener("click", (event) => {
  if (event.target === detailDialog) detailDialog.close();
});
detailDialog?.addEventListener("close", () => detailOpener?.focus());

const roleTabs = Array.from(document.querySelectorAll(".role-tabs [role='tab']"));
const roleList = document.querySelector(".role-tabs");
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

function placeRoleIndicator(activeTab = roleTabs.find(tab => tab.getAttribute("aria-selected") === "true")) {
  roleList.style.setProperty("--tab-offset", `${activeTab.offsetLeft}px`);
  roleList.style.setProperty("--tab-bottom", `${roleList.clientHeight - activeTab.offsetTop - activeTab.offsetHeight}px`);
  roleList.style.setProperty("--tab-width", `${activeTab.offsetWidth}px`);
}

function animatePanel(panel) {
  if (reduceMotion.matches || !window.gsap) return;
  gsap.fromTo(panel, { opacity: 0.35, y: 7 }, {
    opacity: 1, y: 0, duration: 0.24, ease: "power2.out", overwrite: true, clearProps: "opacity,transform",
  });
}

function activateRole(activeTab, moveFocus) {
  const changed = activeTab.getAttribute("aria-selected") !== "true";
  for (const tab of roleTabs) {
    const selected = tab === activeTab;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    document.getElementById(tab.getAttribute("aria-controls")).hidden = !selected;
  }
  placeRoleIndicator(activeTab);
  if (changed) animatePanel(document.getElementById(activeTab.getAttribute("aria-controls")));
  if (moveFocus) {
    activeTab.focus({ preventScroll: true });
    activeTab.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
}

for (const tab of roleTabs) {
  tab.addEventListener("click", () => activateRole(tab, false));
}

roleList.addEventListener("keydown", (event) => {
  const index = roleTabs.indexOf(event.target);
  if (index < 0) return;
  let nextIndex = index;
  switch (event.key) {
    case "ArrowRight":
      nextIndex = (index + 1) % roleTabs.length;
      break;
    case "ArrowLeft":
      nextIndex = (index + roleTabs.length - 1) % roleTabs.length;
      break;
    case "Home":
      nextIndex = 0;
      break;
    case "End":
      nextIndex = roleTabs.length - 1;
      break;
    default:
      return;
  }
  event.preventDefault();
  activateRole(roleTabs[nextIndex], true);
});

placeRoleIndicator();
new ResizeObserver(() => placeRoleIndicator()).observe(roleList);
document.fonts.ready.then(() => placeRoleIndicator());

const experimentPanels = [
  document.querySelector("#decision-panel"),
  document.querySelector("#feedback-panel"),
  document.querySelector("#retest-panel"),
];
const experimentSteps = Array.from(document.querySelectorAll(".experiment-steps li"));
const decisionForm = document.querySelector("#decision-form");
const retestForm = document.querySelector("#retest-form");
const result = document.querySelector("#retest-result");

function syncExperimentSubmit(form) {
  form.querySelector("button[type='submit']").disabled = !form.querySelector("input:checked");
}

for (const form of [decisionForm, retestForm]) {
  form.addEventListener("change", () => syncExperimentSubmit(form));
  syncExperimentSubmit(form);
}

function showExperimentStep(step) {
  experimentPanels.forEach((panel, index) => {
    panel.hidden = index !== step;
  });
  experimentSteps.forEach((item, index) => {
    item.classList.toggle("complete", index < step);
    if (index === step) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  });
  const activePanel = experimentPanels[step];
  activePanel.querySelector("h3").focus();
  animatePanel(activePanel);
}

decisionForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const plan = new FormData(decisionForm).get("plan") === "basic" ? "69 元基础版" : "89 元支持版";
  document.querySelector("#decision-note").textContent = `你的推荐：${plan}`;
  showExperimentStep(1);
});

document.querySelector("#start-retest").addEventListener("click", () => showExperimentStep(2));

const retestResults = {
  controlled: {
    title: "复测只改变了人工支持",
    detail: "两版同价。先预测哪个人群的选择率变化更大，再比较分组结果。结论限于所设人群和模拟条件。",
  },
  mixed: {
    title: "复测同时改变了两个变量",
    detail: "价格和权益同时变化，选择差异无法归因。固定价格，只改变人工支持。",
  },
};

retestForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const choice = new FormData(retestForm).get("comparison");
  const outcome = retestResults[choice];
  document.querySelector("#result-title").textContent = outcome.title;
  document.querySelector("#result-detail").textContent = outcome.detail;
  result.dataset.outcome = choice;
  retestForm.querySelector("fieldset").disabled = true;
  retestForm.querySelector("button").disabled = true;
  retestForm.hidden = true;
  result.hidden = false;
  document.querySelector("#result-title").focus();
});

function reopenRetest() {
  result.hidden = true;
  retestForm.hidden = false;
  retestForm.querySelector("fieldset").disabled = false;
  syncExperimentSubmit(retestForm);
}

document.querySelector("#edit-retest").addEventListener("click", () => {
  reopenRetest();
  retestForm.querySelector("input:checked").focus();
});

document.querySelector("#reset-experiment").addEventListener("click", () => {
  decisionForm.reset();
  retestForm.reset();
  syncExperimentSubmit(decisionForm);
  reopenRetest();
  showExperimentStep(0);
});

if (window.gsap && window.ScrollTrigger) {
  gsap.registerPlugin(ScrollTrigger);
  gsap.matchMedia().add("(prefers-reduced-motion: no-preference)", () => {
    if (window.scrollY < 24 && !location.hash) {
      gsap.from(".hero-copy > *", {
        opacity: 0, y: 11, stagger: 0.06, duration: 0.32, ease: "power2.out", clearProps: "opacity,transform",
      });
    }
    gsap.to(".hero-stage", {
      scale: 1.17,
      yPercent: -9,
      ease: "none",
      scrollTrigger: { trigger: ".hero", start: "top top", end: "75% top", scrub: true },
    });
    gsap.to(".hero h1", {
      y: 24,
      ease: "none",
      scrollTrigger: { trigger: ".hero", start: "top top", end: "45% top", scrub: true },
    });
    gsap.fromTo(".cohort .dot-field", { clipPath: "inset(0% 24% 0% 0%)" }, {
      clipPath: "inset(0% 0% 0% 0%)",
      stagger: 0.10,
      duration: 0.54,
      ease: "power3.out",
      scrollTrigger: { trigger: ".cohorts", start: "top 88%", once: true },
    });
    gsap.fromTo(".tree-branches, .tree-leaves", { clipPath: "inset(0% 0% 22% 0%)" }, {
      clipPath: "inset(0% 0% 0% 0%)",
      stagger: 0.13,
      duration: 0.38,
      ease: "power2.out",
      scrollTrigger: { trigger: ".theory-art", start: "top 88%", once: true },
    });
    gsap.from(".media-art .paper", {
      y: 20,
      rotation: -4,
      opacity: 0.72,
      stagger: 0.065,
      duration: 0.5,
      ease: "power3.out",
      scrollTrigger: { trigger: ".media-art", start: "top 88%", once: true },
    });
  });
}

