"""Pipeline 接駁：AI／原格式模式、強制實體、verify 掛鈎。"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from pathlib import Path

import pytest

import dm.pipeline as pipeline
from dm.engine.analyzer import force_whole_span
from dm.export.handlers import MarkdownExportHandler
from dm.io.base import TextSegment, apply_replacements
from dm.verify import verify_output


class FakeHandler:
    """一段正文 + 一段一定要遮嘅作者名。"""

    output_suffix = ".md"
    allowed_parts = None
    readback = staticmethod(MarkdownExportHandler.readback)

    def __init__(self, body: str, author: str) -> None:
        self.texts = [body, author]
        self.dropped = Counter({"圖片": 2})

    def segments(self):
        def writer(i):
            def _w(reps):
                self.texts[i] = apply_replacements(self.texts[i], reps)

            return _w

        return [
            TextSegment(self.texts[0], "fake:body", writer(0)),
            TextSegment(self.texts[1], "fake:author", writer(1), force_entity="PERSON"),
        ]

    def scrub_metadata(self):
        return []

    def save(self, path: Path) -> None:
        Path(path).write_text("\n".join(self.texts), encoding="utf-8")


@pytest.fixture
def fake_src(tmp_path):
    src = tmp_path / "src.fake"
    src.write_text("x", encoding="utf-8")
    return src


def _use_fake(monkeypatch, body, author):
    handler = FakeHandler(body, author)
    monkeypatch.setattr(pipeline, "get_handler", lambda *a, **k: handler)
    return handler


def test_forced_author_masked_even_if_ner_misses(ai_masker, monkeypatch, fake_src):
    _use_fake(monkeypatch, "本段冇敏感資料", "Keith Lam")
    result = ai_masker.mask_file(fake_src)
    text = result.output.read_text(encoding="utf-8")
    assert result.ok
    assert "Keith Lam" not in text
    assert re.search(r"PERSON_\d{3}", text)


def test_forced_author_reuses_dictionary_code(ai_masker, monkeypatch, fake_src):
    _use_fake(monkeypatch, "由陳大文撰寫", "陳大文")
    text = ai_masker.mask_file(fake_src).output.read_text(encoding="utf-8")
    body, author = text.split("\n")
    assert author.startswith("EMPLOYEE_")
    assert author in body


def test_dropped_counter_reaches_result(ai_masker, monkeypatch, fake_src):
    _use_fake(monkeypatch, "ok", "Keith Lam")
    assert ai_masker.mask_file(fake_src).dropped == Counter({"圖片": 2})


def test_output_suffix_from_handler(ai_masker, monkeypatch, fake_src):
    _use_fake(monkeypatch, "ok", "Keith Lam")
    assert ai_masker.mask_file(fake_src).output.suffix == ".md"


def test_keep_mode_warns_for_office(masker, tmp_path):
    from tests.make_rich_docx import build

    result = masker.mask_file(build(tmp_path / "rich.docx"))
    assert pipeline.KEEP_FORMAT_WARNING in result.warnings


def test_ai_mode_txt_has_no_keep_warning(ai_masker, tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("ok", encoding="utf-8")
    assert pipeline.KEEP_FORMAT_WARNING not in ai_masker.mask_file(src).warnings


def test_invalid_mode_rejected(settings, recognizers, vault):
    with pytest.raises(ValueError):
        pipeline.Masker(settings, recognizers, vault, mode="x")


def test_force_whole_span_empty_text():
    assert force_whole_span("  ", [], "PERSON") == []


def test_force_whole_span_creates_detection_over_stripped_text():
    (d,) = force_whole_span(" Keith Lam ", [], "PERSON")
    assert (d.start, d.end, d.entity_type, d.text, d.decision) == (
        1, 10, "PERSON", "Keith Lam", "mask"
    )


def test_markdown_readback_has_no_protected_ranges(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("```\n陳大文\n```\n", encoding="utf-8")
    (seg,) = MarkdownExportHandler.readback(p)
    assert seg.protected_ranges == [] and "陳大文" in seg.text


def test_verify_flags_known_term_in_filename(ai_masker, vault, tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("訪談陳大文。", encoding="utf-8")
    out = ai_masker.mask_file(src).output
    report = verify_output(
        out, ai_masker.settings, ai_masker.recognizer_config, vault,
        extra_names=("陳大文_masked.md",),
    )
    assert any(leak.locator == "filename" and leak.term == "陳大文" for leak in report.leaks)


def test_verify_zip_unexpected_part_and_raw_scan(ai_masker, vault, tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("訪談陳大文。", encoding="utf-8")
    ai_masker.mask_file(src)  # 令 vault 記低陳大文

    z = tmp_path / "out.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.xml", "<x>陳大文</x>")
        zf.writestr("b.bin", b"\x00\x01")
    report = verify_output(
        z, ai_masker.settings, ai_masker.recognizer_config, vault,
        readback=lambda p: [], allowed_parts=[re.compile(r"a\.xml")],
    )
    locs = {(leak.term, leak.locator) for leak in report.leaks}
    assert ("<unexpected part>", "zip:b.bin") in locs
    assert ("陳大文", "zip:a.xml") in locs


def test_verify_crash_removes_unverified_output(ai_masker, monkeypatch, tmp_path):
    """驗證本身出錯 = 輸出未經驗證，唔可以留喺輸出目錄俾人誤用。"""
    import dm.verify

    def boom(*_a, **_k):
        raise RuntimeError("readback failed")

    monkeypatch.setattr(dm.verify, "verify_output", boom)
    src = tmp_path / "a.txt"
    src.write_text("訪談陳大文。", encoding="utf-8")
    with pytest.raises(RuntimeError):
        ai_masker.mask_file(src)
    out_dir = ai_masker.settings.output_dir
    assert not list(Path(out_dir).glob("*_masked*"))


def test_forced_author_swept_from_body(ai_masker, monkeypatch, fake_src):  # review I3
    """批註人名喺正文再出現、NER 又漏咗——要跟住遮，唔可以令成個檔驗證失敗。"""
    _use_fake(monkeypatch, "Keith Lam 已覆核此段，見 Keith Lam 備註", "Keith Lam")
    result = ai_masker.mask_file(fake_src)
    assert result.ok, result.leaks
    text = result.output.read_text(encoding="utf-8")
    body, author = text.split("\n")
    assert "Keith Lam" not in text
    assert body.count(author) == 2


def test_forced_author_swept_from_filename(ai_masker, monkeypatch, tmp_path):  # review I3
    src = tmp_path / "Keith Lam 覆核.fake"
    src.write_text("x", encoding="utf-8")
    _use_fake(monkeypatch, "本段冇敏感資料", "Keith Lam")
    result = ai_masker.mask_file(src)
    assert result.ok, result.leaks
    assert "Keith Lam" not in result.output.name
