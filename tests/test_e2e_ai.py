"""端到端驗收：demo 文件用 AI 版本脫敏，輸出入面冇任何 ground truth 實體。"""

from __future__ import annotations

import json

from demo import generate_demo
from dm.export.xlsx_export import CleanXlsxHandler


def test_demo_fixtures_ai_mode_zero_residue(ai_masker, tmp_path):
    gt = json.loads(generate_demo.main(tmp_path / "fx").read_text(encoding="utf-8"))
    spans = {
        s["text"] for seg in gt["segments"] for s in seg["spans"] if len(s["text"]) >= 2
    }
    assert spans
    for name in ("訪談記錄.docx", "匯報簡報.pptx", "底稿明細.xlsx"):
        r = ai_masker.mask_file(tmp_path / "fx" / name)
        assert r.ok, r.leaks
        if r.output.suffix == ".md":
            text = r.output.read_text(encoding="utf-8")
        else:
            text = "\n".join(s.text for s in CleanXlsxHandler.readback(r.output))
        assert not [s for s in spans if s in text], name
        assert not [s for s in spans if s in r.output.name], name
