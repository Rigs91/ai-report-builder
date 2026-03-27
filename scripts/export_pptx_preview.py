from __future__ import annotations

import math
import shutil
import sys
from pathlib import Path

import win32com.client  # type: ignore[import-untyped]
from PIL import Image, ImageOps, ImageDraw


def export_slides(pptx_path: Path, output_dir: Path) -> list[Path]:
    slides_dir = output_dir / "slides"
    if slides_dir.exists():
        shutil.rmtree(slides_dir)
    slides_dir.mkdir(parents=True, exist_ok=True)

    app = win32com.client.Dispatch("PowerPoint.Application")
    app.Visible = 1
    presentation = None
    try:
        presentation = app.Presentations.Open(str(pptx_path.resolve()), WithWindow=False)
        presentation.Export(str(slides_dir.resolve()), "PNG", 1600, 900)
    finally:
        if presentation is not None:
            presentation.Close()
        app.Quit()

    return sorted(slides_dir.glob("Slide*.PNG"))


def build_contact_sheet(slide_paths: list[Path], output_path: Path) -> None:
    if not slide_paths:
        raise RuntimeError("No slide images were exported.")

    thumbs = []
    for idx, path in enumerate(slide_paths, start=1):
        img = Image.open(path).convert("RGB")
        thumb = ImageOps.contain(img, (520, 293))
        canvas = Image.new("RGB", (560, 355), "#f3efe6")
        canvas.paste(thumb, ((560 - thumb.width) // 2, 18))
        draw = ImageDraw.Draw(canvas)
        draw.text((20, 320), f"{idx:02d}", fill="#1a2b2e")
        thumbs.append(canvas)

    cols = 3
    rows = math.ceil(len(thumbs) / cols)
    sheet = Image.new("RGB", (cols * 580, rows * 375), "#efe8db")

    for idx, thumb in enumerate(thumbs):
        x = (idx % cols) * 580 + 10
        y = (idx // cols) * 375 + 10
        sheet.paste(thumb, (x, y))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output_path)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    default_pptx = root / "output" / "presentation" / "refined" / "AI-First-Report-Builder-Intro-Demo-Refined.pptx"
    pptx_path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else default_pptx
    preview_dir = root / "output" / "presentation" / f"{pptx_path.stem}-preview"
    preview_dir.mkdir(parents=True, exist_ok=True)

    slide_paths = export_slides(pptx_path, preview_dir)
    contact_sheet_path = preview_dir / f"{pptx_path.stem}-contact-sheet.png"
    build_contact_sheet(slide_paths, contact_sheet_path)
    print(f"Exported {len(slide_paths)} slides to {preview_dir}")
    print(f"Contact sheet: {contact_sheet_path}")


if __name__ == "__main__":
    main()
