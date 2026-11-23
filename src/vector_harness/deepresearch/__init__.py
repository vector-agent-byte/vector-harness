"""Pure configuration, prompt generation, and research log projection."""

from .domain.models import normalize_config
from .domain.projection import project
from .domain.prompts import build_prompt

__all__ = ["normalize_config", "build_prompt", "project"]
