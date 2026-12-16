import socket
from threading import Thread
from time import monotonic, sleep

import pytest
import uvicorn

from teaching_media.api import create_app
from teaching_media.schema import Copy
from teaching_media.service import TeachingMediaService
from teaching_media.store import Store

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


class BrowserModel:
    feedback_enabled = False

    def prepare(self, lesson, node, types):
        if types != ["brief"]:
            return {}
        return {"brief": Copy(title="新任务简报", paragraphs=["先观察，再解释。"])}


@pytest.fixture
def workbench(tmp_path, request):
    generator = BrowserModel() if getattr(request, "param", False) else None
    app = create_app(TeachingMediaService(Store(tmp_path / "browser.sqlite3"), generator=generator))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="none"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = monotonic() + 10
            while not server.started and worker.is_alive() and monotonic() < deadline:
                sleep(.02)
            assert server.started, "Workbench server did not start"
            with playwright.sync_playwright() as runtime:
                browser = runtime.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 900})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("dialog", lambda dialog: dialog.accept())
                    page.goto(url)
                    yield page
                    assert not errors, errors
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            worker.join(timeout=10)


def generate_candidates(page):
    page.get_by_role("button", name="一键生成课前介质").click()
    playwright.expect(page.locator("#candidates article")).to_have_count(6)


def publish_first_candidate(page):
    candidate = page.locator("#candidates article").first
    candidate.get_by_role("checkbox", name="选用此介质").check()
    page.get_by_role("button", name="发布并进入预演").click()
    playwright.expect(page.locator("#published-list button")).to_have_count(1)


def test_daylight_is_the_only_workspace_theme(workbench):
    page = workbench
    playwright.expect(page.locator("html")).to_have_attribute("data-theme", "light")
    assert page.locator("html").evaluate("(el) => getComputedStyle(el).colorScheme") == "light"
    assert "28 45 66" in page.locator("html").evaluate("(el) => getComputedStyle(el).getPropertyValue('--body')")
    assert page.get_by_role("button", name="切换为夜间模式").count() == 0
    assert page.locator('meta[name="theme-color"]').get_attribute("content") == "#EEF3F8"

    # Ignore a stale preference left by the removed theme switch.
    page.evaluate("localStorage.setItem('teaching-media.theme', 'dark')")
    page.reload()
    playwright.expect(page.locator("html")).to_have_attribute("data-theme", "light")
    assert page.locator("html").evaluate("(el) => getComputedStyle(el).colorScheme") == "light"


def test_teacher_revision_and_placement_survive_reload(workbench):
    page = workbench
    generate_candidates(page)
    candidate = page.locator("#candidates article").first
    candidate.get_by_role("checkbox", name="选用此介质").check()
    candidate.get_by_label("展示方式").select_option("on_demand")
    page.get_by_role("button", name="编辑内容").click()
    page.get_by_label("标题", exact=True).fill("保留教师审阅结果")
    page.get_by_role("button", name="保存为新版本").click()
    playwright.expect(page.frame_locator("#draft-preview").locator("h1")).to_have_text("保留教师审阅结果")

    page.reload()
    playwright.expect(page.get_by_role("heading", name="介质审阅与放置")).to_be_visible()
    playwright.expect(candidate.get_by_role("checkbox", name="选用此介质")).to_be_checked()
    playwright.expect(candidate.get_by_label("展示方式")).to_have_value("on_demand")
    playwright.expect(page.frame_locator("#draft-preview").locator("h1")).to_have_text("保留教师审阅结果")

    publish_first_candidate(page)
    page.reload()
    playwright.expect(page.get_by_role("heading", name="发布预演")).to_be_visible()
    page.get_by_role("button", name="保留教师审阅结果 · 学生按需打开").click()
    playwright.expect(page.frame_locator("#published-preview").locator("h1")).to_have_text("保留教师审阅结果")


@pytest.mark.parametrize("workbench", [True], indirect=True)
def test_compare_and_adopt_regeneration(workbench):
    page = workbench
    generate_candidates(page)
    candidate = page.locator("#candidates article").first
    original_node = candidate.get_by_label("放置节点").input_value()
    candidate.get_by_label("展示方式").select_option("on_demand")
    page.get_by_role("button", name="编辑内容").click()
    page.get_by_label("标题", exact=True).fill("已审阅任务简报")
    page.get_by_role("button", name="保存为新版本").click()
    publish_first_candidate(page)
    page.locator('[data-step="media"]').click()

    regenerate = page.get_by_role("button", name="重新生成")
    dialog = page.get_by_role("dialog", name="对照原介质和新版本")
    for action in ("保留原版", "采用新版本"):
        regenerate.click()
        playwright.expect(dialog.frame_locator("#comparison-original").locator("h1")).to_have_text("已审阅任务简报")
        playwright.expect(dialog.frame_locator("#comparison-new").locator("h1")).to_have_text("新任务简报")
        dialog.get_by_role("button", name=action).click()
        playwright.expect(dialog).to_be_hidden()
        title = "已审阅任务简报" if action == "保留原版" else "新任务简报"
        playwright.expect(page.frame_locator("#draft-preview").locator("h1")).to_have_text(title)
        playwright.expect(candidate.get_by_role("checkbox", name="选用此介质")).to_be_checked()
        playwright.expect(candidate.get_by_label("放置节点")).to_have_value(original_node)
        playwright.expect(candidate.get_by_label("展示方式")).to_have_value("on_demand")

    page.reload()
    playwright.expect(candidate.get_by_role("checkbox", name="选用此介质")).to_be_checked()
    playwright.expect(candidate.get_by_label("展示方式")).to_have_value("on_demand")
    playwright.expect(page.frame_locator("#draft-preview").locator("h1")).to_have_text("新任务简报")
    page.locator('[data-step="rehearsal"]').click()
    page.get_by_role("button", name="已审阅任务简报 · 学生按需打开").click()
    playwright.expect(page.frame_locator("#published-preview").locator("h1")).to_have_text("已审阅任务简报")


def test_regeneration_unavailable_shows_recoverable_error(workbench):
    page = workbench
    generate_candidates(page)
    page.get_by_role("button", name="重新生成").click()
    dialog = page.get_by_role("dialog", name="对照原介质和新版本")
    playwright.expect(dialog.get_by_role("status")).to_contain_text("当前未启用模型")
    playwright.expect(dialog.get_by_role("button", name="采用新版本")).to_be_disabled()
    dialog.get_by_role("button", name="保留原版").click()
    playwright.expect(page.frame_locator("#draft-preview").locator("h1")).to_have_text("任务简报")


def test_mobile_generation_failure_keeps_design_and_preview_can_return(workbench):
    page = workbench
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(reduced_motion="reduce")
    title = page.get_by_label("实验名称")
    title.fill("新品套餐决策")
    page.route("**/v1/drafts", lambda route: route.fulfill(
        status=503, json={"detail": "暂时无法生成，请重试。"},
    ), times=1)
    generate = page.get_by_role("button", name="一键生成课前介质")
    generate.click()
    playwright.expect(page.locator("#notice")).to_have_text("暂时无法生成，请重试。")
    playwright.expect(title).to_have_value("新品套餐决策")
    playwright.expect(generate).not_to_have_attribute("aria-busy", "true")
    assert page.locator("#design .heading").evaluate("(el) => getComputedStyle(el).animationName") == "none"

    generate_candidates(page)
    candidate = page.locator("#candidates article").nth(1)
    preview = candidate.get_by_role("button", name="预览决策工作表（从反馈设计复测）")
    preview.click()
    playwright.expect(page.get_by_role("heading", name="HTML 预览")).to_be_focused()
    playwright.expect(page.frame_locator("#draft-preview").locator("h1")).to_have_text("决策工作表")
    page.get_by_role("button", name="返回候选介质").click()
    playwright.expect(preview).to_be_focused()
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")


def test_rehearsal_resumes_pending_feedback_after_reload(workbench):
    page = workbench
    generate_candidates(page)
    publish_first_candidate(page)

    page.get_by_role("button", name="创建模拟作答").click()
    page.get_by_label("宿主证据信号").select_option("missing_evidence")
    page.get_by_role("button", name="模拟学生求助").click()
    playwright.expect(page.frame_locator("#process-preview").locator("h1")).to_have_text("下一步证据提示")

    page.get_by_label("测试节点").select_option(index=1)
    page.get_by_role("button", name="创建模拟作答").click()
    page.get_by_label("宿主证据信号").select_option("mixed_variables")
    page.get_by_role("button", name="模拟学生求助").click()
    playwright.expect(page.locator("#decision")).to_contain_text("独立测评")
    page.get_by_label("学生作答").fill("第一次同时调整了价格与权益。")
    page.get_by_role("button", name="提交并锁定").click()
    playwright.expect(page.locator("#decision")).to_contain_text("测试结束后开放")
    playwright.expect(page.locator("#process-preview")).to_be_hidden()
    storage = page.evaluate("Object.values(sessionStorage).join(' ')")
    assert "第一次同时调整了价格与权益" not in storage
    page.reload()

    playwright.expect(page.locator("#decision")).to_contain_text("测试结束后开放")
    playwright.expect(page.get_by_role("button", name="提交并锁定")).to_be_disabled()
    page.get_by_role("button", name="结束本场测试").click()
    playwright.expect(page.frame_locator("#process-preview").locator("h1")).to_have_text("提交后复盘")
    page.reload()
    playwright.expect(page.frame_locator("#process-preview").locator("h1")).to_have_text("提交后复盘")
    playwright.expect(page.get_by_role("button", name="创建新的模拟作答")).to_be_disabled()

    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")


def test_lost_submission_response_recovers_the_locked_answer(workbench):
    page = workbench
    generate_candidates(page)
    publish_first_candidate(page)
    page.get_by_label("测试节点").select_option(index=1)
    page.get_by_role("button", name="创建模拟作答").click()
    page.get_by_label("学生作答").fill("已经提交的答卷。")
    receipts = []

    def drop_response(route):
        response = route.fetch()
        assert response.ok
        receipts.append(response.json())
        route.abort()

    page.route("**/v1/attempts/*/events", drop_response, times=1)
    page.get_by_role("button", name="提交并锁定").click()
    playwright.expect(page.locator("#decision")).to_contain_text("本次作答已锁定")
    playwright.expect(page.get_by_role("button", name="提交并锁定")).to_be_disabled()
    playwright.expect(page.locator("#process-preview")).to_be_hidden()
    assert len(receipts) == 1 and receipts[0]["status"] == "pending"
