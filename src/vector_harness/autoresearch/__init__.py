"""Pure configuration, prompt and report handling for AutoResearch."""

from .domain.models import options
from .domain.prompts import build_prompt
from .domain.reports import metric_direction, parse_report, project
from .domain.validation import normalize_config

__all__ = [
    "build_prompt",
    "metric_direction",
    "normalize_config",
    "options",
    "parse_report",
    "project",
]
