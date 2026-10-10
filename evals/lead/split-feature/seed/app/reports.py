"""Monthly sales report for the admin console."""
from dataclasses import dataclass
from datetime import date


@dataclass
class Sale:
    day: date
    product: str
    cents: int


def monthly_report(sales: list[Sale], year: int, month: int) -> str:
    """Plain-text report: one line per product with its total, sorted by product name."""
    totals: dict[str, int] = {}
    for sale in sales:
        if sale.day.year == year and sale.day.month == month:
            totals[sale.product] = totals.get(sale.product, 0) + sale.cents
    lines = [f"Sales {year}-{month:02d}"]
    lines += [f"{name}: {cents / 100:.2f}" for name, cents in sorted(totals.items())]
    return "\n".join(lines)
