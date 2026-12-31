"""
Step 4 -- Branch B: HDBSCAN / DBSCAN Clustering

TF-IDF on masked_text + one-hot for reason, type, kind →
HDBSCAN (or DBSCAN fallback) clustering.
cluster_key = entity_key + cluster_label.

Input:  Dict[str, List[dict]] -- entity buckets from step3
Output: List[dict] -- cluster records
"""

from typing import Any, Dict, List

import numpy as np

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.preprocessing import OneHotEncoder

    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False

try:
    from hdbscan import HDBSCAN

    HDBSCAN_AVAILABLE = True
except ImportError:
    HDBSCAN_AVAILABLE = False

try:
    from sklearn.cluster import DBSCAN

    DBSCAN_AVAILABLE = True
except ImportError:
    DBSCAN_AVAILABLE = False


def _build_feature_matrix(all_events: List[dict], cfg_hdbscan: dict) -> np.ndarray:
    """Build combined TF-IDF + one-hot feature matrix."""
    texts = [ev.get("masked_text", "") or "" for ev in all_events]
    reasons = [[ev.get("reason", "") or ""] for ev in all_events]
    types = [[ev.get("type", "") or ""] for ev in all_events]
    kinds = [[ev.get("involvedObject", {}).get("kind", "") or ""] for ev in all_events]

    max_features = cfg_hdbscan.get("tfidf_max_features", 500)

    # TF-IDF on text
    tfidf = TfidfVectorizer(max_features=max_features, stop_words="english")
    tfidf_matrix = tfidf.fit_transform(texts).toarray()

    # One-hot encode reason, type, kind
    ohe = OneHotEncoder(sparse_output=False, handle_unknown="ignore")
    cats = np.hstack([reasons, types, kinds])
    ohe_matrix = ohe.fit_transform(cats)

    # Combine
    return np.hstack([tfidf_matrix, ohe_matrix])


def run(buckets: Dict[str, List[Dict[str, Any]]], cfg: dict) -> List[Dict[str, Any]]:
    """Run HDBSCAN/DBSCAN clustering on entity-bucketed events."""
    if not SKLEARN_AVAILABLE:
        raise ImportError("scikit-learn not installed. pip install scikit-learn")

    cfg_hdbscan = cfg.get("step4_cluster", {}).get("hdbscan", {})
    min_cluster_size = cfg_hdbscan.get("min_cluster_size", 5)

    # Flatten all events
    all_events: List[dict] = []
    for events in buckets.values():
        all_events.extend(events)

    if not all_events:
        return []

    features = _build_feature_matrix(all_events, cfg_hdbscan)

    # Try HDBSCAN first, fall back to DBSCAN
    if HDBSCAN_AVAILABLE:
        clusterer = HDBSCAN(min_cluster_size=min_cluster_size)
        labels = clusterer.fit_predict(features)
    elif DBSCAN_AVAILABLE:
        clusterer = DBSCAN(eps=0.5, min_samples=min_cluster_size)
        labels = clusterer.fit_predict(features)
    else:
        raise ImportError("Neither hdbscan nor sklearn.cluster.DBSCAN available")

    # Group events by (entity_key, label)
    cluster_groups: Dict[str, dict] = {}
    for idx, ev in enumerate(all_events):
        label = int(labels[idx])
        entity_key = ev.get("entity_key", "")
        ckey = f"{entity_key}|cluster_{label}"

        if ckey not in cluster_groups:
            cluster_groups[ckey] = {
                "cluster_key": ckey,
                "entity_key": entity_key,
                "reason": ev.get("reason", ""),
                "cluster_label": label,
                "template_id": None,
                "template": "",
                "events": [],
            }
        cluster_groups[ckey]["events"].append(ev)

    return list(cluster_groups.values())
