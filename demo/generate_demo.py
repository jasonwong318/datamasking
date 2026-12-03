"""生成 demo 文件 + ground truth。

點解要程式化生成
----------------
對比報告如果靠肉眼數「揪到幾多個」，數字唔可靠亦都唔可重複。
因為 demo 文件係我哋自己砌出嚟，所以每個實體嘅**確切字元位置**
都係已知嘅——直接輸出成 ground truth，benchmark 就可以自動計
precision / recall / 漏報數。

所有資料都係虛構，唔涉及任何真實公司或人物。
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
SEED_FILE = HERE / "seed_entities.yaml"


@dataclass
class Span:
    start: int
    end: int
    entity_type: str
    text: str


@dataclass
class Segment:
    """一段文字連埋佢入面每個實體嘅確切位置。"""

    segment_id: str
    text: str = ""
    spans: list[Span] = field(default_factory=list)

    def add(self, text: str, entity_type: str | None = None) -> "Segment":
        """加一段文字。有 entity_type 就順手記低佢嘅位置。"""
        start = len(self.text)
        self.text += text
        if entity_type:
            self.spans.append(Span(start, start + len(text), entity_type, text))
        return self

    def to_dict(self) -> dict:
        return {
            "segment_id": self.segment_id,
            "text": self.text,
            "spans": [vars(s) for s in self.spans],
        }


class DemoBuilder:
    def __init__(self, seed: int = 20260101) -> None:
        self.rng = random.Random(seed)
        data = yaml.safe_load(SEED_FILE.read_text(encoding="utf-8"))
        self.employees = data["employees"]
        self.vendors = data["vendors"]
        self.sites = data["sites"]
        self.ids = data["identifiers"]
        self.segments: list[Segment] = []

    def _seg(self, seg_id: str) -> Segment:
        seg = Segment(seg_id)
        self.segments.append(seg)
        return seg

    # ------------------------------------------------------------------
    def build_interview_notes(self) -> list[Segment]:
        """訪談記錄——花名同裸電話號碼最密集嘅文件類型。"""
        out = []
        e0, e1, e2 = self.employees[0], self.employees[1], self.employees[2]
        v0, v1 = self.vendors[0], self.vendors[1]

        s = self._seg("interview.p1")
        s.add("本次訪談由內部審計部")
        s.add(e0["name"], "PERSON").add(e0["title"]).add("主持，日期 ")
        s.add("2025年3月12日").add("，地點 ")  # 日期預設唔遮（商業內容）
        s.add(self.sites[0]["code"], "SITE_CODE").add("廠區會議室。")
        out.append(s)

        s = self._seg("interview.p2")
        s.add("受訪者為").add(v0["name"], "ORG").add("嘅")
        s.add(e1["title"]).add(" ").add(e1["name"], "PERSON")
        s.add("（同事一般叫佢").add(e1["nickname"], "PERSON").add("）。")
        s.add("聯絡電話 ").add(self.ids["phones"][0], "PHONE").add("，電郵 ")
        s.add(self.ids["emails"][0], "EMAIL").add("。")
        out.append(s)

        s = self._seg("interview.p3")
        s.add("佢表示採購單 ").add(self.ids["contracts"][0], "CONTRACT")
        s.add(" 係由").add(e2["nickname"], "PERSON").add("口頭批准，")
        s.add("當時未經").add(e2["dept"], "DEPARTMENT").add("覆核。")
        s.add("涉及供應商仲有").add(v1["name"], "ORG").add("。")
        out.append(s)

        s = self._seg("interview.p4")
        s.add("受訪者身份證號碼 ").add(self.ids["hkids"][0], "HK_ID")
        s.add("，員工編號 ").add(self.ids["staff_ids"][0], "STAFF_ID").add("。")
        s.add("佢確認金額為 HK$1,250,000，已入賬。")
        out.append(s)
        return out

    def build_vendor_dd(self) -> list[Segment]:
        """供應商盡職調查——公司名同統一社會信用代碼最密集。"""
        out = []
        for i, v in enumerate(self.vendors[:3], start=1):
            s = self._seg(f"vendor_dd.v{i}")
            s.add("供應商 ").add(v["name"], "ORG").add("（下稱「")
            s.add(v["short"], "ORG").add("」），統一社會信用代碼 ")
            s.add(v["uscc"], "USCC").add("。")
            emp = self.employees[i % len(self.employees)]
            s.add("本行對接人為").add(emp["name"], "PERSON")
            s.add("，所屬部門 ").add(emp["dept"], "DEPARTMENT").add("。")
            site = self.sites[i % len(self.sites)]
            s.add("供貨予 ").add(site["code"], "SITE_CODE").add(" ")
            s.add(site["place"], "SITE_NAME").add(" 廠區。")
            out.append(s)

        s = self._seg("vendor_dd.bank")
        s.add("付款戶口 ").add(self.ids["banks"][0], "BANK")
        s.add("，覆核人 ").add(self.employees[2]["name"], "PERSON")
        s.add("（").add(self.employees[2]["nickname"], "PERSON").add("）。")
        out.append(s)
        return out

    def build_related_party(self) -> list[Segment]:
        """關連交易文件——繁體長句，中文 NER 最容易切錯詞嘅場景。"""
        out = []
        s = self._seg("related_party.p1")
        s.add("經查，").add(self.employees[3]["name"], "PERSON")
        s.add("嘅配偶為").add(self.vendors[3]["name"], "ORG")
        s.add("嘅股東，構成《香港上市規則》第14A章所述之關連人士。")
        out.append(s)

        s = self._seg("related_party.p2")
        s.add("有關交易由").add(self.employees[4]["name"], "PERSON")
        s.add("經手，合約編號 ").add(self.ids["contracts"][1], "CONTRACT")
        s.add("，對方聯絡 ").add(self.ids["phones"][2], "PHONE").add("。")
        s.add("內地登記資料顯示該公司註冊於")
        s.add(self.sites[1]["place"], "SITE_NAME").add("。")
        out.append(s)

        s = self._seg("related_party.p3")
        # 呢句刻意包含容易令 NER 切錯詞嘅結構
        s.add("另外").add(self.employees[1]["name"], "PERSON")
        s.add("話呢張單係").add(self.vendors[1]["short"], "ORG")
        s.add("開嘅，但單上冇註明廠區。")
        out.append(s)
        return out

    def build_workpaper_table(self) -> list[Segment]:
        """審計底稿表格——短欄位，冇上下文可以幫 NER。"""
        out = []
        for i, emp in enumerate(self.employees, start=1):
            s = self._seg(f"workpaper.r{i}.name")
            s.add(emp["name"], "PERSON")
            out.append(s)
            s = self._seg(f"workpaper.r{i}.dept")
            s.add(emp["dept"], "DEPARTMENT")
            out.append(s)
            s = self._seg(f"workpaper.r{i}.phone")
            s.add(self.ids["phones"][i % len(self.ids["phones"])], "PHONE")
            out.append(s)
        return out

    # ------------------------------------------------------------------
    def build_all(self) -> list[Segment]:
        self.segments = []
        self.build_interview_notes()
        self.build_vendor_dd()
        self.build_related_party()
        self.build_workpaper_table()
        return self.segments


# ---------------------------------------------------------------------------
# 由 segment 砌真實文件
# ---------------------------------------------------------------------------

def write_markdown(segments: list[Segment], path: Path) -> None:
    lines = ["# 內部審計工作底稿（demo 假資料）", ""]
    section = None
    for seg in segments:
        head = seg.segment_id.split(".")[0]
        if head != section:
            section = head
            titles = {
                "interview": "## 一、訪談記錄",
                "vendor_dd": "## 二、供應商盡職調查",
                "related_party": "## 三、關連交易覆核",
                "workpaper": "## 四、底稿明細",
            }
            lines += ["", titles.get(head, f"## {head}"), ""]
        lines.append(seg.text)
    lines += [
        "",
        "## 附註：程式碼範例（唔應該被誤判）",
        "",
        "```python",
        '# 以下係系統參數，唔係敏感實體',
        'site_code = "V1"',
        'contact_field = "phone"',
        "```",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_docx(segments: list[Segment], path: Path) -> None:
    from docx import Document

    doc = Document()
    doc.core_properties.author = "陳大文"
    doc.core_properties.title = "鴻運電子盡職調查底稿"
    doc.add_heading("內部審計工作底稿（demo 假資料）", 0)

    doc.add_heading("一、訪談記錄", 1)
    for seg in segments:
        if seg.segment_id.startswith("interview"):
            doc.add_paragraph(seg.text)

    doc.add_heading("二、供應商盡職調查", 1)
    for seg in segments:
        if seg.segment_id.startswith("vendor_dd"):
            doc.add_paragraph(seg.text)

    doc.add_heading("三、關連交易覆核", 1)
    for seg in segments:
        if seg.segment_id.startswith("related_party"):
            doc.add_paragraph(seg.text)

    doc.add_heading("四、底稿明細", 1)
    rows = [s for s in segments if s.segment_id.startswith("workpaper")]
    table = doc.add_table(rows=1 + len(rows) // 3, cols=3)
    table.style = "Table Grid"
    for c, label in enumerate(["姓名", "部門", "聯絡電話"]):
        table.cell(0, c).text = label
    for i in range(len(rows) // 3):
        for c in range(3):
            table.cell(i + 1, c).text = rows[i * 3 + c].text

    doc.sections[0].header.paragraphs[0].text = "機密 — 內部審計部 陳大文"
    doc.sections[0].footer.paragraphs[0].text = "V1廠區 / PO-2025-00147"
    doc.save(str(path))


# segment_id 形如 "workpaper.r1.name"，Presidio 嘅 UrlRecognizer 會當佢係域名。
# 呢個係 demo 資料嘅人為產物，唔係真實審計文件會有嘅嘢，所以寫入
# CSV／XLSX 時改用人睇得明嘅標籤。
_SECTION_LABELS = {
    "interview": "訪談記錄",
    "vendor_dd": "供應商盡調",
    "related_party": "關連交易",
    "workpaper": "底稿明細",
}


def friendly_label(segment_id: str) -> str:
    head, _, rest = segment_id.partition(".")
    return f"{_SECTION_LABELS.get(head, head)}-{rest.replace('.', '-')}"


def write_xlsx(segments: list[Segment], path: Path) -> None:
    import openpyxl
    from openpyxl.comments import Comment

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "陳大文底稿"
    ws.append(["段落", "內容"])
    for seg in segments:
        ws.append([friendly_label(seg.segment_id), seg.text])
    ws["B2"].comment = Comment("覆核意見：需向李小明確認採購授權", "審計員")
    ws.oddHeader.center.text = "機密 — 陳大文"
    wb.properties.creator = "陳大文"
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 90
    wb.save(str(path))


def write_pptx(segments: list[Segment], path: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.core_properties.author = "陳大文"

    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "供應商盡職調查匯報（demo）"
    body = slide.placeholders[1].text_frame
    body.text = "負責人：陳大文（內控合規部）"
    body.add_paragraph().text = "覆核：黃美儀"
    slide.notes_slide.notes_text_frame.text = (
        "講者備註：實際係李小明話俾我聽，順昌精密同鴻運電子有限公司都有"
        "同樣問題，可以直接打 9123 4567 搵佢。"
    )

    slide2 = prs.slides.add_slide(prs.slide_layouts[5])
    slide2.shapes.title.text = "主要發現"
    box = slide2.shapes.add_textbox(Inches(0.8), Inches(2), Inches(8), Inches(3))
    tf = box.text_frame
    for seg in segments:
        if seg.segment_id.startswith("related_party"):
            tf.add_paragraph().text = seg.text
    prs.save(str(path))


def write_csv(segments: list[Segment], path: Path) -> None:
    import csv

    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["段落", "內容"])
        for seg in segments:
            writer.writerow([friendly_label(seg.segment_id), seg.text])


# ---------------------------------------------------------------------------
def main(out_dir: Path | None = None) -> Path:
    out_dir = out_dir or (HERE / "fixtures")
    out_dir.mkdir(parents=True, exist_ok=True)

    builder = DemoBuilder()
    segments = builder.build_all()

    write_markdown(segments, out_dir / "審計底稿.md")
    write_docx(segments, out_dir / "訪談記錄.docx")
    write_xlsx(segments, out_dir / "底稿明細.xlsx")
    write_pptx(segments, out_dir / "匯報簡報.pptx")
    write_csv(segments, out_dir / "供應商清單.csv")

    ground_truth = {
        "generated_by": "demo/generate_demo.py",
        "note": "全部為虛構假資料，唔涉及任何真實公司或人物",
        "segments": [s.to_dict() for s in segments],
    }
    gt_path = out_dir / "ground_truth.json"
    gt_path.write_text(
        json.dumps(ground_truth, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    total = sum(len(s.spans) for s in segments)
    print(f"已生成 {len(segments)} 段、{total} 個標註實體 → {out_dir}")
    for f in sorted(out_dir.iterdir()):
        print(f"   {f.name}")
    return gt_path


if __name__ == "__main__":
    main()
