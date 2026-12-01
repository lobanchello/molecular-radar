"""Revision 2, section 4. Decimal conversions only, no dosage conversions."""

from decimal import Decimal

CONVERSIONS = {
    "androstenedione": ("ng/dL", "nmol/L", Decimal("0.0349")),
    "17-oh-progesterone": ("ng/dL", "nmol/L", Decimal("0.0303")),
    "testosterone": ("ng/dL", "nmol/L", Decimal("0.0347")),
    "acth": ("pg/mL", "pmol/L", Decimal("0.220")),
    "cortisol": ("ug/dL", "nmol/L", Decimal("27.59")),
}


def convert(marker, value, unit, target):
    if isinstance(value, float):
        raise ValueError("Use Decimal or an exact decimal string")
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError("Non-finite measurement")
    source, dest, factor = CONVERSIONS[marker.casefold()]
    unit = unit.replace("µ", "u").replace("μ", "u")
    target = target.replace("µ", "u").replace("μ", "u")
    if unit == source and target == dest:
        return number * factor
    if unit == dest and target == source:
        return number / factor
    if unit == target and unit in {source, dest}:
        return number
    raise ValueError("Unsupported biomarker/unit pair")
