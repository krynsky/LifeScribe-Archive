"""Two-layer deterministic classification engine (import-time + saved rules)."""

from lifescribe.classify.rules import (
    CANONICAL_DOMAINS,
    CONTENT_TYPES,
    SOURCE_PLATFORMS,
    apply_all_rules,
    apply_rule,
    classify_at_import,
    evaluate_rule_conditions,
    preview_folder,
    preview_rule,
)

__all__ = [
    "CANONICAL_DOMAINS",
    "CONTENT_TYPES",
    "SOURCE_PLATFORMS",
    "apply_all_rules",
    "apply_rule",
    "classify_at_import",
    "evaluate_rule_conditions",
    "preview_folder",
    "preview_rule",
]
