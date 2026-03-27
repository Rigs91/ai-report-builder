from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_CONNECTOR
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt


OUT_DIR = Path("output/presentation/refined")
PPTX_PATH = OUT_DIR / "AI-First-Report-Builder-Intro-Demo-Refined.pptx"

SLIDE_W = 13.333
SLIDE_H = 7.5

TITLE_FONT = "Georgia"
BODY_FONT = "Segoe UI"
TITLE_FONT_FILE = r"C:\Windows\Fonts\georgiab.ttf"
BODY_FONT_FILE = r"C:\Windows\Fonts\segoeui.ttf"

COLORS = {
    "bg": "F6F2EA",
    "bg_alt": "FBF8F3",
    "ink": "152B2E",
    "ink_soft": "496166",
    "teal": "1E6A64",
    "teal_deep": "113F43",
    "teal_soft": "D6E9E6",
    "amber": "C68421",
    "amber_soft": "F5E2BE",
    "line": "D9D0C1",
    "stone": "857D71",
    "white": "FFFFFF",
    "white_soft": "F2F7F6",
}


def rgb(hex_value: str) -> RGBColor:
    return RGBColor(int(hex_value[0:2], 16), int(hex_value[2:4], 16), int(hex_value[4:6], 16))


def set_bg(slide, color_key: str) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = rgb(COLORS[color_key])


def add_panel(slide, x, y, w, h, fill_key: str, line_key: str | None = None, radius: float | None = None):
    shape = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    if radius is not None:
        try:
            shape.adjustments[0] = radius
        except Exception:
            pass
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(COLORS[fill_key])
    if line_key:
        shape.line.color.rgb = rgb(COLORS[line_key])
        shape.line.width = Pt(1.2)
    else:
        shape.line.fill.background()
    return shape


def add_rect(slide, x, y, w, h, fill_key: str):
    shape = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(COLORS[fill_key])
    shape.line.fill.background()
    return shape


def add_text(
    slide,
    x,
    y,
    w,
    h,
    text,
    *,
    font_name=BODY_FONT,
    font_file=BODY_FONT_FILE,
    size=18,
    color_key="ink",
    bold=False,
    italic=False,
    align=PP_ALIGN.LEFT,
    valign=MSO_ANCHOR.TOP,
    fit=False,
    max_size=None,
    margin=0.02,
    line_spacing=1.1,
):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(margin)
    tf.margin_right = Inches(margin)
    tf.margin_top = Inches(margin)
    tf.margin_bottom = Inches(margin)
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = line_spacing
    run = p.add_run()
    run.text = text
    run.font.name = font_name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = rgb(COLORS[color_key])
    if fit:
        try:
            tf.fit_text(
                font_family=font_name,
                max_size=max_size or size,
                bold=bold,
                italic=italic,
                font_file=font_file,
            )
        except Exception:
            pass
    return box


def add_rule(slide, x, y, w, color_key="line", h=0.02):
    shape = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(COLORS[color_key])
    shape.line.fill.background()
    return shape


def add_badge(slide, x, y, w, text, *, fill_key="teal_soft", color_key="teal_deep"):
    add_panel(slide, x, y, w, 0.42, fill_key, None, 0.18)
    add_text(
        slide,
        x + 0.05,
        y + 0.055,
        w - 0.1,
        0.24,
        text,
        size=10.5,
        color_key=color_key,
        bold=True,
        align=PP_ALIGN.CENTER,
        fit=True,
        max_size=10.5,
    )


def add_bullet_list(slide, x, y, w, items, *, size=17, color_key="ink", accent_key="teal", gap=0.48):
    cursor_y = y
    for item in items:
        add_panel(slide, x, cursor_y + 0.09, 0.12, 0.12, accent_key, None, 0.08)
        add_text(slide, x + 0.22, cursor_y, w - 0.22, 0.32, item, size=size, color_key=color_key, fit=True, max_size=size)
        cursor_y += gap


def add_footer(slide, n: int):
    add_text(slide, 0.55, 7.01, 3.4, 0.2, "AI-First Report Builder | intro / demo", size=10, color_key="stone")
    add_text(slide, 12.45, 7.01, 0.28, 0.2, str(n), size=10, color_key="stone", align=PP_ALIGN.RIGHT)


def add_header(
    slide,
    eyebrow: str,
    title: str,
    subtitle: str,
    *,
    dark=False,
    title_size=28,
    title_h=1.0,
    subtitle_y=1.72,
    subtitle_h=0.62,
):
    ink = "white" if dark else "ink"
    sub = "white_soft" if dark else "ink_soft"
    accent = "amber" if dark else "teal"
    add_text(slide, 0.72, 0.42, 2.5, 0.22, eyebrow.upper(), size=11, color_key=accent, bold=True)
    add_text(
        slide,
        0.72,
        0.78,
        11.2,
        title_h,
        title,
        font_name=TITLE_FONT,
        font_file=TITLE_FONT_FILE,
        size=title_size,
        color_key=ink,
        bold=True,
        fit=True,
        max_size=title_size,
    )
    add_text(slide, 0.72, subtitle_y, 11.0, subtitle_h, subtitle, size=17, color_key=sub, fit=True, max_size=17)


def slide_cover(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "teal_deep")
    add_rect(slide, 0, 0, 0.28, SLIDE_H, "amber")
    add_text(slide, 0.84, 0.55, 2.6, 0.22, "AI REPORTING PLATFORM", size=11, color_key="amber", bold=True)
    add_text(slide, 0.84, 1.0, 6.6, 1.2, "AI-First\nReport Builder", font_name=TITLE_FONT, font_file=TITLE_FONT_FILE, size=30, color_key="white", bold=True, fit=True, max_size=30)
    add_text(
        slide,
        0.86,
        2.45,
        5.8,
        0.9,
        "A trustworthy, local-first workflow that turns messy spreadsheet-shaped data into a polished, deterministic report.",
        size=18,
        color_key="white_soft",
        fit=True,
        max_size=18,
    )
    add_panel(slide, 0.86, 3.55, 5.95, 1.2, "bg_alt", "bg_alt")
    add_text(
        slide,
        1.12,
        3.82,
        5.45,
        0.72,
        "Traditional BI tools make users build reports.\nThis product makes users describe outcomes.",
        font_name=TITLE_FONT,
        font_file=TITLE_FONT_FILE,
        size=21,
        color_key="ink",
        italic=True,
        fit=True,
        max_size=21,
    )
    add_text(slide, 0.86, 5.12, 1.8, 0.2, "Core proof points", size=12, color_key="amber", bold=True)
    badges = ["Trust-first workflow", "Deterministic numbers", "Methodology always visible"]
    for idx, badge in enumerate(badges):
        add_badge(slide, 0.86 + idx * 1.98, 5.42, 1.78, badge, fill_key="teal", color_key="white")
    add_panel(slide, 7.75, 0.58, 4.8, 5.95, "bg_alt", None)
    add_text(slide, 8.1, 1.0, 2.8, 0.26, "Guided product flow", size=17, color_key="ink", bold=True)
    flow = ["Analyze", "Fix", "Model", "Plan", "Report", "Refine"]
    for idx, step in enumerate(flow):
        col = idx % 2
        row = idx // 2
        add_badge(slide, 8.08 + col * 1.95, 1.52 + row * 0.72, 1.7, step, fill_key="teal_soft", color_key="teal_deep")
    add_panel(slide, 8.08, 4.05, 4.15, 2.15, "white", "line")
    add_text(slide, 8.36, 4.3, 3.56, 0.22, "What this deck shows", size=14, color_key="ink", bold=True)
    add_bullet_list(
        slide,
        8.36,
        4.72,
        3.4,
        [
            "The product wedge and who buys first",
            "The full module-by-module workflow",
            "Why the trust boundary matters commercially",
        ],
        size=13,
        color_key="ink_soft",
        accent_key="amber",
        gap=0.44,
    )
    add_footer(slide, 1)


def slide_promise(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Product thesis",
        "Outcome-first reporting instead of chart-first BI",
        "The user brings one dataset and one business outcome. The system owns the path from diagnosis to report.",
    )
    add_panel(slide, 0.82, 2.3, 7.0, 1.15, "white", "line")
    add_text(slide, 1.1, 2.63, 6.4, 0.5, "Give me your data and tell me what outcome you want. I will help you get to a trustworthy report.", font_name=TITLE_FONT, font_file=TITLE_FONT_FILE, size=22, color_key="ink", italic=True, fit=True, max_size=22)
    add_panel(slide, 0.82, 3.8, 3.5, 2.25, "white", "line")
    add_text(slide, 1.06, 4.08, 2.8, 0.24, "Why the category matters", size=15, color_key="teal", bold=True)
    add_bullet_list(
        slide,
        1.06,
        4.46,
        2.9,
        [
            "Structured-first, unstructured-assisted AI reporting",
            "Built for spreadsheet-shaped data, not open-ended BI administration",
            "Optimized for trustworthy outputs, not infinite dashboard flexibility",
        ],
        size=15,
        color_key="ink",
        gap=0.5,
    )
    add_panel(slide, 4.56, 3.8, 3.1, 2.25, "teal_deep", None)
    add_text(slide, 4.86, 4.08, 2.45, 0.22, "Three product rules", size=15, color_key="amber", bold=True)
    add_bullet_list(
        slide,
        4.86,
        4.46,
        2.4,
        [
            "Trust before polish",
            "AI plans; system computes and renders",
            "No blank-canvas builder in the core flow",
        ],
        size=15,
        color_key="white",
        accent_key="amber",
        gap=0.5,
    )
    add_panel(slide, 8.02, 2.3, 4.45, 3.75, "bg_alt", "line")
    add_text(slide, 8.32, 2.62, 3.5, 0.22, "What the user actually wants", size=15, color_key="teal", bold=True)
    add_text(
        slide,
        8.34,
        3.02,
        3.7,
        1.0,
        '"Show the current incident trend, SLA risk, and which queue needs the most attention this week."',
        font_name=TITLE_FONT,
        font_file=TITLE_FONT_FILE,
        size=20,
        color_key="ink",
        italic=True,
        fit=True,
        max_size=20,
    )
    add_rule(slide, 8.32, 4.12, 3.7, "line")
    add_bullet_list(
        slide,
        8.32,
        4.34,
        3.5,
        [
            "The user starts from the outcome, not the chart.",
            "The system turns that request into a guided analytical workflow.",
            "Presentation quality is a product behavior, not an afterthought.",
        ],
        size=15,
        color_key="ink_soft",
        gap=0.48,
    )
    add_footer(slide, 2)


def slide_problem(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Problem",
        "The current path from spreadsheet to report is still too manual",
        "Teams lose time across cleanup, analysis rebuild, narrative translation, and presentation prep.",
    )
    steps = ["Export data", "Clean by hand", "Rebuild analysis", "Rewrite the story", "Recheck numbers"]
    for idx, step in enumerate(steps):
        x = 0.88 + idx * 2.42
        fill = "amber_soft" if idx in (1, 3) else "white"
        add_panel(slide, x, 2.45, 1.9, 0.95, fill, "line")
        add_text(slide, x + 0.16, 2.75, 1.58, 0.24, step, size=14, color_key="ink", bold=True, align=PP_ALIGN.CENTER, fit=True, max_size=14)
        if idx < len(steps) - 1:
            connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x + 1.9), Inches(2.93), Inches(x + 2.3), Inches(2.93))
            connector.line.color.rgb = rgb(COLORS["amber"])
            connector.line.width = Pt(2.6)
    add_panel(slide, 0.88, 4.05, 3.75, 2.02, "white", "line")
    add_text(slide, 1.14, 4.34, 2.9, 0.22, "What goes wrong", size=15, color_key="teal", bold=True)
    add_bullet_list(
        slide,
        1.14,
        4.72,
        3.0,
        [
            "Data quality surprises are discovered too late.",
            "Users rebuild the same logic in every tool.",
            "Context and caveats disappear between steps.",
        ],
        size=15,
        gap=0.44,
    )
    add_panel(slide, 4.82, 4.05, 3.55, 2.02, "teal_deep", None)
    add_text(slide, 5.08, 4.34, 2.5, 0.22, "Why current AI falls short", size=15, color_key="amber", bold=True)
    add_bullet_list(
        slide,
        5.08,
        4.72,
        2.8,
        [
            "It can sound smart without numerical grounding.",
            "It rarely shows what changed in the data.",
            "It does not own the reporting workflow end to end.",
        ],
        size=15,
        color_key="white",
        accent_key="amber",
        gap=0.44,
    )
    add_panel(slide, 8.56, 4.05, 3.9, 2.02, "white", "line")
    add_text(slide, 8.82, 4.34, 2.7, 0.22, "The product wedge", size=15, color_key="teal", bold=True)
    add_bullet_list(
        slide,
        8.82,
        4.72,
        3.1,
        [
            "Messy, reportable operational data",
            "Users who need a trustworthy answer fast",
            "A workflow that should end in a shareable report, not a half-built dashboard",
        ],
        size=15,
        gap=0.44,
    )
    add_footer(slide, 3)


def slide_buyer(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Commercial wedge",
        "The first buyer is the team that needs speed without losing trust",
        "This is a workflow replacement product before it is a broad platform play.",
    )
    add_panel(slide, 0.86, 2.35, 4.0, 3.55, "white", "line")
    add_text(slide, 1.12, 2.66, 2.6, 0.22, "Who buys first", size=15, color_key="teal", bold=True)
    for idx, buyer in enumerate(["Operations leaders", "Product managers", "Analysts who need speed", "Director / VP stakeholders"]):
        add_badge(slide, 1.12 + (idx % 2) * 1.58, 3.08 + (idx // 2) * 0.72, 1.35, buyer, fill_key="teal_soft", color_key="teal_deep")
    add_text(slide, 1.12, 4.68, 3.15, 0.2, "Why they care", size=14, color_key="ink", bold=True)
    add_bullet_list(
        slide,
        1.12,
        5.02,
        3.2,
        [
            "They already have exports; they do not want to become BI-tool builders.",
            "They need a report they can explain, not just a chart they can click.",
        ],
        size=14,
        gap=0.42,
    )
    add_panel(slide, 5.08, 2.35, 3.55, 3.55, "teal_deep", None)
    add_text(slide, 5.34, 2.66, 2.4, 0.22, "Workflow replaced", size=15, color_key="amber", bold=True)
    add_bullet_list(
        slide,
        5.34,
        3.04,
        2.75,
        [
            "Emailing around CSV/XLSX exports",
            "Manual spreadsheet cleanup before analysis",
            "Rebuilding the same charts in BI tools",
            "Rewriting the story in slides or docs",
        ],
        size=14,
        color_key="white",
        accent_key="amber",
        gap=0.46,
    )
    add_panel(slide, 8.86, 2.35, 3.6, 3.55, "white", "line")
    add_text(slide, 9.12, 2.66, 2.6, 0.22, "Why a pilot is worth paying for", size=15, color_key="teal", bold=True)
    add_bullet_list(
        slide,
        9.12,
        3.04,
        2.95,
        [
            "It compresses cleanup, planning, reporting, and narrative handoff into one guided flow.",
            "It preserves methodology so the output is defendable.",
            "It makes default presentation quality part of the product value.",
        ],
        size=14,
        gap=0.46,
    )
    add_footer(slide, 4)


def slide_comparison(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Differentiation",
        "This is not just BI with AI on top",
        "The product wins by owning the workflow from messy dataset to trustworthy report.",
    )
    columns = [("Traditional BI", "white"), ("Copilot-style AI", "white"), ("AI-First Report Builder", "teal_deep")]
    rows = [
        ("User starts from", ["Charts / dashboards", "A prompt, often without structure", "A desired outcome"]),
        ("Trust boundary", ["User-managed", "Often ambiguous", "Explicit AI-vs-deterministic split"]),
        ("Data cleanup", ["Mostly manual", "Often hidden or weak", "Reviewable repair workflow"]),
        ("Output quality", ["Depends on the builder", "Often rough narrative", "Renderer-owned presentation"]),
        ("Methodology", ["Scattered", "Frequently thin", "Visible throughout"]),
    ]
    start_x = 0.98
    col_w = 3.72
    add_text(slide, start_x, 2.28, 1.5, 0.2, "", size=1)
    for c_idx, (label, fill_key) in enumerate(columns):
        add_panel(slide, start_x + 2.1 + c_idx * col_w, 2.28, 3.4, 0.62, fill_key, "line" if fill_key == "white" else None)
        add_text(slide, start_x + 2.28 + c_idx * col_w, 2.47, 3.02, 0.18, label, font_name=TITLE_FONT if c_idx == 2 else BODY_FONT, font_file=TITLE_FONT_FILE if c_idx == 2 else BODY_FONT_FILE, size=15 if c_idx == 2 else 14, color_key="white" if c_idx == 2 else "ink", bold=True, align=PP_ALIGN.CENTER)
    y = 3.06
    for title, vals in rows:
        add_panel(slide, start_x, y, 1.95, 0.82, "amber_soft", None)
        add_text(slide, start_x + 0.12, y + 0.18, 1.7, 0.4, title, size=13, color_key="amber", bold=True, fit=True, max_size=13)
        for c_idx, val in enumerate(vals):
            fill = "white" if c_idx < 2 else "teal_soft"
            add_panel(slide, start_x + 2.1 + c_idx * col_w, y, 3.4, 0.82, fill, "line")
            add_text(slide, start_x + 2.26 + c_idx * col_w, y + 0.14, 3.06, 0.5, val, size=13, color_key="ink" if c_idx < 2 else "teal_deep", fit=True, max_size=13)
        y += 0.92
    add_footer(slide, 5)


def slide_workflow(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Guided workflow",
        "One guided path from upload to report and refinement",
        "Every stage emits a structured artifact and advances only when the prior stage is trustworthy enough.",
    )
    stages = [
        ("Analyze", "DatasetProfile"),
        ("Fix", "Repair plan + clean layer"),
        ("Model", "SemanticModel"),
        ("Plan", "IntentBrief + ReportPlan"),
        ("Report", "Computed data + RenderedReport"),
        ("Refine", "Revision history + export"),
    ]
    for idx, (label, artifact) in enumerate(stages):
        x = 0.9 + idx * 2.05
        add_panel(slide, x, 2.48, 1.45, 0.78, "white", "line")
        add_panel(slide, x + 0.43, 2.3, 0.58, 0.58, "teal_soft", None)
        add_text(slide, x + 0.62, 2.45, 0.2, 0.14, str(idx + 1), size=12, color_key="teal_deep", bold=True, align=PP_ALIGN.CENTER)
        add_text(slide, x + 0.12, 2.7, 1.2, 0.16, label, size=14, color_key="ink", bold=True, align=PP_ALIGN.CENTER)
        add_text(slide, x - 0.08, 3.45, 1.6, 0.44, artifact, size=12, color_key="ink_soft", align=PP_ALIGN.CENTER, fit=True, max_size=12)
        if idx < len(stages) - 1:
            connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x + 1.45), Inches(2.88), Inches(x + 1.93), Inches(2.88))
            connector.line.color.rgb = rgb(COLORS["teal"])
            connector.line.width = Pt(2.5)
    add_panel(slide, 0.9, 4.52, 11.55, 1.35, "teal_deep", None)
    add_text(slide, 1.18, 4.84, 2.7, 0.18, "Why this ordering matters", size=15, color_key="amber", bold=True)
    add_bullet_list(
        slide,
        1.18,
        5.12,
        10.6,
        [
            "The system should not generate expensive downstream artifacts from untrusted upstream state.",
            "Low-confidence data understanding surfaces before repair, not after report generation.",
            "Methodology remains visible because every stage creates inspectable structure.",
        ],
        size=14,
        color_key="white",
        accent_key="amber",
        gap=0.36,
    )
    add_footer(slide, 6)


def module_frame(slide, x, y, w=4.0, h=3.8, title="Guided module"):
    add_panel(slide, x, y, w, h, "white", "line")
    add_rect(slide, x, y, w, 0.42, "bg_alt")
    add_text(slide, x + 0.16, y + 0.11, 2.2, 0.16, title, size=12, color_key="ink", bold=True)


def slide_analyze(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(slide, "Module 1", "Analyze | Profile the dataset before anything is repaired", "Diagnosis-first, not cleanup-first. This stage should understand the data without silently changing it.")
    add_panel(slide, 0.88, 2.3, 7.0, 4.1, "white", "line")
    add_text(slide, 1.14, 2.62, 2.4, 0.2, "What the module owns", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.14, 3.02, 6.1, [
        "File parsing, schema inspection, type detection, null analysis, duplicate detection, and date parsing detection.",
        "Candidate measure, dimension, time field, identifier, grain, and domain hypothesis generation.",
        "Readiness decision, confidence summary, and repair handoff generation.",
    ], size=15, gap=0.54)
    add_text(slide, 1.14, 4.96, 2.0, 0.2, "User-visible proof", size=14, color_key="ink", bold=True)
    for idx, label in enumerate(["Readiness", "Evidence", "Field map", "Repair handoff"]):
        add_badge(slide, 1.14 + idx * 1.55, 5.26, 1.38, label, fill_key="teal_soft", color_key="teal_deep")
    module_frame(slide, 8.12, 2.3, title="Analyze module")
    for idx, tab in enumerate(["Overview", "Fields", "Risks", "Handoff"]):
        add_badge(slide, 8.34 + idx * 0.86, 2.78, 0.75, tab, fill_key="bg_alt", color_key="ink_soft")
    add_panel(slide, 8.34, 3.25, 3.55, 0.62, "teal_soft", None)
    add_text(slide, 8.56, 3.44, 3.05, 0.16, "Ready with caveats | inspect evidence before repair planning", size=12, color_key="teal_deep", bold=True, fit=True, max_size=12)
    rows = ["ticket_id | candidate key", "opened_at | parse rate 97%", "queue | likely dimension", "severity | fragmented category"]
    for idx, row in enumerate(rows):
        add_panel(slide, 8.34, 4.02 + idx * 0.48, 3.55, 0.34, "bg_alt", "line")
        add_text(slide, 8.5, 4.11 + idx * 0.48, 3.1, 0.14, row, size=11, color_key="ink", fit=True, max_size=11)
    add_footer(slide, 7)


def slide_fix(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(slide, "Module 2", "Fix | Create a trustworthy working layer", "The user approves reviewable repair actions. Raw uploads stay intact. Cleaned outputs and transformation logs stay separate.")
    add_panel(slide, 0.88, 2.32, 4.1, 4.0, "white", "line")
    add_text(slide, 1.14, 2.64, 2.2, 0.2, "Repair behaviors", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.14, 3.04, 3.3, [
        "Normalize blanks and whitespace.",
        "Standardize booleans and category labels where safe.",
        "Propose date coercions and unusable-field exclusions.",
        "Flag ambiguous or destructive changes for review.",
    ], size=15, gap=0.48)
    add_panel(slide, 5.2, 2.32, 2.45, 4.0, "teal_deep", None)
    add_text(slide, 5.46, 2.64, 1.8, 0.2, "Trust rules", size=15, color_key="amber", bold=True)
    add_bullet_list(slide, 5.46, 3.04, 1.7, [
        "Raw data is preserved.",
        "Every repair is logged.",
        "Low-confidence actions remain reviewable.",
        "The working layer is explicit, not implied.",
    ], size=14, color_key="white", accent_key="amber", gap=0.46)
    module_frame(slide, 7.9, 2.32, w=4.3, h=4.0, title="Fix module")
    add_panel(slide, 8.18, 2.88, 1.4, 1.2, "bg_alt", "line")
    add_text(slide, 8.42, 3.2, 0.9, 0.18, "Raw upload", size=14, color_key="ink", bold=True)
    add_panel(slide, 10.38, 2.88, 1.52, 1.2, "teal_soft", None)
    add_text(slide, 10.62, 3.2, 1.1, 0.18, "Working layer", size=14, color_key="teal_deep", bold=True)
    connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(9.58), Inches(3.48), Inches(10.3), Inches(3.48))
    connector.line.color.rgb = rgb(COLORS["amber"])
    connector.line.width = Pt(2.6)
    add_text(slide, 8.18, 4.42, 2.0, 0.2, "Transformation log", size=13, color_key="ink", bold=True)
    for idx, row in enumerate(["trim whitespace", "date parsing review", "boolean normalization", "exclude unusable field"]):
        add_panel(slide, 8.18, 4.76 + idx * 0.34, 3.72, 0.24, "white", "line")
        add_text(slide, 8.32, 4.82 + idx * 0.34, 3.25, 0.12, row, size=10, color_key="ink_soft")
    add_footer(slide, 8)


def slide_model(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(slide, "Module 3", "Model | Give the cleaned data a business language", "The semantic model should help the user understand what the fields mean before planning a report.")
    add_panel(slide, 0.88, 2.28, 6.65, 4.08, "white", "line")
    add_text(slide, 1.14, 2.6, 2.4, 0.2, "Semantic responsibilities", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.14, 3.0, 5.8, [
        "Rename technical fields into business-friendly concepts.",
        "Detect measures, dimensions, entities, hierarchies, and time grain.",
        "Generate KPI candidates, aliases, and confidence notes.",
        "Expose ambiguity instead of pretending certainty.",
    ], size=15, gap=0.5)
    add_text(slide, 1.14, 5.16, 2.2, 0.18, "Artifacts emitted", size=14, color_key="ink", bold=True)
    add_badge(slide, 1.14, 5.48, 1.6, "SemanticModel")
    add_badge(slide, 2.94, 5.48, 1.7, "KPI candidates")
    module_frame(slide, 7.82, 2.28, w=4.38, h=4.08, title="Model module")
    for idx, label in enumerate(["Incidents", "Queue", "Severity", "Opened week", "SLA risk"]):
        col = idx % 2
        row = idx // 2
        add_badge(slide, 8.08 + col * 1.75, 2.84 + row * 0.52, 1.5, label, fill_key="teal_soft", color_key="teal_deep")
    add_panel(slide, 8.08, 4.62, 3.62, 1.18, "bg_alt", "line")
    add_text(slide, 8.3, 4.88, 2.2, 0.16, "Candidate KPIs", size=13, color_key="ink", bold=True)
    add_bullet_list(slide, 8.3, 5.16, 3.0, ["Backlog volume", "SLA breach rate", "Median resolution time"], size=12, gap=0.28)
    add_footer(slide, 9)


def slide_plan(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Module 4",
        "Plan | Turn a plain-English request into a report plan",
        "The user should describe the outcome. The system should choose the right archetype, sections, and calculations.",
        title_size=24,
        title_h=0.9,
        subtitle_y=1.66,
    )
    add_panel(slide, 0.88, 2.28, 6.1, 4.08, "white", "line")
    add_text(slide, 1.14, 2.6, 2.5, 0.42, "Planning responsibilities", size=14, color_key="teal", bold=True, fit=True, max_size=14)
    add_bullet_list(slide, 1.14, 3.0, 5.3, [
        "Interpret audience, tone, scope, and analysis type.",
        "Choose a fixed report archetype rather than arbitrary charts.",
        "Define sections, metrics, visuals, tables, assumptions, and caveats.",
        "Emit a schema-valid plan that deterministic code can compute.",
    ], size=15, gap=0.5)
    add_badge(slide, 1.14, 5.54, 1.5, "IntentBrief")
    add_badge(slide, 2.88, 5.54, 1.35, "ReportPlan")
    module_frame(slide, 7.22, 2.28, w=4.98, h=4.08, title="Plan module")
    add_panel(slide, 7.5, 2.84, 4.42, 0.86, "bg_alt", "line")
    add_text(slide, 7.72, 3.05, 4.0, 0.36, '"Show the current incident trend, SLA risk, and which queue needs the most attention this week."', size=13, color_key="ink", italic=True, fit=True, max_size=13)
    add_panel(slide, 7.9, 4.1, 3.6, 1.9, "teal_soft", None)
    add_text(slide, 8.18, 4.34, 2.5, 0.18, "Chosen archetype", size=13, color_key="teal_deep", bold=True)
    add_text(
        slide,
        8.18,
        4.58,
        2.55,
        0.46,
        "Operational Monitoring View",
        font_name=TITLE_FONT,
        font_file=TITLE_FONT_FILE,
        size=15,
        color_key="teal_deep",
        bold=True,
        fit=True,
        max_size=15,
    )
    add_bullet_list(
        slide,
        8.18,
        5.14,
        2.9,
        ["KPI row", "Trend chart", "SLA view", "Exception table"],
        size=11.5,
        color_key="teal_deep",
        accent_key="teal",
        gap=0.28,
    )
    add_footer(slide, 10)


def slide_report_refine(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Modules 5-7",
        "Report | Refine | Methodology are where trust becomes visible",
        "The final product promise is not just a report. It is a report whose numbers, caveats, and lineage can be explained.",
        title_size=24,
        title_h=0.96,
        subtitle_y=1.7,
    )
    add_panel(slide, 0.88, 2.28, 6.2, 4.12, "white", "line")
    add_text(slide, 1.14, 2.6, 2.1, 0.18, "What happens here", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.14, 3.0, 5.35, [
        "Deterministic code computes KPIs, trends, comparisons, and outliers.",
        "The renderer maps those results into fixed premium templates.",
        "Refinement improves wording or triggers deterministic recompute.",
        "Methodology keeps formulas, repairs, confidence, and caveats visible.",
    ], size=15, gap=0.5)
    add_text(slide, 1.14, 5.16, 2.2, 0.18, "Core artifacts", size=14, color_key="ink", bold=True)
    for idx, label in enumerate(["Computed data", "Rendered report", "Audit summary"]):
        add_badge(slide, 1.14 + idx * 2.0, 5.5, 1.8, label)
    module_frame(slide, 7.4, 2.28, w=4.8, h=2.15, title="Report surface")
    add_panel(slide, 7.7, 2.78, 0.9, 0.52, "bg_alt", "line")
    add_panel(slide, 8.78, 2.78, 0.9, 0.52, "bg_alt", "line")
    add_panel(slide, 9.86, 2.78, 0.9, 0.52, "bg_alt", "line")
    add_panel(slide, 7.7, 3.52, 4.1, 0.78, "bg_alt", "line")
    points = [(8.0, 4.06), (8.6, 3.78), (9.32, 3.94), (10.06, 3.6), (10.86, 3.82)]
    for idx in range(len(points) - 1):
        p1 = points[idx]
        p2 = points[idx + 1]
        connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(p1[0]), Inches(p1[1]), Inches(p2[0]), Inches(p2[1]))
        connector.line.color.rgb = rgb(COLORS["teal"])
        connector.line.width = Pt(2.4)
    for px, py in points:
        add_panel(slide, px - 0.05, py - 0.05, 0.1, 0.1, "teal", None)
    add_panel(slide, 7.4, 4.72, 2.28, 1.68, "teal_deep", None)
    add_text(slide, 7.68, 4.98, 1.65, 0.18, "Refine safely", size=14, color_key="amber", bold=True)
    add_bullet_list(slide, 7.68, 5.28, 1.6, ["Wording-only changes preserve numbers", "Analytical changes force recompute"], size=12, color_key="white", accent_key="amber", gap=0.38)
    add_panel(slide, 9.92, 4.72, 2.28, 1.68, "white", "line")
    add_text(slide, 10.18, 4.98, 1.65, 0.18, "Audit rail", size=14, color_key="teal", bold=True)
    add_bullet_list(slide, 10.18, 5.28, 1.65, ["Repairs and exclusions", "Formulas and caveats", "Confidence and export history"], size=12, gap=0.34)
    add_footer(slide, 11)


def slide_example_report(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Rendered output",
        "The report should already look presentation-ready before export",
        "A fixed renderer, tight templates, and visible methodology are what make the output feel premium instead of improvised.",
        title_size=25,
        title_h=0.9,
        subtitle_y=1.66,
    )
    add_panel(slide, 0.9, 2.28, 8.05, 4.45, "white", "line")
    add_text(slide, 1.18, 2.58, 2.8, 0.18, "Example operational report", size=15, color_key="teal", bold=True)
    for idx, label in enumerate(["Backlog", "SLA risk", "Median resolution"]):
        add_panel(slide, 1.18 + idx * 1.76, 2.96, 1.5, 0.86, "bg_alt", "line")
        add_text(
            slide,
            1.3 + idx * 1.76,
            3.04,
            1.26,
            0.24,
            label,
            size=10,
            color_key="ink_soft",
            bold=True,
            align=PP_ALIGN.CENTER,
            fit=True,
            max_size=10,
        )
        add_text(
            slide,
            1.32 + idx * 1.76,
            3.32,
            1.2,
            0.22,
            ["438", "8.2%", "2.6 days"][idx],
            font_name=TITLE_FONT,
            font_file=TITLE_FONT_FILE,
            size=16,
            color_key="ink",
            bold=True,
            align=PP_ALIGN.CENTER,
            fit=True,
            max_size=16,
        )
    add_panel(slide, 1.18, 4.0, 4.95, 1.55, "bg_alt", "line")
    trend_points = [(1.48, 5.1), (2.18, 4.76), (2.95, 4.92), (3.72, 4.5), (4.58, 4.82), (5.6, 4.56)]
    for idx in range(len(trend_points) - 1):
        p1 = trend_points[idx]
        p2 = trend_points[idx + 1]
        connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(p1[0]), Inches(p1[1]), Inches(p2[0]), Inches(p2[1]))
        connector.line.color.rgb = rgb(COLORS["teal"])
        connector.line.width = Pt(2.4)
    for px, py in trend_points:
        add_panel(slide, px - 0.05, py - 0.05, 0.1, 0.1, "teal", None)
    add_text(slide, 1.28, 4.18, 2.0, 0.16, "Incident trend | last 8 weeks", size=12, color_key="ink_soft", bold=True)
    add_panel(slide, 6.36, 4.0, 2.25, 1.55, "white", "line")
    add_text(slide, 6.58, 4.18, 1.6, 0.16, "Exception table", size=12, color_key="ink_soft", bold=True)
    for idx, row in enumerate(["Queue A | SLA 14.2%", "Queue C | volume spike", "Queue D | aging backlog"]):
        add_panel(slide, 6.58, 4.48 + idx * 0.3, 1.8, 0.22, "bg_alt", "line")
        add_text(slide, 6.68, 4.53 + idx * 0.3, 1.62, 0.1, row, size=9.5, color_key="ink")
    add_panel(slide, 1.18, 5.8, 7.43, 0.56, "teal_deep", None)
    add_text(slide, 1.42, 5.97, 6.8, 0.14, "Summary narrative, assumptions, and caveats remain tied to computed values and inspectable formulas.", size=13, color_key="white", fit=True, max_size=13)
    add_panel(slide, 9.28, 2.28, 3.18, 4.45, "teal_deep", None)
    add_text(slide, 9.58, 2.58, 2.2, 0.18, "Why this matters", size=15, color_key="amber", bold=True)
    add_bullet_list(
        slide,
        9.58,
        2.96,
        2.5,
        [
            "The output already looks like something an operator or director can review.",
            "The renderer owns spacing, chart choice, and hierarchy.",
            "The methodology rail turns trust into a visible product behavior.",
        ],
        size=14,
        color_key="white",
        accent_key="amber",
        gap=0.54,
    )
    add_text(slide, 9.58, 5.52, 2.0, 0.18, "Export expectation", size=13, color_key="white", bold=True)
    add_text(slide, 9.58, 5.8, 2.5, 0.48, "HTML and PDF should preserve this same hierarchy without clipped content or layout drift.", size=13, color_key="white_soft", fit=True, max_size=13)
    add_footer(slide, 12)


def slide_archetypes(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(slide, "Fixed archetypes", "The product stays guided through six report archetypes", "This prevents blank-canvas sprawl while still covering the highest-value reporting jobs.")
    cards = [
        ("Executive Summary", "Fastest answer for leadership"),
        ("KPI Performance", "Actual vs target or benchmark"),
        ("Trend Analysis", "Time movement is the main story"),
        ("Comparison Report", "Compare sites, teams, or segments"),
        ("Diagnostic / Outlier", "Understand what is broken or unusual"),
        ("Operational Monitoring", "Backlog, throughput, SLA, exceptions"),
    ]
    for idx, (title, body) in enumerate(cards):
        row = idx // 3
        col = idx % 3
        x = 0.92 + col * 4.1
        y = 2.4 + row * 1.72
        fill = "teal_soft" if idx in (0, 5) else "white"
        add_panel(slide, x, y, 3.5, 1.3, fill, "line")
        add_text(slide, x + 0.18, y + 0.18, 2.9, 0.22, title, font_name=TITLE_FONT, font_file=TITLE_FONT_FILE, size=17, color_key="ink", bold=True)
        add_text(slide, x + 0.18, y + 0.56, 2.95, 0.34, body, size=13, color_key="ink_soft", fit=True, max_size=13)
    add_panel(slide, 0.92, 5.95, 11.5, 0.58, "amber_soft", None)
    add_text(slide, 1.18, 6.11, 10.5, 0.14, "The renderer chooses among fixed report types and enforces visual guardrails: no arbitrary chart soup, no unbounded dashboard sprawl.", size=14, color_key="amber", bold=True, fit=True, max_size=14)
    add_footer(slide, 13)


def slide_trust(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(slide, "Trust contract", "The trust boundary is the product", "The system should be able to answer the questions a former analytics leader will ask in the first meeting.")
    add_panel(slide, 0.88, 2.28, 3.6, 3.95, "white", "line")
    add_text(slide, 1.14, 2.58, 1.8, 0.18, "AI may do", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.14, 2.98, 2.9, ["Semantic inference", "Intent classification", "Report planning", "Narrative wording", "Refinement interpretation"], size=14, gap=0.44)
    add_panel(slide, 4.86, 2.28, 3.6, 3.95, "teal_deep", None)
    add_text(slide, 5.12, 2.58, 2.1, 0.18, "Deterministic code must do", size=15, color_key="amber", bold=True)
    add_bullet_list(slide, 5.12, 2.98, 3.0, ["Metrics and aggregations", "Filters and outlier calculations", "Chart and table payloads", "Rendering and export composition"], size=14, color_key="white", accent_key="amber", gap=0.44)
    add_panel(slide, 8.84, 2.28, 3.6, 3.95, "white", "line")
    add_text(slide, 9.1, 2.58, 2.0, 0.18, "What the user can inspect", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 9.1, 2.98, 2.95, ["Raw vs cleaned lineage", "Repairs and exclusions", "Metric definitions and formulas", "Confidence notes and caveats"], size=14, gap=0.44)
    add_footer(slide, 14)


def slide_architecture(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Architecture",
        "Architecture keeps planning, computation, rendering, and lineage separate",
        "That separation is what allows the product to be both fast and trustworthy.",
        title_size=23,
        title_h=0.98,
        subtitle_y=1.78,
    )
    layers = [
        ("Frontend", "Next.js guided workflow shell, report surfaces, and trust rail", "teal_soft", "ink"),
        ("API orchestration", "FastAPI routes, session state, contracts, and workflow gating", "white", "ink"),
        ("Domain engines", "Profile | Repair | Semantic | Intent | Plan | Compute | Render | Trust | Eval", "white", "ink"),
        ("Storage + contracts", "JSON Schema | local files | SQLite | DuckDB | golden datasets", "amber_soft", "amber"),
    ]
    y = 2.35
    for label, body, fill, text in layers:
        add_panel(slide, 0.92, y, 11.52, 0.88, fill, "line")
        add_text(slide, 1.2, y + 0.18, 2.35, 0.18, label, font_name=TITLE_FONT, font_file=TITLE_FONT_FILE, size=17, color_key=text, bold=True)
        add_text(slide, 3.92, y + 0.2, 7.85, 0.18, body, size=14, color_key=text, fit=True, max_size=14)
        y += 1.0
    add_panel(slide, 0.92, 6.34, 11.52, 0.72, "teal_deep", None)
    add_text(
        slide,
        1.18,
        6.54,
        10.2,
        0.22,
        "Core architectural rule: AI planning stays separate from deterministic computation and renderer-owned output.",
        size=13,
        color_key="white",
        bold=True,
        fit=True,
        max_size=13,
    )
    add_footer(slide, 15)


def slide_scope(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(slide, "Scope discipline", "The MVP should do a narrow workflow extremely well", "Strong scope discipline is part of the wedge. The product should feel trustworthy before it feels broad.")
    add_panel(slide, 0.88, 2.28, 5.72, 4.2, "white", "line")
    add_text(slide, 1.14, 2.58, 2.3, 0.2, "What the MVP should do extremely well", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.14, 2.98, 4.9, [
        "Ingest one messy CSV or XLSX dataset.",
        "Profile it deeply enough to drive trustworthy repair.",
        "Create a reviewable cleaned working layer.",
        "Capture a plain-English outcome request.",
        "Generate a polished report with visible methodology.",
    ], size=14, gap=0.44)
    add_panel(slide, 6.84, 2.28, 5.58, 4.2, "teal_deep", None)
    add_text(slide, 7.1, 2.58, 2.7, 0.2, "What design partners should not expect yet", size=15, color_key="amber", bold=True)
    add_bullet_list(slide, 7.1, 2.98, 4.7, [
        "Blank-canvas dashboard authoring",
        "Collaboration, RBAC, and live connectors",
        "Multi-table semantic joins",
        "A predictive ML suite",
        "Arbitrary document-only analytics",
    ], size=14, color_key="white", accent_key="amber", gap=0.44)
    add_footer(slide, 16)


def slide_demo(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(slide, "Demo walkthrough", "The best live demo is one dataset, one question, one report", "Use the messy operations sample and walk the room through the trust signals at each stage.")
    add_panel(slide, 0.9, 2.28, 6.2, 4.2, "white", "line")
    add_text(slide, 1.16, 2.58, 2.0, 0.18, "Suggested live path", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.16, 2.96, 5.4, [
        "Load the messy operations dataset.",
        "Pause on Analyze and show readiness, risks, and evidence.",
        "Approve reviewable repairs and show raw-versus-clean lineage.",
        "Build the semantic model and show KPI candidates.",
        "Use this prompt: Show the current incident trend, SLA risk, and which queue needs the most attention this week.",
        "Generate the report, then show methodology and refinement.",
    ], size=14, gap=0.42)
    add_panel(slide, 7.42, 2.28, 5.0, 4.2, "teal_deep", None)
    add_text(slide, 7.72, 2.58, 2.2, 0.18, "What to narrate out loud", size=15, color_key="amber", bold=True)
    add_bullet_list(
        slide,
        7.72,
        2.96,
        4.1,
        [
            "The system diagnoses before it cleans.",
            "Every approved change is inspectable.",
            "AI helps infer and plan, but code owns the numbers.",
            "The output is presentation-ready because the renderer owns presentation quality.",
        ],
        size=14,
        color_key="white",
        accent_key="amber",
        gap=0.44,
    )
    add_footer(slide, 17)


def slide_pilot(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "bg")
    add_header(
        slide,
        "Pilot value",
        "A design partner should be able to justify this in workflow terms",
        "The fastest path to adoption is a narrow but painful reporting workflow where the current process is slow, repetitive, and credibility-sensitive.",
        title_size=24,
        title_h=0.86,
        subtitle_y=1.64,
    )
    add_panel(slide, 0.9, 2.28, 4.12, 4.2, "white", "line")
    add_text(slide, 1.16, 2.58, 2.5, 0.44, "What success looks like", size=14, color_key="teal", bold=True, fit=True, max_size=14)
    for idx, (label, value) in enumerate([
        ("Time to first usable report", "Same session"),
        ("Manual cleanup burden", "Materially lower"),
        ("Explainability in review", "Visible by default"),
        ("Shareability", "Export-ready output"),
    ]):
        y = 3.0 + idx * 0.72
        add_panel(slide, 1.16, y, 3.58, 0.52, "bg_alt", "line")
        add_text(slide, 1.32, y + 0.13, 1.9, 0.14, label, size=11.5, color_key="ink_soft", bold=True)
        add_text(slide, 3.24, y + 0.11, 1.24, 0.16, value, size=12.5, color_key="ink", bold=True, align=PP_ALIGN.RIGHT)
    add_panel(slide, 5.34, 2.28, 3.02, 4.2, "teal_deep", None)
    add_text(slide, 5.62, 2.58, 2.2, 0.44, "Good pilot candidates", size=14, color_key="amber", bold=True, fit=True, max_size=14)
    add_bullet_list(
        slide,
        5.62,
        2.98,
        2.35,
        [
            "Operations reviews with weekly spreadsheet exports",
            "Product or support teams producing repetitive status reporting",
            "Analysts spending more time rebuilding than communicating",
        ],
        size=14,
        color_key="white",
        accent_key="amber",
        gap=0.54,
    )
    add_panel(slide, 8.68, 2.28, 3.78, 4.2, "white", "line")
    add_text(slide, 8.94, 2.58, 2.8, 0.44, "What the buyer should hear", size=13.5, color_key="teal", bold=True, fit=True, max_size=13.5)
    add_bullet_list(
        slide,
        8.94,
        2.98,
        3.05,
        [
            "We are not asking teams to become dashboard designers.",
            "We preserve raw data, log repairs, and expose formulas.",
            "We compress a messy reporting workflow into one guided product path.",
            "The default output is already good enough to circulate.",
        ],
        size=13.5,
        gap=0.48,
    )
    add_footer(slide, 18)


def slide_close(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, "teal_deep")
    add_text(slide, 0.9, 0.7, 2.6, 0.22, "CLOSING", size=11, color_key="amber", bold=True)
    add_text(slide, 0.9, 1.1, 8.0, 1.0, "From messy spreadsheet to trustworthy report", font_name=TITLE_FONT, font_file=TITLE_FONT_FILE, size=31, color_key="white", bold=True, fit=True, max_size=31)
    add_text(slide, 0.92, 2.28, 6.4, 0.7, "The wedge is not a broader dashboard builder. The wedge is a calmer, faster, more trustworthy path to an answer the user can actually share.", size=18, color_key="white_soft", fit=True, max_size=18)
    add_panel(slide, 0.92, 3.48, 3.65, 2.1, "bg_alt", None)
    add_text(slide, 1.18, 3.78, 2.4, 0.18, "Why it wins", size=15, color_key="teal", bold=True)
    add_bullet_list(slide, 1.18, 4.16, 2.9, ["Outcome-first workflow", "Trust-first data handling", "Renderer-owned presentation quality"], size=14, gap=0.42)
    add_panel(slide, 4.88, 3.48, 3.65, 2.1, "teal", None)
    add_text(slide, 5.16, 3.78, 2.2, 0.18, "Why it is credible", size=15, color_key="white", bold=True)
    add_bullet_list(slide, 5.16, 4.16, 2.9, ["Deterministic numbers", "Inspectable methodology", "Reviewable repairs and caveats"], size=14, color_key="white", accent_key="amber", gap=0.42)
    add_panel(slide, 8.84, 3.48, 3.65, 2.1, "amber_soft", None)
    add_text(slide, 9.1, 3.78, 2.2, 0.18, "Why it is sellable", size=15, color_key="amber", bold=True)
    add_bullet_list(slide, 9.1, 4.16, 2.9, ["Replaces a painful manual workflow", "Solves a narrow urgent job well", "Looks ready to put in front of leadership"], size=14, gap=0.42)
    add_footer(slide, 19)


def build_deck() -> Presentation:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    slide_cover(prs)
    slide_promise(prs)
    slide_problem(prs)
    slide_buyer(prs)
    slide_comparison(prs)
    slide_workflow(prs)
    slide_analyze(prs)
    slide_fix(prs)
    slide_model(prs)
    slide_plan(prs)
    slide_report_refine(prs)
    slide_example_report(prs)
    slide_archetypes(prs)
    slide_trust(prs)
    slide_architecture(prs)
    slide_scope(prs)
    slide_demo(prs)
    slide_pilot(prs)
    slide_close(prs)
    return prs


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prs = build_deck()
    target = PPTX_PATH
    try:
        prs.save(target)
    except PermissionError:
        target = OUT_DIR / "AI-First-Report-Builder-Intro-Demo-Refined-updated.pptx"
        prs.save(target)
    print(f"Wrote {target}")


if __name__ == "__main__":
    main()
