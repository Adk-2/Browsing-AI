"""One bounded Tavily discovery request using HTTPX, without retries."""

import json
import re
import ssl

import httpx
from knowledge.models import KnowledgeModel
from public_research.policy import valid_https


class Candidate(KnowledgeModel):
    id: str
    title: str
    url: str
    snippet: str


class ProviderFailure(Exception):
    """Only application-owned error codes cross the provider boundary."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def discovery_query(question):
    """Remove presentation/source-count instructions; keep the topic for discovery.

    The original question is retained for synthesis. This adds no model request.
    """
    query = re.sub(r"(?i)^\s*(?:explain|describe|summarize)\s+", "", question)
    query = re.sub(r"(?i),?\s+(?:using|citing)\s+(?:at least\s+)?(?:\d+|one|two|three|four|five|six)?\s*"
                   r"(?:reliable|credible|authoritative|independent)?\s*sources[.!]?\s*$", "", query)
    query = re.sub(r"(?i)\b(?:\d+|one|two|three|four|five|six)\s+(?:(?:major|main|key)\s+)?"
                   r"(applications|examples|benefits|risks|uses)\b", r"\1", query)
    return query.strip(" .?") or question


class TavilySearch:
    def __init__(self, api_key):
        self.api_key = api_key

    async def search(self, question, *, domains=()):
        transport = httpx.AsyncHTTPTransport(verify=ssl.create_default_context(), retries=0, trust_env=False)
        try:
            async with httpx.AsyncClient(transport=transport, trust_env=False, timeout=15,
                                         follow_redirects=False) as client:
                async with client.stream("POST", "https://api.tavily.com/search",
                        headers={"Authorization": "Bearer " + self.api_key, "Accept-Encoding": "identity"}, json={
                            "query": discovery_query(question), "topic": "general", "search_depth": "basic",
                            "auto_parameters": False, "max_results": 10, "include_answer": False,
                            "include_domains": list(domains),
                            "include_raw_content": False, "include_images": False,
                            "include_usage": True,
                        }) as response:
                    if response.status_code != 200:
                        code = {401: "search_authentication_failed", 403: "search_access_denied",
                                429: "search_quota_or_rate_limit", 432: "search_quota_or_rate_limit",
                                433: "search_quota_or_rate_limit"}.get(
                                    response.status_code, "search_provider_failed")
                        raise ProviderFailure(code)
                    body = bytearray()
                    async for part in response.aiter_bytes():
                        body.extend(part)
                        if len(body) > 262_144:
                            raise ProviderFailure("search_response_too_large")
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise ProviderFailure("invalid_search_response")
            candidates, seen, hosts = [], set(), set()
            for row in data["results"][:10]:
                if not isinstance(row, dict) or not valid_https(row.get("url")):
                    continue
                url = str(httpx.URL(row["url"]))
                host = httpx.URL(url).host.removeprefix("www.")
                if url in seen or host in hosts:
                    continue
                seen.add(url)
                hosts.add(host)
                candidates.append(Candidate(id=f"S{len(candidates)+1}", url=url,
                    title=str(row.get("title") or url)[:300], snippet=str(row.get("content") or "")[:800]))
                if len(candidates) == 6:
                    break
            usage = data.get("usage")
            credits = usage.get("credits") if isinstance(usage, dict) else None
            if type(credits) not in (int, float) or not 0 <= credits <= 100:
                credits = None
            return candidates, credits
        except ProviderFailure:
            raise
        except httpx.TimeoutException:
            raise ProviderFailure("search_timeout") from None
        except httpx.HTTPError:
            raise ProviderFailure("search_network_failed") from None
        except (ValueError, TypeError):
            raise ProviderFailure("invalid_search_response") from None
