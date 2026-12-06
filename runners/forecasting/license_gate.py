"""Commercial license allowlist for forecasting models and weights.

Fail-closed: only models with verified Apache-2.0, MIT, or BSD-3-Clause licenses
are accepted. Non-commercial research weights (such as TimesFM 3.0 or Moirai 2.0)
and unknown/unregistered model identifiers are explicitly refused.
"""

from __future__ import annotations

from typing import Any

ALLOWED_LICENSES = frozenset({"Apache-2.0", "MIT", "BSD-3-Clause"})

MODEL_REGISTRY: dict[str, dict[str, str]] = {
    "classical/seasonal-naive": {
        "license": "BSD-3-Clause",
        "family": "classical",
        "weights_sha256": "deterministic:classical/seasonal-naive/v1",
    },
    "classical/ets-damped": {
        "license": "BSD-3-Clause",
        "family": "classical",
        "weights_sha256": "deterministic:classical/ets-damped/v1",
    },
    "classical/ar-ridge": {
        "license": "BSD-3-Clause",
        "family": "classical",
        "weights_sha256": "deterministic:classical/ar-ridge/v1",
    },
    "classical/ets-damped-recent": {
        "license": "BSD-3-Clause",
        "family": "classical",
        "weights_sha256": "deterministic:classical/ets-damped-recent/v1",
    },
    "classical/ar-ridge-strong": {
        "license": "BSD-3-Clause",
        "family": "classical",
        "weights_sha256": "deterministic:classical/ar-ridge-strong/v1",
    },
    "amazon/chronos-bolt-tiny": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-bolt-mini": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-bolt-small": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-bolt-base": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-2": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-3-tiny": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-3-mini": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-3-small": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-3-base": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "amazon/chronos-3-large": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "ibm-granite/granite-timeseries-ttm-r1": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "ibm-granite/granite-timeseries-ttm-r2": {
        "license": "Apache-2.0",
        "family": "foundation",
    },
    "nixtla/statsforecast-autoets": {
        "license": "Apache-2.0",
        "family": "classical",
    },
    "nixtla/statsforecast-autoarima": {
        "license": "Apache-2.0",
        "family": "classical",
    },
    "nixtla/statsforecast-autotheta": {
        "license": "Apache-2.0",
        "family": "classical",
    },
}

DENIED_PREFIXES: tuple[tuple[str, str], ...] = (
    ("google/timesfm-3", "non-commercial research weights (TimesFM 3.x is excluded from commercial redistribution)"),
    ("salesforce/moirai", "non-commercial / restricted weights (Moirai weights are excluded from commercial allowlist)"),
    ("time-series-foundation-models/lag-llama", "unverified commercial weight provenance"),
)


class LicenseGateError(ValueError):
    """Raised when a model fails the commercial weight license allowlist."""


def check_model(model_id: str) -> dict[str, Any]:
    """Validates `model_id` against the commercial-safe allowlist (fail-closed)."""
    if not isinstance(model_id, str) or not model_id.strip():
        raise LicenseGateError("Model identifier must be a non-empty string")
    cleaned = model_id.strip()
    lower = cleaned.lower()

    for prefix, reason in DENIED_PREFIXES:
        if lower.startswith(prefix):
            raise LicenseGateError(f"Refused forecasting model {cleaned!r}: {reason}")

    entry = MODEL_REGISTRY.get(cleaned)
    if entry is None:
        raise LicenseGateError(
            f"Refused unregistered forecasting model {cleaned!r}: only verified "
            f"Apache-2.0 / MIT / BSD-3-Clause models are permitted"
        )

    lic = entry["license"]
    if lic not in ALLOWED_LICENSES:
        raise LicenseGateError(f"Refused forecasting model {cleaned!r}: license {lic!r} is not allowed")

    return {
        "allowed": True,
        "model": cleaned,
        "license": lic,
        "family": entry["family"],
        "weights_sha256": entry.get("weights_sha256"),
    }
