"""Export utilities: RCA document generation, causal DAG images, and ZIP helpers.

These require the ``export`` optional dependency group::

    pip install intelliaide[export]
"""


def __getattr__(name):
    """Lazy-import so that ``import intelliaide`` works without export deps."""
    _causal = {"render_causal_dag_png"}
    _doc = {
        "append_rca_stage_bundle_entries",
        "build_rca_stage_doc_html",
        "build_rca_stage_docx",
        "split_after_heading",
    }
    _utils = {"create_zip_from_buffers", "create_zip_from_files"}

    if name in _causal:
        from intelliaide.export.causal_dag import render_causal_dag_png

        return render_causal_dag_png
    if name in _doc:
        from intelliaide.export import doc_export

        return getattr(doc_export, name)
    if name in _utils:
        from intelliaide.export import utils

        return getattr(utils, name)
    raise AttributeError(f"module 'intelliaide.export' has no attribute {name!r}")


__all__ = [
    "render_causal_dag_png",
    "append_rca_stage_bundle_entries",
    "build_rca_stage_doc_html",
    "build_rca_stage_docx",
    "split_after_heading",
    "create_zip_from_buffers",
    "create_zip_from_files",
]
