"""Unit tests for TASK-GOOGLE-00 Settings defaults, URL normalization, and provider validation."""

from __future__ import annotations

import pytest

from email_monitor.config import Settings


def test_settings_defaults_select_google_native_provider() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_provider == "google"
    assert settings.google_base_url == "https://generativelanguage.googleapis.com"
    assert settings.resolved_google_models_url == (
        "https://generativelanguage.googleapis.com/v1beta/models"
    )
    assert settings.google_model == "gemini-2.5-flash"
    assert settings.action_mode == "draft"


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        ("https://generativelanguage.googleapis.com/v1beta/openai/", "https://generativelanguage.googleapis.com"),
        ("https://generativelanguage.googleapis.com/v1beta/openai", "https://generativelanguage.googleapis.com"),
        ("https://generativelanguage.googleapis.com/v1beta/", "https://generativelanguage.googleapis.com"),
        ("https://generativelanguage.googleapis.com/V1BETA/OpenAI/", "https://generativelanguage.googleapis.com"),
        ("https://generativelanguage.googleapis.com/", "https://generativelanguage.googleapis.com"),
        (None, ""),
    ],
)
def test_google_base_url_normalizes_openai_and_version_suffixes(
    raw_url: str | None,
    expected: str,
) -> None:
    settings = Settings(_env_file=None, google_base_url=raw_url)  # type: ignore[arg-type]
    assert settings.google_base_url == expected


def test_validate_llm_credentials_for_google_provider() -> None:
    missing_key = Settings(_env_file=None, llm_provider="google", google_api_key="")
    with pytest.raises(ValueError, match="GOOGLE_API_KEY"):
        missing_key.validate_llm_credentials()

    placeholder_key = Settings(
        _env_file=None,
        llm_provider="google",
        google_api_key="your-google-api-key",
    )
    with pytest.raises(ValueError, match="GOOGLE_API_KEY"):
        placeholder_key.validate_llm_credentials()

    empty_base = Settings(
        _env_file=None,
        llm_provider="google",
        google_api_key="real-google-key",
        google_base_url="",
    )
    with pytest.raises(ValueError, match="GOOGLE_BASE_URL"):
        empty_base.validate_llm_credentials()

    empty_model = Settings(
        _env_file=None,
        llm_provider="google",
        google_api_key="real-google-key",
        google_model="  ",
    )
    with pytest.raises(ValueError, match="GOOGLE_MODEL"):
        empty_model.validate_llm_credentials()

    valid = Settings(
        _env_file=None,
        llm_provider="google",
        google_api_key="real-google-key",
        google_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        google_model="gemini-4-hydrogen",
    )
    valid.validate_llm_credentials()
    assert valid.google_base_url == "https://generativelanguage.googleapis.com"
    assert valid.resolved_google_models_url == (
        "https://generativelanguage.googleapis.com/v1beta/models"
    )


def test_validate_llm_credentials_for_openai_compat_provider() -> None:
    placeholder_opencode = Settings(
        _env_file=None,
        llm_provider="openai_compat",
        opencode_api_key="changeme",
    )
    with pytest.raises(ValueError, match="OPENCODE_API_KEY"):
        placeholder_opencode.validate_llm_credentials()

    valid_opencode = Settings(
        _env_file=None,
        llm_provider="openai_compat",
        opencode_api_key="oc-real-key",
        google_api_key="",
    )
    valid_opencode.validate_llm_credentials()
