"""
Woden Raven Network — Persona Manager

CRUD for Raven persona files and report storage.
Personas live in data/ravens/{name}.md.
Reports live in data/ravens/{name}_report.json.
"""

import json
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

RAVENS_DIR = Path(__file__).parent.parent.parent / "data" / "ravens"


# ---------------------------------------------------------------------------
# Persona CRUD
# ---------------------------------------------------------------------------

def load_persona(name: str) -> str:
    """
    Load a Raven persona from {name}.md.

    Returns:
        Persona content string. Empty string if file not found.
    """
    path = RAVENS_DIR / f"{name}.md"
    if not path.exists():
        logger.warning(f"Raven persona not found: {name}")
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError as e:
        logger.error(f"Failed to read persona {name}: {e}")
        return ""


def save_persona(name: str, content: str) -> None:
    """Save a Raven persona to {name}.md."""
    RAVENS_DIR.mkdir(parents=True, exist_ok=True)
    path = RAVENS_DIR / f"{name}.md"
    try:
        path.write_text(content, encoding="utf-8")
        logger.info(f"Saved persona: {name}")
    except OSError as e:
        logger.error(f"Failed to save persona {name}: {e}")


# ---------------------------------------------------------------------------
# Report storage
# ---------------------------------------------------------------------------

def load_report(name: str) -> dict[str, Any]:
    """
    Load the most recent report for a Raven.

    Returns:
        Report dict. Empty dict if no report exists.
    """
    path = RAVENS_DIR / f"{name}_report.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.warning(f"Failed to read report for {name}: {e}")
        return {}


def save_report(name: str, report: dict[str, Any]) -> None:
    """Save a Raven report to {name}_report.json."""
    RAVENS_DIR.mkdir(parents=True, exist_ok=True)
    path = RAVENS_DIR / f"{name}_report.json"
    try:
        path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    except OSError as e:
        logger.error(f"Failed to save report for {name}: {e}")


# ---------------------------------------------------------------------------
# List all Ravens
# ---------------------------------------------------------------------------

def get_all_ravens() -> list[dict[str, Any]]:
    """
    Scan RAVENS_DIR for persona files (excludes files starting with _).

    Returns:
        List of dicts with name, score, has_report, mandate.
    """
    RAVENS_DIR.mkdir(parents=True, exist_ok=True)
    ravens = []

    for md_file in sorted(RAVENS_DIR.glob("*.md")):
        name = md_file.stem
        if name.startswith("_"):
            continue  # Skip internal files like _aggregated.md

        try:
            content = md_file.read_text(encoding="utf-8")
            score = _extract_score(content)
            mandate = _extract_mandate(content)
            has_report = (RAVENS_DIR / f"{name}_report.json").exists()

            ravens.append({
                "name": name,
                "score": score,
                "mandate": mandate,
                "has_report": has_report,
            })
        except OSError:
            continue

    return ravens


# ---------------------------------------------------------------------------
# Score tracking
# ---------------------------------------------------------------------------

def update_score(name: str, delta: float, note: str = "") -> float:
    """
    Update a Raven's score by delta. Clamps to 0.0-10.0.

    Edits the Score line in the persona .md file in place.

    Returns:
        New score value.
    """
    persona = load_persona(name)
    if not persona:
        return 5.0

    current = _extract_score(persona)
    new_score = max(0.0, min(10.0, current + delta))

    # Replace score line
    new_persona, replaced = re.subn(
        r'^## Score\s*\n(\d+(?:\.\d+)?)',
        f'## Score\n{new_score:.1f}',
        persona,
        flags=re.MULTILINE,
    )

    if not replaced:
        # Append score section if missing
        new_persona = persona.rstrip() + f"\n\n## Score\n{new_score:.1f}\n"

    if note:
        # Append note after score
        new_persona = re.sub(
            r'^(## Score\s*\n\d+(?:\.\d+)?)',
            f'\\1  # {note}',
            new_persona,
            flags=re.MULTILINE,
        )

    save_persona(name, new_persona)
    logger.info(f"Raven {name} score: {current:.1f} → {new_score:.1f}" + (f" ({note})" if note else ""))
    return new_score


# ---------------------------------------------------------------------------
# Config access
# ---------------------------------------------------------------------------

def load_config() -> dict[str, Any]:
    """Load ravens/config.json."""
    config_path = RAVENS_DIR / "config.json"
    if not config_path.exists():
        return {
            "convergence_threshold": 3,
            "silence_until": None,
            "active_ravens": [],
        }
    try:
        return json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def get_active_ravens() -> list[str]:
    """Return list of active Raven names from config."""
    cfg = load_config()
    active = cfg.get("active_ravens", [])
    if not active:
        # Fallback: all persona files
        return [r["name"] for r in get_all_ravens()]
    return active


def get_raven_metadata() -> dict[str, dict[str, Any]]:
    """Return raven_metadata from config. Keys are raven names."""
    cfg = load_config()
    return cfg.get("raven_metadata", {})


def save_config(cfg: dict[str, Any]) -> None:
    """Write ravens/config.json to disk."""
    config_path = RAVENS_DIR / "config.json"
    RAVENS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        config_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except OSError as e:
        logger.error(f"Failed to save config.json: {e}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_score(content: str) -> float:
    """Extract the numeric score from persona content."""
    match = re.search(r'^## Score\s*\n(\d+(?:\.\d+)?)', content, re.MULTILINE)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass
    return 5.0


def _extract_mandate(content: str) -> str:
    """Extract the mandate line from persona content."""
    match = re.search(r'\*\*(.+?)\.\*\*', content)
    if match:
        return match.group(1)
    # Fallback: second non-empty line after ## Mandate
    mandate_section = re.search(r'## Mandate\s*\n(.+)', content, re.MULTILINE)
    if mandate_section:
        return mandate_section.group(1).strip()
    return ""
