import json
import os

from docx import Document
from PIL import Image
import pytest

from mddocx import __version__
from mddocx import RenderConfig, render_many
from mddocx.cli import main
from mddocx.diagnostics import DiagnosticReporter


def test_sarif_identifies_the_current_distribution_and_preserves_version_overrides():
    reporter = DiagnosticReporter()
    reporter.warn("NORM201", "Example warning", "report.md", 3)
    report = json.loads(reporter.to_sarif())
    driver = report["runs"][0]["tool"]["driver"]
    assert driver["version"] == __version__
    assert driver["informationUri"] == "https://pypi.org/project/mddocx-native/"
    override = json.loads(reporter.to_sarif(tool_version="custom-build"))
    assert override["runs"][0]["tool"]["driver"]["version"] == "custom-build"


@pytest.mark.parametrize("mode", ["batch", "check"])
def test_cli_writes_empty_diagnostic_reports_for_clean_inputs(tmp_path, capsys, mode):
    sources = [tmp_path / "a.md", tmp_path / "b.md"]
    for source in sources:
        source.write_text("# Report", encoding="utf-8")
    report = tmp_path / "reports" / "diagnostics.json"
    sarif = report.with_suffix(".sarif")
    args = [str(path) for path in sources]
    if mode == "check":
        args.append("--check")
    assert (
        main(
            [
                *args,
                "--output-dir",
                str(tmp_path),
                "--json",
                "--diagnostics-json",
                str(report),
                "--diagnostics-sarif",
                str(sarif),
            ]
        )
        == 0
    )
    assert len(json.loads(capsys.readouterr().out)["results"]) == 2
    assert json.loads(report.read_text(encoding="utf-8")) == []
    assert json.loads(sarif.read_text(encoding="utf-8"))["runs"][0]["results"] == []
    assert all(source.with_suffix(".docx").exists() == (mode == "batch") for source in sources)


@pytest.mark.parametrize("jobs", [1, 2])
@pytest.mark.parametrize("fatal", [False, True])
def test_batch_diagnostic_reports_preserve_recovery_and_failure_details(
    tmp_path, capsys, jobs, fatal
):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    first.write_text("Before.\n\n~~~chart\nseries: broken\n~~~\n\nAfter.", encoding="utf-8")
    second.write_text("---\ntitle: [\n---\nBody." if fatal else "# Valid", encoding="utf-8")
    report, sarif = tmp_path / "report.json", tmp_path / "report.sarif"
    status = main(
        [
            str(first),
            str(second),
            "--output-dir",
            str(tmp_path),
            "--jobs",
            str(jobs),
            "--recover",
            "--json",
            "--diagnostics-json",
            str(report),
            "--diagnostics-sarif",
            str(sarif),
        ]
    )
    assert status == (2 if fatal else 3)
    result = json.loads(capsys.readouterr().out)
    assert [item["status"] for item in result["results"]] == [
        "recovered",
        "failed" if fatal else "ok",
    ]
    diagnostics = json.loads(report.read_text(encoding="utf-8"))
    assert diagnostics == [item for record in result["results"] for item in record["diagnostics"]]
    recovered = next(item for item in diagnostics if item["code"] == "RECOVER201")
    assert recovered["source_file"] == str(first) and recovered["line"] == 3
    sarif_results = json.loads(sarif.read_text(encoding="utf-8"))["runs"][0]["results"]
    assert [item["ruleId"] for item in sarif_results] == [item["code"] for item in diagnostics]
    if fatal:
        assert "PARSE353" in {item["code"] for item in diagnostics}
    assert "PARSE351" in "\n".join(p.text for p in Document(first.with_suffix(".docx")).paragraphs)


@pytest.mark.parametrize("check", [False, True])
def test_fail_fast_diagnostic_reports_only_include_attempted_files(tmp_path, capsys, check):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    first.write_text("---\ntitle: [\n---\nBody.", encoding="utf-8")
    second.write_text("# Valid", encoding="utf-8")
    report = tmp_path / "report.json"
    args = [
        str(first),
        str(second),
        "--output-dir",
        str(tmp_path),
        "--fail-fast",
        "--json",
        "--diagnostics-json",
        str(report),
    ]
    assert main([*args, *(["--check"] if check else [])]) == 2
    result = json.loads(capsys.readouterr().out)
    assert len(result["results"]) == 1
    diagnostics = json.loads(report.read_text(encoding="utf-8"))
    assert diagnostics[0]["source_file"] == str(first)
    assert diagnostics[0]["code"] == "PARSE353"
    assert not second.with_suffix(".docx").exists()


@pytest.mark.parametrize("mode", ["batch", "check", "check-fail-fast"])
@pytest.mark.parametrize("target", ["source", "image", "output", "same-report", "alias"])
def test_cli_reports_do_not_replace_inputs_outputs_or_each_other(tmp_path, capsys, mode, target):
    if mode.startswith("check") and target == "output":
        pytest.skip("Source checks do not produce DOCX outputs")
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    first.write_text(
        "---\ntitle: [\n---\nBroken." if mode == "check-fail-fast" else "# Report", encoding="utf-8"
    )
    second.write_text("![Protected](photo%20image.png)", encoding="utf-8")
    image = tmp_path / "photo image.png"
    Image.new("RGB", (8, 8), "navy").save(image)
    output = first.with_suffix(".docx")
    output.write_bytes(b"previous output")
    report = tmp_path / "report.json"
    if target == "alias":
        try:
            os.link(image, report)
        except OSError:
            pytest.skip("Hardlinks are unavailable")
    report = {"source": second, "image": image, "output": output}.get(target, report)
    originals = {path: path.read_bytes() for path in (first, second, image, output)}
    args = [
        str(first),
        str(second),
        "--output-dir",
        str(tmp_path),
        "--diagnostics-json",
        str(report),
    ]
    if target == "same-report":
        args += ["--diagnostics-sarif", str(report)]
    if mode.startswith("check"):
        args.append("--check")
    if mode == "check-fail-fast":
        args.append("--fail-fast")
    assert main(args) == 2
    assert "OUTPUT401" in capsys.readouterr().err
    assert all(path.read_bytes() == original for path, original in originals.items())
    assert not second.with_suffix(".docx").exists()


@pytest.mark.parametrize("jobs", [1, 2])
def test_batch_preserves_known_assets_even_when_their_consumer_exceeds_limits(tmp_path, jobs):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    first.write_text("# Producer", encoding="utf-8")
    second.write_text("![One](a.docx)\n\n![Two](a.docx)", encoding="utf-8")
    asset = first.with_suffix(".docx")
    Image.new("RGB", (8, 8), "navy").save(asset, format="PNG")
    original = asset.read_bytes()
    config = RenderConfig()
    config.limits.max_images = 1
    results = render_many([first, second], tmp_path, config, jobs=jobs)
    assert [item.diagnostics[0].code for item in results] == ["OUTPUT401", "LIMIT405"]
    assert asset.read_bytes() == original


def test_diagnostic_report_failure_preserves_previous_report_and_completed_outputs(
    tmp_path, capsys, monkeypatch
):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    for source in (first, second):
        source.write_text("# Complete", encoding="utf-8")
    report = tmp_path / "report.json"
    report.write_bytes(b"previous report")
    original_replace = type(report).replace

    def fail_report_replace(path, target):
        if target == report:
            raise PermissionError("Report is locked")
        return original_replace(path, target)

    monkeypatch.setattr(type(report), "replace", fail_report_replace)
    assert (
        main(
            [
                str(first),
                str(second),
                "--output-dir",
                str(tmp_path),
                "--json",
                "--diagnostics-json",
                str(report),
            ]
        )
        == 2
    )
    result = json.loads(capsys.readouterr().out)
    assert [item["status"] for item in result["results"]] == ["ok", "ok"]
    assert result["diagnostics"][0]["code"] == "CLI404"
    assert "Report is locked" in result["diagnostics"][0]["message"]
    assert report.read_bytes() == b"previous report"
    assert all(
        source.with_suffix(".docx").read_bytes().startswith(b"PK") for source in (first, second)
    )
    assert not list(tmp_path.glob(".mddocx-*.tmp"))


@pytest.mark.parametrize("check", [False, True])
@pytest.mark.parametrize("resource", ["template", "bibliography", "style"])
def test_reports_protect_configured_resources_before_parsing(tmp_path, capsys, check, resource):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    first.write_text("---\ntitle: [\n---\nBroken.", encoding="utf-8")
    second.write_text("# Valid", encoding="utf-8")
    target = tmp_path / ("template.docx" if resource == "template" else "resource.txt")
    target.write_bytes(b"protected configuration resource")
    option = {
        "template": "--template",
        "bibliography": "--bibliography",
        "style": "--citation-style-file",
    }[resource]
    args = [
        str(first),
        str(second),
        "--output-dir",
        str(tmp_path),
        option,
        str(target),
        "--diagnostics-json",
        str(target),
    ]
    assert main([*args, *(["--check"] if check else [])]) == 2
    assert "OUTPUT401" in capsys.readouterr().err
    assert target.read_bytes() == b"protected configuration resource"
    assert not first.with_suffix(".docx").exists()
    assert not second.with_suffix(".docx").exists()


@pytest.mark.parametrize("check", [False, True])
def test_per_file_io_failures_are_in_aggregate_reports(tmp_path, capsys, monkeypatch, check):
    from mddocx import Compiler, MarkdownWord

    first, second = tmp_path / "a.md", tmp_path / "b.md"
    for source in (first, second):
        source.write_text("# Report", encoding="utf-8")
    owner, method = (MarkdownWord, "check_file") if check else (Compiler, "compile_file")
    original = getattr(owner, method)

    def fail_first(self, source, *args, **kwargs):
        if source == first:
            raise PermissionError("Source is locked")
        return original(self, source, *args, **kwargs)

    monkeypatch.setattr(owner, method, fail_first)
    report = tmp_path / "report.json"
    args = [
        str(first),
        str(second),
        "--output-dir",
        str(tmp_path),
        "--json",
        "--diagnostics-json",
        str(report),
    ]
    assert main([*args, *(["--check"] if check else [])]) == 2
    result = json.loads(capsys.readouterr().out)
    assert [item["status"] for item in result["results"]] == ["failed", "ok"]
    diagnostic = json.loads(report.read_text(encoding="utf-8"))[0]
    assert diagnostic["code"] == "CLI404" and diagnostic["source_file"] == str(first)
    assert "Source is locked" in diagnostic["message"]
