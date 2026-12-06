from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image, ImageChops, ImageStat

_PAGES_MANIFEST = ".mddocx-pages.json"


class VisualQAUnavailable(RuntimeError):
    pass


@dataclass(slots=True)
class PageComparison:
    page: int
    similarity: float
    baseline: str
    actual: str


@dataclass(slots=True)
class VisualQAReport:
    page_count: int
    threshold: float
    comparisons: list[PageComparison] = field(default_factory=list)
    missing_baseline_pages: list[int] = field(default_factory=list)
    extra_baseline_pages: list[int] = field(default_factory=list)

    @property
    def min_similarity(self) -> float:
        return min((item.similarity for item in self.comparisons), default=0.0)

    @property
    def ok(self) -> bool:
        return (
            self.page_count > 0
            and not self.missing_baseline_pages
            and not self.extra_baseline_pages
            and self.page_count == len(self.comparisons)
            and all(item.similarity >= self.threshold for item in self.comparisons)
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "page_count": self.page_count,
            "threshold": self.threshold,
            "min_similarity": self.min_similarity,
            "ok": self.ok,
            "missing_baseline_pages": self.missing_baseline_pages,
            "extra_baseline_pages": self.extra_baseline_pages,
            "comparisons": [asdict(item) for item in self.comparisons],
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    def to_text(self) -> str:
        lines = [
            f"mddocx visual QA: {'PASS' if self.ok else 'DIFF'}",
            f"Pages: {self.page_count}",
            f"Threshold: {self.threshold:.4f}",
            f"Minimum similarity: {self.min_similarity:.4f}",
        ]
        for item in self.comparisons:
            status = "PASS" if item.similarity >= self.threshold else "DIFF"
            lines.append(f"  page {item.page}: {item.similarity:.4f} {status}")
        if self.missing_baseline_pages:
            lines.append(
                "Missing baseline pages: " + ", ".join(map(str, self.missing_baseline_pages))
            )
        if self.extra_baseline_pages:
            lines.append("Extra baseline pages: " + ", ".join(map(str, self.extra_baseline_pages)))
        return "\n".join(lines)


def render_docx_pages(docx_path: str | Path, output_dir: str | Path, dpi: int = 144) -> list[Path]:
    docx_path = Path(docx_path).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    office = shutil.which("libreoffice") or shutil.which("soffice")
    pdftoppm = shutil.which("pdftoppm")
    if not pdftoppm:
        raise VisualQAUnavailable("Visual QA requires pdftoppm.")

    with tempfile.TemporaryDirectory(prefix="mddocx-visual-") as tmp:
        tmp_path = Path(tmp)
        pdf = tmp_path / (docx_path.stem + ".pdf")
        _convert_to_pdf(docx_path, pdf, tmp_path, office)
        pages_dir = tmp_path / "pages"
        pages_dir.mkdir()
        prefix = pages_dir / "page"
        completed = subprocess.run(
            [pdftoppm, "-png", "-r", str(dpi), str(pdf), str(prefix)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
        if completed.returncode != 0:
            raise VisualQAUnavailable((completed.stderr or "pdftoppm failed").strip())
        return _publish_pages(_sorted_pages(pages_dir), output_dir)


def _convert_to_pdf(docx: Path, pdf: Path, temp_dir: Path, office: str | None) -> None:
    env = os.environ.copy()
    if office:
        profile, local_home = temp_dir / "lo-profile", temp_dir / "home"
        profile.mkdir()
        local_home.mkdir()
        env["HOME"] = str(local_home)
        command = [
            office,
            "--headless",
            f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(temp_dir),
            str(docx),
        ]
    elif os.name == "nt":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if not powershell:
            raise VisualQAUnavailable("Visual QA requires LibreOffice or Microsoft Word.")
        env["MDDOCX_VISUAL_INPUT"] = str(docx)
        env["MDDOCX_VISUAL_PDF"] = str(pdf)
        script = (
            "$word=New-Object -ComObject Word.Application; $word.Visible=$false; "
            "try {$doc=$word.Documents.Open($env:MDDOCX_VISUAL_INPUT,$false,$true); "
            "$doc.ExportAsFixedFormat($env:MDDOCX_VISUAL_PDF,17); $doc.Close(0)} "
            "finally {$word.Quit()}"
        )
        command = [powershell, "-NoProfile", "-NonInteractive", "-Command", script]
    else:
        raise VisualQAUnavailable("Visual QA requires LibreOffice/soffice or Microsoft Word.")
    completed = subprocess.run(
        command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120
    )
    if completed.returncode != 0 or not pdf.is_file():
        detail = (completed.stderr or completed.stdout or "Office PDF conversion failed").strip()
        raise VisualQAUnavailable(detail)


def compare_visual_pages(
    baseline_dir: str | Path, actual_dir: str | Path, threshold: float = 0.985
) -> VisualQAReport:
    baseline = _sorted_pages(Path(baseline_dir))
    actual = _sorted_pages(Path(actual_dir))
    baseline_map = {_page_number(path): path for path in baseline}
    actual_map = {_page_number(path): path for path in actual}
    comparisons: list[PageComparison] = []
    for page in sorted(set(baseline_map).intersection(actual_map)):
        score = image_similarity(baseline_map[page], actual_map[page])
        comparisons.append(
            PageComparison(page, score, str(baseline_map[page]), str(actual_map[page]))
        )
    return VisualQAReport(
        page_count=len(actual),
        threshold=threshold,
        comparisons=comparisons,
        missing_baseline_pages=sorted(set(actual_map).difference(baseline_map)),
        extra_baseline_pages=sorted(set(baseline_map).difference(actual_map)),
    )


def image_similarity(first: str | Path, second: str | Path) -> float:
    with Image.open(first) as a_raw, Image.open(second) as b_raw:
        a = a_raw.convert("L")
        b = b_raw.convert("L")
        if a.size != b.size:
            return 0.0
        diff = ImageChops.difference(a, b)
        # Mean absolute pixel difference mapped to [0, 1]. This deliberately
        # tolerates small anti-aliasing differences while reacting strongly to
        # shifted/missing equations, list markers, tables or page reflow.
        mean = ImageStat.Stat(diff).mean[0]
        return max(0.0, 1.0 - mean / 255.0)


def update_visual_baseline(actual_dir: str | Path, baseline_dir: str | Path) -> list[Path]:
    return _publish_pages(_sorted_pages(Path(actual_dir)), Path(baseline_dir))


def _publish_pages(pages: list[Path], directory: Path) -> list[Path]:
    if not pages:
        raise VisualQAUnavailable("No rendered page images were produced.")
    if sorted(_page_number(page) for page in pages) != list(range(1, len(pages) + 1)):
        raise VisualQAUnavailable("Rendered page numbers are missing or duplicated.")
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="mddocx-pages-", dir=directory))
    out = []
    for page in pages:
        if not page.is_file() or page.stat().st_size == 0:
            raise VisualQAUnavailable("A rendered page image is missing or empty.")
        target = run_dir / page.name
        shutil.copy2(page, target)
        out.append(target)
    manifest = run_dir / "manifest.tmp"
    manifest.write_text(
        json.dumps({"pages": [path.relative_to(directory).as_posix() for path in out]}),
        encoding="utf-8",
    )
    manifest.replace(directory / _PAGES_MANIFEST)
    return out


def _sorted_pages(directory: Path) -> list[Path]:
    manifest = directory / _PAGES_MANIFEST
    if manifest.exists() or manifest.is_symlink():
        try:
            values = json.loads(manifest.read_text(encoding="utf-8"))["pages"]
            if not isinstance(values, list) or not values:
                raise ValueError("empty or invalid page list")
            root = directory.resolve()
            pages = []
            for value in values:
                if not isinstance(value, str) or Path(value).is_absolute():
                    raise ValueError("invalid page path")
                path = (directory / value).resolve()
                if (
                    not path.is_relative_to(root)
                    or not path.is_file()
                    or path.stat().st_size == 0
                    or path.suffix != ".png"
                    or not path.name.startswith("page-")
                    or _page_number(path) <= 0
                ):
                    raise ValueError("missing, empty or invalid page")
                pages.append(path)
            if sorted(_page_number(path) for path in pages) != list(range(1, len(pages) + 1)):
                raise ValueError("missing or duplicate page numbers")
            return sorted(pages, key=_page_number)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise VisualQAUnavailable("The current rendered-page manifest is invalid.") from exc
    return sorted(directory.glob("page-*.png"), key=_page_number)


def _page_number(path: Path) -> int:
    try:
        return int(path.stem.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return 0
