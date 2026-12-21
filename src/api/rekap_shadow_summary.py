"""API-side name for the shared Rekap shadow projection.

The reader lives in `src/shared/rekap_shadow_summary.py` so the reporter can
use it without importing the API service.
"""

from src.shared.rekap_shadow_summary import RekapShadowSummary, read_shadow_summary

__all__ = ["RekapShadowSummary", "read_shadow_summary"]
