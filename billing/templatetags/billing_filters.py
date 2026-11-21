from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django import template

register = template.Library()


@register.filter(name='rupiah')
def format_rupiah_number(value):
    """
    Memformat angka nominal dengan tanda titik setiap 3 digit (pemisah ribuan).
    Contoh: 1000000 -> '1.000.000', 250000.00 -> '250.000'.
    """
    if value is None or value == '':
        return '0'
    try:
        dec = Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        return f"{dec:,}".replace(",", ".")
    except (InvalidOperation, ValueError, TypeError):
        return str(value)


@register.filter(name='rp')
def format_rp(value):
    """
    Memformat angka nominal lengkap dengan prefix 'Rp '.
    Contoh: 1000000 -> 'Rp 1.000.000'.
    """
    formatted = format_rupiah_number(value)
    if formatted.startswith('-'):
        return f"- Rp {formatted[1:]}"
    return f"Rp {formatted}"
