from io import BytesIO

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Mm
from lxml import etree
from PIL import Image
from PIL.PngImagePlugin import PngInfo
import pytest

from mddocx import Compiler, RenderConfig, build_project, render_many
from mddocx.diagrams import MermaidRenderer, MermaidRenderError
from mddocx.ooxml.package import read_parts, write_parts
from mddocx.ooxml import bangla
from mddocx.cli import main


def test_large_virtual_flowchart_canvas_allows_a_bounded_panel(tmp_path):
    renderer = MermaidRenderer()
    lines = ["flowchart TD", *(f"N{i} --> N{i + 1}" for i in range(349))]
    direction, nodes, edges = renderer._parse_flow(lines)
    levels = renderer._levels(nodes, edges)
    output = tmp_path / "panel.png"
    renderer._render_flowchart(
        direction,
        nodes,
        edges,
        levels,
        output,
        visible_nodes={"N0", "N1", "N2"},
        crop=(0, 0, 600, 700),
    )
    with Image.open(output) as picture:
        assert picture.size == (600, 700)
    with pytest.raises(MermaidRenderError, match="too large"):
        renderer._render_flowchart(direction, nodes, edges, levels, tmp_path / "whole.png")


@pytest.mark.parametrize("operator", ["-->", "---", "-.->", "==>"])
def test_flowchart_link_types_retain_their_semantics_and_visible_strokes(tmp_path, operator):
    renderer = MermaidRenderer()
    source = f"flowchart TD\nA[Start] {operator} B[Finish]"
    _, _, edges = renderer._parse_flow(source.splitlines())
    assert edges[0].kind == operator
    paths, _, _ = renderer.render_pages(source, tmp_path, width_inches=6, height_inches=9)
    with Image.open(paths[0]).convert("RGB") as picture:
        # The gap is between the two 240x120 nodes, independent of text/font metrics.
        center = picture.width // 2
        assert (picture.getpixel((center + 4, 269)) == (0, 0, 0)) == (operator != "---")
        assert (picture.getpixel((center, 201)) == (255, 255, 255)) == (operator == "-.->")
        assert (picture.getpixel((center + 2, 230)) == (0, 0, 0)) == (operator == "==>")
    markdown = tmp_path / "flow.md"
    markdown.write_text(f"~~~mermaid\n{source}\n~~~", encoding="utf-8")
    compiler = Compiler()
    output = compiler.compile_file(markdown, markdown.with_suffix(".docx")).output_bytes
    assert compiler.verify(markdown, output).ok


@pytest.mark.parametrize(
    "chain,kinds,labels",
    [
        ("A --> B --> C", ["-->", "-->"], ["", ""]),
        ("A --- B --> C", ["---", "-->"], ["", ""]),
        ("A -- yes --> B -- no --> C", ["-->", "-->"], ["yes", "no"]),
        ("A -.->|dotted| B ==> |thick| C", ["-.->", "==>"], ["dotted", "thick"]),
    ],
)
def test_flowchart_chains_keep_intermediate_nodes_and_all_labeled_links(chain, kinds, labels):
    _, nodes, edges = MermaidRenderer()._parse_flow(["flowchart TD", chain])
    assert list(nodes) == ["A", "B", "C"]
    assert [(edge.src, edge.dst) for edge in edges] == [("A", "B"), ("B", "C")]
    assert [edge.kind for edge in edges] == kinds
    assert [edge.label for edge in edges] == labels


@pytest.mark.parametrize("operator", ["-->", "---", "-.->", "==>"])
def test_long_flowchart_connections_keep_link_strokes_and_arrowheads(tmp_path, operator):
    paths, _, _ = MermaidRenderer().render_pages(
        f"flowchart TD\nA --> B --- C\nA {operator} C",
        tmp_path,
        width_inches=6,
        height_inches=9,
    )
    with Image.open(paths[0]).convert("RGB") as picture:
        center, lane = picture.width // 2, picture.width - 20
        assert (picture.getpixel((center + 4, 479)) == (0, 0, 0)) == (operator != "---")
        assert (picture.getpixel((lane, 215)) == (255, 255, 255)) == (operator == "-.->")
        assert (picture.getpixel((lane + 2, 250)) == (0, 0, 0)) == (operator == "==>")


@pytest.mark.parametrize("direction", ["TD", "BT", "LR", "RL"])
@pytest.mark.parametrize("caption_position", ["above", "below"])
@pytest.mark.parametrize("numbering", ["document", "section"])
def test_paginated_flowchart_structure_and_semantic_descriptions_verify_offline(
    tmp_path, monkeypatch, direction, caption_position, numbering
):
    source = tmp_path / "flow.md"
    source.write_text(
        '# Workflow\n\nBefore.\n\n~~~mermaid {#flow caption="Review workflow"}\n'
        + f"flowchart {direction}\n"
        + "\n".join(f"N{i}[Step {i}] -->|condition {i}| N{i + 1}[Step {i + 1}]" for i in range(15))
        + "\n~~~\n\nAfter. See [Figure @flow].",
        encoding="utf-8",
    )
    config = RenderConfig()
    config.references.figure_caption_position = caption_position
    config.references.caption_number_format = numbering
    compiler = Compiler(config)
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    document = Document(BytesIO(output))
    assert len(document.inline_shapes) > 1
    descriptions = [shape._inline.docPr.get("descr", "") for shape in document.inline_shapes]
    assert all("Flowchart " + direction in description for description in descriptions)
    assert any("N0: Step 0" in description for description in descriptions)

    def forbidden(*args, **kwargs):
        raise AssertionError("Verification must not render diagrams or fetch resources")

    monkeypatch.setattr(MermaidRenderer, "render_pages", forbidden)
    monkeypatch.setattr(MermaidRenderer, "_render_flowchart", forbidden)
    monkeypatch.setattr(Image, "new", forbidden)
    monkeypatch.setattr("urllib.request.OpenerDirector.open", forbidden)
    result = compiler.verify(source, output)
    assert result.ok, result.to_json()
    parts = read_parts(output)
    root = etree.fromstring(parts["word/document.xml"])
    first = next(root.iter(qn("wp:docPr")))
    first.set("descr", first.get("descr", "").replace("Step 0", "Deleted step"))
    parts["word/document.xml"] = etree.tostring(root)
    changed = compiler.verify(source, write_parts(parts))
    assert any(finding.code == "VERIFY303" and finding.line for finding in changed.findings)


@pytest.mark.parametrize(
    "edit",
    [
        "panel",
        "legend",
        "page_break",
        "swap_assets",
        "image",
        "binding",
        "changed_binding",
        "raster_size",
        "caption_field",
        "following_text",
    ],
)
def test_independently_edited_flowcharts_report_drift_or_missing_coverage(tmp_path, edit):
    source = tmp_path / "flow.md"
    source.write_text(
        'Before.\n\n~~~mermaid {#flow caption="Workflow"}\nflowchart TD\n'
        + "\n".join(f"N{i}[Step {i}] -->|condition {i}| N{i + 1}[Step {i + 1}]" for i in range(15))
        + "\n~~~\n\nAfter.",
        encoding="utf-8",
    )
    compiler = Compiler()
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, output).ok
    parts = read_parts(output)
    root = etree.fromstring(parts["word/document.xml"])
    relations = etree.fromstring(parts["word/_rels/document.xml.rels"])
    pictures = list(root.iter(qn("a:blip")))
    targets = {
        node.get("Id"): "word/" + node.get("Target")
        for node in relations
        if node.get("Target", "").startswith("media/")
    }
    target = targets[pictures[0].get(qn("r:embed"))]
    if edit == "panel":
        paragraph = pictures[0]
        while paragraph.tag != qn("w:p"):
            paragraph = paragraph.getparent()
        paragraph.getparent().remove(paragraph)
    elif edit in {"legend", "following_text"}:
        text = next(
            node
            for node in root.iter(qn("w:t"))
            if ("condition 0" in (node.text or "") if edit == "legend" else node.text == "After.")
        )
        text.text = "Changed content."
    elif edit == "page_break":
        marker = next(root.iter(qn("w:pageBreakBefore")))
        marker.getparent().remove(marker)
    elif edit == "swap_assets":
        wanted_ids = {picture.get(qn("r:embed")) for picture in pictures[1:3]}
        bindings = [relation for relation in relations if relation.get("Id") in wanted_ids]
        assert len(bindings) == 2
        with Image.open(BytesIO(parts["word/" + bindings[0].get("Target")])) as first:
            with Image.open(BytesIO(parts["word/" + bindings[1].get("Target")])) as second:
                assert first.size == second.size
        first_target = bindings[0].get("Target")
        bindings[0].set("Target", bindings[1].get("Target"))
        bindings[1].set("Target", first_target)
    elif edit == "image":
        parts[target] = b"broken image bytes"
    elif edit in {"binding", "changed_binding", "raster_size"}:
        with Image.open(BytesIO(parts[target])) as original:
            picture = original.copy()
            description = original.info["mddocx.flowchart"]
        if edit == "raster_size":
            picture = picture.crop((0, 0, picture.width, picture.height - 10))
        metadata = PngInfo()
        if edit != "binding":
            metadata.add_itxt(
                "mddocx.flowchart",
                "Wrong source graph" if edit == "changed_binding" else description,
            )
        stream = BytesIO()
        picture.save(stream, format="PNG", pnginfo=metadata)
        parts[target] = stream.getvalue()
    elif edit == "caption_field":
        instruction = next(
            node for node in root.iter(qn("w:instrText")) if "SEQ Figure" in (node.text or "")
        )
        instruction.text = instruction.text.replace("SEQ Figure", "SEQ Listing")
    parts["word/document.xml"] = etree.tostring(root)
    parts["word/_rels/document.xml.rels"] = etree.tostring(relations)
    result = compiler.verify(source, write_parts(parts))
    assert not result.ok
    assert any(
        finding.line
        and finding.code
        == ("VERIFY304" if edit == "binding" else "VERIFY301" if edit == "panel" else "VERIFY303")
        for finding in result.findings
    ), result.to_json()
    if edit in {"image", "binding", "changed_binding", "raster_size"}:
        assert any(finding.part == target for finding in result.findings)


@pytest.mark.parametrize("preserve", [False, True])
@pytest.mark.parametrize("landscape", [False, True])
def test_flowchart_planning_uses_effective_template_and_section_geometry(
    tmp_path, preserve, landscape
):
    template = Document()
    section = template.sections[0]
    section.page_width, section.page_height = Mm(180), Mm(340)
    section.left_margin = section.right_margin = Mm(20)
    section.top_margin = section.bottom_margin = Mm(15)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path, preserve_template_page_setup=preserve)
    config.page.size = "Letter"
    compiler = Compiler(config)
    source = tmp_path / "flow.md"
    source.write_text(
        ("<!-- sectionbreak orientation=landscape -->\n\n" if landscape else "")
        + "~~~mermaid\nflowchart LR\n"
        + "\n".join(f"N{i} --> N{i + 1}" for i in range(12))
        + "\n~~~",
        encoding="utf-8",
    )
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    result = compiler.verify(source, output)
    assert result.ok, result.to_json()


@pytest.mark.parametrize("bengali", [None, "SutonnyMJ"])
def test_multilingual_flowchart_descriptions_and_editable_keys_verify(
    tmp_path, monkeypatch, bengali
):
    monkeypatch.setattr(bangla, "installed_font_stems", lambda: frozenset({"sutonnymjregular"}))
    source = tmp_path / "flow.md"
    source.write_text(
        "~~~mermaid\nflowchart TD\nA[বাংলা ভাষা] -->|अगला| B[中文 日本語]\n~~~", encoding="utf-8"
    )
    config = RenderConfig()
    config.fonts.bengali = bengali
    compiler = Compiler(config)
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert "বাংলা ভাষা" in Document(BytesIO(output)).inline_shapes[0]._inline.docPr.get("descr")
    result = compiler.verify(source, output)
    assert result.ok, result.to_json()


def test_long_flowchart_compilation_limits_each_actual_panel_instead_of_the_virtual_canvas(
    tmp_path,
):
    source = tmp_path / "long.md"
    source.write_text(
        "~~~mermaid\nflowchart TD\n"
        + "\n".join(f"N{i} --> N{i + 1}" for i in range(349))
        + "\n~~~",
        encoding="utf-8",
    )
    config = RenderConfig()
    config.mermaid.fallback = "error"
    compiler = Compiler(config)
    output = compiler.compile_file(source, source.with_suffix(".docx"))
    assert not any(d.code == "DIAGRAM201" for d in output.diagnostics)
    assert len(Document(BytesIO(output.output_bytes)).inline_shapes) > 50
    result = compiler.verify(source, output.output_bytes)
    assert result.ok, result.to_json()


def test_source_limits_and_oversized_actual_panels_still_fail_before_drawing(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid diagram must fail before allocating a raster")

    monkeypatch.setattr(Image, "new", forbidden)
    with pytest.raises(MermaidRenderError, match="size limit"):
        MermaidRenderer(max_source_chars=10).plan_pages(
            "flowchart TD\nA --> B", width_inches=6, height_inches=9
        )
    lines = ["flowchart TD", *(f"N{i}" for i in range(500))]
    with pytest.raises(MermaidRenderError, match="too large"):
        MermaidRenderer().plan_pages("\n".join(lines), width_inches=6, height_inches=9)
    with pytest.raises(MermaidRenderError, match="Unsupported.*direction"):
        MermaidRenderer().plan_pages("flowchart BAD\nA --> B", width_inches=6, height_inches=9)


def test_project_rebuilds_old_flowchart_output_and_certifies_the_new_structure(
    tmp_path, monkeypatch
):
    import mddocx.project as project
    import mddocx.diagrams.mermaid as mermaid

    source = tmp_path / "main.md"
    source.write_text(
        "~~~mermaid\nflowchart TD\nA[Start] -->|yes| B[Finish]\n~~~", encoding="utf-8"
    )
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text("version: 1\nsources: [main.md]\n", encoding="utf-8")
    draw = MermaidRenderer._render_flowchart

    def legacy_draw(*args, **kwargs):
        kwargs["semantic_binding"] = None
        return draw(*args, **kwargs)

    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v40")
        legacy.setattr(MermaidRenderer, "_render_flowchart", legacy_draw)
        legacy.setattr(
            mermaid._FlowPlan,
            "description",
            lambda plan, index: f"Mermaid diagram, part {index + 1} of {len(plan.panels)}",
        )
        old = build_project(manifest)
        assert build_project(manifest).skipped
    old_output = old.output_path.read_bytes()
    assert not Compiler().verify(source, old_output).ok
    rebuilt = build_project(manifest)
    assert not rebuilt.skipped
    assert rebuilt.output_path.read_bytes() != old_output
    assert Compiler().verify(source, rebuilt.output_path).ok
    assert build_project(manifest).skipped


def test_flowchart_bindings_are_byte_reproducible_in_serial_and_parallel_batches(tmp_path):
    sources = []
    for index, direction in enumerate(("TD", "RL")):
        path = tmp_path / f"flow-{index}.md"
        path.write_text(f"~~~mermaid\nflowchart {direction}\nA -->|yes| B\n~~~", encoding="utf-8")
        sources.append(path)
    config = RenderConfig()
    config.page.orientation = "landscape"
    serial = render_many(sources, tmp_path / "serial", config=config)
    parallel = render_many(sources, tmp_path / "parallel", config=config, jobs=2)
    assert all(item.ok for item in [*serial, *parallel])
    for source, first, second in zip(sources, serial, parallel, strict=True):
        assert first.output_path.read_bytes() == second.output_path.read_bytes()
        assert Compiler(config).verify(source, second.output_path).ok


@pytest.mark.parametrize("restore", [False, True])
def test_flowchart_planning_follows_automatic_landscape_and_restoration(tmp_path, restore):
    source = tmp_path / "report.md"
    source.write_text(
        "| A | B | C | D | E | F |\n|---|---|---|---|---|---|\n|1|2|3|4|5|6|\n\n"
        + "~~~mermaid\nflowchart TD\n"
        + "\n".join(f"N{i} --> N{i + 1}" for i in range(15))
        + "\n~~~",
        encoding="utf-8",
    )
    config = RenderConfig()
    config.table.auto_landscape = True
    config.table.restore_portrait_after_landscape = restore
    compiler = Compiler(config)
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    result = compiler.verify(source, output)
    assert result.ok, result.to_json()


@pytest.mark.parametrize(
    "flags",
    [[], ["--caption-numbering", "section"], ["--orientation", "landscape", "--no-crossrefs"]],
)
def test_flowchart_cli_conversion_and_verification_match_effective_settings(
    tmp_path, capsys, flags
):
    source = tmp_path / "flow.md"
    source.write_text(
        '# Workflow\n\n~~~mermaid {#flow caption="Workflow"}\nflowchart LR\nA -->|yes| B\n~~~',
        encoding="utf-8",
    )
    output = source.with_suffix(".docx")
    assert main([str(source), "-o", str(output), *flags]) == 0
    capsys.readouterr()
    assert main(["verify", str(source), str(output), *flags, "--json"]) == 0
    import json

    assert json.loads(capsys.readouterr().out)["ok"]
