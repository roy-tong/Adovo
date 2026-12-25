"""Bundled Adovo Skill discovery and explicit installation (never writes host config implicitly)."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List


def bundled_skill_dir() -> Path:
    pkg_dir = Path(__file__).resolve().parent / "_skills"
    if (pkg_dir / "SKILL.md").is_file():
        return pkg_dir
    repo_skill = Path(__file__).resolve().parent.parent / "skills" / "adovo"
    if (repo_skill / "SKILL.md").is_file():
        return repo_skill
    raise FileNotFoundError("bundled Adovo SKILL.md not found in package or source checkout")


def skill_status() -> Dict[str, Any]:
    root = bundled_skill_dir()
    skill_md = root / "SKILL.md"
    references = sorted(str(p.relative_to(root)) for p in root.rglob("*.md") if p.name != "SKILL.md")
    missing_refs: List[str] = []
    text = skill_md.read_text(encoding="utf-8")
    import re

    for target in re.findall(r"\]\(([^)#\s]+)\)", text):
        if "://" in target or target.startswith("mailto:"):
            continue
        if not (root / target).resolve().is_file():
            missing_refs.append(target)
    return {
        "skill_md": str(skill_md),
        "skill_dir": str(root),
        "references": references,
        "missing_references": missing_refs,
        "playbooks_reference": str((root / "references" / "multichannel-paid-media-playbooks.md").resolve()),
    }


def install_skill(target_dir: str) -> Dict[str, Any]:
    """Explicitly copy bundled Skill into a user-chosen directory (does not touch host config)."""
    src = bundled_skill_dir()
    dest = Path(target_dir).expanduser().resolve()
    if dest == src or dest in src.parents or src in dest.parents:
        raise ValueError("target_dir must be separate from the bundled Skill directory")
    dest.mkdir(parents=True, exist_ok=True)
    for item in src.rglob("*"):
        if item.is_file():
            rel = item.relative_to(src)
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, out)
    return {"installed_to": str(dest), "skill_md": str(dest / "SKILL.md"), "host_config_modified": False}
