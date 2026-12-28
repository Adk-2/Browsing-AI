"""Opt-in lexical evidence selection. No question labels, domain facts or LLMs."""

import re
from dataclasses import dataclass

from .evidence import EvidenceItem, PreparedAnswer, Quotation, extractive_answer, prepare_context, validate_quotes
from .models import validate_search
from .retrieval import tokens


def normalized_tokens(text):
    """Conservative suffix removal plus five-character stems; not semantic expansion."""
    result = []
    for word in tokens(text):
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
            word = word[:-1]
        if len(word) > 5 and word.endswith("ing"):
            word = word[:-3]
        elif len(word) > 4 and word.endswith("ed"):
            word = word[:-2]
        result.append(word[:5] if len(word) > 5 else word)
    return result


# Generic request structure and answer types, never source IDs, facts or rankings.
REQUEST_WORDS = {"speci", "descr", "give", "tell", "provi"}
TIME_WORDS = {"time", "durat", "perio", "inter", "long", "often", "frequ", "when"}
QUANTITY_WORDS = {"capac", "much", "many", "weigh", "diame", "tempe", "thres"}
NUMBER = r"(?:\d+(?::\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fourteen|fifteen|eighteen|twenty|thirty|forty|ninety)"
TEMPORAL = re.compile(rf"\b(?:{NUMBER}\s+(?:minutes?|hours?|days?|weeks?|months?|prints?)|every\s+(?:ride|print|survey|week)|monthly|weekly|dawn|noon|sunset|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b|\b\d{{1,2}}:\d{{2}}\b", re.I)
QUANTITY = re.compile(rf"\b{NUMBER}\b", re.I)
LOCATION = re.compile(r"\b(?:at|in|beside|beneath|outside|near|from|to)\s+(?:the\s+)?\w+", re.I)
NEGATIVE_AVAILABILITY = re.compile(r"\b(?:not (?:specif\w*|document\w*|identif\w*|provid\w*|establish\w*)|no (?:access|credentials|warranty)|does not|do not)\b", re.I)


@dataclass(frozen=True)
class Facet:
    anchors: frozenset[str]
    kind: str


def facets(query):
    """Split coordinated requests; each part must independently have evidence."""
    result = []
    inherited = "text"
    for part in re.split(r"\band\b", query, flags=re.I):
        terms = set(normalized_tokens(part))
        words = set(re.findall(r"\w+", part.casefold()))
        if terms & TIME_WORDS or words & {"when", "often", "frequently"}:
            kind = "time"
        elif terms & QUANTITY_WORDS or words & {"much", "many"}:
            kind = "quantity"
        elif "where" in words:
            kind = "location"
        elif "who" in words:
            kind = "person"
        else:
            kind = inherited
        inherited = kind
        anchors = terms - REQUEST_WORDS - TIME_WORDS - QUANTITY_WORDS
        if not anchors:
            return []
        result.append(Facet(frozenset(anchors), kind))
    return result


def sentences(text):
    """Keep exact text offsets implicitly through substring quotes, not rewritten prose."""
    return [match.group().strip() for match in re.finditer(r"[^.!?\n]+(?:[.!?]|$)", text)
            if match.group().strip()]


def matches_type(text, kind, query_terms=frozenset()):
    if NEGATIVE_AVAILABILITY.search(text):
        return False
    if kind == "time":
        return any(set(normalized_tokens(match.group())) - query_terms for match in TEMPORAL.finditer(text))
    if kind == "quantity":
        return bool(QUANTITY.search(text))
    if kind == "location":
        return bool(LOCATION.search(text))
    if kind == "person":
        # No reliable named-entity/role extraction: retain conservative abstention.
        return False
    return True


def pick(query, items):
    """Full anchor coverage per source/version, then typed sentence coverage per facet."""
    plans = facets(query)
    if not plans:
        return [], "no_supported_request"
    groups = {}
    for item in items:
        # Multiple chunks may jointly supply context; sources/versions never get mixed.
        groups.setdefault((item.source_id, item.version), []).append(item)
    selected = []
    for plan in plans:
        candidates = []
        for group in groups.values():
            document_terms = set(normalized_tokens(" ".join(i.title + " " + i.excerpt for i in group)))
            if not plan.anchors <= document_terms:
                continue
            for item in group:
                title_terms = set(normalized_tokens(item.title))
                for sentence in sentences(item.excerpt):
                    sentence_terms = set(normalized_tokens(sentence))
                    overlap = len(plan.anchors & sentence_terms)
                    # A title can supply subject attribution but cannot be the whole evidence.
                    if (not overlap or not plan.anchors <= (sentence_terms | title_terms)
                            or not matches_type(sentence, plan.kind, set(normalized_tokens(query))) or len(sentence) > 1000):
                        continue
                    candidates.append((overlap, item, sentence))
        candidates.sort(key=lambda c: (-c[0], c[1].source_id, c[1].chunk_position, c[2]))
        if not candidates:
            return [], "unsupported_facet"
        selected.append(candidates[0])
        for candidate in candidates[1:]:
            if possible_conflict([candidates[0], candidate]):
                selected.append(candidate)
    return selected, None


def possible_conflict(selected):
    """Flag scoped numeric disagreements; no general contradiction/authority inference."""
    for left in selected:
        for right in selected:
            if left[1].source_id == right[1].source_id:
                continue
            a, b = set(normalized_tokens(left[2])), set(normalized_tokens(right[2]))
            numbers_a = set(re.findall(NUMBER, left[2], re.I))
            numbers_b = set(re.findall(NUMBER, right[2], re.I))
            if numbers_a and numbers_b and numbers_a != numbers_b and len(a & b)/max(1,len(a | b)) >= .35:
                return True
            if "conflict" in (left[1].excerpt + right[1].excerpt).casefold():
                return True
    return False


class EvidencePipeline:
    """Same budgets as the baseline; candidate depth is independent of context count."""

    def __init__(self, retriever, *, improved=True, depth=20, max_chunks=5, max_chars=6000):
        if type(depth) is not int or not 1 <= depth <= 20:
            raise ValueError("Candidate depth must be 1–20")
        if type(max_chunks) is not int or not 1 <= max_chunks <= 20:
            raise ValueError("Context chunks must be 1–20")
        if type(max_chars) is not int or not 256 <= max_chars <= 64000:
            raise ValueError("Context budget must be 256–64000 characters")
        self.retriever, self.improved = retriever, improved
        self.depth, self.max_chunks, self.max_chars = depth, max_chunks, max_chars

    def prepare(self, query, hits):
        validate_search(query, self.depth, 0)
        if not self.improved:
            context = prepare_context(query, hits, max_chunks=self.max_chunks, max_chars=self.max_chars)
            return context, extractive_answer(context), False
        # Exact duplicate chunks within a source/version are redundant. Other sources stay.
        unique, seen = [], set()
        for hit in hits[:self.depth]:
            key = (hit.source_id, hit.chunk.version, hit.chunk.text)
            if key not in seen:
                unique.append(hit)
                seen.add(key)
        # Candidates are inspected independently of the final serialized context budget.
        candidates = [EvidenceItem(citation_id="K-"+hit.chunk.chunk_id, source_id=hit.source_id,
                                  source_url=hit.source_url, title=hit.title, version=hit.chunk.version,
                                  retrieved_at=hit.retrieved_at.isoformat(), chunk_position=hit.chunk.position,
                                  excerpt=hit.chunk.text, truncated=False) for hit in unique]
        chosen, reason = pick(query, candidates)
        ordered_ids = list(dict.fromkeys(item.citation_id for _, item, _ in chosen))
        ranked = sorted(unique, key=lambda hit: (ordered_ids.index("K-"+hit.chunk.chunk_id)
                        if "K-"+hit.chunk.chunk_id in ordered_ids else 100))
        context = prepare_context(query, ranked, max_chunks=self.max_chunks, max_chars=self.max_chars,
                                  min_score=0, min_coverage=0)
        if possible_conflict(chosen) and any(
                not any(item.source_id == candidate.source_id and sentence in item.excerpt
                        for item in context.items) for _, candidate, sentence in chosen):
            return context, PreparedAnswer(mode="extractive", abstained=True,
                                           reason="conflicting_context_incomplete"), True
        # Re-run on only bounded retained evidence: provisional evidence cannot justify output.
        chosen, bounded_reason = pick(query, context.items)
        if reason or bounded_reason or context.reason:
            # Preserve the original grounded single-request path when the stricter
            # typed selector cannot interpret a request. No new lower threshold.
            if len(facets(query)) == 1:
                legacy = prepare_context(query, unique, max_chunks=self.max_chunks, max_chars=self.max_chars)
                old_answer = extractive_answer(legacy)
                plan = facets(query)[0]
                if not old_answer.abstained and all(matches_type(q.text, plan.kind, set(normalized_tokens(query)))
                                                   for q in old_answer.quotes):
                    return legacy, old_answer, False
            return context, PreparedAnswer(mode="extractive", abstained=True,
                                           reason=reason or bounded_reason or context.reason), False
        quotes, seen = [], set()
        for _, item, sentence in chosen:
            key = (item.source_id, sentence)
            if key not in seen:
                quotes.append(Quotation(text=sentence, citation_ids=[item.citation_id]))
                seen.add(key)
        if len(quotes) > 5:
            return context, PreparedAnswer(mode="extractive", abstained=True, reason="quotation_limit"), False
        if not validate_quotes(quotes, context):
            return context, PreparedAnswer(mode="extractive", abstained=True, reason="invalid_quote"), False
        conflict = possible_conflict(chosen)
        return context, PreparedAnswer(mode="extractive", abstained=False,
                                       reason="possible_conflict_unresolved" if conflict else None,
                                       quotes=tuple(quotes)), conflict

    def answer(self, query):
        return self.prepare(query, self.retriever.search(query, top_k=self.depth))
