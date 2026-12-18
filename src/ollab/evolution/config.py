"""Phase 3 config. ``validation_timeout_s`` is required (docs/evolution.md, Validation timeout)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ollab.kgen.generate import PromptVersion


class EvolutionConfig(BaseModel):
    """Settings of a Phase 3 run. Relative paths are read against the working directory.

    The model, prompt version, temperature, token cap, context size, and
    individual count are those of the starting state in ``results/kgen_main``.
    The starting-state reader refuses a document that disagrees with them.
    ``validation_timeout_s`` has no default: a config without it is rejected.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    ontologies: tuple[Path, ...] = Field(min_length=1)
    start: Path = Path("results/kgen_main")
    output: Path = Path("results/kgen_evolution")
    model: str = Field(min_length=1)
    prompt_version: PromptVersion
    temperature: float
    max_tokens: int = Field(gt=0)
    num_ctx: int = Field(gt=0)
    n_individuals: int = Field(gt=0)
    validation_timeout_s: float = Field(gt=0)
    concurrent_activity: str | None = None


def load_config(path: Path) -> EvolutionConfig:
    """Read a YAML config."""
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"config must be a mapping: {path}")
    return EvolutionConfig.model_validate(payload)


def sha256_file(path: Path) -> str:
    """Hex SHA-256 of a file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve(path: Path, cwd: Path | None = None) -> Path:
    """Make ``path`` absolute against ``cwd`` (default: the working directory)."""
    if path.is_absolute():
        return path
    return (cwd or Path.cwd()) / path
