"""Validate and normalise admin setting edits before persisting them."""

from __future__ import annotations

import math
from typing import Any

from service.admin.catalog import SettingSpec


class SettingsValidationError(ValueError):
    """The submitted value cannot be accepted for this setting."""


def coerce_value(spec: SettingSpec, value: Any) -> str:
    """Return the string to store in overrides, or raise `SettingsValidationError`."""
    if spec.secret or spec.type == "secret":
        if not isinstance(value, str):
            raise SettingsValidationError(f"{spec.key} harus berupa teks.")
        return value.strip()

    if spec.type == "bool":
        if isinstance(value, bool):
            return "1" if value else "0"
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "on"}:
                return "1"
            if lowered in {"0", "false", "no", "off"}:
                return "0"
        raise SettingsValidationError(f"{spec.key} harus berupa true atau false.")

    if spec.type in {"int", "float"}:
        if isinstance(value, bool):
            raise SettingsValidationError(f"{spec.key} harus berupa angka.")
        try:
            if spec.type == "int":
                if isinstance(value, float) and not math.isfinite(value):
                    raise SettingsValidationError(
                        f"{spec.key} tidak boleh NaN atau tak hingga."
                    )
                number = int(value)
                # int("10.5") raises, but int(10.5) silently truncates; reject
                # fractional numbers instead of storing a different value.
                if isinstance(value, (int, float)) and number != value:
                    raise SettingsValidationError(f"{spec.key} harus berupa bilangan bulat.")
            else:
                number = float(value)
        except (TypeError, ValueError):
            raise SettingsValidationError(f"{spec.key} harus berupa angka.") from None
        if isinstance(number, float) and not math.isfinite(number):
            raise SettingsValidationError(f"{spec.key} tidak boleh NaN atau tak hingga.")
        if spec.min is not None and number < spec.min:
            raise SettingsValidationError(f"{spec.key} harus >= {spec.min}.")
        if spec.max is not None and number > spec.max:
            raise SettingsValidationError(f"{spec.key} harus <= {spec.max}.")
        return str(number)

    if spec.type == "choice":
        text = str(value).strip()
        if text not in spec.choices:
            raise SettingsValidationError(
                f"{spec.key} harus salah satu dari: {', '.join(spec.choices)}."
            )
        return text

    if spec.type == "csv":
        if isinstance(value, (list, tuple)):
            items = [str(part).strip() for part in value if str(part).strip()]
        elif isinstance(value, str):
            items = [part.strip() for part in value.split(",") if part.strip()]
        else:
            raise SettingsValidationError(f"{spec.key} harus berupa daftar atau teks.")
        return ", ".join(items)

    if not isinstance(value, str):
        raise SettingsValidationError(f"{spec.key} harus berupa teks.")
    return value.strip()
