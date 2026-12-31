"""Step 0 -- cluster-state fetch (cluster-scoped resource discovery).

Locates and reads the cluster-scoped resource files from a collected
archive.  This package performs **fetch only**: it finds files, loads the
YAML, unwraps list wrappers, and stamps provenance.  All interpretation of
``status`` fields happens later in
``step1_parse.parse_cluster_state``.

Input:  archive root path (or any path inside it)
Output: List[dict] -- one raw resource document per entry
"""

from intelliaide.coe.step0_cluster_state.discover import (
    RESOURCE_SPECS,
    discover_cluster_state,
    find_archive_root,
)
from intelliaide.coe.step0_cluster_state.loaders import load_resource_documents

__all__ = [
    "RESOURCE_SPECS",
    "discover_cluster_state",
    "find_archive_root",
    "load_resource_documents",
]
