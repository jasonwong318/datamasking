"""檔案讀寫外殼：將唔同格式統一抽象成 TextSegment。"""

from dm.io.base import TextSegment, get_handler, SUPPORTED_SUFFIXES

__all__ = ["TextSegment", "get_handler", "SUPPORTED_SUFFIXES"]
