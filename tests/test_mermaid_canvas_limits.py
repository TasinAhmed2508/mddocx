from io import BytesIO

from docx import Document
from PIL import Image
import pytest

from mddocx import Compiler, MermaidConfig, RenderConfig
from mddocx.diagrams import MermaidRenderer, MermaidRenderError
from mddocx.diagnostics import MddocxError


@pytest.mark.parametrize(
    "source",
    [
        "sequenceDiagram\n"
        + "\n".join(f"participant P{i}" for i in range(500))
        + "\n"
        + "\n".join("P0->>P499: Message" for _ in range(1000)),
        "sequenceDiagram\n"
        + "\n".join(f"participant P{i}" for i in range(50))
        + "\n"
        + "\n".join("P0->>P49: Message" for _ in range(80)),
        "erDiagram\n" + "\n".join(f"A{i} ||--o{{ B{i} : owns" for i in range(1000)),
        "mindmap\n" + "\n".join(f"  Node{i}" for i in range(300)),
        "classDiagram\n" + "\n".join(f"Class{i}" for i in range(450)),
        "flowchart TD\n" + "\n".join(f"Node{i}" for i in range(500)),
    ],
)
def test_oversized_mermaid_canvas_is_rejected_before_allocation(tmp_path, monkeypatch, source):
    def forbidden(*args, **kwargs):
        pytest.fail("Oversized diagram reached pixel allocation")

    monkeypatch.setattr(Image, "new", forbidden)
    with pytest.raises(MermaidRenderError, match="too large"):
        MermaidRenderer().render(source, tmp_path)


@pytest.mark.parametrize(
    "source",
    [
        "flowchart TD\nA --> B",
        "sequenceDiagram\nA->>B: Message",
        'pie\n"Alpha": 1\n"Beta": 2',
        "erDiagram\nA ||--o{ B : owns",
        "mindmap\n  Root\n    Child",
        "classDiagram\nA --> B",
    ],
)
def test_every_mermaid_allocation_family_requests_a_bounded_canvas(tmp_path, monkeypatch, source):
    class AllocationCaptured(Exception):
        pass

    requested = []

    def capture(mode, size, *args, **kwargs):
        width, height = size
        assert mode == "RGB"
        assert 0 < width <= 16000 and 0 < height <= 16000
        assert width * height <= 40_000_000
        requested.append(size)
        raise AllocationCaptured

    monkeypatch.setattr(Image, "new", capture)
    with pytest.raises(AllocationCaptured):
        MermaidRenderer().render(source, tmp_path)
    assert len(requested) == 1


@pytest.mark.parametrize("fallback", ["code", "error"])
def test_oversized_mermaid_uses_existing_diagnostic_and_source_fallback(tmp_path, fallback):
    source = "sequenceDiagram\n" + "\n".join(f"participant P{i}" for i in range(90))
    markdown = "~~~mermaid\n" + source + "\n~~~"
    compiler = Compiler(RenderConfig(mermaid=MermaidConfig(fallback=fallback)))
    if fallback == "error":
        with pytest.raises(MddocxError, match="DIAGRAM201"):
            compiler.compile_string(markdown)
    else:
        result = compiler.compile_string(markdown)
        (diagnostic,) = result.diagnostics
        assert diagnostic.code == "DIAGRAM201" and diagnostic.severity == "warning"
        doc = Document(BytesIO(result.output_bytes))
        assert not doc.inline_shapes
        assert "\n".join(p.text for p in doc.paragraphs) == source
