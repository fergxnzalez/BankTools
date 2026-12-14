"""Same account = same name, whatever reader read the statement.

HSBC Hong Kong account statements (Premier / Advance "Deposits") have three tables: HKD Savings,
HKD Current and Foreign Currency Savings (one account per currency). Different layouts of those PDFs
can be read by different readers (the one that comes with BankTools, or ones created with Claude
with names such as "HSBC Premier" or "HSBC Premier Account"), and each reader may name the accounts
its own way ("Foreign Currency Savings USD", "USD", "123-456789-833 HKD Savings"...). They are still
the same accounts, so in the Library (and the account files) they are always:
    HSBC Premier > HKD Savings, HKD Current, USD, EUR, ...
Credit cards (HSBC ... Credit Card / Visa / Mastercard) are other accounts and are not touched.
Time deposits (the "Time Deposits" section of those PDFs) are never an account: they are not read,
and an account a reader names "Time Deposit ..." is left out (never joined into USD, EUR...).
"""
from __future__ import annotations

import re

_TIME_DEPOSIT = re.compile(r"TIME\s*DEPOSITS?|FIXED\s*DEPOSITS?", re.I)


def is_time_deposit(bank_name: str, name: str) -> bool:
    """True for an HSBC time deposits "account" (the Time Deposits section): it is left out."""
    return bool(name) and _hsbc_deposits(bank_name) and _TIME_DEPOSIT.search(str(name)) is not None

CURRENCIES = {"USD", "EUR", "GBP", "CHF", "JPY", "AUD", "CAD", "NZD", "SGD", "CNY", "RMB", "CNH", "AED",
              "SEK", "NOK", "DKK", "THB", "ZAR", "INR", "MOP", "TWD", "KRW"}


def _hsbc_deposits(bank: str) -> bool:
    b = " ".join(str(bank).upper().split())
    return (b.startswith("HSBC") and re.search(r"HONG\s*KONG|PREMIER|ADVANCE", b) is not None
            and not re.search(r"CARD|VISA|MASTER|CREDIT", b))


def bank(name: str) -> str:
    name = " ".join(str(name).split())
    if _hsbc_deposits(name):
        return "HSBC Advance" if "ADVANCE" in name.upper() else "HSBC Premier"
    return name


def account(bank_name: str, name: str) -> str:
    """The account name to use (bank_name: the original or the one from bank())."""
    if not name or not _hsbc_deposits(bank_name) or is_time_deposit(bank_name, name):
        return name
    words = re.findall(r"[A-Z]+", str(name).upper())
    foreign = [w for w in words if w in CURRENCIES]
    if foreign:
        return foreign[-1]
    text = " ".join(words)
    if "FOREIGN" in text:                  # foreign currency account without its currency: as it is
        return name
    if "SAVING" in text:
        return "HKD Savings"
    if "CURRENT" in text:
        return "HKD Current"
    return name
