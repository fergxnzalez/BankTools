"""Library tree for the web window: the same rows as the Tk Library tab, as plain data (JSON).

build() returns (nodes, entries_by_node):
  nodes = [{'id', 'label', 'rows', 'net', 'period', 'sage', 'tags', 'check', 'leaf', 'children': [...]}]
  entries_by_node = {node id: [library entries under that node]}  (kept by the Api, so the page only
  sends node ids back when the person selects something).
No tkinter here: it is also used by the tests.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

GROUPS = {"bank": "Bank › Account › Year › Month", "year": "Year › Month › Bank › Account",
          "tag": "Tag › Bank › Account › Year › Month"}
SORTABLE = ("label", "rows", "net", "period", "sage", "tags", "check")


def check_text(lib, key, chosen, children, problems, by_account) -> str:
    """Warnings of an account: months missing between its first and last month, and PDFs of that
    account in the Problems list (same text as the Tk Library)."""
    if not children or not isinstance(key, dict):
        return ""
    accounts = {(e["bank"], e["account"]) for e in chosen}
    warnings = []
    for bank, account in accounts:
        entries = [e for e in chosen if e["bank"] == bank and e["account"] == account]
        if "account" in key and "year" not in key and "month" not in key:
            entries = by_account.get((bank, account), entries)
        gap = lib.missing_months(entries) if "month" not in key else []
        failed = [p for p in problems if p.get("bank") == bank and account in p.get("accounts", [])]
        if gap or failed:
            warnings.append((account, gap, failed))
    if not warnings:
        return ""
    if len(accounts) > 1:
        return f"⚠ {len(warnings)} account(s) to check"
    _, gap, failed = warnings[0]
    parts = []
    if failed:
        parts.append(f"{len(failed)} PDF(s) in Problems")
    if gap:
        parts.append("missing " + ", ".join(gap[:3]) + (" ..." if len(gap) > 3 else ""))
    return "⚠ " + "; ".join(parts)


def build(lib, group="bank", newest_first=True, search="", sort_col=None, sort_rev=False, problems=None):
    """The whole tree (see the module docstring). 'lib' is the library module."""
    if problems is None:
        try:
            import bank_registry
            problems = bank_registry.problems()
        except Exception:
            problems = []
    group = group if group in GROUPS else "bank"
    data = lib.tree(group, newest_first, search)
    everything = lib.entries()                       # ONE read of the index for the whole tree
    position = {e["id"]: i for i, e in enumerate(everything)}
    by_account: dict = {}
    for e in everything:
        by_account.setdefault((e["bank"], e["account"]), []).append(e)
    searching = bool(str(search or "").strip())
    entries_by_node: dict = {}
    counter = [0]

    def entries_of(key, children):
        if searching:                                # hidden entries of the node count too
            return [e for e in everything if lib._matches(e, key)]
        return sorted(lib.leaves(children), key=lambda e: position.get(e["id"], 0))

    def add(items):
        nodes = []
        for label, key, children in items:
            chosen = [key] if not children else entries_of(key, children)
            if not chosen:
                continue
            first = min(e["first"] for e in chosen)
            last = max(e["last"] for e in chosen)
            done = sum(1 for e in chosen if e.get("sage"))
            if not children:
                sage = f"✓ {chosen[0]['sage']}" if chosen[0].get("sage") else ""
            else:
                sage = "✓ all" if done == len(chosen) else f"{done}/{len(chosen)}" if done else ""
            net = sum(D(e["net"]) for e in chosen)
            counter[0] += 1
            node_id = f"n{counter[0]}"
            entries_by_node[node_id] = chosen
            node = {"id": node_id, "label": label, "leaf": not children,
                    "rows": sum(e["rows"] for e in chosen), "net": f"{net:,.2f}", "net_value": float(net),
                    "period": f"{dt.date.fromisoformat(first):%d/%m/%Y} – {dt.date.fromisoformat(last):%d/%m/%Y}",
                    "first": first, "sage": sage, "sage_share": done / len(chosen),
                    "tags": ", ".join(sorted({t for e in chosen for t in e.get("tags", [])})),
                    "check": check_text(lib, key, chosen, children, problems, by_account),
                    "path": _path_key(key)}
            node["children"] = add(children)
            nodes.append(node)
        if sort_col in SORTABLE:
            field = {"label": lambda n: n["label"].lower(), "net": lambda n: n["net_value"],
                     "period": lambda n: n["first"], "sage": lambda n: n["sage_share"]}.get(
                sort_col, lambda n: n[sort_col])
            nodes.sort(key=field, reverse=bool(sort_rev))
        return nodes

    nodes = add(data)
    return nodes, entries_by_node


def used_columns(nodes) -> dict:
    """Tags / Check columns are only shown when something is in them."""
    used = {"tags": False, "check": False}

    def scan(items):
        for n in items:
            used["tags"] |= bool(n["tags"])
            used["check"] |= bool(n["check"])
            scan(n["children"])
    scan(nodes)
    return used


def _path_key(key) -> str:
    """Stable name of a node (to keep the same branches open after a refresh)."""
    if isinstance(key, dict) and "sha1" in key:
        return key["id"]
    if isinstance(key, dict):
        return "|".join(f"{k}={key[k]}" for k in sorted(key))
    return str(key)
