"""將 BlockDocument 渲染成 Markdown。

**永遠唔轉義 ``_``**：代號 ``PERSON_001`` 一定要原樣出現，否則 AI 會照抄
``PERSON\\_001``，還原就配對唔到。CommonMark 唔會將字內底線當強調，所以安全。
"""

from __future__ import annotations

from dm.export.model import (
    Block,
    BlockDocument,
    Heading,
    Note,
    Paragraph,
    Placeholder,
    Quote,
    Table,
)


def render_markdown(doc: BlockDocument) -> str:
    chunks = [_render(b) for b in doc.body]
    if doc.appendix:
        chunks.append("---")
        for title, blocks in doc.appendix:
            chunks.append(f"## {title}")
            chunks.extend(_render(b) for b in blocks)
    chunks = [c for c in chunks if c]
    return "\n\n".join(chunks) + "\n"


def _render(block: Block) -> str:
    if isinstance(block, Heading):
        return "#" * block.level + " " + block.prefix + block.text.text
    if isinstance(block, Paragraph):
        return block.prefix + block.text.text
    if isinstance(block, Table):
        return _render_table(block)
    if isinstance(block, Quote):
        lines = block.text.text.split("\n")
        out = [f"> {block.label}：{lines[0]}"]
        out.extend(f"> {line}" for line in lines[1:])
        return "\n".join(out)
    if isinstance(block, Placeholder):
        return block.text
    if isinstance(block, Note):
        if block.author is not None:
            return f"{block.label} {block.author.text}：{block.text.text}"
        return f"{block.label} {block.text.text}"
    raise TypeError(f"未知 block 類型：{type(block).__name__}")


def _cell(field) -> str:
    if field is None:
        return ""
    return field.text.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _render_table(table: Table) -> str:
    if not table.rows:
        return ""
    width = max(len(row) for row in table.rows) or 1
    lines = []
    for i, row in enumerate(table.rows):
        cells = [_cell(c) for c in row] + [""] * (width - len(row))
        lines.append("| " + " | ".join(cells) + " |")
        if i == 0:
            lines.append("| " + " | ".join(["---"] * width) + " |")
    return "\n".join(lines)
