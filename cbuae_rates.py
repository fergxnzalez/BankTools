"""Official exchange rates for the 'By account (EUR)' sheet. Everything is INCLUDED in BankTools
(nothing is downloaded). Each currency is converted with the rate of the date of the movement:

  USD -> EUR   European Central Bank (ECB) euro reference rates, US dollar/Euro
               (https://www.ecb.europa.eu/stats/eurofxref/). USD per 1 EUR. EUR = USD / rate.
               Source file: assets/ecb/ECB_USD_EUR_reference_rates.xml  -> assets/ecb_usd_rates.json
  AED -> EUR   Central Bank of the UAE (CBUAE) Foreign Exchange chart, EUR (AED per 1 EUR).
               EUR = AED / rate.  (https://centralbank.ae/en/forex-eibor/exchange-rates/)
               Source file: assets/cbuae/FX_Rates_EUR_....xls  -> assets/cbuae_rates_base.json
  EUR          not converted.
If there is no publication that day (weekend / holiday), the latest earlier publication is used.
Other currencies or later dates: the official file is added to assets in a new BankTools version.
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE_FILE = HERE / "assets" / "cbuae_rates_base.json"     # CBUAE: {"rates": {date: {"EUR": "4.07"}}}
ECB_USD_FILE = HERE / "assets" / "ecb_usd_rates.json"      # ECB:   {"rates": {date: "1.1081"}}
MAX_DAYS_BACK = 10          # weekend / holidays: look back up to this many days for a publication
SOURCES = {"USD": "ECB", "AED": "CBUAE"}


class RatesError(Exception):
    pass


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data.get("rates", data)


def load() -> dict:
    """{'CBUAE': {date: {'EUR': '4.07'}}, 'ECB': {date: '1.1081'}} - the rates included in BankTools."""
    return {"CBUAE": _read(BASE_FILE), "ECB": _read(ECB_USD_FILE)}


def currencies(rates: dict | None = None) -> list[str]:
    rates = load() if rates is None else rates
    return sorted({"EUR"} | ({"AED"} if rates.get("CBUAE") else set()) | ({"USD"} if rates.get("ECB") else set()))


def _span(series: dict) -> str:
    days = sorted(d for d, v in series.items() if v)
    if not days:
        return "none"
    return " to ".join(dt.date.fromisoformat(d).strftime("%d/%m/%Y") for d in (days[0], days[-1]))


def coverage(rates: dict | None = None) -> str:
    rates = load() if rates is None else rates
    return (f"Rates included for the EUR sheet: USD with the ECB reference rate ({_span(rates.get('ECB', {}))}); "
            f"AED with the CBUAE rate ({_span(rates.get('CBUAE', {}))}). EUR is not converted.")


def _lookup(series: dict, day: dt.date, name: str):
    """(value, publication date) for 'day' or the latest earlier publication."""
    for back in range(MAX_DAYS_BACK + 1):
        d = day - dt.timedelta(days=back)
        value = series.get(d.isoformat())
        if value:
            return value, d
    days = sorted(d for d, v in series.items() if v)
    span = f" (included: {days[0]} to {days[-1]})" if days else ""
    raise RatesError(f"No {name} rate for {day.isoformat()}{span}. A BankTools version with newer "
                     f"{name} rates is needed for that date.")


def eur_factor(rates: dict, currency: str, day: dt.date):
    """(factor to convert 1 unit of 'currency' to EUR on 'day', publication date used, source)."""
    if currency == "EUR":
        return Decimal(1), None, ""
    if currency == "USD":
        value, used = _lookup(rates.get("ECB", {}), day, "ECB USD")
        return 1 / Decimal(value), used, "ECB"
    if currency == "AED":
        table, used = _lookup(rates.get("CBUAE", {}), day, "CBUAE")
        if "EUR" not in table:
            raise RatesError(f"The CBUAE publication of {used} has no EUR rate.")
        return 1 / Decimal(table["EUR"]), used, "CBUAE"
    raise RatesError(f"BankTools has no official rates for {currency} (included: "
                     f"{', '.join(currencies(rates))}). The official file for {currency} has to be added "
                     "in a new BankTools version.")
