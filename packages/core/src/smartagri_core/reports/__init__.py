"""Reports and exports for papers: PDF, Excel, LaTeX, publication figures and reproducibility bundles."""

from smartagri_core.reports import extract_ml  # noqa: F401  (registers the ML and processing extractors)
from smartagri_core.reports.bundle import FORMATS, export, figure_svg
from smartagri_core.reports.extract import EXTRACTORS, KIND_TITLES, build_report, supported

__all__ = ["EXTRACTORS", "FORMATS", "KIND_TITLES", "build_report", "export", "figure_svg", "supported"]
