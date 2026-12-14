"""Create a reader for a new bank with Claude (Anthropic API), seeing ONLY anonymized data.

Rules enforced by this code (not just by convention):
  1. The real PDF is never sent. Only text produced by the anonymizer is sent.
  2. Every piece of client-derived text is checked before sending (verify_client_text):
     every word must be a generic allowed word, a mask (XXXX) or 1-2 letters, and no number of
     5+ digits from the original may appear. If the check fails, NOTHING is sent.
  3. The person sees the anonymized text and must confirm before the first request.
  4. Everything sent is saved in ai_requests/<date>/ so it can be audited.
  5. The code Claude writes is checked (validate_code) before it is run: only text processing
     (re, decimal, datetime... and bancos.comun). No files, no network, no system access.
  6. The new reader is tested first on the anonymized text, then on the real PDF LOCALLY.
     If the real test fails, Claude only receives anonymized error reports.
Generated readers are saved in custom_readers/ (kept by updates) and loaded automatically.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
import traceback
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEY_FILE = HERE / "claude_api_key.txt"
MODEL_FILE = HERE / "claude_model.txt"          # optional: force a model id (ignores the level)
LEVEL_FILE = HERE / "claude_level.txt"          # intelligence level chosen in the window
CUSTOM_DIR = HERE / "custom_readers"
REQUESTS_DIR = HERE / "ai_requests"
API = "https://api.anthropic.com/v1"
API_VERSION = "2023-06-01"
FALLBACK_MODEL = "claude-opus-5-5"
# Intelligence levels: model family (the newest model of that family is used) and fallback id
LEVELS = {
    "fast": ("haiku", "claude-haiku-5-5"),
    "balanced": ("sonnet", "claude-sonnet-5-5"),
    "maximum": ("opus", "claude-opus-5-5"),
    "auto": None,  # balanced for the first attempts, maximum if it still does not work
}
LEVEL_LABELS = {
    "fast": "Fast - Haiku (cheapest, simple statements)",
    "balanced": "Balanced - Sonnet (recommended)",
    "maximum": "Maximum - Opus (most capable, most expensive)",
    "auto": "Automatic - Sonnet first, Opus only if needed",
}
DEFAULT_LEVEL = "balanced"
AUTO_SWITCH_AFTER = 2  # attempts with Sonnet before switching to Opus in "auto"
MAX_ATTEMPTS = 4
MAX_DOCUMENT_CHARS = 250_000


class UnsafeText(Exception):
    """Client-derived text that does not look fully anonymized: it is never sent."""


class UnsafeCode(Exception):
    """Generated code that does something other than reading text."""


class ClaudeError(Exception):
    pass


# ============================================================================ API key and model

def clean_key(text: str) -> str:
    """The key as pasted, without what often comes with it: spaces or line breaks (also inside, when
    it was split in two lines), quotes, an invisible BOM, or 'ANTHROPIC_API_KEY=' / 'x-api-key:'."""
    key = "".join(str(text or "").replace("\ufeff", "").split())
    key = re.sub(r"^(ANTHROPIC_API_KEY=|x-api-key:|Authorization:Bearer|Bearer)", "", key, flags=re.I)
    return key.strip("'\"`")


def key_problem(key: str) -> str:
    """'' if the key looks like an API key, otherwise what is wrong with it."""
    if not key:
        return "No API key saved. Paste it in the Claude tab and press Save key."
    if key.startswith("sk-ant-oat"):
        return ("This is a Claude subscription / Claude Code login token, not an API key. Create an API key "
                "in the Claude Console (console.anthropic.com > API keys) and paste that one.")
    if key.startswith("sk-ant-admin"):
        return ("This is an Admin key; it cannot be used to call Claude. Create a normal API key in the "
                "Claude Console (console.anthropic.com > API keys).")
    if not key.startswith("sk-ant-"):
        return "That does not look like an Anthropic API key (it starts with sk-ant-...)."
    if len(key) < 60:
        return "The key looks incomplete (too short). Copy it again, complete."
    return ""


def load_key() -> str:
    try:
        return clean_key(KEY_FILE.read_text(encoding="utf-8"))
    except OSError:
        return ""


def save_key(key: str) -> None:
    key = clean_key(key)
    problem = key_problem(key)
    if problem:
        raise ValueError(problem)
    KEY_FILE.write_text(key + "\n", encoding="utf-8")
    try:
        KEY_FILE.chmod(0o600)
    except OSError:
        pass


def test_key(key: str | None = None) -> str:
    """Checks the key with a free request (list of models). Returns a message; raises ClaudeError."""
    key = load_key() if key is None else clean_key(key)
    problem = key_problem(key)
    if problem:
        raise ClaudeError(problem)
    _request("/models?limit=1", key, timeout=30)
    return f"The API key ending in ...{key[-4:]} works."


from net import ssl_context  # noqa: E402,F401  (kept here: older code imports it from this module)


SSL_HELP = ("The secure connection to the Claude API could not be verified (SSL certificate). "
            "Install the latest BankTools update (it adds the certificates) with Internet connected. "
            "If it still fails, this network may inspect secure connections (company proxy/antivirus): "
            "ask the IT team to allow api.anthropic.com.")


def _send(path: str, key: str, data, timeout: int, bearer: bool) -> dict:
    # The key goes in "x-api-key" (classic) or "Authorization: Bearer" (current Console keys,
    # e.g. personal keys sk-ant-usr-...). Both are accepted by the API.
    auth = {"Authorization": f"Bearer {key}"} if bearer else {"x-api-key": key}
    req = urllib.request.Request(API + path, data=data, method="POST" if data else "GET", headers={
        **auth, "anthropic-version": API_VERSION, "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
        return json.loads(r.read().decode("utf-8"))


def _request(path: str, key: str, body: dict | None = None, timeout: int = 900) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    try:
        try:
            return _send(path, key, data, timeout, bearer=False)
        except urllib.error.HTTPError as first:
            if first.code != 401:
                raise
            first.read()
            return _send(path, key, data, timeout, bearer=True)     # second way of sending the key
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        if e.code == 401:
            try:
                why = json.loads(detail)["error"]["message"]
            except Exception:
                why = detail.strip()[:200]
            raise ClaudeError(
                f"The API key ending in ...{key[-4:]} was rejected (401: {why}).\n"
                "Usual causes: the key expired, was deleted or disabled in the Claude Console, it was "
                "copied incomplete, or it is not an API key. Create a new key in console.anthropic.com > API keys, "
                "paste it in the Claude tab, press Save key and then Test key.")
        raise ClaudeError(f"Claude API error {e.code}: {detail}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e) or "SSL" in type(getattr(e, "reason", e)).__name__:
            raise ClaudeError(SSL_HELP)
        raise ClaudeError(f"Cannot reach the Claude API (Internet connection?): {e}")


def load_level() -> str:
    try:
        level = LEVEL_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        level = ""
    return level if level in LEVELS else DEFAULT_LEVEL


def save_level(level: str) -> None:
    if level not in LEVELS:
        raise ValueError(f"Unknown level: {level}")
    LEVEL_FILE.write_text(level + "\n", encoding="utf-8")


def _available_models(key: str) -> list[str]:
    try:  # the API lists the newest models first
        return [m.get("id", "") for m in _request("/models?limit=100", key, timeout=30).get("data", [])]
    except ClaudeError:
        return []


def pick_model(key: str, level: str = "maximum", models: list | None = None) -> str:
    """The model forced in claude_model.txt, or the newest model of the level's family."""
    if MODEL_FILE.exists() and MODEL_FILE.read_text(encoding="utf-8").strip():
        return MODEL_FILE.read_text(encoding="utf-8").strip()
    family, fallback = LEVELS.get(level) or LEVELS["maximum"]
    models = _available_models(key) if models is None else models
    found = [m for m in models if family in m]
    return found[0] if found else fallback


def models_for_attempts(key: str, level: str, attempts: int) -> list[str]:
    """Model to use in each attempt (Automatic: Sonnet first, then Opus)."""
    models = _available_models(key)
    if level == "auto":
        cheap, best = pick_model(key, "balanced", models), pick_model(key, "maximum", models)
        return [cheap if i < AUTO_SWITCH_AFTER else best for i in range(attempts)]
    return [pick_model(key, level, models)] * attempts


def ask_claude(key: str, model: str, system: str, messages: list) -> str:
    reply = _request("/messages", key, {"model": model, "max_tokens": 16000, "system": system,
                                        "messages": messages})
    return "".join(b.get("text", "") for b in reply.get("content", []) if b.get("type") == "text")


# ============================================================================ safety: outgoing text

FEEDBACK_WORDS = set("""balance does not match invalid sum withdrawals deposits calculated closing statement
transactions transaction found amount line page row date total expected got accounts account error
exception reader returned movements movement description empty detected detect missing
real document detectar leer false true raised on""".split())
RE_WORD = re.compile(r"[A-Za-zÀ-ÿ]+")


def _allowed_words(extra=()) -> set:
    from anonymize import Anonymizer, _strip_accents
    return {_strip_accents(w.lower()) for w in Anonymizer().allowed} | set(extra)


RE_DIGIT_MASK = re.compile(r"X{8,}")  # long numbers are masked as XXXXXXXX (can be glued to letters)


def _norm(word: str) -> str:
    from anonymize import _strip_accents
    return _strip_accents(word.lower())


def find_unsafe(text: str, original: str, extra_words=(), approved=()) -> list[dict]:
    """Everything in 'text' that does not look anonymized:
       - words that are not generic, not masked (XXXX) and longer than 2 letters,
       - numbers of 5+ digits that also appear in the original, and any number of 8+ digits.
    'approved': words / numbers the person marked as not sensitive (case-insensitive).
    Returns [{"item", "kind": "word"/"number", "count"}], most frequent first."""
    from anonymize import _CAMEL, kept_word
    allowed = _allowed_words(extra_words)
    ok = {_norm(a) for a in approved}
    found: dict[tuple, int] = {}
    for w in RE_WORD.findall(text):
        for piece in RE_DIGIT_MASK.split(w):   # ER + XXXXXXXXX (masked number) -> only "ER" is checked
            if (len(piece) > 2 and set(piece) - set("Xx") and not kept_word(piece, allowed)
                    and not all(set(p) <= set("Xx") or kept_word(p, allowed) for p in _CAMEL.split(piece))
                    and _norm(piece) not in ok):
                found[(piece, "word")] = found.get((piece, "word"), 0) + 1
    long_original = set(re.findall(r"\d{5,}", original))
    for n in re.findall(r"\d{5,}", text):
        if (n in long_original or len(n) >= 8) and n not in ok:
            found[(n, "number")] = found.get((n, "number"), 0) + 1
    return [{"item": i, "kind": k, "count": n}
            for (i, k), n in sorted(found.items(), key=lambda x: (-x[1], x[0][0]))]


def verify_client_text(text: str, original: str, extra_words=(), approved=()) -> str:
    """Raises UnsafeText if something does not look anonymized (and was not approved by the person).
    Returns the text, so it can be used inline."""
    issues = find_unsafe(text, original, extra_words, approved)
    if issues:
        first = issues[0]["item"]
        raise UnsafeText(f"{len(issues)} item(s) do not look anonymized (e.g. {first[0]}{'*' * (len(first) - 1)}). "
                         "Nothing was sent.")
    return text


def mask(item: str) -> str:
    """How an item is hidden by hand: letters -> X/x, digits -> X."""
    return "".join("X" if c.isupper() or c.isdigit() else "x" if c.isalpha() else c for c in item)


def mask_in_text(text: str, item: str) -> str:
    """Replaces every whole occurrence of 'item' (word or number) with its mask."""
    edge = r"[A-Za-zÀ-ÿ]" if not item.isdigit() else r"\d"
    return re.sub(rf"(?<!{edge}){re.escape(item)}(?!{edge})", mask(item), text)


def remember_allowed(words) -> None:
    """Adds words to allowed_words.txt so the anonymizer keeps them next time."""
    from anonymize import EXTRA_WORDS_FILE
    existing = EXTRA_WORDS_FILE.read_text(encoding="utf-8") if EXTRA_WORDS_FILE.exists() else ""
    known = {_norm(l.strip()) for l in existing.splitlines() if l.strip() and not l.startswith("#")}
    new = [w for w in words if w.isalpha() and _norm(w) not in known]
    if new:
        with open(EXTRA_WORDS_FILE, "a", encoding="utf-8") as f:
            f.write(("" if existing.endswith("\n") or not existing else "\n") + "\n".join(new) + "\n")


# ============================================================================ safety: generated code

ALLOWED_IMPORTS = {"re", "decimal", "datetime", "collections", "math", "statistics", "itertools",
                   "functools", "typing", "string", "dataclasses", "bancos.comun", "__future__"}
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "__import__", "input", "breakpoint", "globals",
                   "locals", "vars", "getattr", "setattr", "delattr", "memoryview", "help", "exit", "quit"}


def validate_code(source: str) -> None:
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        raise UnsafeCode(f"Syntax error in the generated code (line {e.lineno}).")
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in ALLOWED_IMPORTS:
                    raise UnsafeCode(f"Import not allowed: {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "") not in ALLOWED_IMPORTS:
                raise UnsafeCode(f"Import not allowed: {'.' * node.level}{node.module}")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES or node.id.startswith("__") and node.id != "__name__":
                raise UnsafeCode(f"Name not allowed: {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise UnsafeCode(f"Attribute not allowed: {node.attr}")
        elif isinstance(node, ast.FunctionDef):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    for needed in ("NOMBRE", "detectar", "leer"):
        if needed not in names:
            raise UnsafeCode(f"The generated reader has no {needed}.")


def extract_code(reply: str) -> str:
    blocks = re.findall(r"```(?:python)?\s*\n(.*?)```", reply, re.S)
    if not blocks:
        raise ClaudeError("Claude did not return a code block.")
    return max(blocks, key=len)


# ============================================================================ testing a reader

_RUNNER = r'''
import json, sys, traceback, importlib.util
sys.path.insert(0, sys.argv[1])
out = {}


def hints(e, tol=0.01):
    """Where and how the balances fail, WITHOUT amounts (they are real): only the kind of problem."""
    res, prev = [], e.saldo_inicial
    if prev is None and e.movimientos and e.movimientos[0].saldo is not None:
        prev = e.movimientos[0].saldo - e.movimientos[0].importe
    for m in e.movimientos:
        if prev is None:
            prev = m.saldo
            continue
        calc = prev + m.importe
        if m.saldo is None:
            prev = calc
            continue
        if abs(calc - m.saldo) > tol:
            if abs(prev - m.importe - m.saldo) <= tol:
                kind = "the amount has the WRONG SIGN (with the opposite sign the balance matches)"
            elif abs(m.saldo - prev) <= tol:
                kind = "the balance did not change, so this row is probably not a transaction (or the balance was taken from another row)"
            else:
                kind = ("the amount does not explain the change of balance: a transaction before it is missing or "
                        "extra, or the amount / balance was taken from the wrong column or line")
            res.append({"where": str(m.donde), "kind": kind})
        prev = m.saldo
    if e.saldo_final is not None and prev is not None and abs(prev - e.saldo_final) > tol:
        res.append({"where": "end of the account", "kind": "the calculated closing balance does not match the "
                    "closing balance of the statement: transactions are missing, extra, or have the wrong sign"})
    return res[:15]


try:
    spec = importlib.util.spec_from_file_location("reader_under_test", sys.argv[2])
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    lines = open(sys.argv[3], encoding="utf-8").read().split("\n")
    from bancos.comun import comprobar
    out["detected"] = bool(mod.detectar("\n".join(lines)))
    out["others"] = [bool(mod.detectar(t)) for t in json.loads(open(sys.argv[4], encoding="utf-8").read())]
    res = mod.leer(lines, None)
    res = res if isinstance(res, list) else [res]
    out["accounts"] = []
    for e in res:
        out["accounts"].append({
            "account": str(e.cuenta), "n": len(e.movimientos),
            "has_balances": e.saldo_inicial is not None or any(m.saldo is not None for m in e.movimientos),
            "errors": comprobar(e),
            "bad_rows": [m.donde for m in e.movimientos if not str(m.descripcion).strip()][:5],
            "hints": hints(e)})
except Exception as exc:
    tb = traceback.extract_tb(exc.__traceback__)
    line = next((f.lineno for f in reversed(tb) if f.filename == sys.argv[2]), None)
    out["exception"] = {"type": type(exc).__name__, "line": line, "message": str(exc)[:300]}
print(json.dumps(out))
'''

OTHER_BANKS = [  # short samples of other layouts: a new reader must NOT claim them
    "Statement of Account\nDate Description Chq/Ref No Value Date Debit Credit Balance\n01/01/2022 BALANCE B/F",
    "STATEMENT OF ACCOUNT\nDate Description Debits Credits Balance\n01-01-2022 BALANCE FORWARD 1,000.00 Cr",
    "Date Description Withdrawal Deposit Balance\n05NOV22 BALANCE BROUGHT FORWARD 1,000.00",
    "2026 Transaction Report\nTransaction Details\nDate Date Number Type Number Citi Private Bank",
]


def run_reader(code_path: Path, lines: list[str], timeout: int = 120) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "lines.txt"
        data.write_text("\n".join(lines), encoding="utf-8")
        others = Path(tmp) / "others.json"
        others.write_text(json.dumps(OTHER_BANKS), encoding="utf-8")
        runner = Path(tmp) / "runner.py"
        runner.write_text(_RUNNER, encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, str(runner), str(HERE), str(code_path), str(data), str(others)],
                               capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"exception": {"type": "Timeout", "line": None, "message": "took too long"}}
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"exception": {"type": "Crash", "line": None, "message": r.stderr[-300:]}}


def check_anonymized_run(res: dict) -> list[str]:
    """Problems of a run on the ANONYMIZED text (balances are random there, so not checked)."""
    if "exception" in res:
        e = res["exception"]
        return [f"The reader raised {e['type']} at line {e['line']}: {e['message']}"]
    problems = []
    if not res.get("detected"):
        problems.append("detectar() returned False for this document.")
    if any(res.get("others", [])):
        problems.append("detectar() also returns True for other banks' layouts: make it more specific.")
    accounts = res.get("accounts", [])
    if not accounts or not sum(a["n"] for a in accounts):
        problems.append("leer() returned no transactions.")
    for a in accounts:
        problems += [x for x in a["errors"] if "invalid date" in x or "No transactions" in x][:10]
        if a["bad_rows"]:
            problems.append(f"Empty descriptions at {a['bad_rows']}.")
    return problems


# ============================================================================ prompt

SYSTEM = """You write Python readers that convert bank statements into transactions for an accounting
program. You only ever receive ANONYMIZED text: names and non-generic words are masked as X/x,
amounts have random digits (so balances will NOT add up in the sample), dates keep year and month
with a random day. Never hardcode values from the sample; write general rules for this layout.
Your reader is then run on the REAL statement on the user's computer, where the balances DO add up.
If it fails there you get explanations without amounts (e.g. "at Page 2, line 84: the amount has the
WRONG SIGN") and the anonymized version of that line: use the line number to find it in the text.

The text comes from pdfplumber page.extract_text(layout=True) (positions kept as spaces), with a
line "===== PÁGINA n =====" before each page. Lines starting with "#" are not part of the PDF.

Write ONE Python module with:
- NOMBRE = "<bank / document name>"
- detectar(texto: str) -> bool: True only for this bank/layout. Use distinctive header texts and
  column names. It must return False for other banks' statements.
- leer(lineas: list[str], ruta_pdf=None) -> Extracto or list[Extracto] (one per account/currency).
  Use ONLY `lineas`; never open files.
Use the helpers from bancos.comun (import them with: from bancos.comun import ...):
{comun}
Rules for the output:
- Movimiento(fecha "DD/MM/YYYY", descripcion, importe Decimal (negative = money out), saldo
  Decimal or None (balance after the transaction, if the statement shows it), donde = where it is,
  e.g. "Page 3, line 12").
- Set Extracto.saldo_inicial / saldo_final when the statement shows opening/closing balances and
  fill Movimiento.saldo when there is a running balance: they are used to check the result.
  If totals are shown, set total_retiros / total_ingresos.
- Do not output opening/closing/brought-forward rows as transactions.
- EVERY row with an amount is a transaction, also when its Balance column is empty (several
  transactions on the same date often show the balance only on the last one) and also when a
  deposit and a withdrawal of the same amount cancel out (e.g. 430.00 in and 430.00 out).
- Time deposit / fixed deposit sections (e.g. "Time Deposits": principal, interest rate, maturity)
  are NOT accounts and NOT transactions: skip them completely.
- Multi-line descriptions: join them. Skip page headers, footers and legal text.
- If something cannot be understood, add an English message to Extracto.avisos (this blocks the CSV)
  rather than guessing.
- Allowed imports only: re, decimal, datetime, collections, math, statistics, itertools, functools,
  typing, string, dataclasses, and bancos.comun. No file, network or system access, no getattr/eval,
  no names or attributes starting with "_".
Example of an existing reader (another bank), for style:
{example}
Reply with the complete module in ONE ```python code block. After it, two short lines explaining the
layout you found."""


def _system_prompt() -> str:
    comun = (HERE / "bancos" / "comun.py").read_text(encoding="utf-8")
    comun = comun.split("# --------------------------------------------------------------------------- PDF con contraseña")[0]
    example = (HERE / "bancos" / "adcb.py").read_text(encoding="utf-8").replace("from .comun", "from bancos.comun")
    return SYSTEM.replace("{comun}", comun).replace("{example}", example)


# ============================================================================ main flow

def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return (s or "bank")[:40]


def prepare(pdf_path, passwords=()):
    """Local step: real text + anonymized text (verified). Nothing is sent here."""
    import statements
    from anonymize import Anonymizer
    real = statements.extract_lines(Path(pdf_path), passwords)
    if not any(l.strip() for l in real if not l.startswith("=====")):
        raise ValueError("This PDF has no text (scanned image). It cannot be anonymized as text, "
                         "so it cannot be sent to Claude.")
    anon = Anonymizer()
    lines = [anon.text(l.rstrip()) if l.strip() and not l.startswith("=====") else l.rstrip() for l in real]
    text = "\n".join(lines)
    if len(text) > MAX_DOCUMENT_CHARS:
        cut = text[:MAX_DOCUMENT_CHARS]
        lines = cut.split("\n")[:-1] + ["# (document cut here: too long)"]
        text = "\n".join(lines)
    return real, lines, anon, find_unsafe(text, "\n".join(real))


def can_fix(module) -> str:
    """'' if Claude can fix this reader, otherwise why not."""
    import bank_registry
    if not hasattr(module, "leer") or not hasattr(module, "detectar"):
        return "This reader reads the bank's CSV files; it cannot be fixed with Claude here."
    try:
        validate_code(bank_registry.reader_source(module))
    except UnsafeCode:
        return ("This reader opens the PDF directly (scanned pages / OCR), so Claude cannot fix it from "
                "the anonymized text. Send the _ERRORS.txt file to the BankTools developer.")
    return ""


def prepare_complaint(text: str, anon) -> str:
    """The problem described by the client, anonymized like the document (it can contain names or
    amounts). Shown in the review window before anything is sent."""
    from anonymize import Anonymizer
    a = Anonymizer()
    a.memory = anon.memory
    a.allowed |= FEEDBACK_WORDS | COMPLAINT_WORDS
    return " ".join(a.text(" ".join(str(text).split())).split())


COMPLAINT_WORDS = set("""missing transaction transactions row rows wrong sign amount amounts date dates description
descriptions account accounts currency balance balances page pages line lines first last duplicated duplicate
not recognised recognized detected only some all is are the a an of in on at with without should be
negative positive debit credit deposit withdrawal opening closing interest fee fees year month day cut
truncated joined split two one name empty too long short has have had was were it its this that these
there appears appear shows show shown instead missing wrong reads read but and or not no every each same
twice once more less than from to for by after before total totals number numbers text column columns
statement statements currencies merged separate separated mixed""".split())
COMPLAINT_PREFIX = "# Problem reported by the user: "
HINT_WORDS = set("""real document at amount has wrong sign with opposite matches did change so row probably
transaction taken from another explain before it missing extra or column line that in anonymized text end
account calculated closing statement are have raised returned no false detectar leer this of""".split())


def generate_reader(pdf_path, real_lines, anon_lines, anon, key, log=print, ask=None, model=None,
                    max_attempts=MAX_ATTEMPTS, level=None, approved=(), fix=None) -> tuple[Path, dict]:
    """Asks Claude for a reader until it works on the anonymized text AND on the real text (locally).
    'ask' (optional) is called to send each request: ask(system, messages) -> reply text.
    fix (optional) = {'module': reader to correct, 'complaint': anonymized problem}: Claude gets the
    current reader and returns it corrected; the old version is kept in custom_readers/backups/."""
    from anonymize import Anonymizer
    original = "\n".join(real_lines)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    folder = REQUESTS_DIR / stamp
    folder.mkdir(parents=True, exist_ok=True)
    feedback_anon = Anonymizer()
    feedback_anon.memory = anon.memory            # same fake numbers as in the anonymized document
    feedback_anon.allowed |= FEEDBACK_WORDS | {_norm(a) for a in approved}

    def safe(text: str) -> str:  # any text that may contain real data -> anonymized + verified
        # 12500.00 -> 12,500.00 so the fake digits match the ones in the anonymized document
        text = re.sub(r"(?<![\d,.])(-?)(\d{4,})\.(\d{2})(?!\d)",
                      lambda m: f"{m.group(1)}{int(m.group(2)):,}.{m.group(3)}", text)
        return verify_client_text(feedback_anon.text(text), original, FEEDBACK_WORDS, approved)

    if ask is None:
        level = level or load_level()
        plan = [model] * max_attempts if model else models_for_attempts(key, level, max_attempts)
        log(f"Intelligence level: {LEVEL_LABELS.get(level, level)}")
        used = {"n": 0}

        def ask(system, messages):
            current = plan[min(used["n"], len(plan) - 1)]
            if used["n"] == 0 or current != plan[used["n"] - 1]:
                log(f"  Model: {current}")
            used["n"] += 1
            return ask_claude(key, current, system, messages)

    system = _system_prompt()
    document = verify_client_text("\n".join(anon_lines), original, approved=approved)
    if approved:
        log(f"Sent as approved by the user (not sensitive): {len(set(approved))} item(s).")
    keep_name = None
    if fix:
        import bank_registry
        keep_name = bank_registry.bank_key(fix["module"].NOMBRE)
        current = bank_registry.reader_source(fix["module"])
        complaint = verify_client_text(fix.get("complaint") or "", original,
                                       FEEDBACK_WORDS | COMPLAINT_WORDS, approved)
        messages = [{"role": "user", "content": "Anonymized statement text:\n\n" + document +
                     "\n\nThis is the CURRENT reader used for this layout:\n```python\n" + current +
                     "```\nProblem reported by the user (anonymized): " + (complaint or "(not described)") +
                     f"\n\nFix the reader. Keep NOMBRE = \"{keep_name}\" and keep everything that already "
                     "works. Return the complete corrected module."}]
    else:
        messages = [{"role": "user", "content": "Anonymized statement text:\n\n" + document +
                     "\n\nWrite the reader for this layout."}]
    CUSTOM_DIR.mkdir(exist_ok=True)
    for attempt in range(1, max_attempts + 1):
        (folder / f"sent_{attempt}.txt").write_text(messages[-1]["content"], encoding="utf-8")
        log(f"Attempt {attempt}: asking Claude (only anonymized text is sent)...")
        reply = ask(system, messages)
        (folder / f"reply_{attempt}.txt").write_text(reply, encoding="utf-8")
        messages.append({"role": "assistant", "content": reply})
        problems = []
        try:
            code = extract_code(reply)
            validate_code(code)
        except (ClaudeError, UnsafeCode) as e:
            problems = [str(e)]
            code = None
        if code:
            name = re.search(r"^NOMBRE\s*=\s*['\"](.+?)['\"]", code, re.M)
            target = CUSTOM_DIR / f"{slug(keep_name or (name.group(1) if name else 'bank'))}.py"
            if fix and Path(getattr(fix["module"], "__file__", "")).parent == CUSTOM_DIR:
                target = Path(fix["module"].__file__)          # same file: it is replaced
            candidate = folder / f"reader_{attempt}.py"
            candidate.write_text(code, encoding="utf-8")
            problems = [_strip_paths(p) for p in check_anonymized_run(run_reader(candidate, anon_lines))]
            if keep_name and (not name or name.group(1) != keep_name):
                problems.insert(0, f'Keep NOMBRE = "{keep_name}".')
            if not problems:
                log("  Works on the anonymized text. Testing on the real PDF here (nothing is sent)...")
                real = run_reader(candidate, real_lines)
                raw, clean = _real_problems(real, anon_lines)
                problems = raw + clean
                if not problems:
                    if target.exists():
                        import bank_registry
                        copy = bank_registry.backup(target)
                        log(f"  Previous version kept in custom_readers/backups/{copy.name}")
                    target.write_text(code, encoding="utf-8")
                    log(f"  Works on the real PDF. Reader saved: custom_readers/{target.name}")
                    return target, real
                # real data -> anonymized; explanations (anonymized lines) are only verified
                problems = [safe(p) for p in raw] + [verify_client_text(c, original, FEEDBACK_WORDS | HINT_WORDS,
                                                                        approved) for c in clean]
        for p in problems[:15]:
            log(f"  Problem: {p}")
        if attempt == max_attempts:
            break
        messages.append({"role": "user", "content": "The reader does not work yet. Problems found "
                         "(any values are anonymized like the document):\n- " + "\n- ".join(problems[:30]) +
                         "\n\nReturn the complete corrected module."})
    raise ClaudeError(f"No working reader after {max_attempts} attempts. The requests and replies are "
                      f"in ai_requests/{stamp} (anonymized only).")


def _strip_paths(text: str) -> str:
    """Local folders (they can contain the user name) are never sent."""
    for p in sorted({str(HERE), str(Path.home()), tempfile.gettempdir()}, key=len, reverse=True):
        text = text.replace(p, "<folder>")
    return re.sub(r"(?:[A-Za-z]:\\|/)(?:[^\s'\"]+[\\/])+", "<folder>/", text)


RE_LINE_NO = re.compile(r"line\s+(\d+)", re.I)


def _real_problems(res: dict, anon_lines=None):
    """Problems of the run on the REAL text -> (problems that still contain real values and must be
    anonymized, explanations that contain no real values). Balance errors are NOT sent with their
    amounts (the anonymized amounts are random, so Claude could not do anything with them): instead
    the kind of problem and the ANONYMIZED line where it is. Exception messages are not used."""
    if "exception" in res:
        e = res["exception"]
        return [], [f"On the real document the reader raised {e['type']} at line {e['line']}."]
    raw, clean = [], []
    if not res.get("detected"):
        clean.append("On the real document detectar() returned False.")
    if not any(a["n"] for a in res.get("accounts", [])):
        clean.append("On the real document leer() returned no transactions.")
    for a in res.get("accounts", []):
        for h in a.get("hints", []):
            text = f"Real document: at {h['where']}: {h['kind']}."
            m = RE_LINE_NO.search(h["where"])
            if m and anon_lines and 0 < int(m.group(1)) <= len(anon_lines):
                text += f" That line in the anonymized text: \"{anon_lines[int(m.group(1)) - 1].strip()[:160]}\""
            clean.append(text)
        raw += [x for x in a["errors"] if "balance does not match" not in x
                and "closing balance" not in x][:10]
    return raw, clean


# ============================================================================ loading saved readers

def load_custom_readers() -> list:
    """Generated readers in custom_readers/ (checked again before loading)."""
    import importlib.util
    readers = []
    if not CUSTOM_DIR.exists():
        return readers
    for path in sorted(CUSTOM_DIR.glob("*.py")):
        try:
            validate_code(path.read_text(encoding="utf-8"))
            spec = importlib.util.spec_from_file_location(f"custom_readers.{path.stem}", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.NOMBRE = f"{mod.NOMBRE} (custom)"
            readers.append(mod)
        except Exception as e:  # a broken custom reader must not stop the program
            print(f"    Custom reader {path.name} ignored: {type(e).__name__}")
    return readers
