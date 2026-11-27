"""通过 DuckDuckGo 或 Bing 搜索网页。

优先使用 DuckDuckGo HTML 端点（免密钥）；失败时自动切换到 Bing。
两者都失败时返回错误。结果包含标题、URL 和摘要。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import quote_plus, urlparse, parse_qs


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


def _safe_unescape(text: str) -> str:
    try:
        return unescape(text)
    except Exception:
        return text


async def _fetch(url: str, *, headers: dict, timeout: float = 15.0) -> tuple[int, str]:
    try:
        import httpx
    except ImportError:
        raise RuntimeError("httpx is not installed. Run: pip install httpx")

    async with httpx.AsyncClient(
        follow_redirects=True,
        max_redirects=5,
        timeout=timeout,
        headers=headers,
    ) as client:
        response = await client.get(url)
    return response.status_code, response.text


_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def _parse_ddg(html: str, max_results: int) -> list[dict]:
    results: list[dict] = []
    # DuckDuckGo HTML 结果：href 在重定向参数 uddg= 里
    links = re.findall(
        r'<a[^>]*class="result__a"[^>]*href="//duckduckgo\.com/l/\?uddg=([^"&]+)[^"]*"[^>]*>(.*?)</a>',
        html,
        re.DOTALL,
    )
    snippets = re.findall(
        r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>',
        html,
        re.DOTALL,
    )
    for i, (enc_url, title_html) in enumerate(links):
        if len(results) >= max_results:
            break
        from urllib.parse import unquote
        url = _safe_unescape(unquote(enc_url))
        title = _safe_unescape(_strip_tags(title_html))
        snippet = ""
        if i < len(snippets):
            snippet = _safe_unescape(_strip_tags(snippets[i]))
        if url:
            results.append({"title": title, "url": url, "snippet": snippet})
    return results


def _decode_bing_url(url: str) -> str:
    if "bing.com/ck/" not in url:
        return url
    try:
        import base64
        m = re.search(r"[?&]u=([^&]+)", url)
        if not m:
            return url
        encoded = m.group(1)
        if not encoded.startswith("a1"):
            return url
        b64 = encoded[2:]
        pad = b64 + "=" * ((4 - len(b64) % 4) % 4)
        decoded = base64.urlsafe_b64decode(pad).decode("utf-8", errors="replace")
        return decoded
    except Exception:
        return url


def _parse_bing(html: str, max_results: int) -> list[dict]:
    results: list[dict] = []
    blocks = re.findall(r'<li[^>]*class="b_algo"[^>]*>(.*?)</li>', html, re.DOTALL)
    for block in blocks:
        if len(results) >= max_results:
            break
        m_title = re.search(
            r'<h2[^>]*>.*?<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>',
            block,
            re.DOTALL,
        )
        if not m_title:
            continue
        raw_url = _safe_unescape(m_title.group(1))
        url = _decode_bing_url(raw_url)
        title = _safe_unescape(_strip_tags(m_title.group(2)))
        snippet = ""
        m_snip = re.search(r'<p[^>]*class="b_lineclamp[^"]*"[^>]*>(.*?)</p>', block, re.DOTALL)
        if not m_snip:
            m_snip = re.search(r'<div[^>]*class="b_caption"[^>]*>.*?<p[^>]*>(.*?)</p>', block, re.DOTALL)
        if m_snip:
            snippet = _safe_unescape(_strip_tags(m_snip.group(1)))
        if url:
            results.append({"title": title, "url": url, "snippet": snippet})
    return results


@dataclass
class WebSearch:
    """搜索网页，返回标题、URL 和摘要。优先 DuckDuckGo，失败则切换到 Bing。"""

    name: str = "web_search"
    description: str = (
        "搜索网页，获取当前信息。"
        "返回带标题、URL 和摘要的搜索结果列表。"
        "适用于查找实时信息、文档、新闻等。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "搜索关键词",
                },
                "max_results": {
                    "type": "integer",
                    "description": "最多返回的结果数（默认 10）",
                },
            },
            "required": ["query"],
        }
    )

    async def execute(self, arguments: dict) -> str:
        query = arguments.get("query", "")
        if not isinstance(query, str) or not query.strip():
            return "Error: query is required"
        max_results = int(arguments.get("max_results", 10) or 10)
        if max_results < 1:
            max_results = 10

        last_error: str = ""

        # 1) DuckDuckGo
        try:
            encoded = quote_plus(query)
            _, html = await _fetch(
                f"https://html.duckduckgo.com/html/?q={encoded}",
                headers=_BROWSER_HEADERS,
            )
            results = _parse_ddg(html, max_results)
            if results:
                return self._format(query, results, "DuckDuckGo")
        except Exception as exc:
            last_error = str(exc)

        # 2) Bing fallback
        try:
            encoded = quote_plus(query)
            bing_headers = dict(_BROWSER_HEADERS)
            bing_headers["Accept-Language"] = "en-US,en;q=0.9"
            _, html = await _fetch(
                f"https://www.bing.com/search?q={encoded}&count={max_results}&form=QBLH",
                headers=bing_headers,
            )
            results = _parse_bing(html, max_results)
            if results:
                return self._format(query, results, "Bing")
        except Exception as exc:
            last_error = str(exc)

        return f"Error: all search providers failed. Last error: {last_error}"

    @staticmethod
    def _format(query: str, results: list[dict], provider: str) -> str:
        lines = [f"搜索 '{query}'，来自 {provider}，共 {len(results)} 条结果：\n"]
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. {r['title']}")
            lines.append(f"   URL: {r['url']}")
            if r.get("snippet"):
                lines.append(f"   {r['snippet']}")
            lines.append("")
        return "\n".join(lines).rstrip()
