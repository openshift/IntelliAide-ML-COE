"""COE chronology pipeline package.

Layout ([PYTHON-PKG] PyPA domain package):
- ``ingress/`` — must-gather input resolution (pre-pipeline)
- ``step1_parse`` … ``step9_export`` — pipeline stages
- ``pipeline.py`` — orchestrator (steps 1–8)
"""

from intelliaide.coe.ingress import resolve_coe_input
from intelliaide.coe.pipeline import run_coe_pipeline

__all__ = ["resolve_coe_input", "run_coe_pipeline"]
