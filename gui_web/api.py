"""Everything the web window can ask Python to do (pywebview js_api).

Every public method takes and returns plain JSON data (str, numbers, lists, dicts). Long work
(converting, Claude, updates) runs in a background "job": the page polls job_poll(id) for the log lines
and the result. File dialogs go through a small Dialogs object (pywebview in the app, a fake in the
tests), so this module never imports tkinter or webview and can be tested without a screen.
Everything stays on this computer; Claude only receives the anonymized text the person reviewed.
"""
from __future__ import annotations

import base64
import contextlib
import io
import itertools
import json
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent      # the BankTools folder
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

APP_NAME = "BankTools"
DEFAULT_OUTPUT = HERE / "output"
MODE_FILE = HERE / "output_mode.txt"               # "account" (default) or "statement"
GROUPS_FILE = HERE / "filter_groups.json"
CLASSIC_FILE = HERE / "interface_tk.txt"           # exists = open the classic (Tk) window
PDF_TYPES = ("Bank statements (*.pdf;*.csv;*.xls;*.xlsx)", "PDF (*.pdf)", "CSV (*.csv)", "Excel (*.xls;*.xlsx)")

# PDF passwords typed while BankTools is open: in memory only, never saved or shown.
PASSWORDS: list[str] = []


class Dialogs:
    """File dialogs. The app uses WebviewDialogs; the tests replace it."""

    def open_files(self, title="", types=(), multiple=True) -> list[str]:
        return []

    def folder(self, title="") -> str:
        return ""

    def save(self, title="", name="", types=()) -> str:
        return ""


def _hidden(path) -> bool:
    try:
        from bancos.comun import archivo_oculto
        return archivo_oculto(path)
    except Exception:
        return Path(path).name.startswith("._")


def open_path(path) -> None:
    """Opens a file, folder or web page with the program of this computer."""
    path = str(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class _Job:
    def __init__(self):
        self.lines: list[str] = []
        self.done = False
        self.result = None
        self.error = ""
        self.lock = threading.Lock()

    def log(self, text=""):
        with self.lock:
            self.lines.extend(str(text).split("\n"))


class _LogWriter(io.TextIOBase):
    """print() of the bank readers -> the job log."""

    def __init__(self, job):
        self.job, self.buffer = job, ""

    def write(self, text):
        self.buffer += text
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self.job.log(line)
        return len(text)

    def flush(self):
        if self.buffer:
            self.job.log(self.buffer)
            self.buffer = ""


class Api:
    """The js_api of the web window (window.pywebview.api.<method> in app.js)."""

    def __init__(self, dialogs: Dialogs | None = None):
        self._dialogs = dialogs or Dialogs()
        self._window = None                  # set by app.py (to close it before a restart)
        self._jobs: dict[str, _Job] = {}
        self._ids = itertools.count(1)
        self._nodes: dict = {}               # Library node id -> entries
        self._output = DEFAULT_OUTPUT
        self._claude: dict = {}              # prepared requests (review before sending)
        self._books: dict = {}               # Average balances: sheets of the Excel file
        self._books_path = ""
        self._convert_lock = threading.Lock()

    # ================================================================== general
    def state(self) -> dict:
        import updater
        return {"app": APP_NAME, "version": updater.current_version(), "output": str(self._output),
                "per_account": self._per_account(), "problems": self._problem_count(),
                "platform": sys.platform, "classic": CLASSIC_FILE.exists()}

    def _problem_count(self) -> int:
        try:
            import bank_registry
            return len(bank_registry.problems())
        except Exception:
            return 0

    def open(self, path) -> dict:
        try:
            open_path(path)
            return {"ok": True}
        except Exception as exc:
            return {"error": f"Cannot open {path}: {exc}"}

    def open_output(self) -> dict:
        return self.open(self._output_dir())

    def open_library_folder(self) -> dict:
        import library
        library.root().mkdir(parents=True, exist_ok=True)
        return self.open(library.root())

    def open_guide(self) -> dict:
        return self.open(HERE / "README.txt")

    def open_releases(self) -> dict:
        import updater
        return self.open(updater.RELEASES_PAGE)

    def about(self) -> str:
        import updater
        return (f"{APP_NAME} {updater.current_version()}\n\nBank statements to CSV, Library, average balances "
                "and bank readers.\nEverything runs on this computer; Claude only receives anonymized text.\n\n"
                f"Updates: {updater.RELEASES_PAGE}")

    # ------------------------------------------------------------------ jobs
    def _start(self, work, *args) -> str:
        job_id = f"j{next(self._ids)}"
        job = self._jobs[job_id] = _Job()

        def run():
            try:
                job.result = work(job, *args)
            except Exception as exc:
                job.error = str(exc) or type(exc).__name__
                job.log(traceback.format_exc())
            finally:
                job.done = True
        threading.Thread(target=run, daemon=True).start()
        return job_id

    def job_poll(self, job_id, since=0) -> dict:
        job = self._jobs.get(job_id)
        if job is None:
            return {"done": True, "error": "Unknown task.", "lines": [], "next": since}
        with job.lock:
            lines = job.lines[since:]
            nxt = len(job.lines)
        out = {"done": job.done, "lines": lines, "next": nxt}
        if job.done:
            out.update(result=job.result, error=job.error)
        return out

    def _wait(self, job_id, timeout=600) -> dict:
        """For the tests and the self test: waits for a job and returns its last poll."""
        import time
        end = time.time() + timeout
        while time.time() < end:
            res = self.job_poll(job_id)
            if res["done"]:
                return self.job_poll(job_id)
            time.sleep(0.05)
        raise TimeoutError(job_id)

    # ------------------------------------------------------------------ PDF passwords
    def locked_pdfs(self, paths) -> list[str]:
        """The PDFs of the list that need a password not typed yet."""
        try:
            from bancos.comun import PasswordRequired, probar_contrasenas
        except ModuleNotFoundError:
            return []
        locked = []
        for p in paths:
            if Path(p).suffix.lower() != ".pdf":
                continue
            try:
                probar_contrasenas(p, PASSWORDS)
            except PasswordRequired:
                locked.append(str(p))
            except Exception:
                pass          # other problems (damaged file...) are reported when processing
        return locked

    def try_password(self, path, password) -> bool:
        """True if the password opens the PDF (then it is kept for this session)."""
        from bancos.comun import PasswordRequired, probar_contrasenas
        if not password:
            return False
        try:
            probar_contrasenas(path, [password])
        except PasswordRequired:
            return False
        if password not in PASSWORDS:
            PASSWORDS.append(password)
        return True

    # ================================================================== Convert
    def _per_account(self) -> bool:
        try:
            return MODE_FILE.read_text(encoding="utf-8").strip() != "statement"
        except OSError:
            return True

    def set_per_account(self, per_account) -> bool:
        try:
            MODE_FILE.write_text("account" if per_account else "statement", encoding="utf-8")
        except OSError:
            pass
        return self._per_account()

    def _output_dir(self) -> Path:
        Path(self._output).mkdir(parents=True, exist_ok=True)
        return Path(self._output)

    def choose_output(self) -> str:
        folder = self._dialogs.folder("Folder for the CSV files")
        if folder:
            self._output = Path(folder)
        return str(self._output)

    def pick_statements(self) -> list[dict]:
        return self.describe_files(self._dialogs.open_files("Select bank statements", PDF_TYPES, True))

    def pick_statement_folder(self) -> list[dict]:
        folder = self._dialogs.folder("Select a folder with bank statements")
        return self.describe_files(sorted(str(p) for p in Path(folder).iterdir()) if folder else [])

    def describe_files(self, paths, extensions=(".pdf", ".csv", ".xls", ".xlsx")) -> list[dict]:
        """Files (folders are opened) that can be used: [{'path', 'name', 'folder'}]."""
        out, seen = [], set()
        for p in paths or []:
            p = Path(p)
            items = sorted(f for f in p.iterdir() if f.is_file()) if p.is_dir() else [p]
            for f in items:
                if f.suffix.lower() in extensions and not _hidden(f) and str(f) not in seen:
                    seen.add(str(f))
                    out.append({"path": str(f), "name": f.name, "folder": str(f.parent)})
        return out

    def convert(self, paths, per_account=None) -> str:
        """Starts the conversion. Result: {'ok', 'bad', 'account_files', 'incomplete', 'failed_pdfs'}."""
        per_account = self._per_account() if per_account is None else bool(per_account)
        return self._start(self._convert_job, [str(p) for p in paths], per_account, False)

    def _convert_job(self, job, paths, per_account, retry):
        with self._convert_lock:
            try:
                import statements
            except ModuleNotFoundError as exc:
                job.log(f"PDF support is not installed ({exc.name} is missing).\nAverage balances and "
                        "Anonymize work without it. To read bank statements, run the installer again "
                        "(see README: PDF support).")
                return {"ok": 0, "bad": len(paths), "account_files": 0, "incomplete": 0, "failed_pdfs": []}
            failed: list = []
            writer = _LogWriter(job)
            with contextlib.redirect_stdout(writer):
                ok, bad = statements.convert([Path(p) for p in paths], self._output_dir(), log=job.log,
                                             passwords=list(PASSWORDS), failed=failed, per_account=per_account,
                                             retry=retry)
            writer.flush()
            files = [line for line in job.lines if "[ACCOUNT FILE]" in line]
            return {"ok": ok, "bad": bad, "account_files": len(files),
                    "incomplete": sum(1 for line in files if "INCOMPLETE" in line),
                    "failed_pdfs": [str(f) for f in failed if Path(f).suffix.lower() == ".pdf"],
                    "output": str(self._output)}

    # ================================================================== Library
    def library(self, group="bank", newest_first=True, search="", sort_col=None, sort_rev=False) -> dict:
        import library
        from gui_web import library_view
        nodes, by_node = library_view.build(library, group, newest_first, search, sort_col, sort_rev)
        self._nodes = by_node
        return {"nodes": nodes, "used": library_view.used_columns(nodes), "summary": library.summary(),
                "groups": library_view.GROUPS, "root": str(library.root())}

    def _chosen(self, node_ids) -> list[dict]:
        """The library entries under the selected nodes, as they are NOW in the index."""
        import library
        current = {e["id"]: e for e in library.entries()}
        seen, out = set(), []
        for node_id in node_ids or []:
            for e in self._nodes.get(node_id, []):
                if e["id"] not in seen and e["id"] in current:
                    seen.add(e["id"])
                    out.append(current[e["id"]])
        if not out:
            raise ValueError("Select an account, a year, a month or a statement first.")
        return out

    def library_export(self, node_ids) -> dict:
        import library
        chosen = self._chosen(node_ids)
        folder = self._dialogs.folder("Save the CSV files (one per account) in")
        if not folder:
            return {"cancelled": True}
        done = library.export(chosen, Path(folder))
        open_path(folder)
        return {"folder": folder, "months": len(chosen),
                "files": [f"{d['file'].name}: {d['rows']} rows, {d['from']:%d/%m/%Y} – {d['to']:%d/%m/%Y}"
                          for d in done],
                "warnings": [f"{d['file'].name}: {d['repeated']} row(s) appear in two statements (same period "
                             "twice?)." for d in done if d["repeated"]]}

    def library_balances(self, node_ids) -> dict:
        """Balances by year / month / statement of the selected account (always its whole history:
        a balance needs every row before it)."""
        import library
        chosen = self._chosen(node_ids)
        accounts = sorted({(e["bank"], e["account"]) for e in chosen})
        if len(accounts) > 1:
            raise ValueError("Select one account (or a year, month or statement of it) to see its balances.")
        bank, account = accounts[0]
        return library.balance_report(bank, account)

    def library_balances_save(self, bank, account) -> dict:
        import library
        report = library.balance_report(bank, account)
        target = self._dialogs.save("Save the balances", f"Balances_{library.safe_name(bank)}_"
                                    f"{library.safe_name(account)}.csv", ("CSV (*.csv)",))
        if not target:
            return {"cancelled": True}
        target = Path(target)
        if target.suffix.lower() != ".csv":
            target = target.with_suffix(".csv")
        library.balance_report_csv(report, target)
        return {"file": str(target)}

    def library_set_sage(self, node_ids, imported=None) -> str:
        """imported None = toggle (✓ if any is not marked yet)."""
        import library
        chosen = self._chosen(node_ids)
        if imported is None:
            imported = not all(e.get("sage") for e in chosen)
        library.set_sage(chosen, bool(imported))
        return f"{len(chosen)} month file(s) marked as {'imported' if imported else 'NOT imported'} in Sage."

    def library_tags_info(self, node_ids) -> dict:
        import library
        chosen = self._chosen(node_ids)
        return {"count": len(chosen), "current": sorted({t for e in chosen for t in e.get("tags", [])}),
                "existing": library.all_tags()}

    def library_tags(self, node_ids, text) -> str:
        import library
        chosen = self._chosen(node_ids)
        parts = [p.strip() for p in str(text or "").split(",") if p.strip()]
        add = [p for p in parts if not p.startswith("-")]
        drop = [p[1:].strip() for p in parts if p.startswith("-")]
        if add:
            library.set_tags(chosen, add, "add")
        if drop:
            library.set_tags(chosen, drop, "remove")
        return f"Tags changed on {len(chosen)} month file(s)."

    def library_rename_info(self, node_ids) -> dict:
        import library
        chosen = self._chosen(node_ids)
        accounts = {(e["bank"], e["account"]) for e in chosen}
        if len(accounts) > 1:
            raise ValueError("Select statements of one account only.")
        bank, account = next(iter(accounts))
        whole = len(chosen) == len(library.select({"bank": bank, "account": account}))
        return {"bank": bank, "account": account, "whole": whole, "count": len(chosen),
                "others": sorted(a for b, a in library.accounts() if b == bank and a != account)}

    def library_rename(self, node_ids, new) -> str:
        import library
        info = self.library_rename_info(node_ids)
        if not str(new or "").strip() or str(new).strip() == info["account"]:
            return ""
        chosen = None if info["whole"] else self._chosen(node_ids)
        n = library.rename_account(info["bank"], info["account"], new, chosen)
        return f"{n} month file(s) moved to {str(new).strip()}."

    def library_remove(self, node_ids) -> str:
        import library
        n = library.remove(self._chosen(node_ids))
        return f"{n} month file(s) removed from the Library."

    def library_show_folder(self, node_ids) -> dict:
        import library
        chosen = self._chosen(node_ids)
        return self.open((library.root() / chosen[0]["csv"]).parent)

    def library_open(self, node_ids) -> dict:
        """What the Viewer must show for the selection: {'csv', 'pdf'}."""
        import bank_registry
        import library
        chosen = self._chosen(node_ids)
        if len({(e["bank"], e["account"]) for e in chosen}) > 1:
            raise ValueError("Select one account (or part of it) to open it in the Viewer.")
        root = library.root()
        if len(chosen) == 1:
            e = chosen[0]
            bank_registry.remember_rows((root / e["csv"]).resolve(), [(root / e["pdf"], p) for p in e["pages"]])
            return {"csv": str(root / e["csv"]), "pdf": str(root / e["pdf"]) if e["pdf"].lower().endswith(".pdf") else ""}
        [d] = library.export(chosen, root / "_views")
        return {"csv": str(d["file"]), "pdf": ""}

    # ================================================================== Viewer
    def viewer_files(self) -> list[dict]:
        folder = Path(self._output)
        files = sorted(folder.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.exists() \
            else []
        return [{"path": str(p), "name": p.name} for p in files]

    def pick_csv(self) -> str:
        files = self._dialogs.open_files("Open CSV", ("CSV (*.csv)",), False)
        return files[0] if files else ""

    def pick_pdf(self) -> str:
        files = self._dialogs.open_files("Open PDF", ("PDF (*.pdf)",), False)
        return files[0] if files else ""

    def viewer_load(self, csv_path) -> dict:
        """Rows of a CSV, the totals and the PDF page of every row (if BankTools made it)."""
        import csv as csvmod
        from decimal import Decimal as D
        import bank_registry
        path = Path(csv_path)
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        rows = [r for r in csvmod.reader(text.splitlines()) if any(c.strip() for c in r)]
        if rows and [c.strip().lower() for c in rows[0][:3]] == ["date", "description", "amount"]:
            rows = rows[1:]
        out, total, money_in, money_out = [], D(0), D(0), D(0)
        for n, row in enumerate(rows, start=1):
            row = (row + ["", "", ""])[:3]
            negative = False
            try:
                amount = D(row[2])
                total += amount
                if amount > 0:
                    money_in += amount
                else:
                    money_out += amount
                negative = amount < 0
            except Exception:
                pass
            out.append({"n": n, "date": row[0], "description": row[1], "amount": row[2], "neg": negative})
        pages = [[str(p) if p else "", page] for p, page in bank_registry.rows_for_csv(path.resolve())]
        pdf = next((p for p, _ in pages if p), "")
        return {"name": path.name, "path": str(path), "rows": out, "pages": pages, "pdf": pdf,
                "info": f"{path.name}   ·   {len(rows)} rows   ·   in {money_in:,.2f}   ·   out {money_out:,.2f}"
                        f"   ·   net {total:,.2f}"}

    def pdf_info(self, path) -> dict:
        if self.locked_pdfs([path]):
            return {"locked": True, "name": Path(path).name}
        from bancos.comun import abrir_pdf
        with abrir_pdf(Path(path), PASSWORDS) as pdf:
            return {"pages": len(pdf.pages), "name": Path(path).name}

    def pdf_page(self, path, page=1, zoom=100) -> dict:
        """The page as a PNG picture (data URL), or its text if pictures are not available."""
        from bancos.comun import abrir_pdf
        zoom = max(50, min(250, int(zoom)))
        try:
            with abrir_pdf(Path(path), PASSWORDS) as pdf:
                picture = pdf.pages[int(page) - 1].to_image(resolution=int(110 * zoom / 100) + 40).original
            buffer = io.BytesIO()
            picture.save(buffer, "PNG")
            return {"image": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")}
        except Exception as exc:
            try:
                with abrir_pdf(Path(path), PASSWORDS) as pdf:
                    return {"text": pdf.pages[int(page) - 1].extract_text(layout=True) or ""}
            except Exception:
                return {"text": f"Cannot show this page ({type(exc).__name__})."}

    # ================================================================== Banks: problems
    def problems(self) -> list[dict]:
        import bank_registry
        return [{k: p.get(k, "") for k in ("pdf", "name", "reason", "details", "bank", "date", "claude",
                                           "errors_file")} | {"accounts": p.get("accounts", []),
                                                              "exists": p["exists"]}
                for p in bank_registry.problems()]

    def problems_retry(self, paths=None) -> str:
        """Converts again the given PDFs (None = every PDF of the list)."""
        import bank_registry
        if paths is None:
            paths = [p["pdf"] for p in bank_registry.problems() if p["exists"]]
        return self._start(self._convert_job, [str(p) for p in paths], self._per_account(), True)

    def problems_remove(self, paths) -> int:
        import bank_registry
        for p in paths:
            bank_registry.clear_problem(Path(p))
        return len(paths)

    def problem_errors_file(self, path) -> dict:
        p = next((p for p in self.problems() if p["pdf"] == path), None)
        if p and p.get("errors_file") and Path(p["errors_file"]).exists():
            return self.open(p["errors_file"])
        return {"error": "There is no errors file for this PDF: the details are shown below the list."}

    # ================================================================== Banks: readers
    def _reader(self, name):
        import bank_registry
        import bancos
        bancos.recargar()
        reader = next((r for r in bank_registry.readers() if r["name"] == name), None)
        if reader is None:
            raise ValueError(f"Unknown bank reader: {name}")
        return reader

    def readers(self) -> list[dict]:
        import bancos
        import bank_registry
        import claude_reader
        bancos.recargar()
        out = []
        for r in bank_registry.readers():
            accounts = [{"account": a.get("account", ""), "checked": bool(a.get("checked")), "ok": bool(a.get("ok")),
                         "last": a.get("last", ""), "pdf": a.get("pdf", ""), "csv": a.get("csv", ""),
                         "pdf_name": Path(a.get("pdf", "")).name} for a in r["accounts"]]
            try:
                why_not = claude_reader.can_fix(r["module"])
            except Exception as exc:
                why_not = str(exc)
            out.append({"name": r["name"], "kind": r["kind"], "working": bool(r["working"]),
                        "can_restore": bool(r["can_restore"]), "can_fix": why_not, "accounts": accounts})
        return out

    def set_working(self, bank, value) -> bool:
        import bank_registry
        bank_registry.set_working(bank, bool(value))
        return True

    def set_checked(self, bank, account, value) -> bool:
        import bank_registry
        bank_registry.set_checked(bank, account, bool(value))
        return True

    def restore_reader(self, name) -> str:
        import bank_registry
        reader = self._reader(name)
        if not reader["can_restore"]:
            raise ValueError(f"There is no previous version of {name}.")
        return f"{name}: {bank_registry.restore_previous(reader['file'])}"

    def account_csv(self, csv, pdf="") -> dict:
        if not csv or not Path(csv).exists():
            raise ValueError("This account has no CSV yet (it did not add up). See its _ERRORS.txt file in "
                             "the output folder.")
        return {"csv": csv, "pdf": pdf if pdf and Path(pdf).suffix.lower() == ".pdf" and Path(pdf).exists() else ""}

    # ================================================================== Claude
    def claude_levels(self) -> dict:
        import claude_reader as cr
        return {"labels": cr.LEVEL_LABELS, "current": cr.load_level() or cr.DEFAULT_LEVEL}

    def claude_problem_info(self, pdf) -> dict:
        """For 'Fix with Claude' in Problems: does the PDF need a fix of an existing reader?"""
        import claude_reader as cr
        import statements
        p = next((p for p in self.problems() if p["pdf"] == pdf), None)
        if p is None:
            raise ValueError("That PDF is not in the Problems list any more.")
        if not p["exists"]:
            raise ValueError(f"{p['name']} is not in its folder any more:\n{p['pdf']}")
        out = {"pdf": p["pdf"], "name": p["name"], "fixable": ""}
        if p["reason"] == statements.DOES_NOT_ADD_UP and p.get("bank"):
            try:
                reader = self._reader(p["bank"])
            except ValueError:
                return out
            if not cr.can_fix(reader["module"]):
                first = [l for l in p.get("details", "").splitlines() if l.strip() and not l.startswith("Account ")]
                out.update(fixable=reader["name"],
                           complaint=("The statement does not add up: " + " ".join(first[:3]))[:300])
        return out

    def reader_pdf_choice(self, name) -> dict:
        """Before fixing a reader: why it cannot be fixed, or the last PDF of its accounts."""
        import claude_reader as cr
        reader = self._reader(name)
        why_not = cr.can_fix(reader["module"])
        if why_not:
            return {"error": why_not}
        pdfs = [a["pdf"] for a in reader["accounts"] if a.get("pdf") and Path(a["pdf"]).exists()]
        return {"pdf": pdfs[0] if pdfs else ""}

    def claude_prepare(self, pdf, fix_reader="", complaint="", brief=None) -> dict:
        """Local step (nothing is sent): the anonymized text the person reviews before sending."""
        import claude_reader as cr
        if Path(pdf).suffix.lower() != ".pdf":
            raise ValueError("Readers with Claude are made from PDF statements only. For an Excel or CSV file "
                             "that is not recognised, send an anonymized copy (Anonymize tab) to support.")
        key = cr.load_key()
        problem = cr.key_problem(key)
        if problem:
            raise ValueError(problem if key else "First save the Anthropic API key in Settings.")
        if self.locked_pdfs([pdf]):
            return {"locked": True}
        fix = None
        if fix_reader:
            fix = {"module": self._reader(fix_reader)["module"]}
        real, anon_lines, anon, _issues = cr.prepare(Path(pdf), PASSWORDS)
        told = cr.prepare_brief(brief, anon)    # document type, instructions, example rows (anonymized)
        head = list(told["lines"])
        if fix is not None:
            fix["complaint"] = cr.prepare_complaint(complaint or "", anon)
            head.insert(0, cr.COMPLAINT_PREFIX + fix["complaint"])
        shown = "\n".join(head + anon_lines)
        token = f"c{next(self._ids)}"
        self._claude[token] = {"pdf": str(pdf), "real": real, "anon": anon, "key": key, "fix": fix,
                               "original": "\n".join(real), "expected": told["expected"]}
        levels = self.claude_levels()
        return {"token": token, "text": shown, "name": Path(pdf).name, "issues": self.claude_check(token, shown, []),
                "levels": levels["labels"], "level": levels["current"],
                "fixing": fix_reader or ""}

    def claude_check(self, token, text, approved=()) -> list[dict]:
        """What does not look anonymized in the (edited) text."""
        import claude_reader as cr
        item = self._claude[token]
        approved = set(approved or [])
        head, rest = cr.split_brief(str(text).split("\n"))
        words = cr.FEEDBACK_WORDS | cr.COMPLAINT_WORDS | cr.BRIEF_WORDS   # what the person wrote at the top
        found: dict = {}
        for it in (cr.find_unsafe("\n".join(head), item["original"], words, approved) +
                   cr.find_unsafe("\n".join(rest), item["original"], approved=approved)):
            key = (it["item"], it["kind"])
            found[key] = found.get(key, 0) + it["count"]
        return [{"item": i, "count": n, "kind": k} for (i, k), n in sorted(found.items(), key=lambda x: -x[1])]

    def claude_mask(self, text, items) -> str:
        import claude_reader as cr
        for item in items or []:
            text = cr.mask_in_text(text, item)
        return text

    def claude_send(self, token, text, approved=(), level=None, remember=False) -> str:
        """Sends the reviewed text. Result of the job: {'reader': file name}."""
        import claude_reader as cr
        item = self._claude[token]
        approved = set(approved or [])
        if remember:
            cr.remember_allowed(approved)
        level = level or cr.DEFAULT_LEVEL
        try:
            cr.save_level(level)            # the next time the same model is proposed
        except Exception:
            pass
        head, lines = cr.split_brief(str(text).split("\n"))
        fix = dict(item["fix"]) if item["fix"] else None
        if fix:
            said = [l[len(cr.COMPLAINT_PREFIX):] for l in head if l.startswith(cr.COMPLAINT_PREFIX)]
            fix["complaint"] = " ".join(said)
        item.update(lines=lines, approved=approved, fix_now=fix,
                    brief=[l for l in head if not l.startswith(cr.COMPLAINT_PREFIX)])
        return self.claude_retry(token, level)

    def claude_retry(self, token, level) -> str:
        """Sends the same reviewed request again (e.g. with Maximum - Opus)."""
        item = self._claude[token]
        item["level"] = level
        return self._start(self._claude_job, token, level)

    def _claude_job(self, job, token, level):
        import bank_registry
        import claude_reader as cr
        item = self._claude[token]
        path = Path(item["pdf"])
        fix = item.get("fix_now")
        job.log(f"--- {path.name}" + (f"  (fixing {fix['module'].NOMBRE})" if fix else ""))
        try:
            target, _ = cr.generate_reader(path, item["real"], item["lines"], item["anon"], item["key"], level=level,
                                           approved=item["approved"], fix=fix, log=job.log,
                                           brief=item.get("brief", []), expected=item.get("expected", []))
        except Exception as exc:
            bank_registry.note_claude(path, f"No reader ({cr.LEVEL_LABELS.get(level, '')}): {exc}")
            job.log(f"Stopped: {exc}")
            return {"ok": False, "error": str(exc), "level": level,
                    "can_retry": level != "maximum", "pdf": str(path)}
        bank_registry.note_claude(path, f"Reader saved: custom_readers/{target.name}")
        return {"ok": True, "reader": target.name, "pdf": str(path),
                "problems": len([p for p in bank_registry.problems() if p["exists"]])}

    # ================================================================== Settings
    def key_status(self) -> str:
        import claude_reader as cr
        key = cr.load_key()
        return f"Saved key: ...{key[-4:]}" if key else "No key saved"

    def save_key(self, key) -> str:
        import claude_reader as cr
        cr.save_key(key)
        return self.key_status()

    def test_key(self) -> str:
        import claude_reader as cr
        return cr.test_key()

    def library_move_target(self) -> str:
        folder = self._dialogs.folder("Folder for the Library (it will be moved there)")
        if not folder:
            return ""
        return str(Path(folder) / "BankTools Library" if any(Path(folder).iterdir()) else Path(folder))

    def library_move(self, target) -> str:
        import library
        return library.set_root(Path(target))

    def library_root(self) -> str:
        import library
        return str(library.root())

    def use_classic(self, classic=True) -> bool:
        """Classic window (Tk) from the next start, or the new one again."""
        if classic:
            CLASSIC_FILE.write_text("BankTools opens the classic window. Delete this file for the new one.\n",
                                    encoding="utf-8")
        else:
            CLASSIC_FILE.unlink(missing_ok=True)
        return CLASSIC_FILE.exists()

    # ------------------------------------------------------------------ updates
    def check_update(self) -> dict:
        import updater
        try:
            release = updater.update_available()
        except Exception as exc:
            return {"error": str(exc)}
        if release is None:
            return {"latest": True, "version": updater.current_version()}
        return {"version": release["version"], "notes": release.get("notes", "")[:3000],
                "current": updater.current_version()}

    def update_now(self) -> str:
        return self._start(self._update_job)

    def _update_job(self, job):
        import updater
        release = updater.update_available()
        if release is None:
            return {"version": updater.current_version(), "latest": True}
        job.log(f"Downloading version {release['version']}...")
        zip_path = updater.download_release(release)
        job.log(f"Downloaded and checked: {zip_path.name}")
        return {"version": updater.install_update(zip_path, log=job.log)}

    def pick_update_zip(self) -> dict:
        files = self._dialogs.open_files("Select the BankTools update (ZIP)", ("BankTools package (*.zip)",), False)
        return self.inspect_zip(files[0]) if files else {"cancelled": True}

    def inspect_zip(self, path) -> dict:
        import updater
        try:
            new, _ = updater.inspect_update(path)
        except Exception as exc:
            return {"error": str(exc)}
        old = updater.current_version()
        if updater.version_tuple(new) > updater.version_tuple(old):
            question = f"Update {APP_NAME} from version {old} to {new}?"
        elif updater.version_tuple(new) == updater.version_tuple(old):
            question = f"Version {new} is already installed. Install it again?"
        else:
            question = f"The ZIP has an OLDER version ({new}) than the installed one ({old}). Go back to it?"
        return {"path": str(path), "version": new, "question": question + "\n\nA backup of the current version "
                "is kept. Your banks, Library, results and settings are not touched."}

    def install_zip(self, path) -> str:
        return self._start(lambda job: {"version": __import__("updater").install_update(path, log=job.log)})

    def restart(self) -> None:
        """Opens the new version and ends this process. The window is NOT closed first: closing it
        from a background thread crashed on macOS. Ending the process closes it anyway."""
        import updater
        self._window = None
        threading.Timer(0.3, updater.restart).start()   # lets this call return to the page first

    # ================================================================== Average balances
    def balances_info(self) -> dict:
        import cbuae_rates
        return {"groups": self._load_groups(), "coverage": cbuae_rates.coverage(), "path": self._books_path,
                "sheets": list(self._books)}

    def _load_groups(self) -> list:
        try:
            data = json.loads(GROUPS_FILE.read_text(encoding="utf-8"))
            return [g for g in data if isinstance(g, dict)]
        except (OSError, ValueError, TypeError):
            return []

    def balances_pick(self) -> dict:
        files = self._dialogs.open_files("Select the Excel file", ("Excel (*.xls;*.xlsx)",), False)
        return self.balances_load(files[0]) if files else {"cancelled": True}

    def balances_load(self, path) -> dict:
        import balances
        books = balances.read_excel(path)
        preferred = ("data", "datos", "movimientos", "transactions", "balances", "saldos")
        selected = next((n for n in books if balances.normalize(n) in preferred), None)
        if selected is None:            # the first sheet whose layout is recognised
            for name, rows in books.items():
                try:
                    balances.parse_rows(rows)
                    selected = name
                    break
                except Exception:
                    continue
        self._books, self._books_path = books, str(path)
        return {"path": str(path), "name": Path(path).name, "sheets": list(books),
                "selected": selected or next(iter(books), "")}

    def balances_generate(self, sheet, year, options, groups, confirmed=False, out=None) -> dict:
        """options: annual, quarter, quarter_mode, closing, accounts, eur_daily, detail.
        Returns {'warnings'} (when not confirmed yet), {'cancelled'} or {'file'}."""
        import balances as b
        import cbuae_rates
        if not self._books_path:
            raise ValueError("Select an input file.")
        try:
            year = int(year)
        except (TypeError, ValueError):
            raise ValueError("Write the year as a number, e.g. 2022.") from None
        if not 1901 <= year <= 9998:
            raise ValueError("The year must be between 1901 and 9998.")
        options = dict(options or {})
        if not any(options.get(k) for k in ("annual", "quarter", "closing")):
            raise ValueError("Select at least one measure: annual, quarterly or opening/closing balances.")
        records = b.parse_rows(self._books[sheet])
        groups = [{"name": str(g.get("name", "")).strip(), "filters": [str(f).strip() for f in g.get("filters", [])
                                                                       if str(f).strip()]}
                  for g in groups or []]
        try:
            GROUPS_FILE.write_text(json.dumps(groups, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        if b.last_warnings and not confirmed:
            shown = b.last_warnings[:10] + ([f"... and {len(b.last_warnings) - 10} more."]
                                            if len(b.last_warnings) > 10 else [])
            return {"warnings": shown}
        table = cbuae_rates.load()
        rate = lambda currency, day: cbuae_rates.eur_factor(table, currency, day)  # noqa: E731
        try:
            sheets = b.calculate(records, year, options, eur=rate if options.get("eur_daily") else None)
        except cbuae_rates.RatesError as exc:
            raise ValueError(f"EUR sheet: {exc}") from None
        try:
            b.add_filter_sheets(sheets, records, year, groups, rate)
        except cbuae_rates.RatesError as exc:
            raise ValueError(f"Filter sheets: {exc}") from None
        out = out or self._dialogs.save("Save the report", f"Balances_{year}.xlsx",
                                        ("Excel (*.xlsx)", "Excel 97-2003 (*.xls)"))
        if not out:
            return {"cancelled": True}
        if Path(out).resolve() == Path(self._books_path).resolve():
            raise ValueError("Choose another name: the input file is never overwritten.")
        b.export_excel(out, sheets)
        return {"file": str(out)}

    def balances_template(self) -> dict:
        import balances
        path = self._dialogs.save("Input template", "Input_template.xlsx", ("Excel (*.xlsx)",))
        if not path:
            return {"cancelled": True}
        balances.template(path)
        return {"file": path}

    # ================================================================== Anonymize
    def anonymize_pick(self, kind="statements") -> list[dict]:
        if kind == "excel":
            files = self._dialogs.open_files("Select an Excel file to anonymize", ("Excel (*.xls;*.xlsx)",), False)
        else:
            files = self._dialogs.open_files("Select bank statements to anonymize", PDF_TYPES, True)
        return self.describe_files(files, (".pdf", ".csv", ".xls", ".xlsx"))

    def anonymize(self, paths) -> dict:
        from anonymize import anonymize_any
        done, failed = [], []
        for path in paths:
            try:
                done.append(str(anonymize_any(path, PASSWORDS)))
            except Exception as exc:
                failed.append(f"{Path(path).name}: {exc}")
        return {"done": done, "failed": failed}
