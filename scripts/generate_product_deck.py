from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt


OUTPUT_DIR = Path("output/presentation")
PPTX_PATH = OUTPUT_DIR / "AI-First-Report-Builder-Intro-Demo.pptx"
CONTACT_SHEET_PATH = OUTPUT_DIR / "AI-First-Report-Builder-Intro-Demo-contact-sheet.png"
QC_NOTES_PATH = OUTPUT_DIR / "AI-First-Report-Builder-Intro-Demo-QC.txt"

SLIDE_W = 13.333
SLIDE_H = 7.5
PREVIEW_W = 1600
PREVIEW_H = 900

FONT_DIR = Path(r"C:\Windows\Fonts")
TITLE_FONT_PATH = FONT_DIR / "georgiab.ttf"
BODY_FONT_PATH = FONT_DIR / "segoeui.ttf"
BODY_BOLD_FONT_PATH = FONT_DIR / "segoeuib.ttf"


def rgb(hex_value: str) -> RGBColor:
    hex_value = hex_value.lstrip("#")
    return RGBColor(int(hex_value[0:2], 16), int(hex_value[2:4], 16), int(hex_value[4:6], 16))


def pil_rgb(hex_value: str) -> tuple[int, int, int]:
    hex_value = hex_value.lstrip("#")
    return (int(hex_value[0:2], 16), int(hex_value[2:4], 16), int(hex_value[4:6], 16))


PALETTE = {
    "bg": "#F5F1E8",
    "bg_alt": "#FBF8F2",
    "ink": "#162B2D",
    "ink_soft": "#40575B",
    "teal": "#1E6A64",
    "teal_soft": "#D8EBE8",
    "teal_deep": "#124B47",
    "amber": "#B97A1C",
    "amber_soft": "#F1E1C2",
    "line": "#D8D0C2",
    "stone": "#726E66",
    "white": "#FFFFFF",
}


@dataclass
class SlideSpec:
    kind: str
    title: str
    eyebrow: str
    subtitle: str = ""
    bullets: list[str] | None = None
    outputs: list[str] | None = None
    chips: list[str] | None = None
    steps: list[str] | None = None
    notes: list[str] | None = None
    left_title: str = ""
    right_title: str = ""
    left_items: list[str] | None = None
    right_items: list[str] | None = None


SLIDES: list[SlideSpec] = [
    SlideSpec(
        kind="cover",
        eyebrow="AI reporting platform",
        title="AI-First Report Builder",
        subtitle="A trustworthy, local-first workflow from messy spreadsheet to polished report.",
        chips=["Analyze", "Fix", "Model", "Plan", "Report", "Refine"],
        notes=[
            "Traditional BI tools make users build reports.",
            "This product makes users describe outcomes.",
        ],
    ),
    SlideSpec(
        kind="problem",
        eyebrow="Why this product",
        title="The current path from spreadsheet to report is broken",
        subtitle="Too many handoffs. Too little trust. Too much manual rebuilding.",
        steps=["Export data", "Clean by hand", "Rebuild analysis", "Rewrite the story", "Recheck numbers"],
        bullets=[
            "Data quality problems are discovered too late.",
            "Users keep rebuilding the same logic from scratch.",
            "AI summaries can sound confident without numerical grounding.",
            "Presentation quality still depends on manual slide work.",
        ],
    ),
    SlideSpec(
        kind="pillars",
        eyebrow="Product thesis",
        title="Outcome-first reporting instead of chart-first BI",
        subtitle="The user brings one dataset and one business outcome. The system owns the workflow from diagnosis to report.",
        chips=["Trust before polish", "Guided, not blank canvas", "AI plans, code computes"],
        bullets=[
            "Built for spreadsheet-shaped operational and business exports.",
            "Optimized for product managers, ops leaders, analysts, directors, and VPs.",
            "Designed to turn messy inputs into executive-ready outputs.",
        ],
    ),
    SlideSpec(
        kind="workflow",
        eyebrow="Guided flow",
        title="One guided workflow from upload to shareable output",
        subtitle="Every stage creates a structured artifact, and methodology remains visible throughout.",
        steps=["Analyze", "Fix", "Model", "Plan", "Report", "Refine"],
        notes=[
            "DatasetProfile",
            "RepairPlan",
            "SemanticModel",
            "ReportPlan",
            "RenderedReport",
            "Export + history",
        ],
    ),
    SlideSpec(
        kind="module",
        eyebrow="Module 1",
        title="Analyze | Profile the dataset before anything is repaired",
        subtitle="Diagnosis-first, not cleanup-first.",
        bullets=[
            "Audit file structure, headers, parse conditions, and table shape.",
            "Detect type candidates, parse-success rates, semantic role hypotheses, and candidate keys.",
            "Surface null burden, duplicates, mixed types, grain ambiguity, and risky fields.",
            "Produce a readiness decision and a repair handoff without mutating raw data.",
        ],
        outputs=["DatasetProfile", "Readiness decision", "Confidence summary", "Repair handoff"],
    ),
    SlideSpec(
        kind="module",
        eyebrow="Module 2",
        title="Fix | Create a trustworthy working layer",
        subtitle="Safe, reviewable changes with raw-versus-clean lineage preserved.",
        bullets=[
            "Turn profiling findings into explicit repair actions.",
            "Separate safe recommendations from review-required items.",
            "Normalize blanks, whitespace, date parsing, booleans, categories, and unusable fields.",
            "Log every approved change into a transformation history.",
        ],
        outputs=["DataQualityRepairPlan", "CleanedDatasetVersion", "TransformationLog"],
    ),
    SlideSpec(
        kind="module",
        eyebrow="Module 3",
        title="Model | Give the data a business language",
        subtitle="The system should understand what the fields mean before it plans a report.",
        bullets=[
            "Rename fields into business-friendly concepts.",
            "Detect measures, dimensions, time grain, entities, and likely hierarchies.",
            "Generate KPI candidates, aliases, and descriptive notes.",
            "Surface confidence and ambiguity instead of pretending certainty.",
        ],
        outputs=["SemanticModel", "KPIRegistryCandidate"],
    ),
    SlideSpec(
        kind="module",
        eyebrow="Module 4",
        title="Plan | Turn a plain-English outcome into a schema-valid report plan",
        subtitle="The user describes the outcome. The system chooses the right report shape.",
        bullets=[
            "Interpret audience, tone, scope, and analysis type.",
            "Choose a fixed report archetype instead of freeform chart authoring.",
            "Define sections, metrics, visuals, tables, assumptions, and caveats.",
            "Validate planning output against structured contracts.",
        ],
        outputs=["IntentBrief", "ReportPlan"],
    ),
    SlideSpec(
        kind="module",
        eyebrow="Module 5",
        title="Report | Compute deterministically and render through premium templates",
        subtitle="This is where trust becomes product behavior.",
        bullets=[
            "Compute all KPIs, trends, comparisons, and outliers through deterministic code.",
            "Bind results into renderer-owned templates with consistent hierarchy and spacing.",
            "Keep one story per screen with readable evidence and export-ready structure.",
            "Prevent the model from directly emitting arbitrary UI.",
        ],
        outputs=["ComputedReportData", "RenderedReport"],
    ),
    SlideSpec(
        kind="split",
        eyebrow="Module 6 + trust rail",
        title="Refine safely and keep methodology visible",
        subtitle="The report can improve after generation without losing credibility.",
        left_title="Refine",
        left_items=[
            "Wording-only revisions do not change numbers.",
            "Analytical changes require deterministic recompute.",
            "Revision history stays inspectable.",
        ],
        right_title="Methodology",
        right_items=[
            "Repairs, exclusions, formulas, caveats, confidence, and export history remain visible.",
            "Raw data, cleaned data, and narrative output stay linked but separate.",
            "The trust rail is not an appendix. It is part of the product.",
        ],
    ),
    SlideSpec(
        kind="grid",
        eyebrow="Fixed archetypes",
        title="Reports stay guided through six archetypes",
        subtitle="The product is designed to avoid blank-canvas sprawl and arbitrary chart soup.",
        notes=[
            "Executive Summary | fastest answer for leadership",
            "KPI Performance Report | actual vs target or benchmark",
            "Trend Analysis | time movement is the main story",
            "Comparison Report | compare sites, teams, segments, or regions",
            "Diagnostic / Outlier Report | understand what is broken or unusual",
            "Operational Monitoring View | recurring health, backlog, throughput, SLA",
        ],
    ),
    SlideSpec(
        kind="architecture",
        eyebrow="Architecture",
        title="Architecture separates AI planning from numerical truth",
        subtitle="The system is structured so that inference, computation, rendering, and lineage remain clearly bounded.",
    ),
    SlideSpec(
        kind="split",
        eyebrow="Trust boundary",
        title="The trust boundary is the product",
        subtitle="AI is used where it helps, but not where it becomes the source of truth.",
        left_title="AI may do",
        left_items=[
            "Semantic inference",
            "Intent classification",
            "Report planning",
            "Narrative wording and refinement interpretation",
        ],
        right_title="Code must do",
        right_items=[
            "Metrics, aggregations, and filters",
            "Chart and table payload generation",
            "Rendering and export composition",
            "Formula traceability and reproducibility",
        ],
    ),
    SlideSpec(
        kind="demo",
        eyebrow="Demo flow",
        title="The live demo is one dataset, one question, one guided story",
        subtitle="Best happy path: load the messy operations dataset and generate a trustworthy monitoring report.",
        steps=[
            "Load demo or upload CSV/XLSX",
            "Inspect readiness and top risks",
            "Approve reviewable repairs",
            "Build semantic model and capture the outcome",
            "Generate, refine, and export the report",
        ],
        bullets=[
            "What the audience will see: clear trust signals, fixed report archetypes, deterministic numbers, and presentation-ready output.",
            "Best first buyer: operations leaders, product managers, and analysts who need a fast but credible reporting answer.",
        ],
    ),
]


def load_font(size: int, bold: bool = False, title: bool = False) -> ImageFont.FreeTypeFont:
    if title:
        return ImageFont.truetype(str(TITLE_FONT_PATH), size)
    if bold:
        return ImageFont.truetype(str(BODY_BOLD_FONT_PATH), size)
    return ImageFont.truetype(str(BODY_FONT_PATH), size)


def set_slide_bg(slide, color_hex: str) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = rgb(color_hex)


def wrap_for_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textbbox((0, 0), trial, font=font)[2] <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines)


def rounded_rect(draw: ImageDraw.ImageDraw, box, fill_hex: str, outline_hex: str, radius: int) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=pil_rgb(fill_hex), outline=pil_rgb(outline_hex), width=2)


def draw_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    size: int,
    color_hex: str,
    *,
    bold: bool = False,
    title: bool = False,
    max_width: int | None = None,
) -> None:
    font = load_font(size, bold=bold, title=title)
    if max_width:
        text = wrap_for_width(draw, text, font, max_width)
    draw.multiline_text(xy, text, font=font, fill=pil_rgb(color_hex), spacing=6)


def pill(draw: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int, text: str, fill_hex: str, text_hex: str) -> None:
    rounded_rect(draw, (x, y, x + w, y + h), fill_hex, fill_hex, h // 2)
    font = load_font(18, bold=True)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    draw.text((x + (w - text_w) / 2, y + (h - text_h) / 2 - 2), text, font=font, fill=pil_rgb(text_hex))


def add_shape(slide, shape_type, x, y, w, h, fill_hex, line_hex=None):
    shape = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(fill_hex)
    shape.line.color.rgb = rgb(line_hex or fill_hex)
    if line_hex is None:
        shape.line.fill.background()
    return shape


def add_textbox(
    slide,
    x,
    y,
    w,
    h,
    text,
    *,
    font_name="Segoe UI",
    font_size=18,
    color_hex="#162B2D",
    bold=False,
    italic=False,
    align=PP_ALIGN.LEFT,
    margin=0.0,
    vertical_anchor=MSO_ANCHOR.TOP,
):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = Inches(margin)
    tf.margin_right = Inches(margin)
    tf.margin_top = Inches(margin)
    tf.margin_bottom = Inches(margin)
    tf.vertical_anchor = vertical_anchor
    p = tf.paragraphs[0]
    run = p.add_run()
    run.text = text
    font = run.font
    font.name = font_name
    font.size = Pt(font_size)
    font.bold = bold
    font.italic = italic
    font.color.rgb = rgb(color_hex)
    p.alignment = align
    return box


def add_bullets(
    slide,
    x,
    y,
    w,
    h,
    items: list[str],
    *,
    font_size=18,
    color_hex="#162B2D",
    bullet_color_hex="#1E6A64",
) -> None:
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    for idx, item in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = item
        p.bullet = True
        p.space_after = Pt(8)
        p.font.name = "Segoe UI"
        p.font.size = Pt(font_size)
        p.font.color.rgb = rgb(color_hex)


def add_footer(slide, slide_no: int) -> None:
    add_textbox(slide, 0.55, 7.0, 3.0, 0.25, "AI-First Report Builder | Intro / demo", font_size=10, color_hex=PALETTE["stone"])
    add_textbox(slide, 12.45, 7.0, 0.35, 0.25, str(slide_no), font_size=10, color_hex=PALETTE["stone"], align=PP_ALIGN.RIGHT)


def add_eyebrow(slide, spec: SlideSpec) -> None:
    add_textbox(slide, 0.72, 0.45, 3.0, 0.28, spec.eyebrow.upper(), font_size=11, color_hex=PALETTE["teal"], bold=True)


def add_standard_title(slide, spec: SlideSpec) -> None:
    add_eyebrow(slide, spec)
    add_textbox(slide, 0.72, 0.78, 9.1, 0.9, spec.title, font_name="Georgia", font_size=27, color_hex=PALETTE["ink"], bold=True)
    add_textbox(slide, 0.72, 1.52, 9.2, 0.72, spec.subtitle, font_size=17, color_hex=PALETTE["ink_soft"])


def add_chip(slide, x, y, w, text, fill_hex=None, text_hex=None):
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, x, y, w, 0.38, fill_hex or PALETTE["teal_soft"], fill_hex or PALETTE["teal_soft"])
    add_textbox(slide, x + 0.06, y + 0.05, w - 0.12, 0.2, text, font_size=11, color_hex=text_hex or PALETTE["teal_deep"], bold=True, align=PP_ALIGN.CENTER)


def draw_standard_header(draw: ImageDraw.ImageDraw, spec: SlideSpec) -> None:
    draw_text(draw, (84, 54), spec.eyebrow.upper(), 18, PALETTE["teal"], bold=True)
    draw_text(draw, (84, 108), spec.title, 46, PALETTE["ink"], title=True, bold=True, max_width=1080)
    draw_text(draw, (88, 198), spec.subtitle, 26, PALETTE["ink_soft"], max_width=1060)


def draw_bullets(draw: ImageDraw.ImageDraw, x: int, y: int, items: list[str], size: int, color_hex: str, bullet_hex: str, *, max_width: int) -> None:
    font = load_font(size)
    bullet_font = load_font(size, bold=True)
    current_y = y
    for item in items:
        wrapped = wrap_for_width(draw, item, font, max_width - 36)
        draw.text((x, current_y), "•", font=bullet_font, fill=pil_rgb(bullet_hex))
        draw.multiline_text((x + 32, current_y), wrapped, font=font, fill=pil_rgb(color_hex), spacing=6)
        bbox = draw.multiline_textbbox((x + 32, current_y), wrapped, font=font, spacing=6)
        current_y = bbox[3] + 18


def add_module_visual(slide, mode: str) -> None:
    base_x = 8.85
    base_y = 1.5
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x, base_y, 3.85, 4.95, PALETTE["white"], PALETTE["line"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.RECTANGLE, base_x, base_y, 3.85, 0.52, PALETTE["bg_alt"], PALETTE["bg_alt"])
    add_textbox(slide, base_x + 0.2, base_y + 0.14, 2.4, 0.2, "Guided module view", font_size=11, color_hex=PALETTE["ink"], bold=True)
    if mode == "Analyze":
        for idx, label in enumerate(["Overview", "Fields", "Risks", "Repair"]):
            add_chip(slide, base_x + 0.22 + idx * 0.9, base_y + 0.66, 0.8, label, PALETTE["bg_alt"], PALETTE["ink_soft"])
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.22, base_y + 1.18, 3.38, 0.68, PALETTE["teal_soft"], PALETTE["teal_soft"])
        add_textbox(slide, base_x + 0.35, base_y + 1.36, 2.9, 0.2, "Ready with caveats | inspect evidence", font_size=13, color_hex=PALETTE["teal_deep"], bold=True)
        for row, text in enumerate(["ticket_id | identifier", "opened_at | time", "queue | dimension", "severity | fragmented labels"]):
            add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.22, base_y + 2.02 + row * 0.57, 3.38, 0.45, PALETTE["bg_alt"], PALETTE["line"])
            add_textbox(slide, base_x + 0.34, base_y + 2.17 + row * 0.57, 3.0, 0.15, text, font_size=11, color_hex=PALETTE["ink"])
    elif mode == "Fix":
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.24, base_y + 0.8, 1.45, 1.5, PALETTE["bg_alt"], PALETTE["line"])
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 2.48, base_y + 0.8, 1.12, 1.5, PALETTE["teal_soft"], PALETTE["teal_soft"])
        add_textbox(slide, base_x + 0.38, base_y + 0.98, 1.0, 0.2, "Raw upload", font_size=13, color_hex=PALETTE["ink"], bold=True)
        add_textbox(slide, base_x + 2.62, base_y + 0.98, 0.9, 0.2, "Working layer", font_size=13, color_hex=PALETTE["teal_deep"], bold=True)
        connector = slide.shapes.add_connector(1, Inches(base_x + 1.83), Inches(base_y + 1.24), Inches(base_x + 2.36), Inches(base_y + 1.24))
        connector.line.color.rgb = rgb(PALETTE["amber"])
        connector.line.width = Pt(2.2)
        add_textbox(slide, base_x + 0.24, base_y + 2.58, 2.2, 0.2, "Transformation log", font_size=13, color_hex=PALETTE["ink"], bold=True)
        for row, text in enumerate(["trim whitespace", "standardize booleans", "exclude unusable field", "date parsing review"]):
            add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.24, base_y + 2.9 + row * 0.45, 3.36, 0.32, PALETTE["white"], PALETTE["line"])
            add_textbox(slide, base_x + 0.38, base_y + 2.98 + row * 0.45, 2.8, 0.12, text, font_size=10, color_hex=PALETTE["ink_soft"])
    elif mode == "Model":
        add_textbox(slide, base_x + 0.25, base_y + 0.8, 2.8, 0.2, "Semantic model preview", font_size=13, color_hex=PALETTE["ink"], bold=True)
        for idx, label in enumerate(["Incidents", "Queue", "Severity", "Opened Week", "SLA Risk"]):
            add_chip(slide, base_x + 0.25 + (idx % 2) * 1.72, base_y + 1.15 + (idx // 2) * 0.52, 1.45, label, PALETTE["teal_soft"], PALETTE["teal_deep"])
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.25, base_y + 2.9, 3.35, 1.05, PALETTE["bg_alt"], PALETTE["line"])
        add_textbox(slide, base_x + 0.4, base_y + 3.06, 2.0, 0.2, "Candidate KPIs", font_size=13, color_hex=PALETTE["ink"], bold=True)
        add_textbox(slide, base_x + 0.4, base_y + 3.35, 2.8, 0.45, "Backlog volume\nSLA breach rate\nMedian resolution time", font_size=12, color_hex=PALETTE["ink_soft"])
    elif mode == "Plan":
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.22, base_y + 0.82, 3.38, 0.95, PALETTE["bg_alt"], PALETTE["line"])
        add_textbox(slide, base_x + 0.36, base_y + 0.98, 3.0, 0.4, '"Show the current incident trend, SLA risk, and which queue needs attention."', font_size=12, color_hex=PALETTE["ink"], italic=True)
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.56, base_y + 2.7, 2.7, 1.55, PALETTE["teal_soft"], PALETTE["teal_soft"])
        add_textbox(slide, base_x + 0.82, base_y + 2.95, 2.2, 0.2, "Chosen archetype", font_size=12, color_hex=PALETTE["teal_deep"], bold=True)
        add_textbox(slide, base_x + 0.82, base_y + 3.25, 2.0, 0.24, "Operational Monitoring View", font_size=16, color_hex=PALETTE["teal_deep"], bold=True)
    elif mode == "Report":
        add_textbox(slide, base_x + 0.22, base_y + 0.78, 2.0, 0.2, "Renderer-owned report", font_size=13, color_hex=PALETTE["ink"], bold=True)
        for idx in range(3):
            add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.22 + idx * 1.1, base_y + 1.12, 0.94, 0.62, PALETTE["bg_alt"], PALETTE["line"])
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.22, base_y + 2.0, 3.38, 1.5, PALETTE["bg_alt"], PALETTE["line"])
        points = [(base_x + 0.42, base_y + 3.12), (base_x + 1.0, base_y + 2.72), (base_x + 1.64, base_y + 2.94), (base_x + 2.32, base_y + 2.35), (base_x + 3.05, base_y + 2.6)]
        for idx in range(len(points) - 1):
            x1, y1 = points[idx]
            x2, y2 = points[idx + 1]
            connector = slide.shapes.add_connector(1, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
            connector.line.color.rgb = rgb(PALETTE["teal"])
            connector.line.width = Pt(2)
        for px, py in points:
            add_shape(slide, MSO_AUTO_SHAPE_TYPE.OVAL, px - 0.04, py - 0.04, 0.08, 0.08, PALETTE["teal"], PALETTE["teal"])
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, base_x + 0.22, base_y + 3.78, 3.38, 1.18, PALETTE["white"], PALETTE["line"])


def add_cover(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.RECTANGLE, 8.6, 0, 4.733, 7.5, PALETTE["teal_deep"], PALETTE["teal_deep"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.OVAL, 9.7, 0.7, 2.6, 2.6, PALETTE["teal"], PALETTE["teal"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.OVAL, 10.95, 4.65, 1.7, 1.7, PALETTE["amber"], PALETTE["amber"])
    add_eyebrow(slide, spec)
    add_textbox(slide, 0.72, 0.92, 6.3, 1.5, spec.title, font_name="Georgia", font_size=31, color_hex=PALETTE["ink"], bold=True)
    add_textbox(slide, 0.74, 2.28, 5.5, 0.8, spec.subtitle, font_size=18, color_hex=PALETTE["ink_soft"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.72, 3.18, 6.55, 1.25, PALETTE["white"], PALETTE["line"])
    add_textbox(slide, 1.02, 3.48, 5.85, 0.56, "\n".join(spec.notes or []), font_name="Georgia", font_size=21, color_hex=PALETTE["ink"], italic=True)
    add_textbox(slide, 8.98, 1.58, 2.8, 0.3, "Guided product flow", font_size=16, color_hex=PALETTE["white"], bold=True)
    for idx, chip in enumerate(spec.chips or []):
        add_chip(slide, 8.98 + (idx % 2) * 1.7, 2.12 + (idx // 2) * 0.58, 1.46, chip, PALETTE["teal_soft"], PALETTE["teal_deep"])


def add_problem(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    start_x = 0.9
    y = 2.25
    step_w = 1.8
    for idx, step in enumerate(spec.steps or []):
        fill = PALETTE["amber_soft"] if idx in (1, 3) else PALETTE["bg_alt"]
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, start_x + idx * 2.3, y, step_w, 1.02, fill, PALETTE["line"])
        add_textbox(slide, start_x + idx * 2.3 + 0.18, y + 0.27, step_w - 0.36, 0.42, step, font_size=14, color_hex=PALETTE["ink"], bold=True, align=PP_ALIGN.CENTER)
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.92, 4.05, 11.4, 2.08, PALETTE["white"], PALETTE["line"])
    add_bullets(slide, 1.2, 4.42, 10.5, 1.4, spec.bullets or [], font_size=18, bullet_color_hex=PALETTE["amber"])


def add_pillars(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    for idx, chip in enumerate(spec.chips or []):
        add_chip(slide, 0.82 + idx * 2.25, 2.36, 2.02, chip, PALETTE["teal_soft"], PALETTE["teal_deep"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.82, 3.08, 6.25, 2.52, PALETTE["white"], PALETTE["line"])
    add_bullets(slide, 1.08, 3.45, 5.65, 1.8, spec.bullets or [], font_size=18)
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 7.48, 2.36, 5.0, 3.24, PALETTE["teal_deep"], PALETTE["teal_deep"])
    add_textbox(slide, 7.85, 2.74, 4.15, 0.3, "What the user actually says", font_size=16, color_hex=PALETTE["white"], bold=True)
    add_textbox(slide, 7.84, 3.28, 4.1, 1.42, '"Show the current incident trend, SLA risk, and which queue needs the most attention this week."', font_name="Georgia", font_size=22, color_hex=PALETTE["white"], italic=True)


def add_workflow(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    start_x = 0.86
    y = 2.7
    for idx, step in enumerate(spec.steps or []):
        fill = PALETTE["teal_soft"] if idx in (0, 4) else PALETTE["bg_alt"]
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.OVAL, start_x + idx * 2.08, y, 0.72, 0.72, fill, fill)
        add_textbox(slide, start_x + idx * 2.08 + 0.11, y + 0.2, 0.5, 0.2, str(idx + 1), font_size=17, color_hex=PALETTE["teal_deep"], bold=True, align=PP_ALIGN.CENTER)
        add_textbox(slide, start_x + idx * 2.08 - 0.2, y + 0.96, 1.1, 0.4, step, font_size=15, color_hex=PALETTE["ink"], bold=True, align=PP_ALIGN.CENTER)
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.86, 5.02, 11.65, 0.72, PALETTE["teal_deep"], PALETTE["teal_deep"])
    add_textbox(slide, 1.16, 5.23, 4.0, 0.2, "Methodology and audit stay visible across the full flow", font_size=15, color_hex=PALETTE["white"], bold=True)
    for idx, note in enumerate(spec.notes or []):
        add_chip(slide, 0.92 + idx * 1.98, 6.06, 1.72, note, PALETTE["bg_alt"], PALETTE["ink_soft"])


def add_module_slide(slide, spec: SlideSpec, visual_mode: str) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.84, 2.18, 7.45, 4.45, PALETTE["white"], PALETTE["line"])
    add_textbox(slide, 1.08, 2.48, 2.3, 0.2, "What this module owns", font_size=15, color_hex=PALETTE["ink"], bold=True)
    add_bullets(slide, 1.08, 2.84, 6.6, 2.78, spec.bullets or [], font_size=17)
    add_textbox(slide, 1.08, 5.78, 1.2, 0.2, "Outputs", font_size=15, color_hex=PALETTE["ink"], bold=True)
    for idx, output in enumerate(spec.outputs or []):
        add_chip(slide, 1.08 + idx * 1.7, 6.08, 1.52, output, PALETTE["teal_soft"], PALETTE["teal_deep"])
    add_module_visual(slide, visual_mode)


def add_split_slide(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.86, 2.25, 5.85, 4.15, PALETTE["white"], PALETTE["line"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 6.95, 2.25, 5.48, 4.15, PALETTE["teal_deep"], PALETTE["teal_deep"])
    add_textbox(slide, 1.16, 2.58, 2.2, 0.2, spec.left_title, font_name="Georgia", font_size=22, color_hex=PALETTE["ink"], bold=True)
    add_bullets(slide, 1.16, 3.04, 5.0, 2.9, spec.left_items or [], font_size=17)
    add_textbox(slide, 7.26, 2.58, 2.5, 0.2, spec.right_title, font_name="Georgia", font_size=22, color_hex=PALETTE["white"], bold=True)
    add_bullets(slide, 7.22, 3.04, 4.7, 2.85, spec.right_items or [], font_size=17, color_hex=PALETTE["white"], bullet_color_hex="#DCEBE9")


def add_grid_slide(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    for idx, note in enumerate(spec.notes or []):
        row = idx // 3
        col = idx % 3
        x = 0.86 + col * 4.15
        y = 2.45 + row * 1.75
        fill = PALETTE["teal_soft"] if idx in (0, 5) else PALETTE["white"]
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, x, y, 3.6, 1.26, fill, PALETTE["line"])
        title, use_case = note.split(" | ", 1)
        add_textbox(slide, x + 0.2, y + 0.18, 3.1, 0.22, title, font_name="Georgia", font_size=18, color_hex=PALETTE["ink"], bold=True)
        add_textbox(slide, x + 0.2, y + 0.55, 3.0, 0.42, use_case, font_size=13, color_hex=PALETTE["ink_soft"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.86, 6.33, 11.55, 0.54, PALETTE["amber_soft"], PALETTE["amber_soft"])
    add_textbox(slide, 1.14, 6.47, 9.7, 0.16, "No blank canvas. No arbitrary chart soup. The renderer keeps the experience focused.", font_size=14, color_hex=PALETTE["amber"], bold=True)


def add_architecture_slide(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    layers = [
        ("Frontend", "Next.js guided workflow shell + report surfaces + methodology rail", PALETTE["teal_soft"], PALETTE["ink"]),
        ("Orchestration", "FastAPI routes, session state, contracts, workflow gating", PALETTE["white"], PALETTE["ink"]),
        ("Domain engines", "Profile | Repair | Semantic | Intent | Plan | Compute | Render | Trust | Eval", PALETTE["white"], PALETTE["ink"]),
        ("Storage + contracts", "JSON Schema | local files | SQLite | DuckDB | golden datasets", PALETTE["amber_soft"], PALETTE["amber"]),
    ]
    y = 2.2
    for label, body, fill, text in layers:
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.96, y, 11.45, 0.92, fill, PALETTE["line"])
        add_textbox(slide, 1.22, y + 0.16, 2.45, 0.2, label, font_name="Georgia", font_size=17, color_hex=text, bold=True)
        add_textbox(slide, 3.72, y + 0.2, 7.75, 0.36, body, font_size=14, color_hex=text)
        y += 1.05
    add_textbox(slide, 0.98, 6.58, 7.7, 0.26, "Core rule: AI planning stays separate from deterministic computation and renderer-owned output.", font_size=15, color_hex=PALETTE["teal"], bold=True)


def add_demo_slide(slide, spec: SlideSpec) -> None:
    set_slide_bg(slide, PALETTE["bg"])
    add_standard_title(slide, spec)
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 0.86, 2.2, 6.4, 4.35, PALETTE["white"], PALETTE["line"])
    add_textbox(slide, 1.14, 2.52, 3.0, 0.22, "Live demo path", font_name="Georgia", font_size=20, color_hex=PALETTE["ink"], bold=True)
    for idx, step in enumerate(spec.steps or []):
        add_shape(slide, MSO_AUTO_SHAPE_TYPE.OVAL, 1.16, 2.98 + idx * 0.64, 0.34, 0.34, PALETTE["teal"], PALETTE["teal"])
        add_textbox(slide, 1.26, 3.06 + idx * 0.64, 0.16, 0.12, str(idx + 1), font_size=10, color_hex=PALETTE["white"], bold=True, align=PP_ALIGN.CENTER)
        add_textbox(slide, 1.64, 3.02 + idx * 0.64, 4.95, 0.24, step, font_size=16, color_hex=PALETTE["ink"])
    add_shape(slide, MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, 7.58, 2.2, 4.84, 4.35, PALETTE["teal_deep"], PALETTE["teal_deep"])
    add_textbox(slide, 7.95, 2.54, 3.2, 0.22, "What the room should notice", font_name="Georgia", font_size=20, color_hex=PALETTE["white"], bold=True)
    add_bullets(slide, 7.9, 3.0, 3.95, 2.3, spec.bullets or [], font_size=16, color_hex=PALETTE["white"], bullet_color_hex="#DCEBE9")
    add_textbox(slide, 7.95, 5.64, 3.4, 0.54, "From messy spreadsheet to trustworthy report,\nwithout making the user design charts by hand.", font_name="Georgia", font_size=19, color_hex=PALETTE["white"], italic=True)


def build_ppt() -> Presentation:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    layout = prs.slide_layouts[6]
    for index, spec in enumerate(SLIDES, start=1):
        slide = prs.slides.add_slide(layout)
        if spec.kind == "cover":
            add_cover(slide, spec)
        elif spec.kind == "problem":
            add_problem(slide, spec)
        elif spec.kind == "pillars":
            add_pillars(slide, spec)
        elif spec.kind == "workflow":
            add_workflow(slide, spec)
        elif spec.kind == "module":
            add_module_slide(slide, spec, spec.title.split("|")[0].strip().split()[-1])
        elif spec.kind == "split":
            add_split_slide(slide, spec)
        elif spec.kind == "grid":
            add_grid_slide(slide, spec)
        elif spec.kind == "architecture":
            add_architecture_slide(slide, spec)
        elif spec.kind == "demo":
            add_demo_slide(slide, spec)
        add_footer(slide, index)
    return prs


def draw_module_visual(draw: ImageDraw.ImageDraw, mode: str) -> None:
    x = 1060
    y = 180
    rounded_rect(draw, (x, y, x + 450, y + 540), PALETTE["white"], PALETTE["line"], 28)
    draw.rectangle((x, y, x + 450, y + 58), fill=pil_rgb(PALETTE["bg_alt"]))
    draw_text(draw, (x + 24, y + 18), "Guided module view", 20, PALETTE["ink"], bold=True)
    if mode == "Analyze":
        for idx, label in enumerate(["Overview", "Fields", "Risks", "Repair"]):
            pill(draw, x + 24 + idx * 104, y + 78, 88, 36, label, PALETTE["bg_alt"], PALETTE["ink_soft"])
        rounded_rect(draw, (x + 24, y + 136, x + 412, y + 208), PALETTE["teal_soft"], PALETTE["teal_soft"], 20)
        draw_text(draw, (x + 44, y + 160), "Ready with caveats | inspect evidence", 18, PALETTE["teal_deep"], bold=True)
        for idx, row in enumerate(["ticket_id  |  identifier", "opened_at  |  time field", "queue  |  dimension", "severity  |  fragmented labels"]):
            rounded_rect(draw, (x + 24, y + 236 + idx * 64, x + 412, y + 286 + idx * 64), PALETTE["bg_alt"], PALETTE["line"], 18)
            draw_text(draw, (x + 42, y + 253 + idx * 64), row, 18, PALETTE["ink"])
    elif mode == "Fix":
        rounded_rect(draw, (x + 28, y + 86, x + 176, y + 248), PALETTE["bg_alt"], PALETTE["line"], 22)
        rounded_rect(draw, (x + 278, y + 86, x + 420, y + 248), PALETTE["teal_soft"], PALETTE["teal_soft"], 22)
        draw_text(draw, (x + 56, y + 116), "Raw upload", 22, PALETTE["ink"], bold=True)
        draw_text(draw, (x + 310, y + 116), "Working layer", 22, PALETTE["teal_deep"], bold=True)
        draw_text(draw, (x + 64, y + 154), "Immutable\noriginal file", 18, PALETTE["ink_soft"])
        draw_text(draw, (x + 318, y + 154), "Reviewable\ncleaned data", 18, PALETTE["teal_deep"])
        draw.line((x + 205, y + 182, x + 286, y + 182), fill=pil_rgb(PALETTE["amber"]), width=5)
        draw_text(draw, (x + 28, y + 290), "Transformation log", 20, PALETTE["ink"], bold=True)
        for idx, row in enumerate(["trim whitespace", "standardize booleans", "exclude unusable field", "date parsing review"]):
            rounded_rect(draw, (x + 28, y + 326 + idx * 50, x + 420, y + 366 + idx * 50), PALETTE["white"], PALETTE["line"], 14)
            draw_text(draw, (x + 44, y + 339 + idx * 50), row, 17, PALETTE["ink_soft"])
    elif mode == "Model":
        draw_text(draw, (x + 24, y + 84), "Semantic model preview", 20, PALETTE["ink"], bold=True)
        labels = ["Incidents", "Queue", "Severity", "Opened Week", "SLA Risk"]
        for idx, label in enumerate(labels):
            cx = x + 24 + (idx % 2) * 190
            cy = y + 126 + (idx // 2) * 56
            pill(draw, cx, cy, 156, 38, label, PALETTE["teal_soft"], PALETTE["teal_deep"])
        rounded_rect(draw, (x + 24, y + 330, x + 420, y + 458), PALETTE["bg_alt"], PALETTE["line"], 22)
        draw_text(draw, (x + 42, y + 350), "Candidate KPIs", 20, PALETTE["ink"], bold=True)
        draw_text(draw, (x + 42, y + 388), "Backlog volume\nSLA breach rate\nMedian resolution time", 18, PALETTE["ink_soft"])
    elif mode == "Plan":
        rounded_rect(draw, (x + 24, y + 92, x + 420, y + 206), PALETTE["bg_alt"], PALETTE["line"], 20)
        draw_text(draw, (x + 44, y + 122), '"Show the current incident trend,\nSLA risk, and which queue needs attention."', 18, PALETTE["ink"])
        rounded_rect(draw, (x + 74, y + 334, x + 366, y + 516), PALETTE["teal_soft"], PALETTE["teal_soft"], 24)
        draw_text(draw, (x + 100, y + 362), "Chosen archetype", 18, PALETTE["teal_deep"], bold=True)
        draw_text(draw, (x + 100, y + 398), "Operational Monitoring View", 24, PALETTE["teal_deep"], bold=True)
    elif mode == "Report":
        draw_text(draw, (x + 24, y + 82), "Renderer-owned report", 20, PALETTE["ink"], bold=True)
        for idx in range(3):
            rounded_rect(draw, (x + 24 + idx * 118, y + 126, x + 120 + idx * 118, y + 196), PALETTE["bg_alt"], PALETTE["line"], 16)
        rounded_rect(draw, (x + 24, y + 230, x + 420, y + 428), PALETTE["bg_alt"], PALETTE["line"], 20)
        points = [(x + 58, y + 370), (x + 148, y + 308), (x + 248, y + 338), (x + 330, y + 262), (x + 392, y + 292)]
        draw.line(points, fill=pil_rgb(PALETTE["teal"]), width=5)
        for px, py in points:
            draw.ellipse((px - 6, py - 6, px + 6, py + 6), fill=pil_rgb(PALETTE["teal"]))
        rounded_rect(draw, (x + 24, y + 458, x + 420, y + 620), PALETTE["white"], PALETTE["line"], 20)


def draw_preview(spec: SlideSpec, slide_no: int) -> Image.Image:
    image = Image.new("RGB", (PREVIEW_W, PREVIEW_H), pil_rgb(PALETTE["bg"]))
    draw = ImageDraw.Draw(image)
    if spec.kind == "cover":
        draw.rectangle((1040, 0, PREVIEW_W, PREVIEW_H), fill=pil_rgb(PALETTE["teal_deep"]))
        draw.ellipse((1180, 80, 1440, 340), fill=pil_rgb(PALETTE["teal"]))
        draw.ellipse((1310, 560, 1478, 728), fill=pil_rgb(PALETTE["amber"]))
        draw_text(draw, (84, 58), spec.eyebrow.upper(), 18, PALETTE["teal"], bold=True)
        draw_text(draw, (84, 112), spec.title, 54, PALETTE["ink"], title=True, bold=True, max_width=700)
        draw_text(draw, (88, 270), spec.subtitle, 28, PALETTE["ink_soft"], max_width=640)
        rounded_rect(draw, (84, 390, 840, 540), PALETTE["white"], PALETTE["line"], 26)
        draw_text(draw, (120, 440), "\n".join(spec.notes or []), 34, PALETTE["ink"], title=True, max_width=650)
        draw_text(draw, (1110, 186), "Guided product flow", 24, PALETTE["white"], bold=True)
        for idx, chip in enumerate(spec.chips or []):
            pill(draw, 1110 + (idx % 2) * 150, 250 + (idx // 2) * 56, 128, 38, chip, PALETTE["teal_soft"], PALETTE["teal_deep"])
    elif spec.kind == "problem":
        draw_standard_header(draw, spec)
        for idx, step in enumerate(spec.steps or []):
            x = 110 + idx * 275
            fill = PALETTE["amber_soft"] if idx in (1, 3) else PALETTE["bg_alt"]
            rounded_rect(draw, (x, 270, x + 220, 380), fill, PALETTE["line"], 22)
            draw_text(draw, (x + 28, 308), step, 22, PALETTE["ink"], bold=True, max_width=164)
        rounded_rect(draw, (108, 500, 1494, 760), PALETTE["white"], PALETTE["line"], 28)
        draw_bullets(draw, 150, 560, spec.bullets or [], 28, PALETTE["ink"], PALETTE["amber"], max_width=1250)
    elif spec.kind == "pillars":
        draw_standard_header(draw, spec)
        for idx, chip in enumerate(spec.chips or []):
            pill(draw, 104 + idx * 260, 276, 228, 42, chip, PALETTE["teal_soft"], PALETTE["teal_deep"])
        rounded_rect(draw, (104, 360, 840, 720), PALETTE["white"], PALETTE["line"], 28)
        draw_bullets(draw, 146, 420, spec.bullets or [], 27, PALETTE["ink"], PALETTE["teal"], max_width=620)
        rounded_rect(draw, (900, 276, 1498, 720), PALETTE["teal_deep"], PALETTE["teal_deep"], 30)
        draw_text(draw, (946, 330), "What the user actually says", 24, PALETTE["white"], bold=True)
        draw_text(draw, (946, 410), '"Show the current incident trend, SLA risk,\nand which queue needs the most attention."', 34, PALETTE["white"], title=True, max_width=480)
    elif spec.kind == "workflow":
        draw_standard_header(draw, spec)
        for idx, step in enumerate(spec.steps or []):
            x = 110 + idx * 235
            fill = PALETTE["teal_soft"] if idx in (0, 4) else PALETTE["bg_alt"]
            draw.ellipse((x, 332, x + 74, 406), fill=pil_rgb(fill), outline=pil_rgb(fill))
            draw_text(draw, (x + 27, 349), str(idx + 1), 28, PALETTE["teal_deep"], bold=True)
            draw_text(draw, (x - 22, 430), step, 22, PALETTE["ink"], bold=True, max_width=120)
        rounded_rect(draw, (110, 600, 1490, 666), PALETTE["teal_deep"], PALETTE["teal_deep"], 24)
        draw_text(draw, (148, 620), "Methodology and audit stay visible across the full flow", 24, PALETTE["white"], bold=True)
        for idx, note in enumerate(spec.notes or []):
            pill(draw, 116 + idx * 245, 716, 206, 40, note, PALETTE["bg_alt"], PALETTE["ink_soft"])
    elif spec.kind == "module":
        draw_standard_header(draw, spec)
        rounded_rect(draw, (104, 278, 992, 810), PALETTE["white"], PALETTE["line"], 28)
        draw_text(draw, (136, 320), "What this module owns", 24, PALETTE["ink"], bold=True)
        draw_bullets(draw, 136, 372, spec.bullets or [], 26, PALETTE["ink"], PALETTE["teal"], max_width=760)
        draw_text(draw, (136, 720), "Outputs", 24, PALETTE["ink"], bold=True)
        for idx, output in enumerate(spec.outputs or []):
            pill(draw, 136 + idx * 200, 760, 176, 40, output, PALETTE["teal_soft"], PALETTE["teal_deep"])
        draw_module_visual(draw, spec.title.split("|")[0].strip().split()[-1])
    elif spec.kind == "split":
        draw_standard_header(draw, spec)
        rounded_rect(draw, (106, 286, 812, 810), PALETTE["white"], PALETTE["line"], 28)
        rounded_rect(draw, (846, 286, 1492, 810), PALETTE["teal_deep"], PALETTE["teal_deep"], 28)
        draw_text(draw, (140, 330), spec.left_title, 38, PALETTE["ink"], title=True, bold=True)
        draw_bullets(draw, 140, 400, spec.left_items or [], 26, PALETTE["ink"], PALETTE["teal"], max_width=590)
        draw_text(draw, (880, 330), spec.right_title, 38, PALETTE["white"], title=True, bold=True)
        draw_bullets(draw, 880, 400, spec.right_items or [], 26, PALETTE["white"], "#DCEBE9", max_width=560)
    elif spec.kind == "grid":
        draw_standard_header(draw, spec)
        for idx, note in enumerate(spec.notes or []):
            row = idx // 3
            col = idx % 3
            x = 106 + col * 470
            y = 300 + row * 182
            fill = PALETTE["teal_soft"] if idx in (0, 5) else PALETTE["white"]
            rounded_rect(draw, (x, y, x + 400, y + 136), fill, PALETTE["line"], 24)
            title_part, body_part = note.split(" | ", 1)
            draw_text(draw, (x + 24, y + 24), title_part, 28, PALETTE["ink"], title=True, bold=True, max_width=340)
            draw_text(draw, (x + 24, y + 72), body_part, 20, PALETTE["ink_soft"], max_width=340)
    elif spec.kind == "architecture":
        draw_standard_header(draw, spec)
        layers = [
            ("Frontend", "Next.js guided workflow shell + report surfaces + methodology rail", PALETTE["teal_soft"], PALETTE["ink"]),
            ("Orchestration", "FastAPI routes, session state, contracts, workflow gating", PALETTE["white"], PALETTE["ink"]),
            ("Domain engines", "Profile | Repair | Semantic | Intent | Plan | Compute | Render | Trust | Eval", PALETTE["white"], PALETTE["ink"]),
            ("Storage + contracts", "JSON Schema | local files | SQLite | DuckDB | golden datasets", PALETTE["amber_soft"], PALETTE["amber"]),
        ]
        y = 270
        for label, body, fill, text_color in layers:
            rounded_rect(draw, (120, y, 1480, y + 92), fill, PALETTE["line"], 24)
            draw_text(draw, (160, y + 20), label, 28, text_color, title=True, bold=True, max_width=270)
            draw_text(draw, (540, y + 24), body, 22, text_color, max_width=860)
            y += 110
    elif spec.kind == "demo":
        draw_standard_header(draw, spec)
        rounded_rect(draw, (106, 280, 860, 810), PALETTE["white"], PALETTE["line"], 28)
        draw_text(draw, (142, 324), "Live demo path", 34, PALETTE["ink"], title=True, bold=True)
        for idx, step in enumerate(spec.steps or []):
            draw.ellipse((146, 406 + idx * 78, 180, 440 + idx * 78), fill=pil_rgb(PALETTE["teal"]))
            draw_text(draw, (158, 414 + idx * 78), str(idx + 1), 14, PALETTE["white"], bold=True)
            draw_text(draw, (206, 406 + idx * 78), step, 24, PALETTE["ink"], max_width=580)
        rounded_rect(draw, (902, 280, 1490, 810), PALETTE["teal_deep"], PALETTE["teal_deep"], 28)
        draw_text(draw, (942, 324), "What the room should notice", 34, PALETTE["white"], title=True, bold=True, max_width=480)
        draw_bullets(draw, 942, 406, spec.bullets or [], 24, PALETTE["white"], "#DCEBE9", max_width=480)
    draw_text(draw, (84, 844), "AI-First Report Builder | Intro / demo", 16, PALETTE["stone"])
    draw_text(draw, (1496, 844), str(slide_no), 16, PALETTE["stone"], bold=True)
    return image


def save_previews() -> None:
    preview_dir = OUTPUT_DIR / "slides"
    preview_dir.mkdir(parents=True, exist_ok=True)
    previews: list[Image.Image] = []
    for idx, spec in enumerate(SLIDES, start=1):
        image = draw_preview(spec, idx)
        image.save(preview_dir / f"slide-{idx:02d}.png")
        previews.append(image)
    columns = 2
    thumb_w = 520
    thumb_h = int(thumb_w * PREVIEW_H / PREVIEW_W)
    gutter = 36
    rows = math.ceil(len(previews) / columns)
    sheet = Image.new("RGB", (columns * thumb_w + (columns + 1) * gutter, rows * (thumb_h + 58) + (rows + 1) * gutter), pil_rgb(PALETTE["bg_alt"]))
    draw = ImageDraw.Draw(sheet)
    for idx, image in enumerate(previews):
        row = idx // columns
        col = idx % columns
        x = gutter + col * (thumb_w + gutter)
        y = gutter + row * (thumb_h + 58 + gutter)
        thumb = image.resize((thumb_w, thumb_h))
        sheet.paste(thumb, (x, y))
        draw.rounded_rectangle((x, y, x + thumb_w, y + thumb_h), radius=20, outline=pil_rgb(PALETTE["line"]), width=2)
        draw_text(draw, (x + 8, y + thumb_h + 12), f"{idx + 1}. {SLIDES[idx].title}", 18, PALETTE["ink"], bold=True, max_width=500)
    sheet.save(CONTACT_SHEET_PATH)


def write_qc_notes() -> None:
    QC_NOTES_PATH.write_text(
        "AI-First Report Builder intro/demo deck QC\n\n"
        "- Background: warm ivory for low glare and executive tone.\n"
        "- Primary text: deep ink teal for strong contrast.\n"
        "- Accent: restrained teal for product identity and guided flow.\n"
        "- Secondary accent: amber for tension and trust cues.\n"
        "- Typography: Georgia for titles and thesis moments, Segoe UI for operational clarity.\n"
        "- Slide count: 14.\n"
        "- Intended use: founder intro, design partner walkthrough, and product demo opening.\n"
        "- Density rule: most slides capped at four bullets and one core story.\n",
        encoding="utf-8",
    )


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    prs = build_ppt()
    prs.save(PPTX_PATH)
    save_previews()
    write_qc_notes()
    print(f"Wrote {PPTX_PATH}")
    print(f"Wrote {CONTACT_SHEET_PATH}")
    print(f"Wrote {QC_NOTES_PATH}")


if __name__ == "__main__":
    main()
