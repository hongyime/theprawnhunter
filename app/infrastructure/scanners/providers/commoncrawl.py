"""Scanner client for CommonCrawl."""

import gzip

from app.domain.tokens import sweep_text_for_tokens

from ..common import *


def _warc_http_body(data: bytes) -> bytes:
    """Return the HTTP body of a decompressed WARC response record.

    Layout: WARC headers, blank line, HTTP headers, blank line, body.
    Records that don't match that shape degrade to the raw bytes after the
    first blank line (or the input unchanged) so token sweep still runs.
    """
    first = data.find(b"\r\n\r\n")
    if first == -1:
        first_lf = data.find(b"\n\n")
        return data[first_lf + 2:] if first_lf != -1 else data
    rest = data[first + 4:]
    second = rest.find(b"\r\n\r\n")
    if second != -1:
        return rest[second + 4:]
    second_lf = rest.find(b"\n\n")
    return rest[second_lf + 2:] if second_lf != -1 else rest


class CommonCrawlService:
    """
    Common Crawl Index API — free historical web crawl URL search.

    Endpoint pattern:
        https://index.commoncrawl.org/CC-MAIN-{crawl_id}-index
        ?url=<prefix>*&matchType=prefix&output=json&limit=N

    Response format: NDJSON (one JSON object per line, NOT a JSON array).

    Strategy:
      1. Discover the latest crawl ID from /collinfo.json
      2. Prefix-query the index for archived api.telegram.org/bot URLs
         (tokens sit in the URL) and pastebin raw pastes (tokens sit in
         the body — fetched from WARC via Range requests and swept)
      3. Seen-URL dedupe in Redis (30d TTL) bounds re-fetching; CDX
         prefix order is index order, so monthly crawls rotate coverage

    Cost: zero. No AWS, no Athena, no API key.
    Rate: ~1 req/sec courtesy on the index; WARC fetches capped per run.
    """

    COLLINFO_URL = "https://index.commoncrawl.org/collinfo.json"
    DATA_BASE = "https://data.commoncrawl.org"
    # (url prefix, fetch WARC body?) — body fetch only where tokens live in content.
    QUERY_PREFIXES = (
        ("api.telegram.org/bot", False),
        ("pastebin.com/raw/", True),
    )
    MAX_BODY_FETCHES_PER_RUN = 200
    MAX_BODY_BYTES = 2_000_000
    BODY_FETCH_CONCURRENCY = 5

    def __init__(self):
        self.timeout = httpx.Timeout(30.0, connect=10.0)
        self.dedupe_ttl = 30 * 86400  # 30 days

    async def _fetch_warc_body(self, client, rec: dict) -> str:
        filename = rec.get("filename")
        offset = rec.get("offset")
        length = rec.get("length")
        if not filename or offset is None or length is None:
            return ""
        start = int(offset)
        end = start + int(length) - 1
        resp = await client.get(
            f"{self.DATA_BASE}/{filename}",
            headers={"Range": f"bytes={start}-{end}"},
        )
        if resp.status_code != 200:
            return ""
        try:
            raw = gzip.decompress(resp.content)
        except Exception:
            return ""
        body = _warc_http_body(raw)[: self.MAX_BODY_BYTES]
        return body.decode("utf-8", errors="replace")

    async def search(self, limit: int = 500) -> list[dict[str, Any]]:
        from app.core.redis_srv import redis_srv as _redis

        results: list[dict[str, Any]] = []

        async with httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=True,
            headers={"User-Agent": "TheprawnHunter/1.0 (+research)"},
        ) as client:
            # Step 1: discover the newest crawl
            try:
                cr = await client.get(self.COLLINFO_URL)
                cr.raise_for_status()
                colls = cr.json()
                if not colls:
                    logger.warning("[CommonCrawl] empty collinfo")
                    return []
                latest = colls[0]  # newest first
                index_api = latest.get("cdx-api")
                crawl_id = latest.get("id")
                if not index_api:
                    logger.warning(f"[CommonCrawl] no cdx-api for {crawl_id}")
                    return []
                logger.info(f"[CommonCrawl] using crawl {crawl_id}")
            except Exception as e:
                logger.error(f"[CommonCrawl] collinfo failed: {e}")
                return []

            # Step 2: prefix-query the index per lane shape
            seen_in_run: set[str] = set()
            body_fetch_budget = self.MAX_BODY_FETCHES_PER_RUN
            semaphore = asyncio.Semaphore(self.BODY_FETCH_CONCURRENCY)

            async def process_record(rec: dict, fetch_body: bool) -> None:
                nonlocal body_fetch_budget
                url = rec.get("url")
                if not isinstance(url, str) or not url:
                    return
                url_hash = hashlib.sha256(url.encode("utf-8", errors="replace")).hexdigest()[:16]
                if url_hash in seen_in_run:
                    return
                seen_in_run.add(url_hash)

                redis_key = f"commoncrawl:seen:{url_hash}"
                try:
                    if _redis.client.exists(redis_key):
                        return
                except Exception as _swallowed:
                    logger.debug(f"[suppressed] {_swallowed}")

                def emit(text: str, origin: str) -> None:
                    for hit in sweep_text_for_tokens(text, "commoncrawl"):
                        results.append({
                            "token": hit["token"],
                            "meta": {
                                "commoncrawl_url": url,
                                "commoncrawl_timestamp": rec.get("timestamp"),
                                "commoncrawl_crawl": crawl_id,
                                "extracted_from": origin,
                                "source_kind": "commoncrawl",
                            },
                        })

                emit(url, "url")

                if fetch_body and body_fetch_budget > 0:
                    body_fetch_budget -= 1
                    async with semaphore:
                        try:
                            text = await self._fetch_warc_body(client, rec)
                        except Exception as e:
                            logger.debug(f"[CommonCrawl] WARC fetch failed for {url}: {e}")
                            text = ""
                    if text:
                        emit(text, "warc_body")

                # Mark seen regardless of match (avoids re-processing same URL)
                with contextlib.suppress(Exception):
                    _redis.client.setex(redis_key, self.dedupe_ttl, "1")

            for prefix, fetch_body in self.QUERY_PREFIXES:
                try:
                    idx_resp = await client.get(
                        index_api,
                        params={
                            "url": f"{prefix}*",
                            "matchType": "prefix",
                            "output": "json",
                            "limit": limit,
                            "filter": "=status:200",  # successful captures only
                        },
                    )
                    if idx_resp.status_code != 200:
                        logger.warning(f"[CommonCrawl] index HTTP {idx_resp.status_code} for {prefix}")
                        continue
                    lines = [ln for ln in (idx_resp.text or "").split("\n") if ln.strip()]
                except Exception as e:
                    logger.error(f"[CommonCrawl] index query failed for {prefix}: {e}")
                    continue

                records = []
                for line in lines:
                    try:
                        records.append(json.loads(line))
                    except Exception as _swallowed:
                        logger.debug(f"[suppressed] {_swallowed}")
                await asyncio.gather(
                    *(process_record(rec, fetch_body) for rec in records)
                )

        logger.info(
            f"    [CommonCrawl] returned {len(results)} matches "
            f"across {len(seen_in_run)} URLs"
        )
        return results
