"""Library: every converted statement and its CSV, kept in order on this computer.

Folders (real folders, they can also be opened in Finder / Explorer):
    library/<Bank>/<Account>/<YYYY>/<MM>/<YYYY-MM>__<statement>.csv   rows of that month
    library/<Bank>/Statements/<YYYY>/<statement>.pdf                   the PDF (once, even with
                                                                       several accounts / months)
    library/index.json                                                 what is where
A statement that covers several months is split: each month folder gets its rows. Converting the
same PDF again replaces its files (same content = same statement), so nothing is duplicated.

export(): ONE CSV per account for any selection (whole account, a year, some months...), sorted by
date, in the accounting format (Date,Description,Amount, CRLF, UTF-8): one file per account for Sage.
100 % local.
"""
from __future__ import annotations

import copy
import csv
import datetime as dt
import hashlib
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCATION_FILE = HERE / "library_location.txt"
DEFAULT_ROOT = HERE / "library"
NO_ACCOUNT = "Account not identified"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class LibraryError(Exception):
    pass


# ------------------------------------------------------------------ location and index

ENABLED_FILE = HERE / "library_off.txt"     # exists = do not store conversions in the Library


def enabled() -> bool:
    """Always on since 2.0: the Library is where every converted statement is kept."""
    return True


def set_enabled(on: bool) -> None:
    if on:
        ENABLED_FILE.unlink(missing_ok=True)
    else:
        ENABLED_FILE.write_text("Library off", encoding="utf-8")


def root() -> Path:
    try:
        text = LOCATION_FILE.read_text(encoding="utf-8").strip()
        if text:
            return Path(text)
    except OSError:
        pass
    return DEFAULT_ROOT


def set_root(new: Path, move=True) -> str:
    """Uses another folder for the library (e.g. in Documents or a shared drive). With move, the
    current library is moved there."""
    old, new = root(), Path(new)
    if new.resolve() == old.resolve():
        return "That is already the library folder."
    if move and (old / "index.json").exists():
        if (new / "index.json").exists():
            raise LibraryError("That folder already has a BankTools library. Choose an empty folder.")
        new.mkdir(parents=True, exist_ok=True)
        for item in old.iterdir():
            shutil.move(str(item), str(new / item.name))
    LOCATION_FILE.write_text(str(new), encoding="utf-8")
    return f"Library folder: {new}"


# The index is read once and kept in memory (2.2.1): it is read again only when index.json changes
# (other size or modification time, e.g. another computer changed a shared library) or after save().
# Before, every node of the Library window read it again (157 reads for 60 statements; very slow
# with the library on a network or cloud drive).
_cache: dict = {"key": None, "data": None}


def _index_key(path: Path):
    try:
        st = path.stat()
    except OSError:
        return (str(path), None, None)
    return (str(path), st.st_mtime_ns, st.st_size)


def _read_index() -> dict:
    """The index as it is in memory: do NOT change it (use load() to change and save())."""
    path = root() / "index.json"
    key = _index_key(path)
    if _cache["key"] != key or _cache["data"] is None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data.setdefault("entries", [])
        data.setdefault("assigned", {})   # statement (sha1|bank|account read) -> account chosen by the user
        _cache["key"], _cache["data"] = key, data
    return _cache["data"]


def load() -> dict:
    """A copy of the index that can be changed and then saved with save()."""
    return copy.deepcopy(_read_index())


def save(data: dict) -> None:
    root().mkdir(parents=True, exist_ok=True)
    tmp = root() / "index.json.tmp"
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(root() / "index.json")
    _cache["key"], _cache["data"] = None, None


def safe_name(text: str) -> str:
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(text))
    return " ".join(text.split()).strip(". ")[:80] or "Unnamed"


def sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _date(text: str) -> dt.date:
    return dt.datetime.strptime(text, "%d/%m/%Y").date()


def _page(donde) -> int | None:
    m = re.search(r"Page\s+(\d+)", str(donde or ""), re.I)
    return int(m.group(1)) if m else None


def _write_rows(path: Path, rows) -> None:
    from bancos.comun import descripcion_csv
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\r\n")
        w.writerow(["Date", "Description", "Amount"])
        for r in rows:
            w.writerow([r["date"], descripcion_csv(r["description"]), r["amount"]])


def _read_rows(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return [{"date": r[0], "description": r[1], "amount": r[2]} for r in rows[1:] if len(r) >= 3]


# ------------------------------------------------------------------ adding statements

def _names(bank: str, account: str) -> tuple[str, str]:
    """The same bank / account name whatever reader read it (see account_names)."""
    try:
        import account_names
    except ImportError:
        return bank, account
    new_bank = account_names.bank(bank)
    return new_bank, account_names.account(bank, account) if account else account


def tidy_names() -> int:
    """Entries stored with another name of the same account (before 3.0.0: e.g. HSBC accounts read by
    different readers, under "HSBC Premier" and "HSBC Premier Account") are joined under one name.
    Names the user chose (Rename account) are kept. Returns how many entries were changed."""
    current = _read_index()
    try:
        import account_names
        plazo = [e for e in current["entries"]
                 if account_names.is_time_deposit(e["bank"], e.get("read_as", e["account"]))]
    except ImportError:
        plazo = []
    if plazo:                  # HSBC time deposits are never an account (3.0.2): stored ones are removed
        remove(plazo)
        current = _read_index()
    todo = []
    for e in current["entries"]:
        read_as = e.get("read_as", e["account"])
        bank, new_read = _names(e["bank"], read_as)
        if (bank, new_read) != (e["bank"], read_as):
            todo.append(e["id"])
    if not todo:
        return len(plazo)
    data = load()
    base = root()
    ids = set(todo)
    for e in data["entries"]:
        if e["id"] not in ids:
            continue
        read_as = e.get("read_as", e["account"])
        bank, new_read = _names(e["bank"], read_as)
        chosen = data["assigned"].get(f"{e['sha1']}|{e['bank']}|{read_as}")
        account = chosen if chosen and chosen != read_as else (new_read if e["account"] == read_as else e["account"])
        if chosen:
            data["assigned"][f"{e['sha1']}|{bank}|{new_read}"] = chosen
        source = base / e["csv"]
        target = base / safe_name(bank) / safe_name(account) / str(e["year"]) / f"{e['month']:02d}" / source.name
        if source.exists() and source.resolve() != target.resolve():
            target.parent.mkdir(parents=True, exist_ok=True)
            source.replace(target)
        e.update(bank=bank, account=account, read_as=new_read, csv=target.relative_to(base).as_posix(),
                 id=f"{e['sha1'][:12]}-{safe_name(account)}-{e['year']}-{e['month']:02d}")
    # the same statement stored twice (read once by each reader): the newest one is kept
    kept: dict = {}
    for e in data["entries"]:
        kept[e["id"]] = e
    for e in data["entries"]:
        if kept[e["id"]] is not e and e["csv"] != kept[e["id"]]["csv"]:
            (base / e["csv"]).unlink(missing_ok=True)
    data["entries"] = [e for e in data["entries"] if kept[e["id"]] is e]
    save(data)
    _clean_empty(base)
    return len(ids)


def _tidy_quietly() -> None:
    try:
        tidy_names()
    except Exception:          # never stops the Library (e.g. a file open in another program)
        pass


def account_for(digest: str, bank: str, account: str) -> str:
    """The account a statement belongs to: the one the user chose for it, if any."""
    return _read_index()["assigned"].get(f"{digest}|{bank}|{account}", account)


def add_statement(bank: str, account: str, movements, pdf: Path, digest: str | None = None,
                  opening=None, closing=None, replaces=()) -> list[dict]:
    """Stores the statement (PDF once) and its rows split by month. Returns the new entries.
    opening / closing: the balances the statement itself shows (3.0.7), kept for balance_report().
    replaces: names the same statement's account was stored with before (3.0.8: the Wio accounts that
    are now joined), removed as when the statement is converted again."""
    pdf = Path(pdf)
    digest = digest or sha1(pdf)
    bank, account = _names(bank, account)
    read_as = account or NO_ACCOUNT
    _tidy_quietly()
    data = load()
    account = data["assigned"].get(f"{digest}|{bank}|{read_as}", read_as)
    base = root()
    # same statement converted again: its previous files are replaced
    keep, old = [], []
    names = {read_as} | {_names(bank, r)[1] for r in replaces if r}
    for e in data["entries"]:
        (old if e["sha1"] == digest and e["bank"] == bank and e.get("read_as", e["account"]) in names
         else keep).append(e)
    for e in old:
        (base / e["csv"]).unlink(missing_ok=True)
    marks = {(e["year"], e["month"]): {k: e[k] for k in ("tags", "sage") if e.get(k)} for e in old}
    data["entries"] = keep
    movements = [m for m in movements]
    if not movements:
        save(data)
        return []
    dates = [_date(m.fecha) for m in movements]
    stored_pdf = next((e["pdf"] for e in data["entries"] if e["sha1"] == digest), None)
    if stored_pdf is None or not (base / stored_pdf).exists():
        folder = base / safe_name(bank) / "Statements" / str(max(dates).year)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / safe_name(pdf.name)
        if target.exists() and sha1(target) != digest:
            target = folder / f"{target.stem}_{digest[:6]}{target.suffix}"
        if not target.exists():
            shutil.copy2(pdf, target)
        stored_pdf = target.relative_to(base).as_posix()
    by_month: dict = {}
    for m, d in zip(movements, dates):
        by_month.setdefault((d.year, d.month), []).append(m)
    new = []
    stamp = dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    for (y, mo), movs in sorted(by_month.items()):
        folder = base / safe_name(bank) / safe_name(account) / f"{y}" / f"{mo:02d}"
        name = f"{y}-{mo:02d}__{safe_name(pdf.stem)}.csv"
        rows = [{"date": m.fecha, "description": m.descripcion, "amount": f"{m.importe:.2f}"} for m in movs]
        _write_rows(folder / name, rows)
        entry = {"id": f"{digest[:12]}-{safe_name(account)}-{y}-{mo:02d}", "bank": bank, "account": account,
                 "read_as": read_as, "year": y, "month": mo, "csv": (folder / name).relative_to(base).as_posix(),
                 "pdf": stored_pdf, "source": pdf.name, "sha1": digest, "rows": len(rows),
                 "net": f"{sum(m.importe for m in movs):.2f}", "first": min(_date(m.fecha) for m in movs).isoformat(),
                 "last": max(_date(m.fecha) for m in movs).isoformat(), "pages": [_page(m.donde) for m in movs],
                 "added": stamp}
        entry.update(marks.get((y, mo), {}))
        # the whole statement (also when it is split in months): its dates and its own balances
        entry.update(stmt_first=min(dates).isoformat(), stmt_last=max(dates).isoformat())
        if opening is not None:
            entry["stmt_opening"] = f"{Decimal(str(opening)):.2f}"
        if closing is not None:
            entry["stmt_closing"] = f"{Decimal(str(closing)):.2f}"
        data["entries"].append(entry)
        new.append(entry)
    save(data)
    return new


# ------------------------------------------------------------------ browsing

def entries(text: str = "") -> list[dict]:
    """All entries; with text, only those whose bank, account or statement name contains it."""
    text = text.lower().strip()
    out = [dict(e) for e in _read_index()["entries"]]
    if text:
        out = [e for e in out if text in f"{e['bank']} {e['account']} {e['source']} {e['year']}-{e['month']:02d} "
                                          f"{' '.join(e.get('tags', []))}".lower()]
    return out


def month_label(month: int) -> str:
    return f"{month:02d} {MONTHS[month - 1]}"


def tree(group_by: str = "bank", newest_first: bool = True, text: str = "") -> list:
    """Nested [(label, key, children)] for the window. group_by 'bank' = Bank > Account > Year > Month,
    'year' = Year > Month > Bank > Account. Leaves: (label, entry, [])."""
    _tidy_quietly()
    order = (lambda e: (e["year"], e["month"], e["first"])) if not newest_first else \
        (lambda e: (-e["year"], -e["month"], e["first"]))
    items = sorted(entries(text), key=order)
    if group_by == "tag":
        items = [dict(e, tag=tag) for e in items for tag in (e.get("tags") or [NO_TAG])]
        levels = [("tag", str), ("bank", str), ("account", str), ("year", str), ("month", month_label)]
    elif group_by == "bank":
        levels = [("bank", str), ("account", str), ("year", str), ("month", month_label)]
    else:
        levels = [("year", str), ("month", month_label), ("bank", str), ("account", str)]

    def build(group, depth, path):
        if depth == len(levels):
            return [(e["source"], {k: v for k, v in e.items() if k != "tag"}, []) for e in group]
        field, fmt = levels[depth]
        keys = []
        for e in group:
            if e[field] not in keys:
                keys.append(e[field])
        if field in ("bank", "account", "tag"):
            keys.sort(key=lambda k: (k == NO_TAG, str(k).lower()))
        return [(fmt(k), dict(path, **{field: k}), build([e for e in group if e[field] == k], depth + 1,
                                                          dict(path, **{field: k}))) for k in keys]
    return build(items, 0, {})


NO_TAG = "(no tag)"


def _matches(e: dict, filters: dict) -> bool:
    for k, v in filters.items():
        if k == "tag":
            if not (v in e.get("tags", []) or (v == NO_TAG and not e.get("tags"))):
                return False
        elif e.get(k) != v:
            return False
    return True


def select(filters: dict) -> list[dict]:
    """Entries matching {'bank', 'account', 'year', 'month', 'tag'} (missing = any)."""
    return [dict(e) for e in _read_index()["entries"] if _matches(e, filters)]


def leaves(children: list) -> list[dict]:
    """The entries under a node of tree() (its leaves), without reading the index again."""
    out = []
    for _label, key, sub in children:
        out.extend(leaves(sub) if sub else [key])
    return out


def accounts() -> list[tuple[str, str]]:
    return sorted({(e["bank"], e["account"]) for e in _read_index()["entries"]}, key=lambda x: (x[0].lower(), x[1].lower()))


# ------------------------------------------------------------------ export (one file per account)

def combined_rows(chosen: list[dict]) -> tuple[list[dict], int]:
    """Rows of the chosen entries (one account), sorted by date (same date: statement order).
    Also counts rows identical in two different statements (possible overlap)."""
    base = root()
    rows = []
    for e in sorted(chosen, key=lambda e: (e["first"], e["source"])):
        piece = _read_rows(base / e["csv"])
        pages = e.get("pages") or [None] * len(piece)
        for i, r in enumerate(piece):
            rows.append(dict(r, pdf=str(base / e["pdf"]), page=pages[i] if i < len(pages) else None, sha1=e["sha1"]))
    rows.sort(key=lambda r: _date(r["date"]))
    seen, repeated = {}, 0
    for r in rows:
        key = (r["date"], r["description"], r["amount"])
        if key in seen and seen[key] != r["sha1"]:
            repeated += 1
        seen.setdefault(key, r["sha1"])
    return rows, repeated


def export(chosen: list[dict], folder: Path) -> list[dict]:
    """One CSV per account with the chosen entries. Returns [{'file', 'bank', 'account', 'rows',
    'repeated', 'from', 'to'}]."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    groups: dict = {}
    for e in chosen:
        groups.setdefault((e["bank"], e["account"]), []).append(e)
    out = []
    for (bank, account), group in sorted(groups.items()):
        rows, repeated = combined_rows(group)
        if not rows:
            continue
        start, end = _date(rows[0]["date"]), _date(rows[-1]["date"])
        period = f"{start:%Y-%m}" if f"{start:%Y-%m}" == f"{end:%Y-%m}" else f"{start:%Y-%m}_to_{end:%Y-%m}"
        target = folder / f"{safe_name(bank)}_{safe_name(account)}_{period}.csv"
        _write_rows(target, rows)
        _remember_pages(target, rows)
        out.append({"file": target, "bank": bank, "account": account, "rows": len(rows), "repeated": repeated,
                    "from": start, "to": end, "net": sum(Decimal(r["amount"]) for r in rows)})
    return out


def _remember_pages(csv_path: Path, rows) -> None:
    """So the Viewer can open the right PDF and page for every row of an exported file."""
    try:
        import bank_registry
        bank_registry.remember_rows(csv_path.resolve(), [(r["pdf"], r["page"]) for r in rows])
    except Exception:
        pass


# ------------------------------------------------------------------ organizing

def rename_account(bank: str, account: str, new: str, only: list[dict] | None = None) -> int:
    """Renames an account (or moves some of its entries to another account: they are joined).
    Future conversions of the same statements keep the new name."""
    new = " ".join(str(new).split())
    if not new:
        raise LibraryError("Write the account name.")
    data = load()
    base = root()
    ids = {e["id"] for e in only} if only is not None else None
    moved = 0
    for e in data["entries"]:
        if e["bank"] != bank or e["account"] != account or (ids is not None and e["id"] not in ids):
            continue
        source = base / e["csv"]
        target = base / safe_name(bank) / safe_name(new) / str(e["year"]) / f"{e['month']:02d}" / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.exists():
            shutil.move(str(source), str(target))
        e["csv"] = target.relative_to(base).as_posix()
        e["account"] = new
        e["id"] = f"{e['sha1'][:12]}-{safe_name(new)}-{e['year']}-{e['month']:02d}"
        data["assigned"][f"{e['sha1']}|{bank}|{e.get('read_as', account)}"] = new
        moved += 1
    save(data)
    _clean_empty(base)
    return moved


def missing_months(chosen: list[dict]) -> list[str]:
    """Months with no statement between the first and the last month of these entries (one account)."""
    have = {(e["year"], e["month"]) for e in chosen}
    if not have:
        return []
    (y, m), end = min(have), max(have)
    out = []
    while (y, m) < end:
        if (y, m) not in have:
            out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _money(value) -> str:
    return "" if value is None else f"{value:,.2f}"


def balance_report(bank: str, account: str) -> dict:
    """Balances of ONE account from all its rows in the Library, oldest first (3.0.7).

    The balance is the sum of every row up to that moment: it is the bank's balance when the oldest
    row is the first money of the account (e.g. 'Saldo inicial' of the client's Excel).
    Returns {'bank', 'account', 'rows', 'end',
             'years': [{'year', 'rows', 'in', 'out', 'net', 'start', 'end', 'months': [...same + 'label']}],
             'statements': [{'source', 'first', 'last', 'rows', 'bank_opening', 'before', 'bank_closing', 'after',
                             'diff_opening', 'diff_closing', 'problem'}],
             'first_problem': text ('' if every balance the statements show matches)}.
    The statement balances (bank_opening / bank_closing) are known for statements converted with 3.0.7
    or newer: the first statement whose balance differs shows where rows are missing or repeated."""
    chosen = [e for e in _read_index()["entries"] if e["bank"] == bank and e["account"] == account]
    if not chosen:
        raise LibraryError("This account has no statements in the Library.")
    base = root()
    starts: dict = {}
    for e in chosen:
        first = e.get("stmt_first", e["first"])
        starts[e["sha1"]] = min(starts.get(e["sha1"], first), first)
    rows = []
    for e in sorted(chosen, key=lambda e: (starts[e["sha1"]], e["source"], e["year"], e["month"])):
        for r in _read_rows(base / e["csv"]):
            rows.append((_date(r["date"]), starts[e["sha1"]], e["source"], len(rows), Decimal(r["amount"]), e))
    rows.sort(key=lambda r: r[:4])          # by date; the same day: statement order, then row order

    zero = Decimal("0")
    balance = zero
    years: dict = {}
    stmts: dict = {}
    for day, _start, source, _seq, amount, e in rows:
        before = balance
        balance += amount
        y = years.setdefault(day.year, {"year": day.year, "rows": 0, "in": zero, "out": zero, "start": before,
                                        "months": {}})
        m = y["months"].setdefault(day.month, {"month": day.month, "label": month_label(day.month), "rows": 0,
                                               "in": zero, "out": zero, "start": before})
        for g in (y, m):
            g["rows"] += 1
            g["in" if amount > 0 else "out"] += amount
            g["end"] = balance
        s = stmts.setdefault(e["sha1"], {"source": source, "first": day, "rows": 0, "before": before,
                                         "bank_opening": None, "bank_closing": None})
        s["rows"] += 1
        s["last"], s["after"] = day, balance
        if e.get("stmt_opening") is not None:
            s["bank_opening"] = Decimal(e["stmt_opening"])
        if e.get("stmt_closing") is not None:
            s["bank_closing"] = Decimal(e["stmt_closing"])

    statements = sorted(stmts.values(), key=lambda s: (s["first"], s["source"]))
    first_problem, previous, prev_diff = "", None, zero

    def differs(a, b):
        return abs(a - b) > Decimal("0.005")

    for s in statements:
        s["diff_opening"] = None if s["bank_opening"] is None else s["bank_opening"] - s["before"]
        s["diff_closing"] = None if s["bank_closing"] is None else s["bank_closing"] - s["after"]
        s["problem"] = ""
        if s["diff_opening"] is not None and differs(s["diff_opening"], prev_diff):
            since = f"after {previous['source']} ({previous['last']:%d/%m/%Y})" if previous else "before it"
            s["problem"] = (f"Opening balance: the statement says {_money(s['bank_opening'])}, the Library rows "
                            f"add up to {_money(s['before'])} (difference {_money(s['diff_opening'] - prev_diff)}). "
                            f"Rows are missing or repeated {since}, before {s['first']:%d/%m/%Y}: "
                            "a missing statement or month, or a statement with wrong rows.")
        elif s["diff_closing"] is not None and differs(s["diff_closing"], s["diff_opening"]
                                                       if s["diff_opening"] is not None else prev_diff):
            s["problem"] = (f"Closing balance: the statement says {_money(s['bank_closing'])}, the Library rows "
                            f"add up to {_money(s['after'])}. Some rows of this period are missing or repeated "
                            "(e.g. another statement of the same dates).")
        if s["problem"] and not first_problem:
            first_problem = f"{s['source']}: {s['problem']}"
        for key in ("diff_closing", "diff_opening"):
            if s[key] is not None:
                prev_diff = s[key]
                break
        previous = s

    def shown(g):
        out = dict(g, net=_money(g["in"] + g["out"]))
        for k in ("in", "out", "start", "end"):
            out[k] = _money(g[k])
        return out

    return {
        "bank": bank, "account": account, "rows": len(rows), "end": _money(balance),
        "years": [dict(shown(y), months=[shown(m) for _, m in sorted(y["months"].items())])
                  for _, y in sorted(years.items())],
        "statements": [{"source": s["source"], "first": f"{s['first']:%d/%m/%Y}", "last": f"{s['last']:%d/%m/%Y}",
                        "rows": s["rows"], "bank_opening": _money(s["bank_opening"]), "before": _money(s["before"]),
                        "bank_closing": _money(s["bank_closing"]), "after": _money(s["after"]),
                        "diff_opening": _money(s["diff_opening"]), "diff_closing": _money(s["diff_closing"]),
                        "problem": s["problem"]} for s in statements],
        "first_problem": first_problem,
    }


def balance_report_csv(report: dict, path: Path) -> None:
    """The balance report as a CSV (opens in Excel): years and months, then statements."""
    path = Path(path)

    def n(*values):                     # numbers without the thousands comma (Excel reads them as numbers)
        return [str(v).replace(",", "") for v in values]

    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, lineterminator="\r\n")
        w.writerow([f"{report['bank']} - {report['account']}"])
        w.writerow([])
        w.writerow(["Year", "Month", "Rows", "Money in", "Money out", "Net", "Balance at start", "Balance at end"])
        for y in report["years"]:
            w.writerow([y["year"], "", y["rows"], *n(y["in"], y["out"], y["net"], y["start"], y["end"])])
            for m in y["months"]:
                w.writerow([y["year"], m["label"], m["rows"], *n(m["in"], m["out"], m["net"], m["start"], m["end"])])
        w.writerow([])
        w.writerow(["Statement", "From", "To", "Rows", "Statement opening", "Library before",
                    "Statement closing", "Library after", "Difference", "Problem"])
        for s in report["statements"]:
            w.writerow([s["source"], s["first"], s["last"], s["rows"],
                        *n(s["bank_opening"], s["before"], s["bank_closing"], s["after"],
                           s["diff_closing"] or s["diff_opening"]), s["problem"]])


def all_tags() -> list[str]:
    return sorted({t for e in _read_index()["entries"] for t in e.get("tags", [])}, key=str.lower)


def set_tags(chosen: list[dict], tags, mode: str = "add") -> int:
    """mode 'add' (keep the others), 'remove', or 'set' (only these)."""
    tags = [" ".join(str(t).split()) for t in tags]
    tags = [t for t in dict.fromkeys(tags) if t and t != NO_TAG]
    ids = {e["id"] for e in chosen}
    data = load()
    n = 0
    for e in data["entries"]:
        if e["id"] not in ids:
            continue
        now = e.get("tags", [])
        if mode == "set":
            now = list(tags)
        elif mode == "remove":
            now = [t for t in now if t not in tags]
        else:
            now = now + [t for t in tags if t not in now]
        if now:
            e["tags"] = now
        else:
            e.pop("tags", None)
        n += 1
    save(data)
    return n


def set_sage(chosen: list[dict], imported: bool) -> int:
    """Marks month files as imported in Sage (with today's date) or not."""
    ids = {e["id"] for e in chosen}
    data = load()
    today = dt.date.today().strftime("%d/%m/%Y")
    n = 0
    for e in data["entries"]:
        if e["id"] in ids:
            if imported:
                e["sage"] = today
            else:
                e.pop("sage", None)
            n += 1
    save(data)
    return n


def remove(chosen: list[dict]) -> int:
    """Removes entries (their CSV); a PDF is deleted when no entry uses it any more."""
    data = load()
    base = root()
    ids = {e["id"] for e in chosen}
    gone = [e for e in data["entries"] if e["id"] in ids]
    data["entries"] = [e for e in data["entries"] if e["id"] not in ids]
    for e in gone:
        (base / e["csv"]).unlink(missing_ok=True)
        if not any(x["pdf"] == e["pdf"] for x in data["entries"]):
            (base / e["pdf"]).unlink(missing_ok=True)
    save(data)
    _clean_empty(base)
    return len(gone)


def _clean_empty(base: Path) -> None:
    for folder in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            folder.rmdir()          # only if empty
        except OSError:
            pass


def summary() -> str:
    data = _read_index()["entries"]
    if not data:
        return "Empty: convert statements and they are stored here."
    n_accounts = len({(e["bank"], e["account"]) for e in data})
    n_statements = len({e["sha1"] for e in data})
    return f"{n_statements} statement(s), {n_accounts} account(s), {sum(e['rows'] for e in data)} rows"
