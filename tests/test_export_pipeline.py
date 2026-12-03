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


class _SpottyAnalyzer:
    """模擬 NER 時靈時唔靈：只喺第一次見到 ``term`` 嗰段先偵測到。"""

    def __init__(self, real, term, entity_type="ORGANIZATION"):
        self.real, self.term, self.entity_type, self.seen = real, term, entity_type, False

    def analyze(self, text):
        from dm.engine.analyzer import NER_TIER, Detection

        out = self.real.analyze(text)
        i = text.find(self.term)
        if i >= 0 and not self.seen:
            self.seen = True
            out.append(Detection(i, i + len(self.term), self.entity_type, 0.85, self.term, "fake-ner", NER_TIER))
        return out

    def __getattr__(self, name):
        return getattr(self.real, name)


class _TwoBodies(FakeHandler):
    def __init__(self, a, b):
        super().__init__(a, b)

    def segments(self):
        segs = super().segments()
        segs[1].force_entity = None
        return segs


def test_detected_once_masked_everywhere_in_file(ai_masker, monkeypatch, fake_src):
    """NER 喺一段認到、另一段漏咗——同一個寫法要一律遮，唔可以令成個檔出唔到。"""
    handler = _TwoBodies("海鷗方案 負責交付", "再由 海鷗方案 跟進")
    monkeypatch.setattr(pipeline, "get_handler", lambda *a, **k: handler)
    monkeypatch.setattr(ai_masker, "analyzer", _SpottyAnalyzer(ai_masker.analyzer, "海鷗方案"))
    result = ai_masker.mask_file(fake_src)
    assert result.ok, result.leaks
    assert "海鷗方案" not in result.output.read_text(encoding="utf-8")


def test_vault_term_from_earlier_file_masked(ai_masker, vault, monkeypatch, fake_src):
    """同一個專案之前嘅檔案已經遮過嘅名，今個檔 NER 漏咗都要遮。"""
    code = vault.code_for("ORGANIZATION", "海鷗方案")
    _use_fake(monkeypatch, "由 海鷗方案 提供", "Keith Lam")
    result = ai_masker.mask_file(fake_src)
    assert result.ok, result.leaks
    assert code in result.output.read_text(encoding="utf-8")


def test_short_vault_number_not_swept(ai_masker, vault, monkeypatch, fake_src):
    """vault 入面嘅短數字（例如誤判做日期嘅 30）唔好一律遮——會整爛金額同條款。"""
    vault.code_for("DATE_TIME", "30")
    _use_fake(monkeypatch, "信用期 30 日", "Keith Lam")
    result = ai_masker.mask_file(fake_src)
    assert "30 日" in result.output.read_text(encoding="utf-8")


def test_sweeper_retries_inside_a_clashing_match():
    """長詞撞到已有偵測，要喺佢入面再搵短詞，唔可以成段跳過。"""
    from dm.engine.analyzer import NER_TIER, Detection, TermSweeper

    text = "於 2026 年 4 月 28 日前交付"
    start = text.index("2026")
    end = text.index(" 日前")
    existing = [Detection(start, end, "DATE_TIME", 0.85, text[start:end], "ner", NER_TIER)]
    found = TermSweeper({"28 日前": "DATE_TIME", "日前": "DATE_TIME"}).matches(text, existing)
    assert [(d.text, d.start) for d in found] == [("日前", text.index("日前"))]


def test_sweeper_ignores_skipped_detections():
    """低過門檻（skip）嘅偵測唔會遮，唔可以擋住一致性掃描。"""
    from dm.engine.analyzer import NER_TIER, Detection, TermSweeper

    text = "由海鷗方案負責"
    s = text.index("海鷗")
    skipped = Detection(s, s + 2, "PERSON", 0.2, "海鷗", "ner", NER_TIER, decision="skip")
    found = TermSweeper({"海鷗方案": "ORGANIZATION"}).matches(text, [skipped])
    assert [d.text for d in found] == ["海鷗方案"]


def test_sweeper_promoted_detection_takes_sweep_type():
    """同一範圍嘅 skip／hold 升級做 mask 時，用返 vault 嘅類型，代號先一致。"""
    from dm.engine.analyzer import NER_TIER, Detection, TermSweeper

    held = Detection(0, 4, "PERSON", 0.4, "海鷗方案", "ner", NER_TIER, decision="hold")
    TermSweeper({"海鷗方案": "ORGANIZATION"}).matches("海鷗方案負責", [held])
    assert (held.decision, held.entity_type) == ("mask", "ORGANIZATION")
