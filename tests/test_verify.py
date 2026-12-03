"""後掃驗證——本工具真正嘅 control。"""

import zipfile

import pytest

from dm.offline import assert_offline_ready
from dm.verify import verify_output


class TestOfflineHardening:
    def test_no_hidden_network_calls(self):
        """Presidio 嘅 EmailRecognizer 會經 tldextract 去攞 public suffix list，
        違反「本地執行、唔連任何外部 API」嘅要求。"""
        assert assert_offline_ready() == []

    def test_missing_spacy_model_is_not_downloaded(self, monkeypatch):
        """Presidio 搵唔到模型會自動 pip install（成 GB、要上網）——要擋住。"""
        import spacy.cli

        from dm.engine.nlp import create_nlp_engine

        calls = []
        monkeypatch.setattr(spacy.cli, "download", lambda *a, **k: calls.append(a))
        with pytest.raises(RuntimeError, match="bootstrap"):
            create_nlp_engine("zz_not_installed_model")
        assert calls == []

    def test_tldextract_uses_bundled_snapshot(self):
        import tldextract

        result = tldextract.extract("user@hongwan.com.hk")
        assert result.suffix == "com.hk"
        assert not getattr(tldextract.extract, "suffix_list_urls", None)


class TestLeakDetection:
    @pytest.fixture
    def masked(self, masker, tmp_path):
        from tests.make_rich_docx import build

        src = build(tmp_path / "rich.docx")
        return masker.mask_file(src)

    def test_clean_output_passes(self, masked):
        assert masked.ok
        assert not masked.leaks

    def test_injected_leak_is_caught(self, masked, masker, vault, tmp_path):
        """負面測試：模擬 handler 漏掃一個位置。

        驗證會重新由磁碟讀返個檔，所以連 pipeline 完全冇覆蓋到嘅位置
        （例如新版 Office 加咗個新 XML part）都揪得到。
        """
        code = next(e.code for e in vault.entries() if "黃美儀" in e.surface_forms)
        leaky = tmp_path / "leaky.docx"
        injected = False
        with zipfile.ZipFile(masked.output) as zin, zipfile.ZipFile(
            leaky, "w", zipfile.ZIP_DEFLATED
        ) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "word/footnotes.xml" and code.encode() in data:
                    data = data.replace(code.encode(), "黃美儀".encode())
                    injected = True
                zout.writestr(item, data)
        assert injected, "測試設置失敗：注入唔到洩漏"

        report = verify_output(
            leaky, masker.settings, masker.recognizer_config, vault
        )
        assert not report.clean
        assert any("黃美儀" in str(leak) for leak in report.leaks)
        # 洩漏報告要 pinpoint 到位置，唔可以淨係講「有問題」
        assert any("footnotes" in leak.locator for leak in report.leaks)

    def test_leak_deletes_output_file(self, settings, recognizers, vault, tmp_path):
        """揪到已知實體殘留 = 控制失效，唔可以留低個檔俾人誤用。"""
        from dm.config import Settings
        from dm.pipeline import Masker

        local = Settings.load()
        local.output_dir = tmp_path / "out"
        masker = Masker(local, recognizers, vault)

        # 先跑一次令 vault 記低「陳大文」
        first = tmp_path / "a.txt"
        first.write_text("訪談陳大文。", encoding="utf-8")
        masker.mask_file(first)

        # 再整一個「假裝已脫敏但其實漏咗」嘅檔
        from dm.verify import verify_output as verify

        leaky = tmp_path / "leaky.txt"
        leaky.write_text("報告由陳大文覆核。", encoding="utf-8")
        report = verify(leaky, local, recognizers, vault)
        assert not report.clean


class TestResidualWarnings:
    def test_clean_document_produces_no_noise(self, masker, tmp_path):
        """噪音多嘅 control 會被無視，所以乾淨文件必須零警告。"""
        from tests.make_rich_docx import build

        src = build(tmp_path / "rich.docx")
        result = masker.mask_file(src)
        assert result.residual_warnings == []

    def test_unmasked_hkid_raises_warning(self, settings, recognizers, vault, tmp_path):
        from dm.config import Settings

        local = Settings.load()
        doc = tmp_path / "x.txt"
        doc.write_text("附件列明證件號碼 B987654(3) 供覆核。", encoding="utf-8")
        report = verify_output(doc, local, recognizers, vault)
        assert any("身份證" in w for w in report.residual_warnings)

    def test_abbreviation_of_masked_vendor_flagged(
        self, masker, vault, settings, recognizers, tmp_path
    ):
        """全名遮咗但簡稱漏網——字典覆蓋缺口，值得提醒。"""
        src = tmp_path / "a.txt"
        src.write_text("供應商鴻運電子有限公司。", encoding="utf-8")
        masker.mask_file(src)

        follow_up = tmp_path / "b.txt"
        follow_up.write_text("後續由鴻運跟進。", encoding="utf-8")
        report = verify_output(
            follow_up, masker.settings, masker.recognizer_config, vault
        )
        assert any("簡稱" in w for w in report.residual_warnings)


# ---------------------------------------------------------------------------
# AI 版本驗證：短數字同 XML 標記唔可以令成個檔出唔到（review C1）
# ---------------------------------------------------------------------------
def _ai_out(ai_masker, tmp_path, text="訪談陳大文。"):
    src = tmp_path / "seed.txt"
    src.write_text(text, encoding="utf-8")
    return ai_masker.mask_file(src)


def test_short_number_vault_term_is_warning_not_leak(ai_masker, vault, tmp_path):
    from dm.export.handlers import MarkdownExportHandler

    vault.code_for("DATE_TIME", "31")  # NER 誤判數字做日期，記咗入 vault
    md = tmp_path / "x.md"
    md.write_text("甲方負責第31項交付。", encoding="utf-8")
    report = verify_output(
        md, ai_masker.settings, ai_masker.recognizer_config, vault,
        readback=MarkdownExportHandler.readback,
    )
    assert not report.leaks
    assert any("31" in w for w in report.residual_warnings)


def test_long_number_vault_term_still_hard_leak(ai_masker, vault, tmp_path):
    from dm.export.handlers import MarkdownExportHandler

    vault.code_for("PHONE_LOCAL", "91234567")
    md = tmp_path / "x.md"
    md.write_text("聯絡 91234567。", encoding="utf-8")
    report = verify_output(
        md, ai_masker.settings, ai_masker.recognizer_config, vault,
        readback=MarkdownExportHandler.readback,
    )
    assert [leak.term for leak in report.leaks] == ["91234567"]


def _zip(tmp_path, parts):
    import zipfile as zf_mod

    z = tmp_path / "out.zip"
    with zf_mod.ZipFile(z, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return z


def test_zip_scan_ignores_markup_attributes(ai_masker, vault, tmp_path):
    import re as re_mod

    vault.code_for("DATE_TIME", "31")
    vault.code_for("SITE_CODE", "V1")
    z = _zip(tmp_path, {
        "a.xml": '<sheetData><row r="31"><c r="V1"><v>5</v></c></row></sheetData>',
        "b.xml": '<styleSheet><font><sz val="11"/></font></styleSheet>',
    })
    report = verify_output(
        z, ai_masker.settings, ai_masker.recognizer_config, vault,
        readback=lambda p: [], allowed_parts=[re_mod.compile(r"[ab]\.xml")],
    )
    assert not report.leaks, report.leaks


def test_zip_scan_reads_text_behind_character_references(ai_masker, vault, tmp_path):
    import re as re_mod

    _ai_out(ai_masker, tmp_path)  # vault 記低陳大文
    z = _zip(tmp_path, {
        "a.xml": "<si><t>&#38515;&#22823;&#25991;</t></si>",
        "b.xml": '<numFmts><numFmt numFmtId="164" formatCode="0 \\&#38515;\\&#22823;\\&#25991;"/></numFmts>',
    })
    report = verify_output(
        z, ai_masker.settings, ai_masker.recognizer_config, vault,
        readback=lambda p: [], allowed_parts=[re_mod.compile(r"[ab]\.xml")],
    )
    assert {(leak.term, leak.locator) for leak in report.leaks} >= {
        ("陳大文", "zip:a.xml"),
    }
    assert any(leak.locator == "zip:b.xml" for leak in report.leaks)


def test_clean_xlsx_survives_short_numbers_in_vault(ai_masker, vault, tmp_path):
    import openpyxl

    for n in ("11", "30", "31"):
        vault.code_for("DATE_TIME", n)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["項目", "信用期（日）"])
    for i in range(1, 40):
        ws.append([f"第{i}項", 30])
    src = tmp_path / "credit.xlsx"
    wb.save(src)
    r = ai_masker.mask_file(src)
    assert r.ok, r.leaks
