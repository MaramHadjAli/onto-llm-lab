"""EvolutionConfig refuses a config without a validation timeout."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from ollab.evolution.config import EvolutionConfig, load_config
from tests.support import ROOT

PAYLOAD = {
    "ontologies": ["data/ontologies/pizza.owl"],
    "model": "qwen2.5:7b",
    "prompt_version": "v3",
    "temperature": 0,
    "max_tokens": 1500,
    "num_ctx": 16384,
    "n_individuals": 5,
    "validation_timeout_s": 600,
}


def test_valid_config_loads() -> None:
    config = EvolutionConfig.model_validate(PAYLOAD)
    assert config.validation_timeout_s == 600
    assert config.concurrent_activity is None


def test_config_without_validation_timeout_is_rejected() -> None:
    payload = {key: value for key, value in PAYLOAD.items() if key != "validation_timeout_s"}
    with pytest.raises(ValidationError, match="validation_timeout_s"):
        EvolutionConfig.model_validate(payload)


@pytest.mark.parametrize("value", [0, -1, None])
def test_validation_timeout_must_be_positive(value: object) -> None:
    with pytest.raises(ValidationError):
        EvolutionConfig.model_validate({**PAYLOAD, "validation_timeout_s": value})


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EvolutionConfig.model_validate({**PAYLOAD, "validation_timeout": 600})


def test_yaml_without_the_field_is_rejected(tmp_path: Path) -> None:
    payload = {key: value for key, value in PAYLOAD.items() if key != "validation_timeout_s"}
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(path)


def test_repository_config_matches_the_protocol() -> None:
    config = load_config(ROOT / "configs" / "evolution.yaml")
    assert config.validation_timeout_s == 600
    assert (config.prompt_version, config.temperature, config.max_tokens) == ("v3", 0, 1500)
    assert (config.num_ctx, config.n_individuals, config.model) == (16384, 5, "qwen2.5:7b")
