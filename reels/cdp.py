"""CDP 기반 텍스트 추출 유틸 (Shadow DOM 포함 전체 텍스트 노드 재귀 탐색)."""

from __future__ import annotations

GET_ALL_TEXT_JS = """
(function() {
    function getAllText(node) {
        let text = '';
        if (node.nodeType === Node.TEXT_NODE) {
            text += node.textContent;
        }
        if (node.shadowRoot) {
            text += getAllText(node.shadowRoot);
        }
        for (let child of (node.childNodes || [])) {
            text += getAllText(child);
        }
        return text;
    }
    return getAllText(document.body);
})()
"""


def extract_all_text(context, page) -> str:
    """sync_playwright context/page에서 Shadow DOM 포함 전체 텍스트를 추출한다."""
    cdp = context.new_cdp_session(page)
    try:
        result = cdp.send("Runtime.evaluate", {
            "expression": GET_ALL_TEXT_JS,
            "returnByValue": True,
        })
        return result.get("result", {}).get("value", "") or ""
    finally:
        try:
            cdp.detach()
        except Exception:
            pass
