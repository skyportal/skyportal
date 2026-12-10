import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta

import requests

ADS_SEARCH = "https://api.adsabs.harvard.edu/v1/search/query"
ADS_DESIGNATIONS_PER_QUERY = 20
ADS_PAGE_SIZE = 500
ADS_MATCHES_PER_SOURCE = 30
ARXIV_ID = re.compile(r"arxiv:((?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7}))(?:v\d+)?", re.I)
BARE_ARXIV_ID = re.compile(r"((?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7}))(?:v\d+)?$", re.I)
VALENCY_WORK_ID = re.compile(r"(?:vlnc:)?(W_[2-9a-hjkmnp-z]{8})(?:_v\d+)?$")
VALENCY_DATE_RE = re.compile(
    r"^\d{4}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?)?$"
)

VALENCY_MCP_URL = "https://mcp.valency.io/"
VALENCY_PROTOCOL_VERSION = "2025-11-25"
VALENCY_WORK_URL_BASE = "https://hub.valency.io/works"
VALENCY_BATCH_SIZE = 10


def validate_valency_date(value):
    """Validate YYYY, YYYY-MM, or YYYY-MM-DD dates accepted by Valency Bond MCP."""
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if not VALENCY_DATE_RE.fullmatch(cleaned):
        raise ValueError(
            f"Invalid date {value!r}; expected YYYY, YYYY-MM, or YYYY-MM-DD."
        )
    return cleaned


def _expand_date_bound(value, *, is_end=False):
    if not value:
        return None
    if len(value) == 4:
        return f"{value}-12-31" if is_end else f"{value}-01-01"
    if len(value) == 7:
        return f"{value}-31" if is_end else f"{value}-01"
    return value[:10]


def _date_in_range(paper_date, start_date=None, end_date=None):
    if not start_date and not end_date:
        return True
    if not paper_date:
        return False
    p_start = _expand_date_bound(str(paper_date).strip(), is_end=False)
    p_end = _expand_date_bound(str(paper_date).strip(), is_end=True)
    lo = _expand_date_bound(start_date, is_end=False)
    hi = _expand_date_bound(end_date, is_end=True)
    if lo and p_end < lo:
        return False
    if hi and p_start > hi:
        return False
    return True


def paper_corner_enabled(cfg):
    return bool(
        cfg.get("paper_corner.ads_token") or cfg.get("paper_corner.valency_token")
    )


def valency_search_enabled(cfg):
    return bool(cfg.get("paper_corner.valency_token"))


def microlensing_designations(designation):
    match = re.fullmatch(
        r"(OB|OD|OG|MB|ML|KB|PB)([0-9]{2})([0-9]{3,4})", designation, re.I
    )
    if not match:
        return []
    prefix, year, number = match.groups()
    survey, field = {
        "OB": ("OGLE", "BLG"),
        "OD": ("OGLE", "DG"),
        "OG": ("OGLE", "GD"),
        "MB": ("MOA", "BLG"),
        "ML": ("MOA", "LMC"),
        "KB": ("KMT", "BLG"),
        "PB": ("PRIME", "BLG"),
    }[prefix.upper()]
    numbers = [number]
    if survey == "MOA":
        numbers.extend([str(int(number)), f"{int(number):04d}"])
    return [f"{survey}-20{year}-{field}-{value}" for value in dict.fromkeys(numbers)]


def designation_patterns(designation):
    words = re.findall(r"[^\W_]+", designation)
    phrases = [designation]
    names = [words]
    if tns := re.fullmatch(r"(AT|SN)[\s-]*(\d{4}[a-z]+)", designation, re.I):
        prefix, stem = tns.groups()
        # TNS may reclassify an AT as an SN after papers have used its AT name.
        names = [[prefix, stem], ["SN" if prefix.upper() == "AT" else "AT", stem]]
    for name in names:
        phrases.extend((" ".join(name), "".join(name)))
    patterns = []
    for name in names:
        parts = r"[\s-]*".join(map(re.escape, name))
        patterns.append(
            (" ".join(name), re.compile(rf"(?<![^\W_]){parts}(?![^\W_])", re.I))
        )
    return phrases, patterns


def _earliest_arxiv_month(arxiv_id, date):
    # The identifier encodes the first submission month even if an index has
    # replaced the preprint record with the journal version.
    if not arxiv_id:
        return date
    year_month = arxiv_id.rsplit("/", 1)[-1][:4]
    if not year_month.isdecimal():
        return date
    year = int(year_month[:2])
    month = f"{(1900 if year >= 91 else 2000) + year:04d}-{year_month[2:4]}"
    if date is None or month < date[:7] or date == month[:4]:
        return month
    return date


def paper_metadata(record):
    bibcode = record["bibcode"]
    arxiv_id = next(
        (
            match[1]
            for value in record.get("identifier", [])
            if (match := ARXIV_ID.fullmatch(value))
        ),
        None,
    )
    keys = [f"ads:{value}" for value in [bibcode, *record.get("alternate_bibcode", [])]]
    keys.extend(f"doi:{value.lower()}" for value in record.get("doi", []))
    if arxiv_id:
        keys.append(f"arxiv:{arxiv_id.lower()}")
    date = record.get("pubdate") or None
    if date:
        date = date.removesuffix("-00").removesuffix("-00")
    date = _earliest_arxiv_month(arxiv_id, date)
    return {
        "bibcode": bibcode,
        "keys": keys,
        "arxiv_id": arxiv_id,
        "title": record["title"][0],
        "first_author": record.get("first_author"),
        "date": date,
    }


def _extract_arxiv_id(value):
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    if match := ARXIV_ID.fullmatch(cleaned):
        return match[1]
    if match := BARE_ARXIV_ID.fullmatch(cleaned):
        return match[1]
    return None


def _extract_valency_id(record):
    for key in ("valency_id", "work_id", "corpus_id", "paper_id", "id"):
        value = record.get(key)
        if isinstance(value, str):
            if match := VALENCY_WORK_ID.fullmatch(value.strip()):
                return match[1]
    url = record.get("url")
    if isinstance(url, str) and "hub.valency.io/works/" in url:
        tail = url.rstrip("/").rsplit("/", 1)[-1]
        if match := VALENCY_WORK_ID.fullmatch(tail):
            return match[1]
    return None


def _first_author(record):
    if isinstance(record.get("first_author"), str) and record["first_author"].strip():
        return record["first_author"].strip()
    authors = record.get("authors")
    if isinstance(authors, list) and authors:
        first = authors[0]
        if isinstance(first, str) and first.strip():
            return first.strip()
        if isinstance(first, dict):
            name = first.get("name") or first.get("full_name")
            if isinstance(name, str) and name.strip():
                return name.strip()
    return None


def valency_paper_metadata(record):
    """Normalize a Valency Bond MCP paper record to the PaperCornerCache match shape."""
    raw_title = record.get("title")
    title = (
        raw_title[0]
        if isinstance(raw_title, list) and raw_title
        else (raw_title if isinstance(raw_title, str) else "")
    ).strip()

    bibcode = record.get("bibcode") if isinstance(record.get("bibcode"), str) else None
    valency_id = _extract_valency_id(record)
    raw_url = record.get("url") if isinstance(record.get("url"), str) else None
    valency_url = (
        raw_url
        if raw_url and "hub.valency.io/works/" in raw_url
        else (f"{VALENCY_WORK_URL_BASE}/{valency_id}" if valency_id else None)
    )

    arxiv_id = (
        _extract_arxiv_id(record.get("arxiv_id"))
        or _extract_arxiv_id(record.get("corpus_id"))
        or _extract_arxiv_id(record.get("paper_id"))
        or _extract_arxiv_id(record.get("id"))
    )
    if not arxiv_id:
        for ident in record.get("identifiers") or record.get("identifier") or []:
            if found := _extract_arxiv_id(ident):
                arxiv_id = found
                break

    raw_doi = record.get("doi")
    dois = (
        [d for d in raw_doi if isinstance(d, str) and d.strip()]
        if isinstance(raw_doi, list)
        else ([raw_doi.strip()] if isinstance(raw_doi, str) and raw_doi.strip() else [])
    )

    keys = []
    if bibcode:
        keys.append(f"ads:{bibcode}")
    if valency_id:
        keys.append(f"valency:{valency_id}")
    keys.extend(f"doi:{d.lower()}" for d in dois)
    if arxiv_id:
        keys.append(f"arxiv:{arxiv_id.lower()}")
    if not keys:
        fallback_id = record.get("id") or record.get("paper_id") or title.lower()
        keys.append(f"valency-doc:{fallback_id}")

    raw_date = (
        ((record.get("dates") or {}).get("first_available") or {}).get("value")
        or record.get("first_submitted")
        or record.get("published_date")
        or record.get("publication_date")
        or record.get("pubdate")
        or record.get("date")
        or record.get("datestamp")
        or record.get("updated_date")
    )
    date = None
    if isinstance(raw_date, str) and raw_date.strip():
        date = raw_date.strip()[:10].removesuffix("-00").removesuffix("-00")
    elif isinstance(record.get("publication_year"), int):
        date = str(record["publication_year"])
    elif isinstance(record.get("year"), int):
        date = str(record["year"])
    date = _earliest_arxiv_month(arxiv_id, date)

    meta = {
        "bibcode": bibcode,
        "keys": keys,
        "arxiv_id": arxiv_id,
        "title": title,
        "first_author": _first_author(record),
        "date": date,
    }
    if valency_id:
        meta["valency_id"] = valency_id
    if valency_url:
        meta["valency_url"] = valency_url
    return meta


class ProviderRequestLimit(Exception):
    pass


class ADSRequestLimit(ProviderRequestLimit):
    pass


class ValencyRequestLimit(ProviderRequestLimit):
    pass


class ValencyArgumentError(Exception):
    pass


class ADSClient:
    def __init__(self, token, max_requests, *, refereed=False):
        self.token = token
        self.remaining = max_requests
        self.resume_at = 0
        self.refereed = refereed

    def _page(self, query, offset):
        if self.remaining <= 0:
            raise ADSRequestLimit
        self.remaining -= 1
        response = requests.get(
            ADS_SEARCH,
            headers={"Authorization": f"Bearer {self.token}"},
            params={
                "q": query,
                "fl": "bibcode,alternate_bibcode,doi,identifier,title,first_author,pubdate,abstract",
                "rows": ADS_PAGE_SIZE,
                "sort": "date desc,bibcode desc",
                "start": offset,
            },
            # A full page with abstracts can take longer than a small search.
            timeout=(5, 60),
        )
        quota = response.headers.get("X-RateLimit-Remaining", "")
        if quota.isdecimal():
            self.remaining = min(self.remaining, int(quota))
        if quota == "0" or response.status_code == 429:
            self.remaining = 0
            reset = response.headers.get("X-RateLimit-Reset", "")
            if reset.isdecimal():
                self.resume_at = int(reset)
        if response.status_code == 429:
            raise ADSRequestLimit
        response.raise_for_status()
        return response.json()["response"]

    def search(self, designations):
        matches = {designation: [] for designation in designations}
        if not matches:
            return matches

        phrases = {}
        patterns = {}
        for designation in matches:
            variants, patterns[designation] = designation_patterns(designation)
            phrases.update(dict.fromkeys(variants))
        quoted = [
            phrase.replace("\\", "\\\\").replace('"', '\\"') for phrase in phrases
        ]
        query = " OR ".join(f'abs:"{phrase}"' for phrase in quoted)
        query = f"({query}) AND database:astronomy"
        if self.refereed:
            query += " AND property:refereed"

        offset = 0
        seen = set()
        while patterns:
            page = self._page(query, offset)
            docs = page["docs"]
            for record in docs:
                if not record.get("title") or record["bibcode"] in seen:
                    continue
                seen.add(record["bibcode"])
                fields = [*record["title"], record.get("abstract") or ""]
                for designation, aliases in list(patterns.items()):
                    labels = [
                        label
                        for label, pattern in aliases
                        if any(pattern.search(field) for field in fields)
                    ]
                    if labels:
                        matches[designation].append(
                            {**paper_metadata(record), "designations": labels}
                        )
                        if len(matches[designation]) == ADS_MATCHES_PER_SOURCE:
                            del patterns[designation]
            offset += len(docs)
            if offset >= page["numFound"]:
                break
            if not docs:
                raise ValueError("ADS returned an incomplete search page")
        return matches


def _parse_mcp_response(response):
    """Parse an MCP Streamable HTTP response (either JSON or text/event-stream)."""
    content_type = (response.headers.get("Content-Type") or "").lower()
    if "text/event-stream" in content_type:
        payload = None
        for line in response.text.splitlines():
            if not line.startswith("data:"):
                continue
            chunk = line[len("data:") :].strip()
            if not chunk or chunk == "[DONE]":
                continue
            parsed = json.loads(chunk)
            if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                payload = parsed
        if payload is None:
            raise ValueError("Valency MCP SSE stream contained no JSON-RPC payload")
        return payload
    return response.json()


def _extract_records_from_tool_result(result):
    """Pull paper dicts out of an MCP tools/call result payload."""
    candidates = []
    if isinstance(result, dict) and result.get("structuredContent") is not None:
        candidates.append(result["structuredContent"])
    for block in (result or {}).get("content", []):
        if block.get("type", "text") != "text":
            continue
        text = (block.get("text") or "").strip()
        if not text:
            continue
        try:
            candidates.append(json.loads(text))
        except ValueError:
            continue

    records = []

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if "title" in node and isinstance(node.get("title"), (str, list)):
                records.append(node)
                return
            for key in ("papers", "results", "items", "works", "docs", "data"):
                if key in node:
                    walk(node[key])

    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("error"), dict):
            err = candidate["error"]
            raise RuntimeError(
                f"{err.get('code', 'VALENCY_ERROR')}: {err.get('message', 'tool error')}"
            )
        walk(candidate)
    return records


def _valency_query_terms(designation):
    """Single-token FTS query terms for a designation.

    Spaced TNS names like "AT 2026xyz" contain the English stop-word "AT" or
    the broad token "SN", which can trigger FTS statement timeouts across
    millions of abstracts. Searching by the unique stem + unspaced forms hits
    the exact same papers in milliseconds while `designation_patterns` still
    enforces strict boundary matching client-side.
    """
    if tns := re.fullmatch(r"(AT|SN)[\s-]*(\d{4}[a-z]+)", designation, re.I):
        _, stem = tns.groups()
        return [stem, f"SN{stem}", f"AT{stem}"]
    words = re.findall(r"[^\W_]+", designation)
    joined = "".join(words)
    return [joined] if joined else [designation]


class ValencyBondClient:
    """Streamable HTTP MCP JSON-RPC client for Valency Bond (mcp.valency.io)."""

    def __init__(self, token, max_requests, mcp_url=VALENCY_MCP_URL):
        self.token = token
        self.remaining = max_requests
        self.resume_at = 0
        self.mcp_url = mcp_url.rstrip("/") + "/"
        self.protocol_version = VALENCY_PROTOCOL_VERSION
        self.session_id = None
        self._initialized = False
        self._rpc_id = 0
        self._tool_schemas = None
        self._enabled_sources = None

    def _headers(self, include_protocol=True):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if include_protocol and self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _apply_rate_headers(self, response):
        quota = response.headers.get("X-RateLimit-Remaining", "")
        if quota.isdecimal():
            self.remaining = min(self.remaining, int(quota))
        if quota == "0" or response.status_code == 429:
            self.remaining = 0
            reset = response.headers.get("X-RateLimit-Reset", "")
            retry_after = response.headers.get("Retry-After", "")
            if reset.isdecimal():
                self.resume_at = int(reset)
            elif retry_after.isdecimal():
                self.resume_at = int(time.time()) + int(retry_after)
        if response.status_code == 429:
            raise ValencyRequestLimit

    def _rpc(self, method, params=None, *, is_notification=False, count_quota=True):
        if count_quota:
            if self.remaining <= 0:
                raise ValencyRequestLimit
            self.remaining -= 1

        body = {"jsonrpc": "2.0", "method": method}
        if not is_notification:
            self._rpc_id += 1
            body["id"] = self._rpc_id
        if params is not None:
            body["params"] = params

        response = requests.post(
            self.mcp_url,
            headers=self._headers(include_protocol=method != "initialize"),
            json=body,
            timeout=(5, 60),
        )
        self._apply_rate_headers(response)
        response.raise_for_status()
        if session_id := response.headers.get("Mcp-Session-Id"):
            self.session_id = session_id
        if is_notification or response.status_code == 202 or not response.text.strip():
            return {}
        payload = _parse_mcp_response(response)
        if "error" in payload:
            msg = payload["error"].get("message", "Valency MCP error")
            raise RuntimeError(msg)
        return payload.get("result") or {}

    def _ensure_initialized(self):
        if self._initialized:
            return
        init_res = self._rpc(
            "initialize",
            {
                "protocolVersion": VALENCY_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "skyportal-paper-corner", "version": "1.0.0"},
            },
            count_quota=False,
        )
        if negotiated := init_res.get("protocolVersion"):
            self.protocol_version = negotiated
        self._rpc("notifications/initialized", is_notification=True, count_quota=False)
        tools_res = self._rpc("tools/list", {}, count_quota=False)
        self._tool_schemas = {
            t["name"]: (t.get("inputSchema") or {}).get("properties") or {}
            for t in tools_res.get("tools") or []
            if isinstance(t, dict) and t.get("name")
        }
        if "list_sources" in self._tool_schemas:
            src_res = self._rpc(
                "tools/call",
                {"name": "list_sources", "arguments": {}},
                count_quota=False,
            )
            enabled = set()
            for blk in src_res.get("content", []):
                try:
                    data = json.loads(blk.get("text") or "")
                except ValueError:
                    continue
                for s in data.get("sources") or []:
                    if s.get("enabled") and s.get("source"):
                        enabled.add(s["source"])
            self._enabled_sources = enabled
        self._initialized = True

    def _call_search(
        self, tool_name, phrases, *, sources=None, category=None, limit=None
    ):
        props = (self._tool_schemas or {}).get(tool_name) or {}
        if tool_name == "search_by_abstract_batch":
            arg_key = next(
                (
                    k
                    for k in ("queries", "terms", "keywords", "abstracts", "searches")
                    if k in props
                ),
                "queries",
            )
            args = {arg_key: list(phrases)}
        else:
            arg_key = next(
                (
                    k
                    for k in ("query", "keyword", "keywords", "text", "term", "q")
                    if k in props
                ),
                "query",
            )
            args = {arg_key: phrases}
        limit_key = next(
            (
                k
                for k in ("limit", "max_results", "per_query_limit", "top_k", "size")
                if k in props
            ),
            None,
        )
        if limit_key is not None:
            args[limit_key] = limit or ADS_MATCHES_PER_SOURCE
        if sources and "sources" in props:
            args["sources"] = list(sources)
        if category and "category" in props:
            args["category"] = category
        if "enrich_citations" in props:
            args["enrich_citations"] = False
        if "max_authors" in props:
            args["max_authors"] = 1
        if "semantic_fallback" in props:
            args["semantic_fallback"] = False
        result = self._rpc("tools/call", {"name": tool_name, "arguments": args})
        return _extract_records_from_tool_result(result)

    def _source_scopes(self):
        """Return fast astronomy-scoped (sources, category) pairs enabled on this account."""
        if self._enabled_sources is None:
            return [(None, None)]
        scopes = []
        if "arxiv" in self._enabled_sources:
            scopes.append((["arxiv"], "astro-ph"))
        if "hub" in self._enabled_sources:
            # Hub uses "physics-and-astronomy" rather than arXiv's "astro-ph".
            scopes.append((["hub"], None))
        return scopes or [(None, None)]

    def search(self, designations):
        matches = {designation: [] for designation in designations}
        if not matches:
            return matches

        self._ensure_initialized()
        available = self._tool_schemas or {}

        phrases = []
        seen_phrases = set()
        patterns = {}
        for designation in matches:
            _, patterns[designation] = designation_patterns(designation)
            for term in _valency_query_terms(designation):
                if term not in seen_phrases:
                    seen_phrases.add(term)
                    phrases.append(term)

        records = []
        limit = min(200, ADS_MATCHES_PER_SOURCE * max(1, len(matches)))
        for sources, category in self._source_scopes():
            if "search_by_abstract_batch" in available:
                for start in range(0, len(phrases), VALENCY_BATCH_SIZE):
                    chunk = phrases[start : start + VALENCY_BATCH_SIZE]
                    records.extend(
                        self._call_search(
                            "search_by_abstract_batch",
                            chunk,
                            sources=sources,
                            category=category,
                            limit=limit,
                        )
                    )
            else:
                tool_name = (
                    "search_by_abstract"
                    if "search_by_abstract" in available
                    else "search_by_title"
                )
                for phrase in phrases:
                    records.extend(
                        self._call_search(
                            tool_name,
                            phrase,
                            sources=sources,
                            category=category,
                            limit=ADS_MATCHES_PER_SOURCE,
                        )
                    )

        seen_keys = set()
        for record in records:
            meta = valency_paper_metadata(record)
            if not meta["title"]:
                continue
            dedup_key = tuple(meta["keys"])
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            fields = [meta["title"], str(record.get("abstract") or "")]
            for designation, aliases in list(patterns.items()):
                labels = [
                    label
                    for label, pattern in aliases
                    if any(pattern.search(field) for field in fields)
                ]
                if labels:
                    matches[designation].append({**meta, "designations": labels})
                    if len(matches[designation]) == ADS_MATCHES_PER_SOURCE:
                        del patterns[designation]
        return matches

    def _apply_common_filters(
        self,
        args,
        props,
        *,
        limit,
        start_date=None,
        end_date=None,
        author=None,
        category=None,
        sort_by=None,
        hub_works_only=False,
        include_abstract=False,
        sources=None,
    ):
        if "limit" in props:
            args["limit"] = limit
        if sources and "sources" in props:
            args["sources"] = list(sources)
        if hub_works_only and "hub_works_only" in props:
            args["hub_works_only"] = True
        if start_date and "start_date" in props:
            args["start_date"] = start_date
        if end_date and "end_date" in props:
            args["end_date"] = end_date
        if author and "author" in props:
            args["author"] = author
        if category and "category" in props:
            args["category"] = category
        if sort_by and "sort_by" in props:
            args["sort_by"] = sort_by
        if "max_authors" in props:
            args["max_authors"] = 1
        if "enrich_citations" in props:
            args["enrich_citations"] = sort_by == "citations"
        if "include_abstract" in props:
            args["include_abstract"] = bool(include_abstract)

    def _default_astro_sources(self, hub_works_only=False):
        if hub_works_only:
            return ["hub"]
        if self._enabled_sources is not None:
            astro = [s for s in ("arxiv", "hub") if s in self._enabled_sources]
            if astro:
                return astro
        return None

    def _dedup_query_records(self, records, capped, *, include_abstract=False):
        papers = []
        seen = set()
        for record in records:
            parsed = _valency_query_result_entry(
                record, include_abstract=include_abstract
            )
            if parsed is None:
                continue
            keys, paper = parsed
            if any(k in seen for k in keys):
                continue
            seen.update(keys)
            papers.append(paper)
            if len(papers) >= capped:
                break
        return papers

    def search_query(
        self,
        query="",
        *,
        mode="semantic",
        limit=10,
        hub_works_only=False,
        include_abstract=False,
        start_date=None,
        end_date=None,
        author=None,
        category=None,
        sort_by="relevance",
    ):
        cleaned = (query or "").strip()
        cleaned_author = (author or "").strip() or None
        norm_start = validate_valency_date(start_date)
        norm_end = validate_valency_date(end_date)
        cleaned_cat = (category or "").strip() or None
        all_categories = bool(cleaned_cat) and cleaned_cat.lower() in ("all", "*")
        filter_cat = None if all_categories else cleaned_cat
        if mode not in ("semantic", "keyword", "title"):
            raise ValencyArgumentError(f"Unsupported Valency search mode: {mode!r}")
        if sort_by not in ("relevance", "citations"):
            raise ValencyArgumentError(f"Unsupported Valency sort_by: {sort_by!r}")

        if not any(
            (cleaned, cleaned_author, norm_start, norm_end, cleaned_cat, hub_works_only)
        ):
            return []

        self._ensure_initialized()
        available = self._tool_schemas or {}
        capped = max(1, min(50, int(limit)))

        records = []
        if cleaned:
            if mode == "semantic" and "semantic_search_papers" in available:
                props = available["semantic_search_papers"]
                args = {"query": cleaned}
                self._apply_common_filters(
                    args,
                    props,
                    limit=capped,
                    start_date=norm_start,
                    end_date=norm_end,
                    author=cleaned_author,
                    category=filter_cat,
                    sort_by=sort_by,
                    hub_works_only=hub_works_only,
                    include_abstract=include_abstract,
                    sources=self._default_astro_sources(hub_works_only),
                )
                result = self._rpc(
                    "tools/call", {"name": "semantic_search_papers", "arguments": args}
                )
                records = _extract_records_from_tool_result(result)
            else:
                if mode == "title" and "search_by_title" in available:
                    tool_name = "search_by_title"
                elif "search_by_abstract" in available:
                    tool_name = "search_by_abstract"
                else:
                    tool_name = "search_by_title"
                props = available.get(tool_name) or {}
                if hub_works_only:
                    scopes = [(["hub"], filter_cat)]
                elif all_categories:
                    scopes = [(self._default_astro_sources(), None)]
                elif cleaned_cat:
                    scopes = [(["arxiv"], cleaned_cat)]
                else:
                    scopes = self._source_scopes()
                for sources, scope_cat in scopes:
                    args = {"query": cleaned}
                    self._apply_common_filters(
                        args,
                        props,
                        limit=capped,
                        start_date=norm_start,
                        end_date=norm_end,
                        author=cleaned_author,
                        category=scope_cat,
                        sort_by=sort_by,
                        hub_works_only=hub_works_only,
                        include_abstract=include_abstract,
                        sources=sources,
                    )
                    if "semantic_fallback" in props:
                        args["semantic_fallback"] = False
                    result = self._rpc(
                        "tools/call", {"name": tool_name, "arguments": args}
                    )
                    records.extend(_extract_records_from_tool_result(result))
        elif cleaned_author and "search_by_author" in available:
            props = available["search_by_author"]
            args = {"author": cleaned_author}
            self._apply_common_filters(
                args,
                props,
                limit=capped,
                start_date=norm_start,
                end_date=norm_end,
                sort_by=sort_by,
                hub_works_only=hub_works_only,
                include_abstract=include_abstract,
                sources=self._default_astro_sources(hub_works_only),
            )
            result = self._rpc(
                "tools/call", {"name": "search_by_author", "arguments": args}
            )
            records = _extract_records_from_tool_result(result)
        elif "filter_by_date_range" in available:
            props = available["filter_by_date_range"]
            today_str = datetime.now(UTC).strftime("%Y-%m-%d")
            eff_start = norm_start
            if not eff_start and not norm_end:
                eff_start = (datetime.now(UTC) - timedelta(days=30)).strftime(
                    "%Y-%m-%d"
                )
            eff_end = norm_end or today_str
            args = {}
            self._apply_common_filters(
                args,
                props,
                limit=capped,
                start_date=eff_start,
                end_date=eff_end,
                category=(
                    None
                    if hub_works_only or all_categories
                    else (cleaned_cat or "astro-ph")
                ),
                sort_by=sort_by,
                hub_works_only=hub_works_only,
                include_abstract=include_abstract,
                sources=(["hub"] if hub_works_only else ["arxiv"]),
            )
            result = self._rpc(
                "tools/call", {"name": "filter_by_date_range", "arguments": args}
            )
            records = _extract_records_from_tool_result(result)

        return self._dedup_query_records(
            records, capped, include_abstract=include_abstract
        )

    def find_similar(
        self,
        paper_id,
        *,
        limit=10,
        start_date=None,
        end_date=None,
        include_abstract=False,
    ):
        cleaned_id = (paper_id or "").strip()
        if not cleaned_id:
            return []
        norm_start = validate_valency_date(start_date)
        norm_end = validate_valency_date(end_date)

        self._ensure_initialized()
        available = self._tool_schemas or {}
        if "find_similar_papers" not in available:
            raise ValencyArgumentError(
                "Valency Bond MCP does not expose find_similar_papers"
            )
        capped = max(1, min(50, int(limit)))
        props = available["find_similar_papers"]
        args = {"paper_id": cleaned_id}
        self._apply_common_filters(
            args,
            props,
            limit=capped,
            start_date=norm_start,
            end_date=norm_end,
            include_abstract=include_abstract,
            sources=self._default_astro_sources(False),
        )
        if "enrich_citations" in props:
            args["enrich_citations"] = True
        result = self._rpc(
            "tools/call", {"name": "find_similar_papers", "arguments": args}
        )
        records = _extract_records_from_tool_result(result)
        return self._dedup_query_records(
            records, capped, include_abstract=include_abstract
        )

    def get_citing(
        self,
        paper_id,
        *,
        limit=10,
        sort_by="citations",
    ):
        cleaned_id = (paper_id or "").strip()
        if not cleaned_id:
            return []
        if sort_by not in ("citations", "year", "year_asc"):
            raise ValencyArgumentError(f"Unsupported citing sort_by: {sort_by!r}")

        self._ensure_initialized()
        available = self._tool_schemas or {}
        if "get_citing_papers" not in available:
            raise ValencyArgumentError(
                "Valency Bond MCP does not expose get_citing_papers"
            )
        capped = max(1, min(50, int(limit)))
        props = available["get_citing_papers"]
        args = {"paper_id": cleaned_id}
        if "limit" in props:
            args["limit"] = capped
        if "sort_by" in props:
            args["sort_by"] = sort_by
        sources = self._default_astro_sources(False)
        if sources and "sources" in props:
            args["sources"] = list(sources)
        if "max_authors" in props:
            args["max_authors"] = 1
        result = self._rpc(
            "tools/call", {"name": "get_citing_papers", "arguments": args}
        )
        records = _extract_records_from_tool_result(result)
        return self._dedup_query_records(records, capped, include_abstract=False)


def _record_priority(record):
    bibcode = record.get("bibcode")
    if bibcode:
        return (0 if "arXiv" not in bibcode else 1, bibcode)
    return (2, record.get("valency_id") or record["keys"][0])


def collect_papers(matches, limit, *, start_date=None, end_date=None):
    norm_start = validate_valency_date(start_date)
    norm_end = validate_valency_date(end_date)
    groups = {}
    for obj_id, match in matches:
        keys = match["keys"]
        merged = {}
        for key in keys:
            group = groups.get(key)
            if group is not None:
                merged.update(group)
        record_id = match.get("bibcode") or match.get("valency_id") or keys[0]
        merged[obj_id, record_id] = match
        for record in merged.values():
            for key in record["keys"]:
                groups[key] = merged

    papers = []
    for group in {id(group): group for group in groups.values()}.values():
        records = sorted(group.values(), key=_record_priority)
        preferred = records[0]
        dates = [record["date"] for record in records if record["date"]]
        date = min(dates, default=None)
        if date and len(date) == 7:
            date = min(
                (value for value in dates if value.startswith(date + "-")), default=date
            )
        sources = {}
        for (obj_id, _), record in group.items():
            sources.setdefault(obj_id, set()).update(record["designations"])
        paper = {
            "bibcode": preferred.get("bibcode"),
            "title": preferred["title"],
            "first_author": next(
                (
                    record["first_author"]
                    for record in records
                    if record.get("first_author")
                ),
                None,
            ),
            "date": date,
            "arxiv_id": next(
                (record["arxiv_id"] for record in records if record.get("arxiv_id")),
                None,
            ),
            "sources": [
                {"id": obj_id, "designations": sorted(designations)}
                for obj_id, designations in sorted(sources.items())
            ],
        }
        valency_id = next(
            (record["valency_id"] for record in records if record.get("valency_id")),
            None,
        )
        valency_url = next(
            (record["valency_url"] for record in records if record.get("valency_url")),
            None,
        )
        if valency_id:
            paper["valency_id"] = valency_id
        if valency_url:
            paper["valency_url"] = valency_url
        if _date_in_range(paper["date"], norm_start, norm_end):
            papers.append(paper)
    papers.sort(
        key=lambda paper: (
            paper["date"] or "",
            paper.get("bibcode") or paper.get("valency_id") or "",
        ),
        reverse=True,
    )
    return papers[:limit]


def _valency_query_result_entry(record, *, include_abstract=False):
    meta = valency_paper_metadata(record)
    if not meta["title"]:
        return None
    paper = {
        "bibcode": meta.get("bibcode"),
        "title": meta["title"],
        "first_author": meta.get("first_author"),
        "date": meta.get("date"),
        "arxiv_id": meta.get("arxiv_id"),
        "sources": [],
    }
    if meta.get("valency_id"):
        paper["valency_id"] = meta["valency_id"]
    if meta.get("valency_url"):
        paper["valency_url"] = meta["valency_url"]
    citations = record.get("citation_count")
    if citations is None:
        citations = record.get("cited_by_count")
    if isinstance(citations, int):
        paper["citation_count"] = citations
    if include_abstract and record.get("abstract"):
        paper["abstract"] = str(record["abstract"]).strip()
    return meta["keys"], paper


_interactive_lock = threading.Lock()
_interactive_client = {"key": None, "client": None}


def _run_valency_interactive(cfg, call_fn):
    """Run an interactive Valency Bond MCP call reusing an initialized session."""
    token = cfg.get("paper_corner.valency_token")
    if not token:
        raise ValueError("Valency Bond search is not configured")
    mcp_url = cfg.get("paper_corner.valency_mcp_url") or VALENCY_MCP_URL
    cache_key = (mcp_url, token)

    with _interactive_lock:
        client = (
            _interactive_client["client"]
            if _interactive_client["key"] == cache_key
            else None
        )
        if time.time() < (client.resume_at if client else 0):
            raise ValencyRequestLimit
        if client is None or client.remaining <= 0:
            client = ValencyBondClient(token, max_requests=1000, mcp_url=mcp_url)
            _interactive_client["key"] = cache_key
            _interactive_client["client"] = client
        try:
            client._ensure_initialized()
        except Exception:
            _interactive_client["client"] = None
            raise
    try:
        return call_fn(client)
    except (ValencyRequestLimit, ValencyArgumentError):
        raise
    except Exception:
        with _interactive_lock:
            if _interactive_client["client"] is client:
                _interactive_client["client"] = None
        raise


def search_valency_papers(
    cfg,
    query="",
    *,
    mode="semantic",
    limit=10,
    hub_works_only=False,
    include_abstract=False,
    start_date=None,
    end_date=None,
    author=None,
    category=None,
    sort_by="relevance",
):
    """Run an ad-hoc Valency Bond search reusing an initialized MCP session."""
    return _run_valency_interactive(
        cfg,
        lambda client: client.search_query(
            query,
            mode=mode,
            limit=limit,
            hub_works_only=hub_works_only,
            include_abstract=include_abstract,
            start_date=start_date,
            end_date=end_date,
            author=author,
            category=category,
            sort_by=sort_by,
        ),
    )


def find_similar_valency_papers(
    cfg,
    paper_id,
    *,
    limit=10,
    start_date=None,
    end_date=None,
    include_abstract=False,
):
    """Find papers semantically similar to a seed paper via Valency Bond MCP."""
    return _run_valency_interactive(
        cfg,
        lambda client: client.find_similar(
            paper_id,
            limit=limit,
            start_date=start_date,
            end_date=end_date,
            include_abstract=include_abstract,
        ),
    )


def get_citing_valency_papers(
    cfg,
    paper_id,
    *,
    limit=10,
    sort_by="citations",
):
    """Retrieve papers citing a given paper via Valency Bond MCP."""
    return _run_valency_interactive(
        cfg,
        lambda client: client.get_citing(
            paper_id,
            limit=limit,
            sort_by=sort_by,
        ),
    )
