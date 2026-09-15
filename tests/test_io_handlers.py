"""各格式 handler：格式保留 + 易漏位置覆蓋。"""

import re
import zipfile

import pytest

# 呢啲係測試 fixture 入面嘅假實體，脫敏後絕對唔應該再出現
LEAK_TERMS = [
    "陳大文", "李小明", "黃美儀", "周志強", "何嘉欣",
    "鴻運電子", "順昌精密", "恒基五金貿易行",
    "A123456", "91234567", "9123 4567", "PO-2025-00147", "EMP-10234",
]


def _xml_parts(path):
    with zipfile.ZipFile(path) as z:
        return {
            name: z.read(name).decode("utf-8", "ignore")
            for name in z.namelist()
            if name.endswith(".xml")
        }


def _residue(path):
    """回傳 {part: [殘留字串]}。空 dict = 乾淨。"""
    out = {}
    for name, body in _xml_parts(path).items():
        hits = sorted({t for t in LEAK_TERMS if t in body})
        if hits:
            out[name] = hits
    return out


# ---------------------------------------------------------------------------
class TestDocx:
    @pytest.fixture
    def masked(self, masker, tmp_path):
        from tests.make_rich_docx import build

        src = build(tmp_path / "rich.docx")
        result = masker.mask_file(src)
        assert result.ok, f"後掃驗證失敗：{result.leaks}"
        return result

    def test_no_residue_in_any_xml_part(self, masked):
        """逐個 XML part 掃——正文乾淨唔代表批註、註腳、文字框都乾淨。"""
        assert _residue(masked.output) == {}

    def test_covers_every_leak_prone_part(self, masked):
        parts = _xml_parts(masked.output)
        code = re.compile(r"[A-Z][A-Z_]*_\d{3,}")
        for name in ("word/document.xml", "word/header1.xml", "word/footer1.xml",
                     "word/comments.xml", "word/footnotes.xml"):
            assert name in parts, f"{name} 唔見咗"
            assert code.search(parts[name]), f"{name} 冇任何代號——即係完全冇掃過"

    def test_run_formatting_preserved(self, masked):
        """「陳大文」原本拆散喺 bold / italic / 紅色三個 run。

        天真做法（全部塞入第一個 run、其餘清空）會摧毀格式。
        正確做法係逐個 run 剪接，每個 w:rPr 原封不動。
        """
        from docx import Document

        doc = Document(str(masked.output))
        target = next(p for p in doc.paragraphs if "EMPLOYEE_" in p.text)
        runs = target.runs
        assert any(r.bold for r in runs), "粗體 run 冇咗"
        assert any(r.italic for r in runs), "斜體 run 冇咗"
        assert any(r.underline for r in runs), "底線 run 冇咗"
        assert any(
            r.font.color is not None and r.font.color.type is not None for r in runs
        ), "顏色 run 冇咗"

    def test_tracked_change_deleted_text_masked(self, masked):
        """修訂記錄已刪文字視覺上睇唔到，但仍然存喺檔案入面。"""
        body = _xml_parts(masked.output)["word/document.xml"]
        assert "恒基五金貿易行" not in body
        assert "何嘉欣" not in body

    def test_comment_author_attribute_masked(self, masked):
        """w:author 係 XML 屬性唔係文字節點，只掃 w:t 會漏。"""
        comments = _xml_parts(masked.output)["word/comments.xml"]
        assert 'w:author="陳大文"' not in comments

    def test_core_properties_scrubbed(self, masked):
        from docx import Document

        cp = Document(str(masked.output)).core_properties
        assert not cp.author
        assert not cp.last_modified_by
        assert not cp.title

    def test_nested_table_masked(self, masked):
        body = _xml_parts(masked.output)["word/document.xml"]
        assert "周志強" not in body
        assert "EMP-10234" not in body


# ---------------------------------------------------------------------------
class TestXlsx:
    @pytest.fixture
    def masked(self, masker, tmp_path):
        import openpyxl
        from openpyxl.comments import Comment

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "陳大文底稿"
        ws.append(["供應商", "聯絡人", "電話", "金額"])
        ws.append(["鴻運電子有限公司", "李小明", "91234567", 125000])
        ws["A2"].comment = Comment("內部評語：周志強介紹", "審計員")
        ws["E2"] = "=D2*1.1"
        ws.oddHeader.center.text = "機密 — 陳大文"
        wb.properties.creator = "陳大文"
        src = tmp_path / "底稿.xlsx"
        wb.save(str(src))
        result = masker.mask_file(src)
        assert result.ok, f"後掃驗證失敗：{result.leaks}"
        return result

    def test_no_residue(self, masked):
        assert _residue(masked.output) == {}

    def test_sheet_name_masked(self, masked):
        import openpyxl

        wb = openpyxl.load_workbook(str(masked.output))
        assert "陳大文" not in wb.sheetnames[0]

    def test_comment_and_header_masked(self, masked):
        import openpyxl

        ws = openpyxl.load_workbook(str(masked.output)).worksheets[0]
        assert "周志強" not in ws["A2"].comment.text
        assert "陳大文" not in ws.oddHeader.center.text

    def test_formula_left_intact_and_reported(self, masked):
        """改動公式會爆咗條公式，所以只讀不改，但要報俾人知。"""
        import openpyxl

        ws = openpyxl.load_workbook(str(masked.output)).worksheets[0]
        assert ws["E2"].value == "=D2*1.1"
        assert any("公式儲存格" in w for w in masked.warnings)


# ---------------------------------------------------------------------------
class TestPptx:
    @pytest.fixture
    def masked(self, masker, tmp_path):
        from pptx import Presentation
        from pptx.util import Inches

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "鴻運電子有限公司 盡職調查"
        slide.placeholders[1].text = "負責人：陳大文"
        slide.notes_slide.notes_text_frame.text = "備註：李小明話順昌精密都有問題"

        s2 = prs.slides.add_slide(prs.slide_layouts[5])
        table = s2.shapes.add_table(1, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
        table.cell(0, 0).text = "恒基五金貿易行"
        table.cell(0, 1).text = "周志強 / A123456(7)"
        b1 = s2.shapes.add_textbox(Inches(1), Inches(4), Inches(3), Inches(0.5))
        b1.text_frame.text = "群組內：何嘉欣"
        b2 = s2.shapes.add_textbox(Inches(5), Inches(4), Inches(3), Inches(0.5))
        b2.text_frame.text = "合約 PO-2025-00147"
        s2.shapes.add_group_shape([b1, b2])

        src = tmp_path / "匯報.pptx"
        prs.save(str(src))
        result = masker.mask_file(src)
        assert result.ok, f"後掃驗證失敗：{result.leaks}"
        return result

    def test_no_residue(self, masked):
        assert _residue(masked.output) == {}

    def test_speaker_notes_masked(self, masked):
        """講者備註最容易漏——內部審計簡報成日喺呢度寫真實個案。"""
        from pptx import Presentation

        notes = Presentation(str(masked.output)).slides[0].notes_slide
        text = notes.notes_text_frame.text
        assert "李小明" not in text
        assert "順昌精密" not in text
        assert "EMPLOYEE_" in text or "VENDOR_" in text

    def test_group_shapes_masked_recursively(self, masked):
        from pptx import Presentation

        body = "".join(
            p for n, p in _xml_parts(masked.output).items() if "slide2" in n
        )
        assert "何嘉欣" not in body
        assert "PO-2025-00147" not in body

    def test_master_placeholder_noise_suppressed(self, masked):
        """掃母片預留位置會將範本提示文字當成實體，產生大量噪音。"""
        assert masked.stats.get("ORGANIZATION", 0) < 5


# ---------------------------------------------------------------------------
class TestCsv:
    def test_round_trip(self, masker, vault, tmp_path):
        from dm.pipeline import Restorer

        src = tmp_path / "供應商.csv"
        original = "供應商,聯絡人,電話\n鴻運電子有限公司,李小明,91234567\n"
        src.write_text(original, encoding="utf-8-sig")
        masked = masker.mask_file(src)
        text = masked.output.read_text(encoding="utf-8-sig")
        assert "鴻運電子有限公司" not in text
        assert "VENDOR_001" in text

        restored = Restorer(vault).restore_file(masked.output, tmp_path / "back.csv")
        assert restored.output.read_text(encoding="utf-8-sig") == original
