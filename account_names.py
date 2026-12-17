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


# ------------------------------------------------------------------ Wio (3.0.8)
# Wio statements always give the same 3 current accounts (AED, USD, EUR: "Summary of Accounts" on the
# first page), but the bank keeps opening and closing savings accounts with new numbers ("Summary of
# Savings"). For the accounting program they are always 5 accounts:
#     AED Current, USD Current, EUR Current, AED Savings, USD Savings
# Every savings account of one currency is joined into "<currency> Savings" (statements._join_wio).

_NUMBER = re.compile(r"(?<![\d.,])\d{6,}(?!\d|[.,]\d)")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[0-9A-Z]{4}){3,7}(?:\s?[0-9A-Z]{1,4})?\b")
_CURRENCY = re.compile(r"\b(" + "|".join(sorted(CURRENCIES)) + r")\b")


def is_wio(bank_name: str) -> bool:
    return re.match(r"\s*WIO\b", str(bank_name), re.I) is not None


def _numbers(text: str) -> list[str]:
    """Account numbers in a text: plain numbers of 6+ digits and the digits of IBANs."""
    text = str(text or "").upper()
    found = ["".join(re.findall(r"\d", m.group(0)))[2:] for m in _IBAN.finditer(text)]  # without check digits
    found += _NUMBER.findall(_IBAN.sub(" ", text))
    return [n for n in found if len(n) >= 6]


def wio_summary(lines) -> dict[str, tuple[str, str | None]]:
    """{account number: ("Current" | "Savings", currency or None)} from the "Summary of Accounts" and
    "Summary of Savings" sections of a Wio statement. A number listed in both is a savings account."""
    found: dict[str, tuple[str, str | None]] = {}
    kind, currency, read = None, None, 0
    for line in lines:
        upper = " ".join(str(line).upper().split())
        if upper.startswith("====="):                        # new page: the sections end there
            kind = None
            continue
        if re.search(r"SUMMARY OF (?:YOUR )?SAVING", upper):
            kind, currency, read = "Savings", None, 0
        elif re.search(r"SUMMARY OF (?:YOUR )?ACCOUNT", upper):
            kind, currency, read = "Current", None, 0
        elif re.search(r"\bSUMMARY OF\b", upper):            # another summary: not an account list
            kind = None
        if kind is None:
            continue
        read += 1
        if read > 60:                                         # never the whole statement
            kind = None
            continue
        on_line = _CURRENCY.findall(upper)
        if on_line:
            currency = on_line[0]
        for number in _numbers(upper):
            if kind == "Savings" or found.get(number, ("",))[0] != "Savings":
                found[number] = (kind, on_line[0] if on_line else currency)
    for key, value in _wio_sections(lines).items():          # each account's own header is the surest
        found[key] = value
    return found


def _below(lines, i, col, pattern, width=60):
    """First match of pattern in the 3 lines under lines[i], from column col (the label's column)."""
    for line in lines[i + 1:i + 4]:
        line = str(line)
        if line.startswith("====="):
            return None
        m = re.search(pattern, line[max(col - 2, 0):max(col - 2, 0) + width].upper())
        if m:
            return m
    return None


def _wio_sections(lines) -> dict[str, tuple[str, str]]:
    """Each account of a Wio PDF starts with a header (right column):
        ACCOUNT HOLDER NAME  CURRENCY  ...    -> AED
        ACCOUNT TYPE                          -> CURRENT ACCOUNT / ... SAVINGS / FIXED DEPOSIT ...
        ACCOUNT NAME                          -> USD account / XXX AED SAVINGS ACCOUNT ...
        ACCOUNT NUMBER                        -> 1234567890
    Returns {account number: (kind, currency)} and {"NAME:<account name>": (kind, currency)} (names
    only when they are not used by two different kinds of account)."""
    lines = [str(l) for l in lines]
    found: dict[str, tuple[str, str]] = {}
    names: dict[str, set] = {}
    section: dict = {}

    def close():
        kind, cur = section.get("kind"), section.get("currency")
        if kind and cur:
            for number in section.get("numbers", ()):
                found[number] = (kind, cur)
            if section.get("name"):
                names.setdefault(section["name"], set()).add((kind, cur))
        section.clear()

    for i, line in enumerate(lines):
        upper = line.upper()
        if line.startswith("=====") or "OPENING BALANCE" in upper:
            close()
            continue
        m = re.search(r"NAME\s+CURRENCY", upper)
        if m:
            close()
            start = upper.rfind("ACCOUNT", 0, m.start())
            c = _below(lines, i, start if start >= 0 else m.start(), _CURRENCY.pattern)
            if c:
                section["currency"] = c.group(1)
            continue
        col = upper.find("ACCOUNT TYPE")
        if col >= 0:
            t = _below(lines, i, col, r"SAVING|DEPOSIT|CURRENT", 40)
            if t:
                section["kind"] = "Current" if t.group(0) == "CURRENT" else "Savings"
            continue
        col = upper.find("ACCOUNT NUMBER")
        if col >= 0 and "INTEREST" not in upper:              # not the summary table's header
            n = _below(lines, i, col, r"[A-Z]{2}\d{2}(?:\s?[0-9A-Z]{4}){3,}|\d{6,}", 40)
            if n:
                section["numbers"] = _numbers(n.group(0))
            continue
        col = upper.find("ACCOUNT NAME")
        if col >= 0 and "INTEREST" not in upper:
            for below in lines[i + 1:i + 4]:
                value = " ".join(below[max(col - 2, 0):].split())
                if value and re.search(r"[A-Za-z]", value):     # skips the Arabic label line
                    section["name"] = value.upper()
                    break
    close()
    for name, kinds in names.items():
        if len(kinds) == 1:
            found["NAME:" + name] = next(iter(kinds))
    return found


def _same_number(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 8 and (a.endswith(b) or b.endswith(a)))


def wio_account(account: str, currency: str = "", summary: dict | None = None) -> str | None:
    """The name of a Wio account ("AED Current", "USD Savings"...) or None if it cannot be told.
    account / currency: what the reader returned (number, IBAN, name; currency or account type)."""
    text = f"{account or ''} {currency or ''}".upper()
    kind = cur = None
    named = (summary or {}).get("NAME:" + " ".join(str(account or "").upper().split()))
    if named:                                   # the reader used the account's name ("USD account")
        kind, cur = named
    for number in [] if kind else _numbers(account):
        for listed, (k, c) in (summary or {}).items():
            if not listed.startswith("NAME:") and _same_number(number, listed):
                kind, cur = k, c
                break
        if kind:
            break
    if kind is None:
        if re.search(r"SAVING|\bSPACES?\b|DEPOSIT", text):
            kind = "Savings"
        elif re.search(r"CURRENT", text) or not _numbers(text):
            kind = "Current"               # also an account named only by its currency ("AED")
    codes = _CURRENCY.findall(text)
    cur = cur or (codes[-1] if codes else None)
    if kind is None or cur is None:
        return None
    return f"{cur} {kind}"
