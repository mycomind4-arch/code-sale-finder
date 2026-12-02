"""CSV export safety helpers."""

_FORMULA_PREFIXES = ("=", "+", "-", "@")
_LEADING_IGNORABLE = " \t\r\n\v\f\u00a0\ufeff"


def safe_csv_cell(value):
    """Prefix spreadsheet-formula-like text so CSV viewers treat it as text.

    Numeric values remain numeric. The apostrophe is added before the original
    text, including any leading whitespace or control characters, so spreadsheet
    applications do not interpret a trimmed formula prefix as a formula.
    """
    if not isinstance(value, str) or not value:
        return value

    candidate = value.lstrip(_LEADING_IGNORABLE)
    if candidate.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value
