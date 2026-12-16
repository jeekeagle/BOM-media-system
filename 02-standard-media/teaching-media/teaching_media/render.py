from html import escape

from .schema import Copy

TYPE_META = {
    "brief": ("课前准备", "01", "情境 · 任务 · 交付"),
    "decision_sheet": ("实践记录", "02", "判断 · 证据 · 验证"),
    "theory_card": ("理论与证据", "03", "概念 · 观察 · 解释"),
    "test_prompt": ("独立测试", "04", "迁移 · 作答 · 提交"),
    "debrief_template": ("学习复盘", "05", "回看 · 修订 · 迁移"),
    "hint_card": ("过程提示", "↗", "观察 · 下一步"),
    "evidence_feedback": ("提交后复盘", "↗", "证据 · 反思 · 行动"),
}


def _blocks(content: Copy) -> list[tuple[str | None, str]]:
    blocks: list[tuple[str | None, str]] = []
    for text in content.paragraphs:
        label, separator, body = text.partition("：")
        if not separator:
            label, separator, body = text.partition(":")
        if separator and len(label) <= 14:
            blocks.append((label.strip(), body.strip()))
        else:
            blocks.append((None, text))
    return blocks


def _block_html(block: tuple[str | None, str], index: int, *, empty: str = "请结合情境填写") -> str:
    label, body = block
    safe_body = escape(body)
    if label:
        return (
            f'<article class="block"><div class="block-head"><span>{index:02d}</span>'
            f'<h2>{escape(label)}</h2></div><p>{safe_body}</p></article>'
        )
    return (
        f'<article class="block block-plain"><div class="block-head"><span>{index:02d}</span></div>'
        f'<p>{safe_body}</p></article>'
    )


def _base_styles() -> str:
    return r"""
    :root {
      color-scheme: light; --ink: #172436; --muted: #5c6877; --paper: #fbfcfe;
      --line: rgba(31, 54, 79, .14); --steel: #33517a; --steel-soft: #e8eef5;
      --champagne: #d8b77c; --champagne-soft: #f6eddd;
      font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", system-ui, sans-serif;
      color: var(--ink); background: #eaf0f5;
    }
    * { box-sizing: border-box; }
    body { min-height: 100vh; margin: 0; padding: clamp(16px, 4vw, 56px); background:
      radial-gradient(circle at 12% 4%, rgba(255,255,255,.95), transparent 34%),
      radial-gradient(circle at 92% 18%, rgba(124,156,196,.33), transparent 45%),
      linear-gradient(145deg, #f7f9fb, #dce6ef); }
    .sheet { position: relative; display: flex; flex-direction: column; max-width: 1120px; min-height: 760px;
      margin: auto; overflow: hidden; border: 1px solid rgba(255,255,255,.72); border-radius: 32px;
      background: rgba(255,255,255,.76); box-shadow: 0 32px 84px rgba(30,48,69,.16),
      inset 0 1px 0 rgba(255,255,255,.9); backdrop-filter: blur(40px) saturate(180%); }
    .sheet::before { position: absolute; inset: 0; pointer-events: none; content: "";
      background: linear-gradient(145deg, rgba(255,255,255,.46), transparent 35%),
      radial-gradient(circle at 88% 12%, rgba(124,156,196,.13), transparent 30%); }
    .masthead { position: relative; display: flex; align-items: center; justify-content: space-between;
      gap: 16px; padding: 24px clamp(28px, 5vw, 64px); border-bottom: 1px solid var(--line);
      color: var(--muted); font-size: 13px; letter-spacing: .06em; }
    .brand { display: inline-flex; align-items: center; gap: 10px; color: var(--ink); font-weight: 700; }
    .brand-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--champagne);
      box-shadow: 0 0 0 5px rgba(216,183,124,.19); }
    .hero { position: relative; padding: clamp(42px, 7vw, 78px) clamp(28px, 6vw, 76px) 42px; }
    .hero-meta { display: flex; align-items: center; gap: 12px; color: #8b6a2f; font-size: 13px; font-weight: 700; }
    .hero-meta::before { width: 32px; height: 1px; background: var(--champagne); content: ""; }
    h1 { max-width: 820px; margin: 16px 0 14px; font-family: "STSong", "Songti SC", Georgia, serif;
      font-size: clamp(36px, 6vw, 64px); font-weight: 600; line-height: 1.2; letter-spacing: -.035em; }
    .rhythm { margin: 0; color: var(--muted); font-size: 14px; }
    .content { position: relative; flex: 1; padding: 0 clamp(28px, 6vw, 76px) 28px; }
    .use-note { position: relative; display: grid; grid-template-columns: auto 1fr; gap: 16px; align-items: start;
      margin: 10px clamp(28px, 6vw, 76px) 30px; padding: 18px 22px; border: 1px solid rgba(216,183,124,.45);
      border-radius: 18px; background: rgba(246,237,221,.6); color: #604d2b; font-size: 14px; line-height: 1.7; }
    .use-note strong { color: #8b6a2f; }
    .folio { position: relative; display: flex; justify-content: space-between; gap: 18px;
      padding: 18px clamp(28px, 6vw, 76px); border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; }
    .block-head { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
    .block-head span { color: #9a7a43; font: 700 12px/1.5 system-ui, sans-serif; letter-spacing: .08em; }
    .block-head h2 { margin: 0; color: var(--steel); font-size: 16px; }
    .block p { margin: 0; color: #2f3d4d; font-size: 16px; line-height: 1.85; white-space: pre-wrap; }
    .answer-line { display: block; min-height: 44px; margin-top: 12px; border-bottom: 1px dashed rgba(51,81,122,.32); }
    @media (max-width: 600px) {
      body { padding: 0; } .sheet { min-height: 100vh; border-radius: 0; border: 0; }
      .masthead { padding: 18px 22px; } .masthead > span:last-child { display: none; }
      .hero { padding: 36px 22px 28px; } .content { padding: 0 22px 20px; }
      .use-note { grid-template-columns: 1fr; margin: 8px 22px 24px; }
      .folio { padding: 16px 22px; } .folio span:last-child { display: none; }
    }
    @media print {
      @page { size: A4; margin: 0; } body { padding: 0; background: #fff; }
      .sheet { max-width: none; min-height: 297mm; border: 0; border-radius: 0; box-shadow: none; background: #fff; }
    }
    """


def _shell(content: Copy, media_type: str, recommendation: str, styles: str, body: str, foot: str) -> str:
    eyebrow, number, rhythm = TYPE_META.get(media_type, ("教学介质", "01", "理解 · 判断 · 行动"))
    safe_title = escape(content.title)
    recommendation_markup = (
        f'<aside class="use-note"><strong>课堂使用</strong><span>{escape(recommendation)}</span></aside>'
        if recommendation else ""
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
  <meta name="theme-color" content="#eaf0f5">
  <title>{safe_title}</title>
  <style>{_base_styles()}{styles}</style>
</head>
<body data-media-type="{escape(media_type or 'general')}">
  <main class="sheet">
    <header class="masthead"><span class="brand"><span class="brand-dot"></span>营小理 · 虚拟教学实验</span><span>{escape(eyebrow)} · {number}</span></header>
    <section class="hero"><div class="hero-meta">{escape(eyebrow)}</div><h1>{safe_title}</h1><p class="rhythm">{escape(rhythm)}</p></section>
    {body}
    {recommendation_markup}
    <footer class="folio"><span>标准化教学介质 · HTML</span><span>{escape(foot)}</span></footer>
  </main>
</body>
</html>"""


def _brief(content: Copy, recommendation: str) -> str:
    styles = r"""
    .brief-layout { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(250px, .75fr); gap: 24px; }
    .brief-main { display: grid; gap: 16px; }
    .brief-main .block { padding: 24px 26px; border: 1px solid var(--line); border-radius: 22px; background: rgba(255,255,255,.62); }
    .brief-aside { display: grid; align-content: start; gap: 16px; padding: 26px; border-radius: 24px;
      background: linear-gradient(160deg, #243b5b, #33517a); color: #fff; box-shadow: 0 18px 40px rgba(35,59,90,.24); }
    .brief-aside h2 { margin: 0 0 12px; font: 600 20px/1.4 Georgia, serif; }
    .brief-aside p { margin: 0 0 18px; color: rgba(255,255,255,.78); font-size: 14px; line-height: 1.75; white-space: pre-wrap; }
    .brief-aside .aside-label { color: #f3dca8; font-size: 12px; font-weight: 700; }
    @media (max-width: 760px) { .brief-layout { grid-template-columns: 1fr; } }
    """
    blocks = _blocks(content)
    main = "".join(_block_html(block, index) for index, block in enumerate(blocks[:3], 1))
    if len(blocks) > 3:
        aside = "".join(
            f'<div class="aside-block"><span class="aside-label">{escape(label or f"补充 {i}")}</span><p>{escape(body)}</p></div>'
            for i, (label, body) in enumerate(blocks[3:], 4)
        )
    else:
        aside = '<span class="aside-label">本课任务</span><p>阅读情境，确认角色与交付要求，再进入实践判断。</p>'
    body = f'<div class="content brief-layout"><div class="brief-main">{main}</div><aside class="brief-aside">{aside}</aside></div>'
    return _shell(content, "brief", recommendation, styles, body, "先理解情境，再进入任务")


def _decision(content: Copy, recommendation: str) -> str:
    styles = r"""
    .decision-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
    .decision-grid .block { min-height: 170px; padding: 22px 24px; border: 1px solid var(--line); border-radius: 22px;
      background: rgba(255,255,255,.68); }
    .decision-grid .block:nth-child(1), .decision-grid .block:nth-child(4) { background: rgba(232,238,245,.72); }
    .decision-grid .block p { min-height: 82px; }
    .writing { margin-top: 15px; padding-top: 13px; border-top: 1px dashed rgba(51,81,122,.28); color: var(--muted); font-size: 12px; }
    .writing span { display: block; min-height: 22px; margin-top: 8px; border-bottom: 1px solid rgba(51,81,122,.18); }
    @media (max-width: 680px) { .decision-grid { grid-template-columns: 1fr; } }
    """
    blocks = _blocks(content)
    cards = []
    for index, block in enumerate(blocks, 1):
        cards.append(_block_html(block, index).replace("</article>", '<div class="writing">记录你的判断或证据<span></span><span></span></div></article>'))
    if not cards:
        cards.append('<article class="block"><p>请根据情境记录判断、证据、替代方案和验证步骤。</p></article>')
    body = f'<div class="content"><div class="decision-grid">{"".join(cards)}</div></div>'
    return _shell(content, "decision_sheet", recommendation, styles, body, "判断 · 证据 · 替代方案 · 验证")


def _theory(content: Copy, recommendation: str) -> str:
    styles = r"""
    .theory-layout { display: grid; grid-template-columns: .82fr 1.18fr; gap: 18px; align-items: stretch; }
    .theory-lead { display: flex; flex-direction: column; justify-content: space-between; min-height: 280px; padding: 28px;
      border-radius: 24px; background: linear-gradient(155deg, #eef3f8, #dbe6f0); border: 1px solid rgba(124,156,196,.3); }
    .theory-lead .block-head { margin-bottom: 16px; } .theory-lead p { font: 20px/1.75 "STSong", "Songti SC", Georgia, serif; }
    .theory-lead .lead-mark { align-self: flex-end; color: #b18a49; font: 600 54px/1 Georgia, serif; opacity: .55; }
    .theory-list { display: grid; gap: 12px; }
    .theory-list .block { padding: 19px 22px; border: 1px solid var(--line); border-radius: 18px; background: rgba(255,255,255,.68); }
    .theory-list .block:nth-child(even) { background: rgba(246,237,221,.48); }
    @media (max-width: 760px) { .theory-layout { grid-template-columns: 1fr; } .theory-lead { min-height: 190px; } }
    """
    blocks = _blocks(content)
    lead = blocks[0] if blocks else (None, content.title)
    rest = blocks[1:] if len(blocks) > 1 else [(None, "用概念解释观察，用证据检验解释，并明确适用边界。")]
    lead_html = _block_html(lead, 1) + '<span class="lead-mark" aria-hidden="true">↗</span>'
    rest_html = "".join(_block_html(block, index) for index, block in enumerate(rest, 2))
    body = (
        f'<div class="content theory-layout"><section class="theory-lead">{lead_html}</section>'
        f'<div class="theory-list">{rest_html}</div></div>'
    )
    return _shell(content, "theory_card", recommendation, styles, body, "概念 · 机制 · 证据 · 边界")


def _test(content: Copy, recommendation: str) -> str:
    styles = r"""
    .test-layout { display: grid; gap: 16px; }
    .test-layout .block { position: relative; padding: 24px 28px 24px 74px; border: 1px solid var(--line); border-radius: 22px;
      background: rgba(255,255,255,.7); }
    .test-layout .block .block-head { margin-bottom: 8px; } .test-layout .block .block-head span { position: absolute; left: 25px;
      top: 24px; display: grid; width: 34px; height: 34px; place-items: center; border-radius: 50%; background: var(--champagne-soft);
      color: #8b6a2f; }
    .test-layout .block:last-child { background: rgba(232,238,245,.78); }
    .test-layout .block:last-child::after { position: absolute; right: 24px; bottom: 20px; color: rgba(51,81,122,.45);
      content: "独立完成 · 提交后再对照反馈"; font-size: 12px; }
    @media (max-width: 560px) { .test-layout .block { padding: 20px 20px 20px 62px; } .test-layout .block .block-head span { left: 17px; top: 20px; } }
    """
    blocks = _blocks(content)
    cards = "".join(_block_html(block, index) for index, block in enumerate(blocks, 1))
    if not blocks:
        cards = '<article class="block"><p>请阅读新材料，独立完成判断，并提交你的证据与验证方案。</p></article>'
    body = f'<div class="content"><div class="test-layout">{cards}</div></div>'
    return _shell(content, "test_prompt", recommendation, styles, body, "独立迁移测试 · 不提前展示答案")


def _debrief(content: Copy, recommendation: str) -> str:
    styles = r"""
    .debrief-track { position: relative; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
    .debrief-track::before { position: absolute; left: 31px; top: 28px; bottom: 28px; width: 1px; background: rgba(51,81,122,.2); content: ""; }
    .debrief-track .block { position: relative; padding: 22px 24px 22px 64px; border: 1px solid var(--line); border-radius: 22px;
      background: rgba(255,255,255,.68); }
    .debrief-track .block .block-head { margin-bottom: 9px; } .debrief-track .block .block-head span { position: absolute; z-index: 1;
      left: 17px; top: 22px; display: grid; width: 28px; height: 28px; place-items: center; border: 5px solid #edf3f8;
      border-radius: 50%; background: var(--steel); color: #fff; font-size: 10px; }
    .debrief-track .block p { min-height: 66px; } .debrief-track .block::after { display: block; min-height: 28px; margin-top: 12px;
      border-bottom: 1px dashed rgba(51,81,122,.28); content: ""; }
    @media (max-width: 680px) { .debrief-track { grid-template-columns: 1fr; } }
    """
    blocks = _blocks(content)
    cards = "".join(_block_html(block, index) for index, block in enumerate(blocks, 1))
    if not blocks:
        cards = '<article class="block"><p>回看初始判断，对照反馈，记录修订与下一次迁移计划。</p></article>'
    body = f'<div class="content"><div class="debrief-track">{cards}</div></div>'
    return _shell(content, "debrief_template", recommendation, styles, body, "回看初判 · 对照反馈 · 修订 · 迁移")


def _generic(content: Copy, media_type: str, recommendation: str) -> str:
    styles = r"""
    .generic-list { display: grid; gap: 14px; }
    .generic-list .block { padding: 22px 24px; border: 1px solid var(--line); border-radius: 20px; background: rgba(255,255,255,.68); }
    """
    blocks = "".join(_block_html(block, index) for index, block in enumerate(_blocks(content), 1))
    body = f'<div class="content"><div class="generic-list">{blocks}</div></div>'
    return _shell(content, media_type, recommendation, styles, body, "围绕证据形成判断，再走向行动")


def render_html(
    content: Copy,
    *,
    label: str = "教学介质",
    media_type: str = "",
    recommendation: str = "",
) -> str:
    renderers = {
        "brief": _brief,
        "decision_sheet": _decision,
        "theory_card": _theory,
        "test_prompt": _test,
        "debrief_template": _debrief,
    }
    renderer = renderers.get(media_type)
    if renderer:
        return renderer(content, recommendation)
    return _generic(content, media_type or label, recommendation)
