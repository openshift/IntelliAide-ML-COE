"""
Step 6 -- Branch B: N-gram Frequency Mining + LCS Alignment

Custom sequence mining algorithm (no external deps beyond stdlib):

  1. Extract per-entity reason sequences (sorted by first_seen, deduped).
  2. Build n-gram frequency table (bigrams, trigrams) across all entities.
     Support = number of distinct entities containing each n-gram.
  3. Filter n-grams by min_support, keep top-K by support.
  4. Build canonical chain: greedy chaining from highest-support bigram,
     extend by overlapping n-grams (last token == first token of next).
  5. Align each entity's actual sequence to canonical via LCS.
  6. Score: coverage = len(LCS) / len(canonical).

Input:  List[dict] -- merged clusters from step5
Output: Dict[str, dict] -- entity_key → chain info with alignment
"""

from collections import defaultdict
from typing import Any, Dict, List, Sequence, Tuple

from intelliaide.coe.step6_chains import (
    build_entity_chain,
    dedupe_consecutive,
    sort_by_timestamp,
)

# --------------------------------------------------------------------------
# N-gram extraction and support counting
# --------------------------------------------------------------------------


def _extract_ngrams(sequence: List[str], sizes: List[int]) -> List[Tuple[str, ...]]:
    """Extract all n-grams of given sizes from a reason sequence."""
    ngrams = []
    for n in sizes:
        for i in range(len(sequence) - n + 1):
            ngrams.append(tuple(sequence[i : i + n]))
    return ngrams


def _count_ngram_support(
    entity_seqs: Dict[str, List[Tuple[str, str, str]]],
    ngram_sizes: List[int],
) -> Dict[Tuple[str, ...], int]:
    """Count support = number of distinct entities containing each n-gram."""
    support: Dict[Tuple[str, ...], int] = defaultdict(int)
    for seq in entity_seqs.values():
        reasons = [s[0] for s in seq]
        entity_ngrams = set(_extract_ngrams(reasons, ngram_sizes))
        for ng in entity_ngrams:
            support[ng] += 1
    return dict(support)


# --------------------------------------------------------------------------
# Build canonical chain via greedy n-gram chaining
# --------------------------------------------------------------------------


def _build_canonical_chain(
    support: Dict[Tuple[str, ...], int],
    min_support: int,
    top_k: int,
) -> List[str]:
    """Greedy-chain top n-grams into a canonical reason sequence.

    Start from highest-support bigram. Extend forward by finding the
    best n-gram whose first token matches the last token of current chain.
    Extend backward similarly.
    """
    filtered = [(ng, s) for ng, s in support.items() if s >= min_support]
    filtered.sort(key=lambda x: (-x[1], -len(x[0])))

    if not filtered:
        return []

    top_ngrams = [ng for ng, _ in filtered[:top_k]]
    if not top_ngrams:
        return []

    # Seed with highest-support n-gram
    chain = list(top_ngrams[0])
    used = {top_ngrams[0]}

    # Forward extension
    changed = True
    while changed:
        changed = False
        tail = chain[-1]
        for ng in top_ngrams:
            if ng in used:
                continue
            if ng[0] == tail:
                chain.extend(ng[1:])
                used.add(ng)
                changed = True
                break

    # Backward extension
    changed = True
    while changed:
        changed = False
        head = chain[0]
        for ng in top_ngrams:
            if ng in used:
                continue
            if ng[-1] == head:
                chain = list(ng[:-1]) + chain
                used.add(ng)
                changed = True
                break

    return chain


# --------------------------------------------------------------------------
# LCS alignment
# --------------------------------------------------------------------------


def _lcs(a: Sequence[str], b: Sequence[str]) -> List[str]:
    """Standard Longest Common Subsequence (dynamic programming)."""
    m, n = len(a), len(b)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            if a[i - 1] == b[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
            else:
                dp[i][j] = max(dp[i - 1][j], dp[i][j - 1])

    result = []
    i, j = m, n
    while i > 0 and j > 0:
        if a[i - 1] == b[j - 1]:
            result.append(a[i - 1])
            i -= 1
            j -= 1
        elif dp[i - 1][j] >= dp[i][j - 1]:
            i -= 1
        else:
            j -= 1

    return list(reversed(result))


def align_to_canonical_pattern(
    entity_reasons: List[str], canonical: List[str]
) -> List[Dict[str, Any]]:
    """Align entity sequence to canonical, marking matched steps."""
    matched_set = set()
    common = _lcs(entity_reasons, canonical)

    ci = 0
    for reason in common:
        while ci < len(canonical) and canonical[ci] != reason:
            ci += 1
        if ci < len(canonical):
            matched_set.add(ci)
            ci += 1

    aligned = []
    for i, reason in enumerate(canonical):
        aligned.append(
            {
                "reason": reason,
                "matched": i in matched_set,
                "position_in_canonical": i,
            }
        )

    return aligned


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------


def _coverage_score(entity_reasons: List[str], canonical: List[str]) -> float:
    """Coverage = len(LCS) / len(canonical)."""
    if not canonical:
        return 0.0
    common = _lcs(entity_reasons, canonical)
    return len(common) / len(canonical)


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------


def run(merged: List[Dict[str, Any]], cfg: dict) -> Dict[str, Any]:
    """Build sequence-mining-based chains per entity.

    Returns:
        {entity_key: {
            chain: [...],
            alignment: [...],
            coverage_score: float,
            canonical_chain: [...]
        }}
    """
    cfg_sm = cfg.get("step6_chains", {}).get("sequence_mining", {})
    ngram_sizes = cfg_sm.get("ngram_sizes", [2, 3])
    min_support = cfg_sm.get("min_support", 2)
    top_k = cfg_sm.get("top_k_ngrams", 20)

    # Shared helpers: sort → dedupe → build chain tuples
    sorted_groups = sort_by_timestamp(merged)
    entity_seqs: Dict[str, List[Tuple[str, str, str]]] = {}
    # Deduped rows are looked up by cluster_key (keys are composite after merge).
    deduped_lookup: Dict[str, Dict[str, Any]] = {}
    for ek, recs in sorted_groups.items():
        deduped = dedupe_consecutive(recs)
        entity_seqs[ek] = build_entity_chain(deduped)
        for rec in deduped:
            deduped_lookup[rec["cluster_key"]] = rec

    # Build n-gram support table
    support = _count_ngram_support(entity_seqs, ngram_sizes)

    # Build canonical chain
    canonical = _build_canonical_chain(support, min_support, top_k)

    chains: Dict[str, Any] = {}
    for ek, seq in entity_seqs.items():
        if not seq:
            continue

        actual_reasons = [s[0] for s in seq]
        coverage = _coverage_score(actual_reasons, canonical) if canonical else 0.0
        alignment = (
            align_to_canonical_pattern(actual_reasons, canonical) if canonical else []
        )

        chain_steps = []
        for reason, first_seen, ckey in seq:
            rec = deduped_lookup.get(ckey, {})
            step = {
                "reason": reason,
                "first_seen": first_seen,
                "last_seen": rec.get("last_seen", ""),
                "total_count": rec.get("total_count", 0),
                "sample_message": rec.get("sample_message", ""),
                # Drain3 template of the merged message: downstream
                # grouping (step 8 cascades) reuses it instead of
                # re-implementing message-masking regexes.
                "template_id": rec.get("template_id"),
                "cluster_key": ckey,
            }
            # Carried only for cluster-state rows, so pod chains keep their
            # existing shape.
            if rec.get("synthetic"):
                step["synthetic"] = True
                step["confidence"] = rec.get("confidence", "")
            chain_steps.append(step)

        chains[ek] = {
            "chain": chain_steps,
            "alignment": alignment,
            "coverage_score": round(coverage, 4),
            "canonical_chain": canonical,
        }

    return chains
