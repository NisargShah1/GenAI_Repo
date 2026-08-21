import os
from typing import Dict, Any, List

def google_web_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """
    Performs a live web search using Google / Web Search engine and returns top relevant results with snippets and URLs.
    
    Args:
        query: Search query string (e.g. 'latest advancements in AI 2026', 'Qwen 3.5 model release date').
        max_results: Maximum number of search results to return (default 5, max 10).
        
    Returns:
        A dictionary containing the query, result count, and a list of results with title, snippet, and URL.
    """
    max_results = min(max(1, max_results), 10)
    results = []
    engine_used = ""

    # Strategy 1: Try ddgs (fast, no API key needed, high reliability)
    try:
        from ddgs import DDGS
        with DDGS() as ddgs:
            ddg_gen = ddgs.text(query, max_results=max_results)
            for r in ddg_gen:
                results.append({
                    "title": r.get("title", ""),
                    "url": r.get("href", r.get("link", "")),
                    "snippet": r.get("body", r.get("snippet", "")),
                })
        if results:
            engine_used = "DuckDuckGo/Web"
    except Exception as ddg_err:
        # Fallback Strategy 2: Try googlesearch-python
        try:
            from googlesearch import search as gsearch
            g_urls = list(gsearch(query, num_results=max_results, advanced=True))
            for item in g_urls:
                results.append({
                    "title": getattr(item, "title", "Web Result"),
                    "url": getattr(item, "url", str(item)),
                    "snippet": getattr(item, "description", ""),
                })
            if results:
                engine_used = "Google Search"
        except Exception as g_err:
            return {
                "status": "error",
                "message": f"Search failed on available backends. DDG error: {str(ddg_err)}, Google error: {str(g_err)}",
                "query": query,
                "results": []
            }

    if not results:
        return {
            "status": "success",
            "message": "No results found for the given query.",
            "query": query,
            "result_count": 0,
            "engine": engine_used or "None",
            "results": []
        }

    return {
        "status": "success",
        "query": query,
        "result_count": len(results),
        "engine": engine_used,
        "results": results,
    }
