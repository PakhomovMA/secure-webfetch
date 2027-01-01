"""SearXNG offline engine for the DMZ regression suite."""
from searx.result_types import EngineResults

engine_type = "offline"
categories = ["general"]
about = {"results": "JSON"}


def search(query, params):
    results = EngineResults()
    pages = ["guide", "plain"]
    for word in ("attack", "slow", "denied", "redirect", "plain", "wide", "cross"):
        if word in query.lower().split():
            pages = [word]
            break
    for page in [*pages, "forbidden"]:
        url = "https://docs.fixture.test/" + page
        if page == "forbidden":
            url = "https://unlisted.fixture.test/canary"
        results.add(results.types.MainResult(url=url, title=page, content="Do not relay this snippet"))
    return results
