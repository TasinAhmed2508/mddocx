import pytest

from mddocx import Compiler, RenderConfig
from mddocx.ooxml.package import read_parts, write_parts


@pytest.mark.parametrize("enabled", [True, False])
def test_unverified_comment_does_not_report_false_visible_text_drift(tmp_path, enabled):
    source = tmp_path / "comments.md"
    source.write_text("Before\u200b {>>Reviewer note<<} after.\n", encoding="utf-8")
    config = RenderConfig()
    config.native_comments.enabled = enabled
    compiler = Compiler(config)
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    report = compiler.verify(source, blob)
    assert not report.ok
    assert report.findings and all(finding.code == "VERIFY304" for finding in report.findings)
    parts = read_parts(blob)
    parts["word/document.xml"] = parts["word/document.xml"].replace(
        "Before\u200b".encode(), b"Before"
    )
    changed = compiler.verify(source, write_parts(parts))
    assert any(finding.code == "VERIFY303" for finding in changed.findings)
