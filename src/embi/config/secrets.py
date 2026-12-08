"""OS keyring secret storage helpers for Embi AI."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

KEYRING_SERVICE = "embi-ai"


class SecretStorageError(RuntimeError):
    """Raised when writing or deleting a secret in the OS keyring fails."""


def _account_name(provider_name: str) -> str:
    cleaned = provider_name.strip().lower()
    if not cleaned:
        raise SecretStorageError("Select an AI provider before storing an API key.")
    return f"ai_api_key:{cleaned}"


def get_api_key(provider_name: str) -> str | None:
    """Return the stored API key for *provider_name* from the OS keyring, if any."""
    cleaned_provider = provider_name.strip().lower()
    if not cleaned_provider:
        return None
    try:
        secret = keyring.get_password(KEYRING_SERVICE, _account_name(cleaned_provider))
    except KeyringError:
        return None
    if not secret:
        return None
    stripped = secret.strip()
    return stripped or None


def set_api_key(provider_name: str, api_key: str) -> None:
    """Store *api_key* for *provider_name* in the OS keyring."""
    cleaned_key = api_key.strip()
    if not cleaned_key:
        delete_api_key(provider_name)
        return
    account = _account_name(provider_name)
    try:
        keyring.set_password(KEYRING_SERVICE, account, cleaned_key)
    except KeyringError as exc:
        raise SecretStorageError(f"Unable to store API key in OS keyring: {exc}") from exc


def delete_api_key(provider_name: str) -> bool:
    """Delete the stored API key for *provider_name* from the OS keyring."""
    cleaned_provider = provider_name.strip().lower()
    if not cleaned_provider:
        return False
    account = _account_name(cleaned_provider)
    try:
        keyring.delete_password(KEYRING_SERVICE, account)
    except PasswordDeleteError:
        return False
    except KeyringError as exc:
        raise SecretStorageError(f"Unable to remove API key from OS keyring: {exc}") from exc
    return True
