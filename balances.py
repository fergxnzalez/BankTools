"""Average balance calculator (engine). Python 3.10+, no external services.

Input: an Excel sheet with one row per balance change. Supported layouts (see INPUT_READERS):
  - Simple 5-column table: Bank, Account, Currency, Date, Balance (Spanish headers also accepted).
Output: an Excel report (values, not formulas).
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

D = Decimal


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFD', str(value or '').lower())
                   if unicodedata.category(c) != 'Mn').strip()


def number(value):
    if value is None or isinstance(value, bool):
        raise ValueError('Missing balance or non-numeric value.')
    if isinstance(value, (int, float, Decimal)):
        result = D(str(value))
    else:
        value = str(value).strip().replace(' ', '').replace(' ', '')
        negative = value.startswith('(') and value.endswith(')')
        if negative:
            value = value[1:-1]
        # Spanish text: 1.234,56; English text: 1,234.56. A single point is a decimal point.
        if ',' in value and '.' in value:
            value = (value.replace('.', '').replace(',', '.') if value.rfind(',') > value.rfind('.')
                     else value.replace(',', ''))
        elif ',' in value:
            value = value.replace(',', '.')
        try:
            result = D(value)
        except InvalidOperation:
            raise ValueError(f'Invalid amount: {value}')
        if negative:
            result = -result
    if not result.is_finite():
        raise ValueError('The amount must be a finite number.')
    return result


def date_value(value):
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y'):
        try:
            return dt.datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f'Invalid date: {value}. Use an Excel date or dd/mm/yyyy.')


def read_excel(path):
    """Returns {sheet name: list of rows (lists of values)}.
    Reads real .xls, .xlsx, and 'Excel' files that are really HTML / XML tables
    (whatever the extension says), using the same reader as the anonymizer."""
    from anonymize import read_any
    path = Path(path)
    if path.suffix.lower() not in ('.xls', '.xlsx'):
        raise ValueError('Select an .xls or .xlsx file.')
    _, sheets = read_any(path)
    result = {}
    for s in sheets:
        rows_n = max((r for r, _ in s['cells']), default=0)
        cols_n = max((c for _, c in s['cells']), default=0)
        rows = [[None] * cols_n for _ in range(rows_n)]
        for (r, c), (value, _fmt, _bold) in s['cells'].items():
            rows[r - 1][c - 1] = value
        result[s['name']] = rows
    return result


# ------------------------------------------------------------------------ input readers

FIVE_COLUMNS = {'bank', 'account', 'currency', 'date', 'balance'}
ALIASES = {
    # Spanish headers (the original template) and other common names
    'banco': 'bank', 'cuenta': 'account', 'moneda': 'currency', 'divisa': 'currency',
    'fecha': 'date', 'saldo': 'balance', 'saldo documento': 'balance', 'saldo final': 'balance',
    'account number': 'account', 'account no': 'account', 'bank name': 'bank',
    'closing balance': 'balance',
}


def _five_columns(rows):
    """Simple table: Bank, Account, Currency, Date, Balance. Returns None if it is not this layout."""
    header = None
    for i, row in enumerate(rows[:30]):
        names = [ALIASES.get(normalize(c), normalize(c)) for c in row]
        if FIVE_COLUMNS.issubset(names):
            header = i
            cols = {n: names.index(n) for n in FIVE_COLUMNS}
            break
    if header is None:
        return None
    parsed = []
    for line, row in enumerate(rows[header + 1:], header + 2):
        if all(v is None or v == '' for v in row):
            continue
        try:
            fields = {name: row[col] if col < len(row) else None for name, col in cols.items()}
            bank = str(fields['bank'] or '').strip()
            account = fields['account']
            if isinstance(account, float) and account.is_integer():
                account = int(account)
            account = str(account or '').strip().lstrip("'")
            currency = str(fields['currency'] or '').strip().upper()
            if not bank or not account or not re.fullmatch(r'[A-Z]{3}', currency):
                raise ValueError('Empty bank/account or invalid currency (use EUR, USD, AED...).')
            parsed.append({'bank': bank, 'account': account, 'currency': currency,
                           'date': date_value(fields['date']), 'balance': number(fields['balance']),
                           'row': line})
        except (ValueError, TypeError) as exc:
            raise ValueError(f'Row {line}: {exc}') from exc
    return parsed


# ---- Accounting program export ("Bank Account | Debit | Credit | Balance" ledger) ----------
# Layout (one block per account, everything in the first 4 columns):
#   Bank Account | Debit | Credit | Balance          <- header (a second header row says "Date")
#   ADCB - 12345678901234 USD [extra text]           <- account: BANK - ACCOUNT CURRENCY
#   Opening Balance as at: 01/01/2022 | 1,000.00     <- Debit column = positive, Credit = negative
#   <Excel date> | debit | credit | balance           <- one row per transaction, running balance
#   Closing Balance as at: 31/12/2022 | 1,500.00
#   ... for the period | net                          <- ignored
# Checks: running balance (previous +/- amount = balance), closing = last balance, no repeats.

TOLERANCE = D('0.005')
CHECK_RUNNING_BALANCE = True   # switched off only in tests with anonymized (random) numbers
last_warnings: list[str] = []  # notes from the last parse_rows() call, shown in the window
RE_ACCOUNT_HEADER = re.compile(r'^(?P<bank>.+?)\s+-\s+(?P<account>.+?)\s+(?P<currency>[A-Z]{3})(?:\s+(?P<extra>.*))?$')
LEDGER_HEADERS = {'bank account': 'label', 'cuenta bancaria': 'label', 'debit': 'debit', 'debe': 'debit',
                  'credit': 'credit', 'haber': 'credit', 'balance': 'balance', 'saldo': 'balance'}
# Optional columns of the longer export (kept for the filter sheets). Keys without spaces or slashes.
LEDGER_DETAILS = {'description': 'description', 'reference': 'reference', 'transactiontype': 'type',
                  'accountcustomersupplier': 'party'}
DETAIL_TITLES = {'description': 'Description', 'reference': 'Reference', 'type': 'Transaction type',
                 'party': 'Account / Customer / Supplier'}
RE_DATE_TEXT = re.compile(r'\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}')


def _ledger_column(cell_value):
    low = normalize(cell_value)
    if low in LEDGER_HEADERS:
        return LEDGER_HEADERS[low]
    if low.startswith('bank account') or low.startswith('cuenta bancaria'):   # e.g. "Bank Account Date"
        return 'label'
    return LEDGER_DETAILS.get(re.sub(r'[\s/]+', '', low))


def _accounting_ledger(rows):
    header = None
    for i, row in enumerate(rows[:40]):
        names = {}
        for j, c in enumerate(row):
            kind = _ledger_column(c)
            if kind and kind not in names:
                names[kind] = j
        if {'label', 'debit', 'credit', 'balance'}.issubset(names):
            header, col = i, names
            break
    if header is None:
        return None

    def cell(row, name):
        j = col[name]
        v = row[j] if j < len(row) else None
        return None if v is None or (isinstance(v, str) and not v.strip()) else v

    blocks, current, problems = [], None, []
    for line, row in enumerate(rows[header + 1:], header + 2):
        label = cell(row, 'label')
        debit, credit, balance = cell(row, 'debit'), cell(row, 'credit'), cell(row, 'balance')
        if label is None and debit is None and credit is None and balance is None:
            continue
        is_date = isinstance(label, (dt.date, dt.datetime)) or (
            isinstance(label, str) and RE_DATE_TEXT.fullmatch(label.strip()))
        if is_date:                                                        # transaction
            if current is None:
                raise ValueError(f'Row {line}: transaction before any account header.')
            if balance is None:
                raise ValueError(f'Row {line}: transaction without balance.')
            if (debit is None) == (credit is None):
                raise ValueError(f'Row {line}: a transaction needs an amount in Debit OR Credit.')
            info = {k: ' '.join(str(cell(row, k) or '').split()) for k in DETAIL_TITLES if k in col}
            current['moves'].append((line, date_value(label), number(debit or 0), number(credit or 0),
                                     number(balance), info))
            continue
        text = ' '.join(str(label or '').split())
        low = normalize(text)
        if low.startswith('opening balance') or low.startswith('closing balance'):
            if current is None:
                raise ValueError(f'Row {line}: "{text}" before any account header.')
            m = re.search(r'(\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})', text)
            if not m:
                raise ValueError(f'Row {line}: no date in "{text}".')
            value = number(debit) if debit is not None else -number(credit) if credit is not None else None
            if value is None:
                # longer export: the amount of these rows is in the 1st column after the label
                # (positive) or in the 2nd one (negative), like Debit / Credit
                first = col['label'] + 1
                for j, sign in ((first, 1), (first + 1, -1)):
                    v = row[j] if j < len(row) else None
                    if v is not None and str(v).strip():
                        value = sign * number(v)
                        break
            if value is None:
                raise ValueError(f'Row {line}: "{text}" without amount.')
            kind = 'opening' if low.startswith('opening') else 'closing'
            if current[kind] is not None:
                raise ValueError(f'Row {line}: second "{kind} balance" for {current["name"]}.')
            current[kind] = (line, date_value(m.group(1)), value)
            continue
        m = RE_ACCOUNT_HEADER.match(text)
        if m and debit is None and credit is None and balance is None and not low.startswith('date'):
            account = m['account'] + (f" {m['extra']}" if m['extra'] else '')
            current = {'line': line, 'bank': m['bank'], 'account': account, 'currency': m['currency'],
                       'name': text, 'opening': None, 'closing': None, 'moves': []}
            blocks.append(current)
            continue
        # anything else ("... for the period", second header line "Date"...) is not needed

    if not blocks:
        return None
    records, seen = [], {}
    for b in blocks:
        where = f'{b["name"]} (row {b["line"]})'
        if b['opening'] is None:
            raise ValueError(f'{where}: missing "Opening Balance as at".')
        key = (b['bank'], b['account'], b['currency'])
        if key in seen:
            seen[key] += 1
            b['account'] = f'{b["account"]} ({seen[key]})'
            last_warnings.append(f'{where}: the same account appears again; it is treated as a separate '
                                 f'account "{b["account"]}". Check the input file.')
        else:
            seen[key] = 1
        line, opening_date, previous = b['opening']
        records.append({'bank': b['bank'], 'account': b['account'], 'currency': b['currency'],
                        'date': opening_date, 'balance': previous, 'row': line})
        # Running balance: previous + debit - credit = balance (or the reverse convention)
        if CHECK_RUNNING_BALANCE and b['moves']:
            fits = {+1: [], -1: []}
            prev = previous
            for line_m, _, deb, cre, bal, _ in b['moves']:
                for sign in (+1, -1):
                    if abs(prev + sign * (deb - cre) - bal) > TOLERANCE:
                        fits[sign].append(f'row {line_m}: {prev} {"+" if sign > 0 else "-"} '
                                          f'({deb} - {cre}) is not {bal}')
                prev = bal
            if fits[+1] and fits[-1]:
                raise ValueError(f'{where}: the balances do not add up: ' + '; '.join(fits[+1][:3]))
        for line_m, date, deb, cre, bal, info in b['moves']:
            records.append({'bank': b['bank'], 'account': b['account'], 'currency': b['currency'],
                            'date': date, 'balance': bal, 'row': line_m,
                            'move': {'debit': deb, 'credit': cre, **info}})
        last = b['moves'][-1][4] if b['moves'] else previous
        if b['closing'] is not None and abs(b['closing'][2] - last) > TOLERANCE:
            raise ValueError(f'{where}: closing balance {b["closing"][2]} (row {b["closing"][0]}) is not '
                             f'the last balance {last}.')
        if b['closing'] is None:
            last_warnings.append(f'{where}: no "Closing Balance" row to check against.')
    return records


# Readers are tried in order; each returns a list of records or None if the layout is not its own.
INPUT_READERS = [_five_columns, _accounting_ledger]


def parse_rows(rows):
    del last_warnings[:]
    for reader in INPUT_READERS:
        parsed = reader(rows)
        if parsed is not None:
            if not parsed:
                raise ValueError('The sheet has no records.')
            return parsed
    raise ValueError('Layout not recognised. Supported: (1) the columns Bank, Account, Currency, Date '
                     'and Balance in the first 30 rows, or (2) the accounting program export '
                     '(Bank Account | Debit | Credit | Balance, one block per account).')


# ------------------------------------------------------------------------ calculation

def movement_dates(records, year):
    """Dates of the movements whose balances are used for 'year' (for the EUR conversion)."""
    start, end = dt.date(year, 1, 1), dt.date(year + 1, 1, 1)
    groups, dates = {}, set()
    for r in records:
        groups.setdefault((r['bank'], r['account'], r['currency']), []).append(r)
    for entries in groups.values():
        prior = [e['date'] for e in entries if e['date'] <= start]
        if prior:
            dates.add(max(prior))
        dates.update(e['date'] for e in entries if start < e['date'] < end)
    return dates


def calculate(records, year, options, eur=None):
    """options: annual, quarter, quarter_mode ('all' or 'last'), closing, accounts, detail.
    eur: optional function (currency, date) -> (factor to EUR, publication date used, source), for the
    'By account (EUR)' sheet: each balance is converted with the rate of the date of its movement."""
    start, end = dt.date(year, 1, 1), dt.date(year + 1, 1, 1)
    edges = [start, dt.date(year, 4, 1), dt.date(year, 7, 1), dt.date(year, 10, 1), end]
    days = [(edges[i + 1] - edges[i]).days for i in range(4)]
    groups = {}
    for record in records:
        key = (record['bank'], record['account'], record['currency'])
        groups.setdefault(key, []).append(record)
    results, detail = [], []
    closing_rates = {}      # currency -> (source, publication used, EUR per unit) for 31 December
    for key, entries in sorted(groups.items()):
        entries = sorted(entries, key=lambda x: (x['date'], x['row']))
        # An account that only exists after the selected year does not belong to that report.
        if entries[0]['date'] >= end:
            continue
        prior = [e for e in entries if e['date'] <= start]
        if not prior:
            raise ValueError(f'{key[0]} / {key[1]} / {key[2]}: missing the balance on 01/01/{year} or '
                             f'earlier. If the account was opened later, add a zero balance on 01/01/{year}.')
        opening = prior[-1]['balance']
        # (from, balance, date of the movement that produced that balance)
        periods = [(start, opening, prior[-1]['date'])]
        # Last record of each day = closing balance; intraday balances are not added up.
        daily = {}
        for e in entries:
            if start < e['date'] < end:
                daily[e['date']] = e['balance']
        periods += [(d, b, d) for d, b in sorted(daily.items())]
        products = [D(0)] * 4
        products_eur = [D(0)] * 4
        euro_values = []
        for i, (date, balance, moved) in enumerate(periods):
            until = periods[i + 1][0] if i + 1 < len(periods) else end
            factor = used = None
            source = ''
            if eur is not None:
                # a zero balance is zero in EUR too: no rate needed (e.g. empty GBP / JPY accounts)
                factor, used, source = (D(0), None, '') if balance == 0 else eur(key[2], moved)
                euro_values.append(balance * factor)
            for j in range(4):
                count = max(0, (min(until, edges[j + 1]) - max(date, edges[j])).days)
                products[j] += balance * count
                if eur is not None:
                    products_eur[j] += balance * factor * count
            row = [*key, date, until - dt.timedelta(days=1), balance, (until - date).days,
                   balance * (until - date).days]
            if eur is not None:
                row += [moved, source, used or moved, factor, balance * factor,
                        balance * factor * (until - date).days]
            detail.append(row)
        result = {'key': key, 'opening': opening, 'closing': periods[-1][1],
                  'quarter': [products[j] / days[j] for j in range(4)],
                  'annual': sum(products) / D((end - start).days)}
        if eur is not None:
            # Closing balance in EUR (Spanish practice): closing balance x the rate of 31 December of the
            # year (or the latest earlier publication), not the rate of the date of its movement.
            closing = periods[-1][1]
            year_end = dt.date(year, 12, 31)
            if closing == 0:
                closing_eur = D(0)
            else:
                factor, used, source = eur(key[2], year_end)
                closing_eur = closing * factor
                if key[2] != 'EUR':
                    closing_rates[key[2]] = (source, used or year_end, factor)
            result['eur'] = {'opening': euro_values[0], 'closing': closing_eur,
                             'quarter': [products_eur[j] / days[j] for j in range(4)],
                             'annual': sum(products_eur) / D((end - start).days)}
        results.append(result)
    if not results:
        raise ValueError('There are no accounts for the selected year.')

    quarters = [3] if options.get('quarter_mode') == 'last' else [0, 1, 2, 3]

    def values(r):
        v = []
        if options['annual']:
            v.append(r['annual'])
        if options['quarter']:
            v.extend(r['quarter'][j] for j in quarters)
        if options['closing']:
            v.extend([r['opening'], r['closing']])
        return v

    labels = []
    if options['annual']:
        labels += ['Annual average balance']
    if options['quarter']:
        labels += [f'Average balance Q{j + 1}' for j in quarters]
    if options['closing']:
        labels += ['Opening balance', 'Closing balance']
    sheets = {}
    summary = [['Currency'] + labels]
    for currency in sorted({r['key'][2] for r in results}):   # each currency on its own: never mixed
        matching = [r for r in results if r['key'][2] == currency]
        summary.append([currency] + [sum(values(r)[i] for r in matching) for i in range(len(labels))])
    sheets['Summary'] = summary
    if eur is not None:
        # Same as Summary, in EUR: each account converted with the rate of each movement date, then the
        # accounts of the same original currency added up. All in EUR, so a total row is added as well.
        summary_eur = [['Currency'] + [f'{l} (EUR)' for l in labels]]
        for currency in sorted({r['key'][2] for r in results}):
            matching = [r for r in results if r['key'][2] == currency]
            summary_eur.append([currency] + [sum(values(r['eur'])[i] for r in matching)
                                             for i in range(len(labels))])
        summary_eur.append(['Total (EUR)'] + [sum(values(r['eur'])[i] for r in results)
                                              for i in range(len(labels))])
        sheets['Summary (EUR)'] = summary_eur
    if options['accounts']:
        sheets['By account'] = [['Bank', 'Account', 'Currency'] + labels] + [
            [*r['key'], *values(r)] for r in results]
    if eur is not None:
        sheets['By account (EUR)'] = [['Bank', 'Account', 'Currency'] + [f'{l} (EUR)' for l in labels]] + [
            [*r['key'], *values(r['eur'])] for r in results]
    if options['detail']:
        head = ['Bank', 'Account', 'Currency', 'From', 'To', 'Balance', 'Days', 'Balance x days']
        if eur is not None:
            head += ['Movement date', 'Rate source', 'Rate publication used', 'EUR per unit', 'Balance EUR',
                     'Balance x days EUR']
        sheets['Balance periods'] = [head] + detail
    sheets['Criteria'] = [
        ['Item', 'Value'], ['Year', year], ['Days in year', (end - start).days],
        ['Days per quarter', ', '.join(map(str, days))],
        ['Method', 'Sum of daily closing balance x days / days in the period.'],
        ['Same day', 'The last record of the day is used, in file order.'],
        ['Start', 'A balance on 1 January or earlier is required.'],
        ['Quarters', 'Only the last quarter (Q4)' if options['quarter'] and len(quarters) == 1
         else 'All quarters' if options['quarter'] else 'Not included'],
        ['Summary', 'Balances of the same currency added up; different currencies are never mixed.'],
        ['Results', 'Values calculated by Python. Generate again if the input changes.']]
    if eur is not None:
        sheets['Criteria'] += [
            ['Summary (EUR)', 'Like Summary, in EUR: the EUR values of By account (EUR) added up by original '
                              'currency, plus a total of all currencies (all in EUR).'],
            ['By account (EUR)', 'Each balance converted to EUR with the official rate of the date of the '
                                 'movement that produced it (the opening balance: the date of its movement).'],
            ['USD to EUR', 'European Central Bank euro reference rate, US dollar/Euro '
                           '(https://www.ecb.europa.eu/stats/eurofxref/): EUR = USD / rate (USD per 1 EUR).'],
            ['AED to EUR', 'Central Bank of the UAE, Foreign Exchange chart, EUR '
                           '(https://centralbank.ae/en/forex-eibor/exchange-rates/): EUR = AED / rate (AED per 1 EUR).'],
            ['EUR accounts', 'Not converted.'],
            ['Closing balance (EUR)', 'Exception: the closing balance is converted with the rate of 31 December '
                                      f'{year} (or the latest earlier publication), not the rate of its movement '
                                      'date. Summary (EUR) adds up these values.'],
            *[[f'Closing rate {cur}', f'{src} {used.strftime("%d/%m/%Y")}: 1 {cur} = {f:.6f} EUR']
              for cur, (src, used, f) in sorted(closing_rates.items())],
            ['Days without rates', 'Weekends / holidays: the latest earlier publication of that source is used '
                                   '(see Balance periods when the detail is included).'],
            ['EUR averages', 'Sum of (balance in EUR x days) / days in the period.']]
    return sheets


# ------------------------------------------------------------------------ filter sheets

def sheet_name(text, used, prefix='Filter '):
    """A valid, unique Excel sheet name (max. 31 characters, without [ ] : * ? / \\)."""
    base = ' '.join((prefix + re.sub(r'[\[\]:*?/\\]', ' ', text)).split())[:31].strip("' ") or 'Filter'
    name, n = base, 2
    while normalize(name) in {normalize(u) for u in used}:
        suffix = f' ({n})'
        name, n = base[:31 - len(suffix)] + suffix, n + 1
    return name


def clean_groups(groups):
    """[{'name': sheet name, 'filters': [texts]}] without empty / repeated filters and without empty groups.
    A plain text (old one-filter-per-line format) becomes a group with one filter, sheet 'Filter <text>'."""
    out = []
    for i, g in enumerate(groups, 1):
        if isinstance(g, str):
            g = {'name': None, 'filters': [g]}
        unique = []
        for text in g.get('filters', []):
            text = ' '.join(str(text).split())
            if text and normalize(text) not in {normalize(u) for u in unique}:
                unique.append(text)
        if unique:
            name = ' '.join(str(g.get('name') or '').split())
            out.append({'name': name, 'filters': unique})
    return out


def add_filter_sheets(sheets, records, year, groups, eur):
    """Adds the filter sheets (one per group) before 'Criteria' and explains them in Criteria."""
    groups = clean_groups(groups)
    new = filter_sheets(records, year, groups, eur, used_names=list(sheets))
    if not new:
        return sheets
    criteria = sheets.pop('Criteria', None)
    sheets.update(new)
    if criteria is not None:
        criteria += [
            ['Filter sheets', 'One sheet per filter group: the transactions of the year whose Account / Customer / '
                              'Supplier contains ANY of the filters of the group (upper/lower case and accents '
                              'ignored). Column "Matched filter" shows which one(s).']]
        criteria += [[f'Sheet "{name}"', ' OR '.join(f'"{f}"' for f in g['filters'])]
                     for name, g in zip(new, groups)]
        criteria += [['Filter EUR', 'Debit EUR / Credit EUR = amount converted with the official rate of the date '
                                    'of the transaction (USD: ECB, AED: CBUAE, EUR not converted; weekends / '
                                    'holidays: the latest earlier publication).']]
        sheets['Criteria'] = criteria
    return sheets


def filter_sheets(records, year, groups, eur, used_names=()):
    """One sheet per filter group: the transactions of 'year' whose Account / Customer / Supplier contains
    any of the group's filters (upper/lower case and accents ignored), each converted to EUR with the
    official rate of its date. eur: function (currency, date) -> (factor, publication used, source)."""
    groups = clean_groups(groups)
    moves = [r for r in records if 'move' in r]
    if groups and not any('party' in r['move'] for r in moves):
        raise ValueError('The filters need the column "Account / Customer / Supplier", and the input '
                         'sheet does not have it (use the accounting export with that column).')
    start, end = dt.date(year, 1, 1), dt.date(year + 1, 1, 1)
    keys = [k for k in DETAIL_TITLES if any(k in r['move'] for r in moves)]
    head = (['Bank', 'Account', 'Currency', 'Date'] + [DETAIL_TITLES[k] for k in keys] +
            ['Matched filter', 'Debit', 'Credit', 'Balance', 'Rate source', 'Rate publication used',
             'EUR per unit', 'Debit EUR', 'Credit EUR'])
    sheets, used = {}, list(used_names)
    for number_, g in enumerate(groups, 1):
        wanted = [(f, normalize(f)) for f in g['filters']]
        rows, total_d, total_c = [head], D(0), D(0)
        for r in sorted(moves, key=lambda x: x['row']):
            if not start <= r['date'] < end:
                continue
            party = normalize(r['move'].get('party', ''))
            matched = [f for f, low in wanted if low in party]
            if not matched:
                continue
            m = r['move']
            factor, used_day, source = eur(r['currency'], r['date'])
            d_eur, c_eur = m['debit'] * factor, m['credit'] * factor
            total_d, total_c = total_d + d_eur, total_c + c_eur
            rows.append([r['bank'], r['account'], r['currency'], r['date']] + [m.get(k, '') for k in keys] +
                        [', '.join(matched), m['debit'] or None, m['credit'] or None, r['balance'], source,
                         used_day or r['date'], factor, d_eur if m['debit'] else None,
                         c_eur if m['credit'] else None])
        if len(rows) == 1:
            rows.append([f'No transactions of {year} contain ' + ' or '.join(f'"{f}"' for f in g['filters']) +
                         ' in Account / Customer / Supplier.'])
        else:
            rows.append(['Total (EUR)'] + [None] * (len(head) - 3) + [total_d, total_c])
        if g['name']:
            name = sheet_name(g['name'], used, prefix='')
        elif len(g['filters']) == 1:
            name = sheet_name(g['filters'][0], used)
        else:
            name = sheet_name(f'Group {number_}', used, prefix='')
        used.append(name)
        sheets[name] = rows
    return sheets


# ------------------------------------------------------------------------ output

def export_excel(path, sheets):
    path = Path(path)

    def safe(value):
        if isinstance(value, D):
            return float(value)
        return value

    if path.suffix.lower() == '.xls':
        import xlwt
        book = xlwt.Workbook()
        header = xlwt.easyxf('font: bold on, colour white; pattern: pattern solid, fore_colour dark_blue;')
        numeric = xlwt.easyxf(num_format_str='#,##0.00;(#,##0.00)')
        datefmt = xlwt.easyxf(num_format_str='DD/MM/YYYY')
        for name, rows in sheets.items():
            if len(rows) > 65536 or max(map(len, rows)) > 256:
                raise ValueError('Too large for .xls. Save as .xlsx.')
            sh = book.add_sheet(name)
            for i, row in enumerate(rows):
                for j, v in enumerate(row):
                    style = (header if i == 0 else datefmt if isinstance(v, dt.date)
                             else numeric if isinstance(v, (int, float, D)) else xlwt.Style.default_style)
                    sh.write(i, j, safe(v), style)
                    sh.col(j).width = min(60, max(18, len(str(rows[0][j])) + 3)) * 256
            sh.set_panes_frozen(True)
            sh.set_horz_split_pos(1)
        book.save(str(path))
        return
    if path.suffix.lower() != '.xlsx':
        raise ValueError('The output must end in .xls or .xlsx.')
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        if len(rows) > 1048576:
            raise ValueError('Too many rows for Excel.')
        sh = book.create_sheet(name)
        sh.sheet_view.showGridLines = False
        precise = {j for j, h in enumerate(rows[0], 1) if 'per unit' in str(h)}
        for i, row in enumerate(rows, 1):
            for j, v in enumerate(row, 1):
                cell = sh.cell(i, j, safe(v))
                if isinstance(v, str):
                    cell.data_type = 's'  # never turn imported text into a formula
                cell.font = Font(name='Calibri', size=11)
                if isinstance(v, dt.date):
                    cell.number_format = 'dd/mm/yyyy'
                elif isinstance(v, (D, float)):
                    cell.number_format = '0.000000' if j in precise else '#,##0.00;(#,##0.00)'
                if i == 1:
                    cell.fill = PatternFill('solid', fgColor='203C59')
                    cell.font = Font(name='Calibri', bold=True, color='FFFFFF')
                    cell.alignment = Alignment(wrap_text=True)
            sh.row_dimensions[i].height = 30 if i == 1 else 22
        for j in range(1, len(rows[0]) + 1):
            width = max(len(str(row[j - 1] if j <= len(row) and row[j - 1] is not None else ''))
                        for row in rows)
            sh.column_dimensions[get_column_letter(j)].width = min(95 if name == 'Criteria' else 30,
                                                                   max(16, width + 2))
        sh.freeze_panes = 'A2'
        sh.auto_filter.ref = sh.dimensions
    book.save(path)


def template(path):
    export_excel(path, {
        'Data': [['Bank', 'Account', 'Currency', 'Date', 'Balance'],
                 ['Example bank', '001234', 'EUR', dt.date(2022, 1, 1), 1000],
                 ['Example bank', '001234', 'EUR', dt.date(2022, 7, 1), 2000]],
        'Instructions': [
            ['Rule', 'Detail'],
            ['Columns', 'Bank, Account, Currency, Date, Balance. One row per balance change.'],
            ['Balance', 'Balance AFTER the transaction; not the transaction amount.'],
            ['Start', 'Include a balance on 1 January or earlier for each account.'],
            ['No transactions', 'One starting row is enough if the balance does not change all year.'],
            ['Same day', 'Keep the order; the last row of a day is its closing balance.'],
            ['Account', 'Store it as TEXT to keep leading zeros.'],
            ['Currency', 'Three-letter code: EUR, USD, AED...'],
            ['Completeness', 'Include every change of the year; omissions cannot be detected automatically.'],
            ['New account', 'Add a zero balance on 1 January if it was opened during the year.']]})
