"""What the Banks tab shows and remembers (banks_status.json, kept by updates):
  - every bank reader (built-in, created with Claude, or a built-in fixed with Claude),
  - the client's "Working" tick per bank and "Checked" tick per account,
  - for every account converted: last PDF, last CSV and the PDF page of each CSV row (for the Viewer).
Also the copies of replaced readers (custom_readers/backups/) and "Restore previous version".
100 % local.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATUS_FILE = HERE / "banks_status.json"
CUSTOM_DIR = HERE / "custom_readers"
BACKUP_DIR = CUSTOM_DIR / "backups"


# ------------------------------------------------------------------ status file

def load() -> dict:
    try:
        data = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.setdefault("banks", {})
    data.setdefault("accounts", {})
    return data


def save(data: dict) -> None:
    try:
        STATUS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def bank_key(name: str) -> str:
    return str(name).removesuffix(" (custom)").strip()


def account_key(bank: str, account: str) -> str:
    return f"{bank_key(bank)}|{account}"


def set_working(bank: str, value: bool) -> None:
    data = load()
    data["banks"].setdefault(bank_key(bank), {})["working"] = bool(value)
    save(data)


def set_checked(bank: str, account: str, value: bool) -> None:
    data = load()
    data["accounts"].setdefault(account_key(bank, account), {"bank": bank_key(bank), "account": account})
    data["accounts"][account_key(bank, account)]["checked"] = bool(value)
    save(data)


def _page(donde) -> int | None:
    m = re.search(r"Page\s+(\d+)", str(donde or ""), re.I)
    return int(m.group(1)) if m else None


def record(bank: str, account: str, pdf: Path, csv: Path | None, ok: bool, movements=()) -> None:
    """Called after each account is converted (never raises)."""
    try:
        data = load()
        entry = data["accounts"].setdefault(account_key(bank, account),
                                            {"bank": bank_key(bank), "account": account})
        entry.update({"pdf": str(pdf), "last": dt.datetime.now().strftime("%d/%m/%Y %H:%M"), "ok": bool(ok)})
        if csv is not None:
            entry["csv"] = str(csv)
            data.setdefault("csv_pages", {})[str(csv)] = {"pdf": str(pdf),
                                                         "pages": [_page(m.donde) for m in movements]}
        save(data)
    except Exception:
        pass


def remember_rows(csv: Path, rows) -> None:
    """rows = [(pdf path, page)] for every row of a CSV made of several statements."""
    data = load()
    data.setdefault("csv_pages", {})[str(csv)] = {"rows": [[str(pdf), page] for pdf, page in rows]}
    save(data)


def _shown(pdf) -> Path | None:
    """The statement if the Viewer can show it (a PDF that still exists; not an Excel / CSV source)."""
    return Path(pdf) if pdf and Path(pdf).suffix.lower() == ".pdf" and Path(pdf).exists() else None


def rows_for_csv(csv: Path) -> list:
    """[(pdf Path or None, page)] for every row of a CSV created by BankTools."""
    info = load().get("csv_pages", {}).get(str(csv))
    if not info:
        return []
    if "rows" in info:
        return [(_shown(pdf), page) for pdf, page in info["rows"]]
    pdf = _shown(info["pdf"])
    return [(pdf, page) for page in info.get("pages", [])]


def pdf_for_csv(csv: Path):
    """(pdf path or None, [page of each row]) of a CSV created by BankTools."""
    info = load().get("csv_pages", {}).get(str(csv))
    if not info:
        return None, []
    return _shown(info["pdf"]), info.get("pages", [])


# ------------------------------------------------------------------ readers

def readers() -> list[dict]:
    """Every reader in use: [{'name', 'kind', 'module', 'file', 'builtin', 'working', 'accounts'}]."""
    import bancos
    data = load()
    extra = list(getattr(bancos, "BANCOS_CSV", [])) + list(getattr(bancos, "BANCOS_EXCEL", []))
    builtin_names = {b.NOMBRE for b in bancos.DE_SERIE + extra}
    out, seen = [], set()
    for mod in list(bancos.BANCOS) + extra:
        name = bank_key(mod.NOMBRE)
        if name in seen:
            continue
        seen.add(name)
        custom = str(mod.NOMBRE).endswith(" (custom)")
        file = Path(getattr(mod, "__file__", "") or "")
        kind = ("Fixed with Claude" if custom and name in builtin_names
                else "Created with Claude" if custom else "Built-in")
        accounts = sorted((v for v in data["accounts"].values() if v.get("bank") == name),
                          key=lambda v: v.get("account", ""))
        out.append({"name": name, "kind": kind, "module": mod, "file": file, "custom": custom,
                    "builtin": name in builtin_names, "working": data["banks"].get(name, {}).get("working"),
                    "accounts": accounts, "can_restore": bool(backups(file)) or (custom and name in builtin_names)})
    return out


def backups(file: Path) -> list[Path]:
    file = Path(file)
    if not file or file.parent != CUSTOM_DIR or not BACKUP_DIR.exists():
        return []
    return sorted(BACKUP_DIR.glob(f"{file.stem}__*.py"))


def backup(file: Path) -> Path | None:
    """Copies a custom reader to custom_readers/backups/<name>__<date>.py before it is replaced."""
    file = Path(file)
    if not file.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    target = BACKUP_DIR / f"{file.stem}__{stamp}.py"
    shutil.copy2(file, target)
    return target


def restore_previous(file: Path) -> str:
    """Goes back to the previous version of a custom reader. The current one is kept in backups.
    If there is no earlier copy and it overrides a built-in reader, the built-in one is used again."""
    file = Path(file)
    previous = backups(file)
    if not file.exists() and not previous:
        raise ValueError("There is no previous version of this reader.")
    if file.exists():
        backup(file)
        file.unlink()
    if previous:
        shutil.copy2(previous[-1], file)
        previous[-1].unlink()
        return f"Previous version restored ({previous[-1].name.split('__')[-1][:15]})."
    return "The built-in reader is used again."


def reader_source(module) -> str:
    """Source code of a reader, written so that it works from custom_readers/ (for Claude to fix)."""
    code = Path(module.__file__).read_text(encoding="utf-8")
    code = code.replace("from .comun import", "from bancos.comun import")
    return code


# ------------------------------------------------------------------ problems (PDFs not converted)
# Kept until the PDF converts correctly (or the user removes it from the list), so it is always
# possible to see what failed and fix it.

def add_problem(pdf: Path, reason: str, details: str = "", bank: str = "", account: str = "",
                errors_file: Path | None = None, tried=()) -> None:
    try:
        data = load()
        key = str(Path(pdf).resolve())
        old = data.setdefault("problems", {}).get(key, {})
        accounts = sorted(set(old.get("accounts", [])) | ({account} if account else set())) \
            if old.get("reason") == reason else ([account] if account else [])
        data["problems"][key] = {"pdf": key, "name": Path(pdf).name, "reason": reason, "details": details[:6000],
                                 "bank": bank_key(bank) if bank else old.get("bank", ""), "accounts": accounts,
                                 "errors_file": str(errors_file) if errors_file else old.get("errors_file", ""),
                                 "tried": list(tried), "date": dt.datetime.now().strftime("%d/%m/%Y %H:%M"),
                                 "claude": old.get("claude", "")}
        save(data)
    except Exception:
        pass


def clear_problem(pdf: Path) -> None:
    try:
        data = load()
        if data.get("problems", {}).pop(str(Path(pdf).resolve()), None) is not None:
            save(data)
    except Exception:
        pass


def note_claude(pdf: Path, text: str) -> None:
    """Remembers the result of the last Claude attempt for a problem PDF."""
    data = load()
    item = data.get("problems", {}).get(str(Path(pdf).resolve()))
    if item is not None:
        item["claude"] = f"{dt.datetime.now():%d/%m/%Y %H:%M}: {text}"[:1500]
        save(data)


def problems() -> list[dict]:
    from bancos.comun import archivo_oculto
    # "._x.pdf" files (Mac metadata) listed by older versions are not statements: not shown
    items = [it for it in load().get("problems", {}).values() if not archivo_oculto(it["pdf"])]
    for it in items:
        it["exists"] = Path(it["pdf"]).exists()
    return sorted(items, key=lambda x: (x.get("bank", ""), x["name"]))
