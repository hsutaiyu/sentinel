"""Load and validate YAML rule files from a directory."""

from __future__ import annotations

import logging
from pathlib import Path

import yaml

from .models import Rule

log = logging.getLogger(__name__)


def load_rules(rules_dir: str | Path) -> list[Rule]:
    """Parse every ``*.yaml`` / ``*.yml`` file in ``rules_dir`` into ``Rule`` objects.

    Invalid files are logged and skipped rather than aborting the whole load, so
    one bad rule can't take the service down.
    """
    directory = Path(rules_dir)
    if not directory.exists():
        log.warning("rules dir %s does not exist; no rules loaded", directory)
        return []

    rules: list[Rule] = []
    seen: set[str] = set()
    for path in sorted([*directory.glob("*.yaml"), *directory.glob("*.yml")]):
        try:
            data = yaml.safe_load(path.read_text()) or {}
            rule = Rule.model_validate(data)
        except Exception as exc:  # noqa: BLE001 - surface & skip bad files
            log.error("skipping invalid rule %s: %s", path.name, exc)
            continue
        if rule.name in seen:
            log.error("skipping duplicate rule name %r in %s", rule.name, path.name)
            continue
        seen.add(rule.name)
        rules.append(rule)

    log.info("loaded %d rule(s) from %s", len(rules), directory)
    return rules
