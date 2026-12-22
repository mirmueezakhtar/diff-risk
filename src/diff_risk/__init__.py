"""Score a git diff for review risk."""
from .parser import FileDiff, parse_diff
from .score import Reason, Report, assess, to_markdown

__version__ = "1.0.0"
__all__ = ["FileDiff", "Reason", "Report", "assess", "parse_diff", "score_diff", "to_markdown"]


def score_diff(text: str) -> Report:
    return assess(parse_diff(text))
