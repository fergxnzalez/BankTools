"""Automatic checks. Run:  py tests.py   (or .venv\\Scripts\\python tests.py)"""
import datetime as dt
import re
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

import balances
from balances import calculate, export_excel, number, parse_rows, read_excel

import bank_registry  # noqa: E402
bank_registry.STATUS_FILE = Path(tempfile.mkdtemp()) / 'banks_status.json'   # never the real one
import library  # noqa: E402
_LIB_TMP = Path(tempfile.mkdtemp())
library.DEFAULT_ROOT, library.LOCATION_FILE = _LIB_TMP / 'library', _LIB_TMP / 'library_location.txt'
library.ENABLED_FILE = _LIB_TMP / 'library_off.txt'

OPTIONS = dict(annual=True, quarter=True, quarter_mode='all', closing=True, accounts=True, detail=True)


def records(rows, header=('Bank', 'Account', 'Currency', 'Date', 'Balance')):
    return parse_rows([list(header)] + rows)


class CalculationTests(unittest.TestCase):
    def test_same_day_and_leap_year(self):
        data = records([['B', '001', 'EUR', '01/01/2024', 100], ['B', '001', 'EUR', '01/07/2024', 1000],
                        ['B', '001', 'EUR', '01/07/2024', 200]])
        result = calculate(data, 2024, OPTIONS)
        row = result['By account'][1]
        self.assertEqual(row[3], (D(100) * 182 + D(200) * 184) / 366)
        self.assertEqual(row[4:8], [100, 100, 200, 200])
        self.assertEqual(sum(r[6] for r in result['Balance periods'][1:]), 366)

    def test_spanish_headers_still_work(self):
        data = records([['B', '1', 'EUR', '01/01/2022', 50]], ('Banco', 'Cuenta', 'Moneda', 'Fecha', 'Saldo'))
        self.assertEqual(data[0]['balance'], 50)

    def test_missing_opening(self):
        with self.assertRaisesRegex(ValueError, 'missing the balance'):
            calculate(records([['B', '001', 'EUR', '02/01/2022', 100]]), 2022, OPTIONS)

    def test_prior_balance_and_negative(self):
        r = calculate(records([['B', '1', 'EUR', '31/12/2021', -100]]), 2022, OPTIONS)
        self.assertEqual(r['Summary'][1][1], -100)

    def test_currencies_summed_never_mixed(self):
        data = records([['B', '1', 'AED', '01/01/2022', 100], ['B', '2', 'AED', '01/01/2022', 250],
                        ['B', '3', 'USD', '01/01/2022', 1000]])
        r = calculate(data, 2022, OPTIONS)
        self.assertEqual([row[:2] for row in r['Summary'][1:]], [['AED', 350], ['USD', 1000]])

    def test_only_last_quarter(self):
        data = records([['B', '1', 'EUR', '01/01/2022', 100], ['B', '1', 'EUR', '01/11/2022', 400]])
        r = calculate(data, 2022, dict(OPTIONS, quarter_mode='last'))
        head = r['By account'][0]
        self.assertEqual(head, ['Bank', 'Account', 'Currency', 'Annual average balance', 'Average balance Q4',
                                'Opening balance', 'Closing balance'])
        self.assertEqual(r['By account'][1][4], (D(100) * 31 + D(400) * 61) / 92)
        self.assertIn(['Quarters', 'Only the last quarter (Q4)'], r['Criteria'])

    def test_small_output(self):
        opts = dict(annual=True, quarter=False, closing=False, accounts=False, detail=False)
        r = calculate(records([['B', '1', 'EUR', '01/01/2022', 100]]), 2022, opts)
        self.assertEqual(set(r), {'Summary', 'Criteria'})
        self.assertEqual(r['Summary'][1], ['EUR', 100])

    def test_numbers_and_rates(self):
        self.assertEqual(number('1.234,56'), D('1234.56'))
        self.assertEqual(number('1,234.56'), D('1234.56'))
        with self.assertRaises(ValueError):
            number(None)
        with self.assertRaises(ValueError):
            number('NaN')

    def test_excel_roundtrip_xlsx(self):
        table = {'Data': [['Bank', 'Account', 'Currency', 'Date', 'Balance'],
                          ['B', '001234', 'EUR', dt.date(2022, 1, 1), D('10.25')]]}
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'test.xlsx'
            export_excel(p, table)
            r = parse_rows(read_excel(p)['Data'])
            self.assertEqual(r[0]['account'], '001234')
            self.assertEqual(r[0]['balance'], D('10.25'))
            self.assertEqual(r[0]['date'], dt.date(2022, 1, 1))

    def test_excel_roundtrip_xls(self):
        try:
            import xlrd, xlwt  # noqa: F401
        except ImportError:
            self.skipTest('xlrd/xlwt not installed')
        table = {'Data': [['Bank', 'Account', 'Currency', 'Date', 'Balance'],
                          ['B', '001234', 'EUR', dt.date(2022, 1, 1), D('10.25')]]}
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'test.xls'
            export_excel(p, table)
            r = parse_rows(read_excel(p)['Data'])
            self.assertEqual((r[0]['account'], r[0]['balance'], r[0]['date']),
                             ('001234', D('10.25'), dt.date(2022, 1, 1)))

    def test_html_disguised_as_xls(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'export.xls'
            p.write_text('<table><tr><td>Bank</td><td>Account</td><td>Currency</td><td>Date</td>'
                         '<td>Balance</td></tr><tr><td>B</td><td>01</td><td>EUR</td><td>01/01/2022</td>'
                         '<td>1.234,56</td></tr></table>', encoding='utf-8')
            r = parse_rows(next(iter(read_excel(p).values())))
            self.assertEqual(r[0]['balance'], D('1234.56'))


def ledger_rows(closing='1300', middle_balance=1100):
    """Accounting program export layout (same shape as the real file)."""
    d = dt.datetime
    return [[None] * 4] * 8 + [
        ['Bank Account', 'Debit', 'Credit', 'Balance'], ['Date', None, None, None],
        ['ADCB - 12345678901234 USD', None, None, None],
        ['Opening Balance as at: 01/01/2022', 1000.0, None, None],
        [d(2022, 3, 1), None, 100.0, 900.0],
        [d(2022, 7, 1), 200.0, None, middle_balance],
        [d(2022, 10, 1), 200.0, None, 1300.0],
        ['Closing Balance as at: 31/12/2022', float(closing), None, None],
        ['Movement for the period', 300.0, None, None],
        ['SC PRIORITY - 01234567890 EUR CALL', None, None, None],
        ['Opening Balance as at: 01/01/2022', None, 50.0, None],     # credit side = negative
        [d(2022, 7, 1), 150.0, None, 100.0],
        ['Closing Balance as at: 31/12/2022', 100.0, None, None]]


class LedgerTests(unittest.TestCase):
    def test_accounting_export(self):
        import balances
        recs = parse_rows(ledger_rows())
        self.assertEqual(balances.last_warnings, [])
        usd = [(r['date'], r['balance']) for r in recs if r['currency'] == 'USD']
        self.assertEqual(usd[0], (dt.date(2022, 1, 1), 1000))
        self.assertEqual(usd[-1], (dt.date(2022, 10, 1), 1300))
        eur = [r for r in recs if r['currency'] == 'EUR']
        self.assertEqual((eur[0]['bank'], eur[0]['account'], eur[0]['balance']),
                         ('SC PRIORITY', '01234567890 CALL', -50))
        r = calculate(recs, 2022, OPTIONS)
        usd_row = next(x for x in r['By account'] if x[2] == 'USD')
        self.assertEqual(usd_row[3], (D(1000) * 59 + D(900) * 122 + D(1100) * 92 + D(1300) * 92) / 365)

    def test_accounting_export_errors(self):
        with self.assertRaisesRegex(ValueError, 'do not add up'):
            parse_rows(ledger_rows(middle_balance=1150))
        with self.assertRaisesRegex(ValueError, 'closing balance'):
            parse_rows(ledger_rows(closing='1299'))

    def test_repeated_account_warning(self):
        import balances
        rows = ledger_rows()
        parse_rows(rows + rows[10:17])
        self.assertEqual(len(balances.last_warnings), 1)


class CbuaeRatesTests(unittest.TestCase):
    def test_included_rates(self):
        import cbuae_rates as cb
        rates = cb.load()
        days = sorted(rates['CBUAE'])
        self.assertEqual((days[0], days[-1], len(days)), ('2018-04-18', '2026-11-12', 2230))
        self.assertEqual(rates['CBUAE']['2026-11-11']['EUR'], '4.075574')     # CBUAE table of that day
        ecb = sorted(rates['ECB'])
        self.assertEqual((ecb[0], ecb[-1], len(ecb)), ('1999-01-04', '2026-11-12', 7135))
        self.assertEqual(cb.currencies(rates), ['AED', 'EUR', 'USD'])
        # USD: ECB. Saturday 2018-04-21 -> Friday 20/04 publication (1.2309 USD per EUR)
        self.assertEqual(cb.eur_factor(rates, 'USD', dt.date(2018, 4, 21)),
                         (1 / D('1.2309'), dt.date(2018, 4, 20), 'ECB'))
        # 01/01/2022 (holiday) -> 31/12/2021 = 1.1326: 100 USD = 88.29 EUR
        f, used, src = cb.eur_factor(rates, 'USD', dt.date(2022, 1, 1))
        self.assertEqual((round(100 * f, 2), used), (D('88.29'), dt.date(2021, 12, 31)))
        self.assertEqual(cb.eur_factor(rates, 'AED', dt.date(2026, 11, 12))[:3:2], (1 / D('4.07467'), 'CBUAE'))
        self.assertEqual(cb.eur_factor(rates, 'EUR', dt.date(2030, 1, 1)), (1, None, ''))
        self.assertIn('ECB', cb.coverage(rates))

    def test_clear_errors(self):
        import cbuae_rates as cb
        rates = cb.load()
        with self.assertRaisesRegex(cb.RatesError, 'no official rates for GBP'):
            cb.eur_factor(rates, 'GBP', dt.date(2022, 1, 5))
        with self.assertRaisesRegex(cb.RatesError, 'No CBUAE rate for 2018-01-02'):
            cb.eur_factor(rates, 'AED', dt.date(2018, 1, 2))
        with self.assertRaisesRegex(cb.RatesError, 'No ECB USD rate for 2030-01-02'):
            cb.eur_factor(rates, 'USD', dt.date(2030, 1, 2))

    def test_weekend_uses_previous_publication(self):
        import cbuae_rates as cb
        rates = {'CBUAE': {'2022-01-07': {'EUR': '4.1'}}, 'ECB': {'2022-01-07': '1.25'}}
        self.assertEqual(cb.eur_factor(rates, 'USD', dt.date(2022, 1, 9)), (D('0.8'), dt.date(2022, 1, 7), 'ECB'))
        self.assertEqual(cb.eur_factor(rates, 'AED', dt.date(2022, 1, 9)),
                         (1 / D('4.1'), dt.date(2022, 1, 7), 'CBUAE'))


class EurSheetTests(unittest.TestCase):
    def test_by_account_eur_uses_movement_date_rates(self):
        from balances import movement_dates
        data = records([['B', '1', 'USD', '31/12/2021', 100], ['B', '1', 'USD', '01/07/2022', 300],
                        ['B', '2', 'EUR', '01/01/2022', 50]])
        factors = {dt.date(2021, 12, 31): D('0.9'), dt.date(2022, 7, 1): D('0.8'), dt.date(2022, 12, 31): D('0.85')}
        self.assertEqual(movement_dates(data, 2022), {dt.date(2021, 12, 31), dt.date(2022, 7, 1), dt.date(2022, 1, 1)})

        def eur(currency, day):
            return (D(1), None, '') if currency == 'EUR' else (factors[day], day, 'ECB')
        r = calculate(data, 2022, OPTIONS, eur=eur)
        self.assertEqual(list(r), ['Summary', 'Summary (EUR)', 'By account', 'By account (EUR)', 'Balance periods',
                                   'Criteria'])
        usd = next(x for x in r['By account (EUR)'][1:] if x[2] == 'USD')
        self.assertEqual(usd[3], (D(100) * D('0.9') * 181 + D(300) * D('0.8') * 184) / 365)   # annual EUR
        # opening: rate of its movement date; closing: rate of 31 December of the year
        self.assertEqual(usd[-2:], [D(100) * D('0.9'), D(300) * D('0.85')])
        self.assertEqual(r['By account (EUR)'][0][3], 'Annual average balance (EUR)')
        eur_row = next(x for x in r['By account (EUR)'][1:] if x[2] == 'EUR')
        self.assertEqual(eur_row[3:], next(x for x in r['By account'][1:] if x[2] == 'EUR')[3:])
        # Summary (EUR): same shape as Summary, EUR values by currency + total
        s = r['Summary (EUR)']
        self.assertEqual(s[0], ['Currency'] + [h + ' (EUR)' for h in r['Summary'][0][1:]])
        self.assertEqual([x[0] for x in s[1:]], [x[0] for x in r['Summary'][1:]] + ['Total (EUR)'])
        self.assertEqual(next(x for x in s if x[0] == 'USD')[1:], usd[3:])
        self.assertEqual(next(x for x in s if x[0] == 'EUR')[1:], eur_row[3:])
        self.assertEqual(s[-1][1:], [a + b for a, b in zip(usd[3:], eur_row[3:])])
        self.assertEqual(r['Balance periods'][0][-6:], ['Movement date', 'Rate source', 'Rate publication used',
                                                         'EUR per unit', 'Balance EUR', 'Balance x days EUR'])


class ClosingBalanceDecemberTests(unittest.TestCase):
    def test_closing_uses_31_december_rate(self):
        import cbuae_rates as cb
        table = cb.load()
        data = records([['B', '1', 'USD', '01/01/2022', 500], ['B', '1', 'USD', '01/07/2022', 1000],
                        ['B', '2', 'USD', '01/01/2022', 200],
                        ['B', '3', 'AED', '01/01/2022', 3919.005], ['B', '4', 'EUR', '01/01/2022', 50]])
        r = calculate(data, 2022, OPTIONS, eur=lambda c, d: cb.eur_factor(table, c, d))
        by = {x[1]: x for x in r['By account (EUR)'][1:]}
        # 31/12/2022 is a Saturday -> ECB 30/12/2022 = 1.0666; the movement (01/07/2022, 1.0425) is NOT used
        self.assertEqual(round(by['1'][-1], 2), D('937.56'))
        self.assertEqual(round(by['2'][-1], 2), D('187.51'))
        self.assertEqual(round(by['3'][-1], 2), D('1000.00'))        # CBUAE 30/12/2022 = 3.919005
        self.assertEqual(by['4'][-1], 50)
        summary = {x[0]: x for x in r['Summary (EUR)'][1:]}
        self.assertEqual(summary['USD'][-1], by['1'][-1] + by['2'][-1])
        self.assertEqual(summary['Total (EUR)'][-1], by['1'][-1] + by['2'][-1] + by['3'][-1] + 50)
        crit = dict((row[0], row[1]) for row in r['Criteria'] if len(row) > 1)
        self.assertIn('ECB 30/12/2022', crit['Closing rate USD'])
        self.assertIn('CBUAE 30/12/2022', crit['Closing rate AED'])


class EurZeroBalanceTests(unittest.TestCase):
    def test_zero_balance_account_needs_no_rate(self):
        import cbuae_rates as cb
        table = cb.load()
        data = records([['B', '1', 'GBP', '01/01/2022', 0], ['B', '2', 'USD', '01/01/2022', 100]])
        r = calculate(data, 2022, OPTIONS, eur=lambda c, d: cb.eur_factor(table, c, d))
        gbp = next(x for x in r['By account (EUR)'][1:] if x[2] == 'GBP')
        self.assertEqual(gbp[3:], [0] * (len(gbp) - 3))
        bad = records([['B', '1', 'GBP', '01/01/2022', 5]])
        with self.assertRaisesRegex(cb.RatesError, 'GBP'):
            calculate(bad, 2022, OPTIONS, eur=lambda c, d: cb.eur_factor(table, c, d))


class LongLedgerAndFilterTests(unittest.TestCase):
    """Longer accounting export (HTML saved as .xls): text dates, Description, Reference, Transaction Type,
    Account / Customer / Supplier; opening/closing amounts in the 1st column after the label."""
    ROWS = [
        ['Bank Account Date', 'Amount', 'Description', 'Reference', 'Transaction Type',
         'Account / Customer / Supplier', 'Debit', 'Credit', 'Balance'],
        ['ADCB - 12345678901234 USD', None, None, None, None, None, None, None, None],
        ['Opening Balance as at: 01/01/2022', '1000.00', None, None, None, None, None, None, None],
        ['03/01/2022', None, 'TRANSFER', 'R-1', 'Account Payment', 'Acme Trading LLC', None, '200.00', '800.00'],
        ['15/04/2022', None, 'INTEREST', 'R-2', 'Account Receipt', 'ADCB 884027 - Interest income', '10.00',
         None, '810.00'],
        ['Closing Balance as at: 31/12/2022', '810.00', None, None, None, None, None, None, None],
        ['Net Change for the period', None, '190.00', None, None, None, None, None, None],
        ['CITIGOLD - 9876543210 AED', None, None, None, None, None, None, None, None],
        ['Opening Balance as at: 01/01/2022', '500', None, None, None, None, None, None, None],
        ['01/01/2022', None, 'PAYMENT', 'R-3', 'Account Receipt', 'ACME trading llc', '100', None, '600'],
        ['Closing Balance as at: 31/12/2022', '600', None, None, None, None, None, None, None],
    ]

    def test_reader_and_filters(self):
        import cbuae_rates as cb
        records = parse_rows(self.ROWS)
        moves = [r for r in records if 'move' in r]
        self.assertEqual(len(records), 5)
        self.assertEqual(moves[0]['move']['party'], 'Acme Trading LLC')
        self.assertEqual((moves[0]['move']['credit'], moves[0]['balance']), (D('200.00'), D('800.00')))
        table = cb.load()
        sheets = calculate(records, 2022, OPTIONS, eur=lambda c, d: cb.eur_factor(table, c, d))
        balances.add_filter_sheets(sheets, records, 2022, ['acme', 'interest', 'zzz', '  '],
                                   lambda c, d: cb.eur_factor(table, c, d))
        self.assertEqual(list(sheets)[-4:], ['Filter acme', 'Filter interest', 'Filter zzz', 'Criteria'])
        acme = sheets['Filter acme']
        head = acme[0]
        self.assertEqual(head[-5:], ['Rate source', 'Rate publication used', 'EUR per unit', 'Debit EUR',
                                     'Credit EUR'])
        self.assertEqual(len(acme), 4)                       # header + 2 transactions + total
        usd = dict(zip(head, acme[1]))
        self.assertEqual((usd['Rate source'], usd['Rate publication used']), ('ECB', dt.date(2022, 1, 3)))
        self.assertEqual(usd['Credit EUR'], D('200.00') * cb.eur_factor(table, 'USD', dt.date(2022, 1, 3))[0])
        aed = dict(zip(head, acme[2]))                       # 01/01/2022 holiday -> CBUAE 31/12/2021
        self.assertEqual((aed['Rate source'], aed['Rate publication used']), ('CBUAE', dt.date(2021, 12, 31)))
        self.assertEqual(acme[3][0], 'Total (EUR)')
        self.assertEqual(acme[3][-2:], [aed['Debit EUR'], usd['Credit EUR']])
        self.assertIn('No transactions', sheets['Filter zzz'][1][0])
        self.assertTrue(any(r[0] == 'Sheet "Filter acme"' for r in sheets['Criteria']))

    def test_groups(self):
        import cbuae_rates as cb
        records = parse_rows(self.ROWS)
        table = cb.load()
        eur = lambda c, d: cb.eur_factor(table, c, d)  # noqa: E731
        groups = [{'name': 'Clients: A/B', 'filters': ['acme', ' ', 'ACME', 'interest']},
                  {'name': '', 'filters': ['zzz', 'trading']},
                  {'name': 'Empty group', 'filters': ['', '  ']},
                  {'name': 'Summary', 'filters': ['acme']}]
        sheets = calculate(records, 2022, OPTIONS, eur=eur)
        balances.add_filter_sheets(sheets, records, 2022, groups, eur)
        self.assertEqual(list(sheets)[-4:], ['Clients A B', 'Group 2', 'Summary (2)', 'Criteria'])
        rows = sheets['Clients A B']
        col = rows[0].index('Matched filter')
        self.assertEqual([r[col] for r in rows[1:-1]], ['acme', 'interest', 'acme'])   # file order, OR
        self.assertEqual([r[3] for r in rows[1:-1]],
                         [dt.date(2022, 1, 3), dt.date(2022, 4, 15), dt.date(2022, 1, 1)])
        self.assertEqual(rows[-1][0], 'Total (EUR)')
        self.assertEqual(len(sheets['Group 2']), 4)                                       # 2 Acme rows + total
        self.assertIn('"acme" OR "interest"', str(sheets['Criteria']))

    def test_running_balance_still_checked(self):
        bad = [list(r) for r in self.ROWS]
        bad[3][8] = '700.00'
        with self.assertRaisesRegex(ValueError, 'do not add up'):
            parse_rows(bad)

    def test_filters_need_the_column(self):
        data = records([['B', '1', 'USD', '01/01/2022', 1]])
        self.assertEqual(balances.filter_sheets(data, 2022, [], None), {})
        with self.assertRaisesRegex(ValueError, 'Account / Customer / Supplier'):
            balances.filter_sheets(data, 2022, ['x'], None)

    def test_sheet_names_valid_and_unique(self):
        name = balances.sheet_name('a/b:c*' + 'x' * 40, ['Filter a b c'])
        self.assertLessEqual(len(name), 31)
        self.assertFalse(set('[]:*?/\\') & set(name))
        self.assertEqual(balances.sheet_name('Summary', ['Filter summary']), 'Filter Summary (2)')
        self.assertEqual(balances.sheet_name(' ', [], prefix=''), 'Filter')


class ApiKeyTests(unittest.TestCase):
    GOOD = 'sk-ant-api03-' + 'A' * 80 + '-' + 'B' * 10 + 'AA'

    def test_clean_key(self):
        import claude_reader as cr
        for pasted in [self.GOOD, f'  {self.GOOD}\n', f'"{self.GOOD}"', '\ufeff' + self.GOOD,
                       f'ANTHROPIC_API_KEY={self.GOOD}', self.GOOD[:40] + '\n' + self.GOOD[40:]]:
            self.assertEqual(cr.clean_key(pasted), self.GOOD)

    def test_key_problems(self):
        import claude_reader as cr
        self.assertEqual(cr.key_problem(self.GOOD), '')
        self.assertIn('subscription', cr.key_problem('sk-ant-oat01-' + 'x' * 90))
        self.assertIn('Admin', cr.key_problem('sk-ant-admin01-' + 'x' * 90))
        self.assertIn('incomplete', cr.key_problem('sk-ant-api03-abc'))
        self.assertIn('does not look', cr.key_problem('hello'))

    def test_401_explained(self):
        import io
        import urllib.error
        from unittest import mock
        import claude_reader as cr
        body = io.BytesIO(b'{"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}')
        err = urllib.error.HTTPError(cr.API + '/models', 401, 'Unauthorized', {}, body)
        err2 = urllib.error.HTTPError(cr.API + '/models', 401, 'Unauthorized', {}, io.BytesIO(body.getvalue()))
        with mock.patch('urllib.request.urlopen', side_effect=[err, err2]):
            with self.assertRaisesRegex(cr.ClaudeError, r'\.\.\.BBAA was rejected \(401: invalid x-api-key\)'):
                cr.test_key(self.GOOD.replace('BAA', 'BBAA'))


class ApiKeyBearerTests(unittest.TestCase):
    def test_second_way_of_sending_the_key(self):
        import io
        import json
        import urllib.error
        from unittest import mock
        import claude_reader as cr
        seen = []

        class Ok(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake(req, timeout=None, context=None):
            seen.append({k.lower(): v for k, v in req.header_items()})
            if 'x-api-key' in seen[-1]:
                raise urllib.error.HTTPError(req.full_url, 401, 'Unauthorized', {}, io.BytesIO(b'{}'))
            return Ok(json.dumps({'data': []}).encode())
        key = 'sk-ant-usr-' + 'k' * 90
        with mock.patch('urllib.request.urlopen', side_effect=fake):
            self.assertIn('works', cr.test_key(key))
        self.assertEqual(seen[1]['authorization'], 'Bearer ' + key)
        self.assertNotIn('x-api-key', seen[1])


class AnonymizedDatesTests(unittest.TestCase):
    def test_day_month_without_year_stays_a_valid_date(self):
        from anonymize import Anonymizer
        import re
        for _ in range(30):
            a = Anonymizer()
            for line in ('13 Dec CREDIT CARD PAYMENT 953.10', '  8 Dec B/F BALANCE 52,557.23',
                         'Dec 31, 2021 payment', '31-DEC SALARY', '4 Mayfair Street'):
                out = a.text(line)
                self.assertEqual(len(out), len(line))                      # layout kept
                m = re.search(r'(\d{1,2})[ -](Dec|DEC)\b|Dec (\d{1,2})', out)
                if m:
                    self.assertLessEqual(int(m.group(1) or m.group(3)), 28, out)
            self.assertNotIn('Mayfair', a.text('4 Mayfair Street'))


class BalanceCheckTests(unittest.TestCase):
    def test_rows_without_balance_are_still_checked(self):
        from bancos.comun import Extracto, Movimiento, comprobar
        ext = Extracto(banco='X', saldo_inicial=D(100), saldo_final=D(150))
        ext.movimientos = [Movimiento('01/01/2022', 'A', D(-20), None, 'r1'),
                           Movimiento('02/01/2022', 'B', D(70), None, 'r2')]
        self.assertEqual(comprobar(ext), [])
        ext.movimientos[0].importe = D(20)                 # wrong sign -> closing does not match
        self.assertTrue(any('closing balance' in e for e in comprobar(ext)))
        ext.movimientos[1].saldo = D(190)                  # running balance shown again: checked from there
        self.assertEqual([e for e in comprobar(ext) if 'r2' in e], [])


class LibraryTests(unittest.TestCase):
    def setUp(self):
        import library
        self.lib = library
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (library.DEFAULT_ROOT, library.LOCATION_FILE)
        library.DEFAULT_ROOT = Path(self.tmp.name) / 'library'
        library.LOCATION_FILE = Path(self.tmp.name) / 'loc.txt'

    def tearDown(self):
        self.lib.DEFAULT_ROOT, self.lib.LOCATION_FILE = self.old
        self.tmp.cleanup()

    def pdf(self, name, content):
        p = Path(self.tmp.name) / name
        p.write_bytes(content)
        return p

    @staticmethod
    def moves(*rows):
        from bancos.comun import Movimiento
        return [Movimiento(d, desc, D(a), None, f'Page {n}, line 1') for n, (d, desc, a) in enumerate(rows, 1)]

    def test_balance_report_by_year_and_statement(self):
        """3.0.7: balances of an account by year / month, and the first statement whose own balance
        differs from the Library rows (here: one row missing between the Excel and the PDFs)."""
        lib = self.lib
        lib.add_statement('HSBC Premier', 'EUR', self.moves(('03/01/2018', 'saldo inicial', '1000.00'),
                                                            ('10/06/2018', 'A', '-100.00'),
                                                            ('20/12/2018', 'B', '50.00')),
                          self.pdf('ledger.xlsx', b'xlsx'), opening=D('0'), closing=D('950'))
        lib.add_statement('HSBC Premier', 'EUR', self.moves(('05/01/2019', 'C', '-20.00'),
                                                            ('25/01/2019', 'D', '5.00')),
                          self.pdf('Jan.pdf', b'%PDF jan'), opening=D('950'), closing=D('935'))
        # February opens with 900: 35 are missing in the Library between January and February
        lib.add_statement('HSBC Premier', 'EUR', self.moves(('10/02/2019', 'E', '-10.00')),
                          self.pdf('Feb.pdf', b'%PDF feb'), opening=D('900'), closing=D('890'))
        lib.add_statement('HSBC Premier', 'EUR', self.moves(('10/03/2019', 'F', '-5.00')),
                          self.pdf('Mar.pdf', b'%PDF mar'), opening=D('890'), closing=D('885'))
        lib.add_statement('HSBC Premier', 'USD', self.moves(('10/03/2019', 'X', '7.00')), self.pdf('Mar.pdf', b'%PDF mar'))
        r = lib.balance_report('HSBC Premier', 'EUR')
        self.assertEqual(r['rows'], 7)
        self.assertEqual([(y['year'], y['rows'], y['start'], y['end'], y['net']) for y in r['years']],
                         [(2018, 3, '0.00', '950.00', '950.00'), (2019, 4, '950.00', '920.00', '-30.00')])
        self.assertEqual([(m['label'], m['end']) for m in r['years'][1]['months']],
                         [('01 Jan', '935.00'), ('02 Feb', '925.00'), ('03 Mar', '920.00')])
        self.assertEqual([s['source'] for s in r['statements']], ['ledger.xlsx', 'Jan.pdf', 'Feb.pdf', 'Mar.pdf'])
        self.assertEqual([bool(s['problem']) for s in r['statements']], [False, False, True, False])
        self.assertTrue(r['first_problem'].startswith('Feb.pdf'))
        self.assertIn('-35.00', r['first_problem'])
        self.assertIn('after Jan.pdf', r['first_problem'])
        out = Path(self.tmp.name) / 'balances.csv'
        lib.balance_report_csv(r, out)
        text = out.read_text(encoding='utf-8-sig')
        self.assertIn('2019,02 Feb,1,0.00,-10.00,-10.00,935.00,925.00', text)
        with self.assertRaises(lib.LibraryError):
            lib.balance_report('HSBC Premier', 'Nothing')

    def test_split_by_month_replace_and_export(self):
        lib = self.lib
        jan = self.pdf('Jan.pdf', b'%PDF jan')
        feb = self.pdf('Feb.pdf', b'%PDF feb')
        new = lib.add_statement('HSBC', 'HKD Savings', self.moves(('28/12/2021', 'A', '-1.00'),
                                                                  ('05/01/2022', 'B', '2.00')), jan)
        self.assertEqual([(e['year'], e['month'], e['rows']) for e in new], [(2021, 12, 1), (2022, 1, 1)])
        root = lib.root()
        self.assertTrue((root / 'HSBC' / 'HKD Savings' / '2021' / '12' / '2021-12__Jan.csv').exists())
        self.assertTrue((root / 'HSBC' / 'Statements' / '2022' / 'Jan.pdf').exists())
        lib.add_statement('HSBC', 'HKD Savings', self.moves(('05/01/2022', 'B', '2.00'),
                                                            ('03/02/2022', 'C', '-3.50')), feb)
        lib.add_statement('HSBC', 'HKD Savings', self.moves(('28/12/2021', 'A', '-1.00'),
                                                            ('05/01/2022', 'B', '2.00')), jan)   # again
        self.assertEqual(len(lib.entries()), 4)
        [(label, key, years)] = lib.tree('bank', newest_first=False)
        self.assertEqual(label, 'HSBC')
        self.assertEqual([y[0] for y in years[0][2]], ['2021', '2022'])
        self.assertEqual([m[0] for m in years[0][2][1][2]], ['01 Jan', '02 Feb'])
        out = Path(self.tmp.name) / 'sage'
        [res] = lib.export(lib.select({'bank': 'HSBC', 'account': 'HKD Savings'}), out)
        self.assertEqual(res['file'].name, 'HSBC_HKD Savings_2021-12_to_2022-02.csv')
        self.assertEqual(res['file'].read_bytes(), b'Date,Description,Amount\r\n28/12/2021,A,-1.00\r\n'
                         b'05/01/2022,B,2.00\r\n05/01/2022,B,2.00\r\n03/02/2022,C,-3.50\r\n')
        self.assertEqual(res['repeated'], 1)         # B is in both statements
        [res] = lib.export(lib.select({'bank': 'HSBC', 'year': 2022, 'month': 2}), out)
        self.assertEqual((res['rows'], res['file'].name), (1, 'HSBC_HKD Savings_2022-02.csv'))

    def test_stored_hsbc_time_deposits_are_removed(self):
        lib = self.lib
        real = lib._names
        lib._names = lambda b, a: (b, a)                   # stored by an older version
        try:
            lib.add_statement('HSBC Premier', 'USD', self.moves(('05/01/2022', 'A', '1.00')), self.pdf('Jan.pdf', b'%PDF jan'))
            lib.add_statement('HSBC Premier', 'Time Deposits USD', self.moves(('05/01/2022', 'T', '9.00')),
                              self.pdf('Jan.pdf', b'%PDF jan'))
        finally:
            lib._names = real
        self.assertEqual(lib.tidy_names(), 1)
        self.assertEqual([e['account'] for e in lib.entries()], ['USD'])
        self.assertTrue((lib.root() / lib.entries()[0]['pdf']).exists())

    def test_same_hsbc_accounts_from_different_readers_are_joined(self):
        import account_names as an
        self.assertEqual(an.bank('HSBC Premier Account'), 'HSBC Premier')
        self.assertEqual(an.bank('HSBC Hong Kong'), 'HSBC Premier')
        self.assertEqual(an.bank('HSBC Hong Kong Credit Card'), 'HSBC Hong Kong Credit Card')
        self.assertEqual(an.bank('HSBC'), 'HSBC')
        for raw, want in (('Foreign Currency Savings USD', 'USD'), ('Foreign Currency Savings - EUR', 'EUR'),
                          ('123-456789-833 HKD Savings', 'HKD Savings'), ('HKD Current', 'HKD Current'),
                          ('Foreign Currency Savings', 'Foreign Currency Savings'), ('USD', 'USD')):
            self.assertEqual(an.account('HSBC Premier', raw), want, raw)
        self.assertEqual(an.account('ADCB', 'Savings USD'), 'Savings USD')
        lib = self.lib
        real = lib._names
        lib._names = lambda b, a: (b, a)                   # stored by an older version, as each reader named them
        try:
            lib.add_statement('HSBC Premier', 'HKD Savings', self.moves(('05/01/2022', 'A', '1.00')),
                              self.pdf('Jan.pdf', b'%PDF jan'))
            lib.add_statement('HSBC Premier', 'USD', self.moves(('05/01/2022', 'B', '2.00')), self.pdf('Jan.pdf', b'%PDF jan'))
            lib.add_statement('HSBC Premier Account', 'HKD Savings', self.moves(('05/02/2022', 'C', '3.00')),
                              self.pdf('Feb.pdf', b'%PDF feb'))
            lib.add_statement('HSBC Premier Account', 'Foreign Currency Savings USD',
                              self.moves(('05/02/2022', 'D', '4.00')), self.pdf('Feb.pdf', b'%PDF feb'))
            lib.add_statement('HSBC Hong Kong', 'Foreign Currency Savings EUR',      # same PDF, other reader
                              self.moves(('05/02/2022', 'E', '5.00')), self.pdf('Feb.pdf', b'%PDF feb'))
            lib.rename_account('HSBC Hong Kong', 'Foreign Currency Savings EUR', 'My euros')
        finally:
            lib._names = real
        [(bank, _k, accounts)] = lib.tree()
        self.assertEqual(bank, 'HSBC Premier')
        self.assertEqual([a[0] for a in accounts], ['HKD Savings', 'My euros', 'USD'])
        self.assertEqual(len(lib.select({'account': 'HKD Savings'})), 2)
        root = lib.root()
        self.assertTrue((root / 'HSBC Premier' / 'USD' / '2022' / '02' / '2022-02__Feb.csv').exists())
        self.assertFalse((root / 'HSBC Premier Account').exists() and any((root / 'HSBC Premier Account').rglob('*.csv')))
        # converted again with the new names: replaces, nothing duplicated, the chosen name is kept
        lib.add_statement('HSBC Hong Kong', 'Foreign Currency Savings EUR', self.moves(('05/02/2022', 'E', '5.00')),
                          self.pdf('Feb.pdf', b'%PDF feb'))
        lib.add_statement('HSBC Premier Account', 'Foreign Currency Savings USD',
                          self.moves(('05/02/2022', 'D', '4.00')), self.pdf('Feb.pdf', b'%PDF feb'))
        self.assertEqual(len(lib.entries()), 5)
        self.assertEqual(lib.accounts(), [('HSBC Premier', 'HKD Savings'), ('HSBC Premier', 'My euros'),
                                          ('HSBC Premier', 'USD')])

    def test_rename_remove_and_assignment_kept(self):
        lib = self.lib
        jan = self.pdf('Jan.pdf', b'%PDF jan')
        lib.add_statement('ADCB', '', self.moves(('05/01/2022', 'B', '2.00')), jan)
        self.assertEqual(lib.accounts(), [('ADCB', lib.NO_ACCOUNT)])
        self.assertEqual(lib.rename_account('ADCB', lib.NO_ACCOUNT, 'Current 1234'), 1)
        lib.add_statement('ADCB', '', self.moves(('05/01/2022', 'B', '2.00')), jan)      # converted again
        self.assertEqual(lib.accounts(), [('ADCB', 'Current 1234')])
        self.assertFalse((lib.root() / 'ADCB' / lib.NO_ACCOUNT).exists())
        self.assertEqual(lib.remove(lib.entries()), 1)
        self.assertEqual(lib.entries(), [])
        self.assertFalse((lib.root() / 'ADCB' / 'Statements' / '2022' / 'Jan.pdf').exists())

    def test_tags_and_sage_marks(self):
        lib = self.lib
        jan = self.pdf('Jan.pdf', b'%PDF jan')
        lib.add_statement('HSBC', 'X', self.moves(('28/12/2021', 'A', '-1.00'), ('05/01/2022', 'B', '2.00')), jan)
        dec = lib.select({'month': 12})
        lib.set_tags(dec, ['Client A', 'Pending'])
        lib.set_tags(lib.entries(), ['Client A'])
        lib.set_tags(dec, ['Pending'], 'remove')
        lib.set_sage(dec, True)
        self.assertEqual(lib.all_tags(), ['Client A'])
        self.assertEqual([lab for lab, _k, _c in lib.tree('tag')], ['Client A'])
        self.assertEqual(len(lib.select({'tag': 'Client A'})), 2)
        lib.add_statement('HSBC', 'X', self.moves(('28/12/2021', 'A', '-1.00'), ('05/01/2022', 'B', '2.00')), jan)
        dec = lib.select({'month': 12})[0]                               # converted again: marks kept
        self.assertEqual((dec['tags'], bool(dec.get('sage'))), (['Client A'], True))
        lib.set_tags(lib.entries(), [], 'set')
        self.assertEqual([lab for lab, _k, _c in lib.tree('tag')], [lib.NO_TAG])
        self.assertEqual(len(lib.entries('client a')), 0)

    def test_index_read_once_and_reread_when_changed(self):
        import json as _json
        lib = self.lib
        lib.add_statement('HSBC', 'X', self.moves(('05/01/2022', 'B', '2.00')), self.pdf('a.pdf', b'1'))
        lib.entries()
        reads = []
        real = Path.read_text
        Path.read_text = lambda p, *a, **k: (reads.append(p.name), real(p, *a, **k))[1]
        try:
            for _ in range(20):
                lib.select({'bank': 'HSBC'})
            self.assertEqual(reads.count('index.json'), 0)           # kept in memory
            e = lib.entries()[0]
            e['account'] = 'changed by the caller'                     # a copy: the index is not touched
            self.assertEqual(lib.entries()[0]['account'], 'X')
            data = _json.loads(real(lib.root() / 'index.json', encoding='utf-8'))
            data['entries'][0]['account'] = 'Other computer'            # changed outside (shared library)
            (lib.root() / 'index.json').write_text(_json.dumps(data), encoding='utf-8')
            self.assertEqual(lib.accounts(), [('HSBC', 'Other computer')])
        finally:
            Path.read_text = real

    def test_move_library(self):
        lib = self.lib
        lib.add_statement('HSBC', 'X', self.moves(('05/01/2022', 'B', '2.00')), self.pdf('a.pdf', b'1'))
        new = Path(self.tmp.name) / 'Documents' / 'BankTools library'
        lib.set_root(new)
        self.assertEqual(lib.root(), new)
        self.assertEqual(len(lib.entries()), 1)
        self.assertTrue((new / lib.entries()[0]['csv']).exists())

    def test_guess_account(self):
        import statements
        self.assertEqual(statements.guess_account(['x', 'Account Number : 1234-567890-001 AED']), '1234-567890-001')
        self.assertEqual(statements.guess_account(['A/C No. 12 345 678 90']), '12 345 678 90')
        self.assertEqual(statements.guess_account(['Statement date 01/01/2022']), '')


def _draw_pdf(path, lines):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path))
    c.setFont('Courier', 7)
    y = 800
    for line in lines:
        if line.startswith('====='):
            if y < 800:
                c.showPage()
                c.setFont('Courier', 7)
                y = 800
            continue
        c.drawString(20, y, line)
        y -= 10
    c.save()


class OneCsvPerAccountTests(unittest.TestCase):
    def test_statements_joined_per_account_and_kept_in_library(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest('reportlab not installed')
        import library
        import statements
        tmp = Path(tempfile.mkdtemp())
        old = (library.DEFAULT_ROOT, library.LOCATION_FILE)
        library.DEFAULT_ROOT, library.LOCATION_FILE = tmp / 'library', tmp / 'loc.txt'
        try:
            jan, feb = tmp / 'Statement_2021-01.pdf', tmp / 'Statement_2021-02.pdf'
            _draw_pdf(jan, HSBC_LINES)
            _draw_pdf(feb, [l.replace('9 January 2021', '9 February 2021').replace(' Dec ', ' Jan ')
                            for l in HSBC_LINES])
            log = []
            ok, bad = statements.convert([feb, jan], tmp / 'out', log.append, per_account=True)
            self.assertEqual((ok, bad), (2, 0), '\n'.join(log))
            names = sorted(p.name for p in (tmp / 'out').glob('*.csv'))
            self.assertEqual(names, ['HSBC Premier_HKD Current_2020-12_to_2021-01.csv',
                                     'HSBC Premier_HKD Savings_2020-12_to_2021-01.csv',
                                     'HSBC Premier_USD_2020-12_to_2021-01.csv'])
            rows = (tmp / 'out' / names[1]).read_text().splitlines()
            self.assertEqual(len(rows), 7)                       # header + 3 + 3
            self.assertEqual([r[:10] for r in rows[1:]], ['13/12/2020', '18/12/2020', '31/12/2020',
                                                          '13/01/2021', '18/01/2021', '31/01/2021'])
            self.assertEqual(len(library.select({'account': 'HKD Savings'})), 2)       # Dec and Jan
            self.assertEqual(len({e['pdf'] for e in library.entries()}), 2)            # each PDF once
            import bank_registry
            per_row = bank_registry.rows_for_csv((tmp / 'out' / names[1]).resolve())
            self.assertEqual([p.name for p, _ in per_row], ['Statement_2021-01.pdf'] * 3 + ['Statement_2021-02.pdf'] * 3)
        finally:
            library.DEFAULT_ROOT, library.LOCATION_FILE = old


def _hsbc_ledger_rows(currency_sheet=False):
    """Rows of one sheet of the client's HSBC Excel: title, header, rows, totals and SALDOS."""
    d = dt.datetime
    return [[None, None, 'EUR' if currency_sheet else 'HKD savings', None],
            ['fecha', 'CONCEPTO', 'DEBE', 'HABER'],
            [d(2011, 1, 3), 'saldo inicial', 1000, None],
            [d(2011, 1, 7), 'intereses', 0.28, None],
            [d(2011, 1, 13), None, None, None],                       # no amount in this sheet
            [d(2011, 1, 20), 'transferencia', 430, None],
            [d(2011, 1, 20), 'transferencia', None, 430],             # same day, same amount: kept apart
            [None, 'intereses', 0.66, None],                          # no date: the one above is used
            [d(2011, 2, 5), 'cambio', 50, 20.5],                      # both columns: two transactions
            [d(2011, 2, 9), 'tarjeta marzo', None, 9830.3, 'nota del cliente'],
            [None, None, None, None],
            [None, None, 2000.94, 10280.8],                           # totals: not transactions
            [None, None, 'SALDOS', -8799.86],
            [None, None, None, 'OK']]


WIO_FIRST_PAGE = [
    '===== PAGE 1 =====',
    'Wio Bank P.J.S.C.                Monthly statement',
    'Summary of Accounts',
    'Account          Account number   IBAN                          Currency  Closing balance',
    'Current account  6135786121       AE07 0860 0000 0961 3578 6121 AED       12,500.00',
    'Current account  6524199370       AE21 0860 0000 0965 2419 9370 USD       3,000.00',
    'Current account  8349318589       AE33 0860 0000 0983 4931 8589 EUR       1,000.50',
    'Summary of Savings',
    'Saving space   Account number   Currency   Balance',
    'Rainy day      8792674918       AED        5,000.00',
    'Holiday        2053502521       AED        0.00',
    'Dollar pot     7712345601       USD        250.00',
    'Summary of Cards',
    'Card 4321 1234 5678 9999  AED  0.00',
]


class WioAccountsTests(unittest.TestCase):
    """3.0.8: Wio always gives 5 accounts: AED / USD / EUR Current and AED / USD Savings (every savings
    account the bank opens, whatever its number, joined by currency)."""

    def test_summary(self):
        import account_names
        s = account_names.wio_summary(WIO_FIRST_PAGE)
        self.assertEqual(s['6135786121'], ('Current', 'AED'))
        self.assertEqual(s['8349318589'], ('Current', 'EUR'))
        self.assertEqual(s['8792674918'], ('Savings', 'AED'))
        self.assertEqual(s['7712345601'], ('Savings', 'USD'))
        self.assertFalse(any(n.startswith('4321') for n in s))                 # cards are not accounts
        name = account_names.wio_account
        self.assertEqual(name('6135786121', '', s), 'AED Current')
        self.assertEqual(name('6524199370 USD', '', s), 'USD Current')
        self.assertEqual(name('AE07 0860 0000 0961 3578 6121', '', s), 'AED Current')   # read as IBAN
        self.assertEqual(name('2053502521', 'AED', s), 'AED Savings')
        self.assertEqual(name('7712345601', '', s), 'USD Savings')
        self.assertEqual(name('1111111111', 'AED Savings space', {}), 'AED Savings')    # Wio CSV type
        self.assertEqual(name('EUR', '', s), 'EUR Current')                             # named by currency
        self.assertIsNone(name('1111111111', '', s))                                    # unknown: kept
        self.assertIsNone(name('1111111111', 'AED', s))

    def test_savings_joined_in_one_account(self):
        import library
        import statements
        from types import SimpleNamespace
        from bancos.comun import Extracto, Movimiento
        tmp = Path(tempfile.mkdtemp())
        old = (library.DEFAULT_ROOT, library.LOCATION_FILE)
        library.DEFAULT_ROOT, library.LOCATION_FILE = tmp / 'library', tmp / 'loc.txt'
        pdf = tmp / 'Monthly statement (2024.11).pdf'
        pdf.write_bytes(b'%PDF wio nov')
        bank = SimpleNamespace(NOMBRE='Wio Bank (custom)')

        def ext(number, opening, *rows):
            e = Extracto(banco='Wio Bank', cuenta=number)
            balance = D(opening)
            for i, (date, amount) in enumerate(rows, 1):
                balance += D(amount)
                e.movimientos.append(Movimiento(date, f'Row {number}', D(amount), balance, f'Page 2, line {i}'))
            e.saldo_inicial, e.saldo_final = D(opening), balance
            return e

        def read():
            return [ext('6135786121', '20000', ('03/11/2024', '-2500'), ('20/11/2024', '-5000')),
                    ext('8792674918', '0', ('03/11/2024', '2500'), ('15/11/2024', '2500')),
                    ext('2053502521', '1000', ('10/11/2024', '-1000')),
                    ext('7712345601', '0', ('12/11/2024', '250'))]
        try:
            # before 3.0.8 the accounts were kept with their numbers
            for e in read():
                library.add_statement('Wio Bank', e.cuenta, e.movimientos, pdf)
            log, out = [], tmp / 'out'
            out.mkdir()
            ok = statements._save(pdf, bank, read(), out, log.append,
                                  wio=__import__('account_names').wio_summary(WIO_FIRST_PAGE))
            self.assertTrue(ok, '\n'.join(log))
            self.assertEqual(sorted(p.name for p in out.glob('*.csv')),
                             ['Monthly statement (2024.11)_AED Current.csv',
                              'Monthly statement (2024.11)_AED Savings.csv',
                              'Monthly statement (2024.11)_USD Savings.csv'])
            rows = (out / 'Monthly statement (2024.11)_AED Savings.csv').read_text().splitlines()
            self.assertEqual(rows[1:], ['03/11/2024,Row 8792674918,2500.00', '10/11/2024,Row 2053502521,-1000.00',
                                        '15/11/2024,Row 8792674918,2500.00'])     # each row on its own, by date
            accounts = sorted({e['account'] for e in library.entries()})
            self.assertEqual(accounts, ['AED Current', 'AED Savings', 'USD Savings'])   # old names replaced
            savings = library.select({'account': 'AED Savings'})
            self.assertEqual((savings[0]['stmt_opening'], savings[0]['stmt_closing']), ('1000.00', '5000.00'))
        finally:
            library.DEFAULT_ROOT, library.LOCATION_FILE = old

    def test_savings_account_that_does_not_add_up(self):
        import statements
        from types import SimpleNamespace
        from bancos.comun import Extracto, Movimiento
        good = Extracto(banco='Wio', cuenta='8792674918', saldo_inicial=D('0'), saldo_final=D('10'))
        good.movimientos = [Movimiento('01/11/2024', 'A', D('10'), D('10'), 'Page 2, line 1')]
        bad = Extracto(banco='Wio', cuenta='2053502521', saldo_inicial=D('0'), saldo_final=D('99'))
        bad.movimientos = [Movimiento('02/11/2024', 'B', D('10'), D('10'), 'Page 3, line 1')]
        joined = statements._join_wio([good, bad], __import__('account_names').wio_summary(WIO_FIRST_PAGE),
                                      lambda *_: None)
        self.assertEqual(len(joined), 1)
        problems = statements.comprobar(joined[0])
        self.assertTrue(problems and problems[0].startswith('Account 2053502521:'), problems)


def _wio_real_header(currency, account_type, name, number):
    """An account header as Wio PDFs really give it (layout of an anonymized statement, Nov 2024)."""
    return [
        '===== PÁGINA 2 =====',
        '   ACCOUNT   STATEMENT                   ACCOUNT HOLDER NAME CURRENCY     INTEREST RATE',
        '                                         ﺏﺎﺴﺤﻟﺍ ﺐﺣﺎﺻ ﻢﺳﺍ  ﺔﻠﻤﻌﻟﺍ          ﺓﺪﺋﺎﻔﻟﺍ ﻝﺪﻌﻣ',
        f'   ﺏﺎﺴﺤﻟﺍ ﻒﺸﻛ                            JOHN SMITH        {currency}               0%   ',
        '                                         DE LA CRUZ                               ',
        '   FROM 01/11/2024 TO 30/11/2024                                                  ',
        '                                         ACCOUNT TYPE                             ',
        '                                         ﺏﺎﺴﺤﻟﺍ ﻉﻮﻧ                               ',
        ' ' * 41 + account_type,
        '   JOHN SMITH DE LA                                                               ',
        '                                         ACCOUNT NAME                             ',
        '   CRUZ                                  ﺏﺎﺴﺤﻟﺍ ﻢﺳﺍ                               ',
        '   6740, Palm Jumeirah The Shoreline'.ljust(41) + name,
        '   Dubai, UAE                            ACCOUNT NUMBER                           ',
        '                                         ﺏﺎﺴﺤﻟﺍ ﻢﻗﺭ                               ',
        '   429492'.ljust(41) + number,
        '                                         IBAN                                     ',
        '                                                          OPENING BALANCE CLOSING BALANCE',
        '                                                               0          6,000,000',
        '   26/11/2024 P123456789 From JOHN SMITH 367,000 367,000 ',
    ]


WIO_REAL = [
    '===== PÁGINA 1 =====',
    '   Summary of Accounts                                                            ',
    '   ACCOUNT IBAN                  INTEREST RATE ACCOUNT OPENING          CLOSING BALANCE',
    '   AE070860000009611111111         0%           19/11/2024                  0 AED ',
    '   AE070860000009622222222         0%           01/11/2024             6,000,000 USD',
    '   AE070860000009633333333         0%           15/11/2024                  0 EUR ',
    '   Summary of Savings                                                             ',
    '   ACCOUNT NAME   ACCOUNT NUMBER INTEREST RATE ACCOUNT OPENING ACCOUNT CLOSING CLOSING BALANCE',
    '   WIO AED SAVINGS                                                                ',
    '                  9644444444      6.68%        20/11/2024  18/09/2025  6,379,000 AED',
    '   ACCOUNT                                                                        ',
    '   WIO USD SAVINGS                                                                ',
    '                  9655555555      9.68%        27/11/2024              6,000,000 USD',
    '   ACCOUNT                                                                        ',
    '   Wio Fixed Deposit fixed rate                                                   ',
    '                  9666666666    1 AED = 0.3 pts 24/11/2024 14/05/2025 9,000,000 AED',
    '   saver                                                                          ',
    '   Wio Bank customer service at 600 500 946. Page 1 of 8',
] + _wio_real_header('AED', 'CURRENT ACCOUNT', 'John Smith De La Cruz', '9611111111') \
  + _wio_real_header('USD', 'CURRENT ACCOUNT', 'USD account', '9622222222') \
  + _wio_real_header('EUR', 'CURRENT ACCOUNT', 'EUR account', '9633333333') \
  + _wio_real_header('AED', 'FLEXIBLE SAVINGS', 'WIO AED SAVINGS ACCOUNT', '9644444444') \
  + _wio_real_header('USD', 'FLEXIBLE SAVINGS', 'WIO USD SAVINGS ACCOUNT', '9655555555') \
  + _wio_real_header('AED', 'FIXED DEPOSIT ACCOUNT', 'Wio Fixed Deposit fixed rate saver', '9666666666')


class WioRealLayoutTests(unittest.TestCase):
    """3.0.8, with the layout of a real (anonymized) Wio PDF: the current accounts only give an IBAN in
    Summary of Accounts, but every account's own header says its currency, type, name and number."""

    def test_accounts(self):
        import account_names
        s = account_names.wio_summary(WIO_REAL)
        name = account_names.wio_account
        for number, expected in [('9611111111', 'AED Current'), ('9622222222', 'USD Current'),
                                 ('9633333333', 'EUR Current'), ('9644444444', 'AED Savings'),
                                 ('9655555555', 'USD Savings'), ('9666666666', 'AED Savings')]:
            self.assertEqual(name(number, '', s), expected, number)
        self.assertNotIn('429492', s)                          # the postcode of the address is not an account
        # readers that name the accounts by their name instead of their number
        self.assertEqual(name('USD account', '', s), 'USD Current')
        self.assertEqual(name('EUR account', '', s), 'EUR Current')
        self.assertEqual(name('John Smith De La Cruz', '', s), 'AED Current')
        self.assertEqual(name('WIO USD SAVINGS ACCOUNT', '', s), 'USD Savings')
        self.assertEqual(name('Wio Fixed Deposit fixed rate saver', '', s), 'AED Savings')
        self.assertEqual(name('AE070860000009622222222', '', s), 'USD Current')    # read as IBAN

    def test_anonymized_numbers(self):
        """Without numbers (as in the anonymized copy) the names still tell the accounts."""
        import account_names
        lines = [l.replace('96', 'XX') if 'ACCOUNT NUMBER' not in l else l for l in WIO_REAL]
        lines = [re.sub(r'\b\d{10}\b', 'XXXXXXXXXX', l) for l in lines]
        s = account_names.wio_summary(lines)
        self.assertEqual(account_names.wio_account('USD account', '', s), 'USD Current')
        self.assertEqual(account_names.wio_account('WIO AED SAVINGS ACCOUNT', '', s), 'AED Savings')


def _wio_pdf_account(page, currency, account_type, name, number, opening, closing, rows, more=()):
    """An account of a Wio PDF as text (layout of the anonymized statement, Nov 2024)."""
    head = _wio_real_header(currency, account_type, name, number)[:-3]
    head[0] = f'===== PÁGINA {page} ====='
    return head + [
        '                                                          OPENING BALANCE CLOSING BALANCE',
        '                                                          ﻲﺣﺎﺘﺘﻓﻻﺍ ﺪﻴﺻﺮﻟﺍ ﻲﻣﺎﺘﺨﻟﺍ ﺪﻴﺻﺮﻟﺍ',
        f'                                                               {opening}          {closing}',
        '                                                            Amount                ',
        '                                                            (Incl. VAT) Balance   ',
        '   Date    Ref. Number Description                                                ',
        f'                                                            ﺔﺒﻳﺮﺿ ﻞﻣﺎﺷ) ﻎﻠﺒﻤﻟﺍ ({currency})',
        '   ﺦﻳﺭﺎﺘﻟﺍ ﻲﻌﺟﺮﻤﻟﺍ ﻢﻗﺮﻟﺍ ﻒﺻﻮﻟﺍ                              (ﺔﻓﺎﻀﻤﻟﺍ ﺔﻤﻴﻘﻟﺍ ﺪﻴﺻﺮﻟﺍ',
    ] + list(rows) + [
        '   Please review this account statement and report any discrepancies ﺏﺎﺴﺤﻟﺍ ﻒﺸﻛ',
        '   to raise a complaint, contact Wio Bank customer service at 600 500 946.',
        f'                                                                          Page {page} of 8',
    ] + list(more)


WIO_PDF = WIO_REAL[:WIO_REAL.index('===== PÁGINA 2 =====')] \
    + _wio_pdf_account(2, 'AED', 'CURRENT ACCOUNT', 'John Smith De La Cruz', '9611111111', '0', '0', [
        '   02/11/2024 P100000001 From JOHN SMITH DE LA CRUZ PO B 367,000 367,000 ',
        '   03/11/2024 P100000002 John Smith De La Cruz to WIO AED SAVINGS ACCOUNT -367,000 0',
        '   20/11/2024 P100000003 USD to AED (rate: 3.67)            3,673,000 3,673,000   ',
        '   21/11/2024 P100000004 John Smith De La Cruz to Wio Fixed Deposit fixed rate -3,673,000 0',
        '                         saver',
    ]) \
    + _wio_pdf_account(3, 'USD', 'CURRENT ACCOUNT', 'USD account', '9622222222', '0', '1,000,000', [
        '   03/11/2024 P200000001 From BC BUSINESS BANK (HK) (rate: 1.00) 2,000,000 2,000,000',
        '   04/11/2024 P200000002 USD to AED (rate: 3.67)            -1,000,000 1,000,000  ',
        '   05/11/2024 P200000003 USD account to WIO USD SAVINGS ACCOUNT -1,000,000 0      ',
    ], more=[
        '===== PÁGINA 4 =====',
        '                                                            Amount                ',
        '                                                            (Incl. VAT) Balance   ',
        '   Date    Ref. Number Description                                                ',
        '   ﺦﻳﺭﺎﺘﻟﺍ ﻲﻌﺟﺮﻤﻟﺍ ﻢﻗﺮﻟﺍ ﻒﺻﻮﻟﺍ                              (ﺔﻓﺎﻀﻤﻟﺍ ﺔﻤﻴﻘﻟﺍ ﺪﻴﺻﺮﻟﺍ',
        '   26/11/2024 P200000004 From ACME TRADING COMPANY, LLC. (rate: 1.00) 1,000,095.68 1,000,095.68',
        '   27/11/2024 P200000005 Swift International Transaction Fee -95.68 1,000,000',
        '   Please review this account statement and report any discrepancies',
        '                                                                          Page 4 of 8',
    ]) \
    + _wio_pdf_account(5, 'EUR', 'CURRENT ACCOUNT', 'EUR account', '9633333333', '0', '0', []) \
    + _wio_pdf_account(6, 'AED', 'FLEXIBLE SAVINGS', 'WIO AED SAVINGS ACCOUNT', '9644444444', '0', '367,000', [
        '   03/11/2024 P300000001 John Smith De La Cruz to WIO AED SAVINGS ACCOUNT 367,000 367,000',
    ]) \
    + _wio_pdf_account(7, 'USD', 'FLEXIBLE SAVINGS', 'WIO USD SAVINGS ACCOUNT', '9655555555', '0', '1,000,000', [
        '   05/11/2024 P400000001 USD account to WIO USD SAVINGS ACCOUNT 1,000,000 1,000,000',
    ]) \
    + _wio_pdf_account(8, 'AED', 'FIXED DEPOSIT ACCOUNT', 'Wio Fixed Deposit fixed rate saver', '9666666666',
                       '0', '3,673,000', [
        '   21/11/2024 P500000001 John Smith De La Cruz to Wio Fixed Deposit 3,673,000 3,673,000',
    ])


class WioPdfReaderTests(unittest.TestCase):
    """3.0.9: BankTools reads the Wio PDF itself (before, only the Wio CSV: 'a reader is needed')."""

    def test_reads_every_account(self):
        from bancos import BANCOS, wio
        import statements
        text = '\n'.join(WIO_PDF)
        self.assertIn(wio, [b for b in BANCOS if b.detectar(text)])
        exts = wio.leer(WIO_PDF)
        self.assertEqual([e.cuenta for e in exts], ['9611111111', '9622222222', '9633333333', '9644444444',
                                                    '9655555555', '9666666666'])
        self.assertEqual(statements._failing_accounts(exts), (0, 5))   # all add up (EUR: no rows)
        usd = exts[1]
        self.assertEqual(len(usd.movimientos), 5)                       # the table goes on to page 4
        self.assertEqual(usd.movimientos[3].descripcion, 'From ACME TRADING COMPANY, LLC. (rate: 1.00)')
        self.assertEqual(exts[0].movimientos[3].descripcion,           # description on 2 lines
                         'John Smith De La Cruz to Wio Fixed Deposit fixed rate saver')
        self.assertEqual((usd.saldo_inicial, usd.saldo_final), (D('0'), D('1000000')))

    def test_no_control_characters_in_the_code(self):
        """3.0.8 shipped r"<backspace>WIO<backspace>" instead of r"\\bWIO\\b": Wio PDFs were never joined."""
        here = Path(__file__).resolve().parent
        for path in list(here.glob('*.py')) + list((here / 'bancos').glob('*.py')):
            for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                self.assertIsNone(re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', line), f'{path.name}:{n}')

    def test_converted_in_five_accounts(self):
        import statements
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        pdf, out = tmp / 'Monthly statement (2024.11).pdf', tmp / 'out'
        pdf.write_bytes(b'%PDF')
        out.mkdir()
        log = []
        with mock.patch.object(statements, 'extract_lines', return_value=list(WIO_PDF)), \
                mock.patch('library.enabled', return_value=False):
            ok = statements.convert_file(pdf, out, log.append)
        self.assertTrue(ok, '\n'.join(log))
        self.assertEqual(sorted(p.name for p in out.glob('*.csv')),
                         ['Monthly statement (2024.11)_AED Current.csv',
                          'Monthly statement (2024.11)_AED Savings.csv',
                          'Monthly statement (2024.11)_USD Current.csv',
                          'Monthly statement (2024.11)_USD Savings.csv'])          # EUR: no transactions
        rows = (out / 'Monthly statement (2024.11)_AED Savings.csv').read_text().splitlines()
        self.assertEqual(rows[1:], ['03/11/2024,John Smith De La Cruz to WIO AED SAVINGS ACCOUNT,367000.00',
                                    '21/11/2024,John Smith De La Cruz to Wio Fixed Deposit,3673000.00'])


# HSBC UAE statement as the macOS OCR gives it (layout of the client's anonymized text, invented figures
# that add up). Page 2 holds the table; it goes on to page 3; "0ct" = OCR reading O as zero.
HSBC_UAE_OCR = [
    '===== PAGE 1 =====',
    '      MD HSBC',
    '                                                         Premier Private Banking',
    '          Branch: 061                       Branch Number: 061',
    '                                             STATEMENT DATE           30OCT2026',
    '        ACCOUNTS AND  Currency   Account Number  Credit Limit Balance AED Equivalent',
    '        INVESTMENTS                                        (DR=Debit)   (DR=Debit)',
    '       GLOBAL MONEY ACCOUNT AED   061-123456-043           1,000,000.00 1,000,000.00',
    '                       BHD                                     0.000       0.00',
    '       EMIRATES PLATINUM AED    1234 5678 9012 3456 259,000 37,433.03DR 37,433.03DR',
    '                                                                   P.O. Box : 66',
    '                      This is a system generated statement and does not require signature',
    '===== PAGE 2 =====',
    '              • HSBC',
    '                                              Page 2 of 4',
    '       The following statement contains only AED transactions on your Global Money Account.',
    '                                 Details of Your Accounts',
    '        GLOBAL MONEY ACCOUNT     061-123456-043 IBAN - AE070200000061123456043',
    '        Date    Transaction Details             Deposits Withdrawals   Balance',
    '                                                                      (DR=Debit)',
    '                                                                       AED',
    '      28Sep2026 BALANCE BROUGHT FORWARD                              1,020,000.00',
    '       30Oct2026 PAYMENT BY 061-123456-043',
    '                TO 1234 5678 9012 3456',
    '                REF CARD-03455                              16,823.16 1,003,176.84',
    '       31Oct2026 SALARY ACME LLC                 430.00               1,003,606.84',
    '                TRANSFER OUT',
    '                REF 99                                         430.00  1,003,176.84',
    '                                                                    P.O. Box : 66',
    '===== PAGE 3 =====',
    '              • HSBC',
    '                                              Page 3 of 4',
    '        Date    Transaction Details             Deposits Withdrawals   Balance',
    '                                                                       AED',
    '       31 0ct 2026 ATM WITHDRAWAL                               3,176.84 1,000,000.00',
    '                CLOSING BALANCE                                      1,000,000.00',
    '                Transaction Summary             430.00      20,430.00',
    '                Transaction Count',
    '                      This is a system generated statement and does not require signature',
]


class HsbcUaeTests(unittest.TestCase):
    """3.1.2: HSBC UAE (scanned PDF read with the macOS OCR)."""

    def test_reader(self):
        from bancos import BANCOS, hsbc, hsbc_uae
        from bancos.comun import comprobar
        text = '\n'.join(HSBC_UAE_OCR)
        detected = [b for b in BANCOS if b.detectar(text)]
        self.assertEqual(detected[0], hsbc_uae)
        self.assertNotIn(hsbc, detected)
        exts = hsbc_uae.leer(HSBC_UAE_OCR)
        self.assertEqual(len(exts), 1)                 # the summary and the card are not accounts
        ext = exts[0]
        self.assertEqual((ext.cuenta, ext.divisa), ('Global Money Account AED', 'AED'))
        self.assertEqual((ext.saldo_inicial, ext.saldo_final), (D('1020000.00'), D('1000000.00')))
        self.assertEqual(comprobar(ext), [])           # balances and Transaction Summary add up
        self.assertEqual([(m.fecha, m.importe) for m in ext.movimientos], [
            ('30/10/2026', D('-16823.16')), ('31/10/2026', D('430.00')),
            ('31/10/2026', D('-430.00')), ('31/10/2026', D('-3176.84'))])
        self.assertEqual(ext.movimientos[0].descripcion,
                         'PAYMENT BY 061-123456-043 TO 1234 5678 9012 3456 REF CARD-03455')
        self.assertEqual(ext.movimientos[2].descripcion, 'TRANSFER OUT REF 99')   # same day, no date
        self.assertEqual(ext.movimientos[3].donde.split(',')[0], 'Page 3')

    def test_same_day_one_balance(self):
        """3.1.3: two operations under one date, only the second with a balance. The OCR may push the
        first amount under Balance, into the wrong column, onto one line or drop its decimals; a page
        break may repeat the account title. Both operations must be read, each with its own amount."""
        from bancos import hsbc_uae
        from bancos.comun import comprobar
        head = ['===== PAGE 2 =====',
                '        GLOBAL MONEY ACCOUNT     061-123456-043 IBAN - AE07',
                '        Date    Transaction Details             Deposits Withdrawals   Balance',
                '                                                                       AED',
                '      28Sep2026 BALANCE BROUGHT FORWARD                              1,020,000.00']
        tail = ['                CLOSING BALANCE                                      1,003,000.00',
                '                                                                    P.O. Box : 66']
        two = '                PAYMENT TWO                                   1,000.00 1,003,000.00'
        cases = {
            'amount only': ['       30Oct2026 PAYMENT ONE                                  16,000.00', two],
            'pushed under Balance': [
                '       30Oct2026 PAYMENT ONE BY 061-123456-043 LONG TEXT FROM OCR   16,000.00', two],
            'wrong column': ['       30Oct2026 PAYMENT ONE                    16,000.00', two],
            'one OCR line': ['       30Oct2026 PAYMENT ONE  16,000.00  PAYMENT TWO  1,000.00 1,003,000.00'],
            'no decimals': ['       30Oct2026 PAYMENT ONE                                  16,000',
                            two],
            'page break': ['       30Oct2026 PAYMENT ONE                                  16,000.00',
                           '===== PAGE 3 =====',
                           '        GLOBAL MONEY ACCOUNT     061-123456-043 IBAN - AE07',
                           '        Date    Transaction Details             Deposits Withdrawals   Balance',
                           two],
        }
        for name, rows in cases.items():
            with self.subTest(name):
                ext = hsbc_uae.leer(head + rows + tail)[0]
                self.assertEqual([(m.fecha, m.importe) for m in ext.movimientos],
                                 [('30/10/2026', D('-16000')), ('30/10/2026', D('-1000'))])
                self.assertEqual([m.descripcion.split()[:2] for m in ext.movimientos],
                                 [['PAYMENT', 'ONE'], ['PAYMENT', 'TWO']])
                self.assertEqual(comprobar(ext), [])
        # a deposit and a withdrawal the same day: the column sign is kept when it adds up
        ext = hsbc_uae.leer(head + ['       30Oct2026 SALARY                         20,000.00',
                                    '                PAYMENT                                     37,000.00 1,003,000.00']
                            + tail)[0]
        self.assertEqual([m.importe for m in ext.movimientos], [D('20000.00'), D('-37000.00')])
        # a figure under Balance that repeats the balance is not an operation
        ext = hsbc_uae.leer(head + ['       30Oct2026 NOTE                                                1,020,000.00']
                            + tail)[0]
        self.assertEqual(ext.movimientos, [])

    def test_converted(self):
        import statements
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        pdf, out = tmp / '061-123456_6.pdf', tmp / 'out'
        pdf.write_bytes(b'%PDF')
        out.mkdir()
        log = []
        with mock.patch.object(statements, 'extract_lines', return_value=list(HSBC_UAE_OCR)), \
                mock.patch('library.enabled', return_value=False):
            ok = statements.convert_file(pdf, out, log.append)
        self.assertTrue(ok, '\n'.join(log))
        csvs = list(out.glob('*.csv'))
        self.assertEqual(len(csvs), 1, [p.name for p in csvs])
        rows = csvs[0].read_text().splitlines()
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1], '30/10/2026,PAYMENT BY 061-123456-043 TO 1234 5678 9012 3456 REF CARD-03455,-16823.16')


# HSBC UAE credit card statement: layout of the client's anonymized text (3.1.4), invented figures that add
# up: opening 0.00 + 4 operations (one payment CR) = 12,069.71 owed. The table goes on to page 3.
HSBC_UAE_CARD = [
    '===== PAGE 1 =====',
    '     HSBC Bank Middle East Limited                            ﻙﻮﺪﺤﻤﻟﺍ HSBC ﺻﻨﺑ',
    '      HSBC Emirates Skywards Infinite Credit Card Statement',
    '     Statement Period: From 03 July 26 to 10 August 26',
    '                                                  Total Outstanding',
    '                                                  Statement Date (1) AED 12,069.71',
    '       Credit Card Number                                   AED 603.49',
    '       4321-1234-5678-3346',
    '===== PAGE 2 =====',
    '         Total Outstanding (Previous                    ( +) New Purchases/Cash Advances/',
    '               Statement)      (-) Payment/Refunds/Other Credits Other Debits',
    '               0.00                    500.00                     11,000.00',
    '       (+) Finance Charges/',
    '           Interest         (+) Fees       (+) VAT     Total Outstanding (Current Statement)',
    '             0.00           1,500.00       69.71              12,069.71',
    '===== PAGE 3 =====',
    '      Details of your transactions this month                 ﺭﻬﺸﻟﺍ',
    '      Transaction                                     Original Amount VAT Total Amount',
    '        Date  Posting Date Transaction Details         ﻲﻠﺻﻷﺍ (AED)',
    '                      Opening Balance ﻲﺣﺎﺘﺘﻓﻻﺍ                       0.00',
    '                      4321 1234 5678 3346',
    '                      JOHN A SMITH',
    '                      POS - (AP-123)-LA BOTIGA DEL PA EUR 40.00 172.50',
    '       28-Jul-26 29-Jul-26 BARCELONA ES',
    '                      EUR/AED 4.3125',
    '                      FOREIGN CURRENCY TRANSACTION FEE       3.36  0.17',
    '                      CARD SCHEME FEE (AS PER VISA)          2.59  0.13     178.75',
    '                      -',
    '       02-Aug-26 03-Aug-26 PAYMENT RECEIVED - THANK YOU                     500.00CR',
    '                      -',
    '                                         Page 3',
    '===== PAGE 4 =====',
    '      Transaction                                     Original Amount VAT Total Amount',
    '        Date  Posting Date Transaction Details         ﻲﻠﺻﻷﺍ (AED)',
    '                      SHOP DUBAI MALL                                  10,827.50',
    '       05-Aug-26 06-Aug-26 DUBAI AE',
    '                      -',
    '       11-Aug-26 11-Aug-26 ANNUAL FEE PRIMARY        1,500.00 63.46 1,563.46',
    '                      -',
    '      Get a complimentary 12-month membership with HSBC. Sign up by 04 December 2026.',
    '                                         Page 4',
]


class HsbcUaeCardTests(unittest.TestCase):
    """3.1.4: HSBC UAE credit card statements (the client's Claude reader missed some PDFs)."""

    def test_reader(self):
        from bancos import BANCOS, hsbc_card, hsbc_uae, hsbc_uae_card
        from bancos.comun import comprobar
        text = '\n'.join(HSBC_UAE_CARD)
        detected = [b for b in BANCOS if b.detectar(text)]
        self.assertIn(hsbc_uae_card, detected)
        self.assertNotIn(hsbc_uae, detected)
        self.assertNotIn(hsbc_card, detected)
        self.assertFalse(hsbc_uae_card.detectar('\n'.join(HSBC_UAE_OCR)))
        [ext] = hsbc_uae_card.leer(HSBC_UAE_CARD)
        self.assertEqual(ext.cuenta, 'Emirates Skywards Infinite Credit Card 3346')
        self.assertEqual((ext.saldo_inicial, ext.saldo_final), (D('0.00'), D('-12069.71')))
        self.assertEqual(comprobar(ext), [])
        self.assertEqual([(m.fecha, m.importe) for m in ext.movimientos], [
            ('29/07/2026', D('-178.75')), ('03/08/2026', D('500.00')),
            ('06/08/2026', D('-10827.50')), ('11/08/2026', D('-1563.46'))])
        self.assertEqual([m.descripcion for m in ext.movimientos], [
            'POS - (AP-123)-LA BOTIGA DEL PA EUR 40.00 BARCELONA ES', 'PAYMENT RECEIVED - THANK YOU',
            'SHOP DUBAI MALL DUBAI AE', 'ANNUAL FEE PRIMARY'])
        self.assertEqual(ext.movimientos[2].donde.split(',')[0], 'Page 4')

    def test_problems_are_reported(self):
        from bancos import hsbc_uae_card
        from bancos.comun import comprobar
        rows = [r for r in HSBC_UAE_CARD if r.strip() != '-']        # no separators: cannot be split
        [ext] = hsbc_uae_card.leer(rows)
        self.assertTrue(comprobar(ext))

    def test_sept_dates(self):
        """3.1.5: HSBC writes September as 'Sept' (17-Sept-26): those rows were not read."""
        from bancos import hsbc_uae_card
        from bancos.comun import comprobar
        rows = [r.replace('Aug-26', 'Sept-26') for r in HSBC_UAE_CARD]
        self.assertTrue(hsbc_uae_card.detectar('\n'.join(rows)))
        [ext] = hsbc_uae_card.leer(rows)
        self.assertEqual(comprobar(ext), [])
        self.assertEqual([(m.fecha, m.importe) for m in ext.movimientos], [
            ('29/07/2026', D('-178.75')), ('03/09/2026', D('500.00')),
            ('06/09/2026', D('-10827.50')), ('11/09/2026', D('-1563.46'))])
        self.assertIsNone(hsbc_uae_card._fecha('01', 'Augt', '26'))     # only 'Sept' has 4 letters

    def test_statement_without_transactions(self):
        """3.1.5: a card with 'NO TRANSACTIONS' and 0.00 balances is read (no CSV, not an error)."""
        import tempfile
        import statements
        from bancos import BANCOS, hsbc_uae_card
        from unittest import mock
        rows = HSBC_UAE_CARD[:8] + [
            '===== PAGE 2 =====',
            '      Details of your transactions this month',
            '      Transaction                                     Original Amount VAT Total Amount',
            '        Date  Posting Date Transaction Details         (AED)',
            '                      Opening Balance                       0.00',
            '                      4321 1234 5678 3346',
            '                      JOHN A SMITH',
            '                      NO TRANSACTIONS',
            '                      -',
            '                                         Page 2']
        rows = [r.replace('AED 12,069.71', 'AED 0.00') for r in rows]
        self.assertIn(hsbc_uae_card, [b for b in BANCOS if b.detectar('\n'.join(rows))])
        [ext] = hsbc_uae_card.leer(rows)
        self.assertEqual((ext.movimientos, ext.avisos), ([], []))
        self.assertEqual((ext.saldo_inicial, ext.saldo_final), (D('0.00'), D('0.00')))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(statements, 'extract_lines', return_value=rows), \
                mock.patch.object(statements, '_problem') as problem:
            pdf = Path(tmp) / 'card.pdf'
            pdf.write_bytes(b'%PDF')
            self.assertTrue(statements.convert_file(pdf, Path(tmp), log=lambda *a: None))
            problem.assert_not_called()

    def test_custom_card_reader_goes_after(self):
        """A card reader made with Claude ('HSBC Credit Card (custom)') is tried after the built-in ones."""
        import types
        import bancos
        from unittest import mock
        custom = types.SimpleNamespace(NOMBRE='HSBC Credit Card (custom)', detectar=lambda t: True)
        other = types.SimpleNamespace(NOMBRE='Some Bank (custom)', detectar=lambda t: True)
        with mock.patch('claude_reader.load_custom_readers', return_value=[custom, other]):
            bancos.recargar()
            order = list(bancos.BANCOS)
        bancos.recargar()
        self.assertEqual(order[0], other)
        self.assertLess(order.index(bancos.hsbc_uae_card), order.index(custom))
        self.assertLess(order.index(bancos.hsbc_card), order.index(custom))


class SageDescriptionTests(unittest.TestCase):
    """The CSV Description column must be something Sage imports: ASCII, never empty."""

    def test_cleaned(self):
        from bancos.comun import descripcion_csv
        self.assertEqual(descripcion_csv('Transferencia Dirección'), 'Transferencia Direccion')
        self.assertEqual(descripcion_csv('Direcci√≥n'), 'Direccion')              # UTF-8 read as Mac Roman
        self.assertEqual(descripcion_csv('DirecciÃ³n'), 'Direccion')              # UTF-8 read as Windows-1252
        self.assertEqual(descripcion_csv('NO RECONOCIDA 2.886,00 € (VISA)'), 'NO RECONOCIDA 2.886 00 EUR (VISA)')
        self.assertEqual(descripcion_csv('XXX P SHOP, NC "A";B'), 'XXX P SHOP NC A B')
        self.assertEqual(descripcion_csv('pago ????'), 'pago')
        self.assertEqual(descripcion_csv('Is it ok?'), 'Is it ok?')
        self.assertEqual(descripcion_csv('?????'), 'No description')
        self.assertEqual(descripcion_csv(''), 'No description')
        self.assertEqual(descripcion_csv(None), 'No description')
        self.assertEqual(descripcion_csv('a\tb\x00c'), 'a b c')
        self.assertTrue(descripcion_csv('A' * 200).isascii())
        self.assertLessEqual(len(descripcion_csv('word ' * 50)), 90)

    def test_csv_file(self):
        from bancos.comun import Extracto, Movimiento, escribir_csv
        ext = Extracto(banco='HSBC Premier Excel', cuenta='hkd savings')
        ext.movimientos = [Movimiento('13/01/2011', '', D('43071.30'), None, 'x'),
                           Movimiento('12/12/2012', '?????', D('5821'), None, 'x'),
                           Movimiento('30/07/2015', 'Cargo 2.886,00 € tarjeta', D('-54179'), None, 'x')]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'out.csv'
            escribir_csv(ext, path)
            data = path.read_bytes()
        self.assertTrue(data.isascii())
        self.assertEqual(data.decode().split('\r\n'), [
            'Date,Description,Amount', '13/01/2011,No description,43071.30', '12/12/2012,No description,5821.00',
            '30/07/2015,Cargo 2.886 00 EUR tarjeta,-54179.00', ''])
        self.assertNotIn(b'"', data)


class HsbcExcelTests(unittest.TestCase):
    """The client's Excel (.xls / .xlsx) with one sheet per HSBC account (fecha / concepto / debe / haber)."""

    def _workbook(self, path, sheets):
        from openpyxl import Workbook
        book = Workbook()
        book.remove(book.active)
        for name, rows in sheets.items():
            sheet = book.create_sheet(name)
            for row in rows:
                sheet.append(row)
        book.save(path)
        return path

    def test_rows_read_one_by_one(self):
        from bancos import hsbc_excel
        sheets = {'hkd savings': _hsbc_ledger_rows(), '_ANONYMIZER_INFO': [['Original format', 'x']]}
        self.assertTrue(hsbc_excel.detectar_excel(sheets, Path('Ledger.xlsx')))
        [ext] = hsbc_excel.leer_excel(sheets)
        got = [(m.fecha, m.descripcion, m.importe) for m in ext.movimientos]
        self.assertEqual(got, [('03/01/2011', 'saldo inicial', D('1000.00')),    # a transaction (3.0.7)
                               ('07/01/2011', 'intereses', D('0.28')),
                               ('20/01/2011', 'transferencia', D('430.00')),
                               ('20/01/2011', 'transferencia', D('-430.00')),
                               ('20/01/2011', 'intereses', D('0.66')),
                               ('05/02/2011', 'cambio', D('50.00')),
                               ('05/02/2011', 'cambio', D('-20.50')),
                               ('09/02/2011', 'tarjeta marzo - nota del cliente', D('-9830.30'))])
        self.assertEqual((ext.saldo_inicial, ext.saldo_final), (D('0'), D('-8799.86')))
        self.assertTrue(any('no date' in n for n in ext.notas))
        self.assertFalse(any('SALDOS' in n for n in ext.notas))             # SALDOS matches the rows

    def test_other_excel_not_taken(self):
        from bancos import hsbc_excel
        balances_sheet = {'Sheet1': [['Bank', 'Account', 'Currency', 'Date', 'Balance']]}
        self.assertFalse(hsbc_excel.detectar_excel(balances_sheet, Path('HSBC balances.xlsx')))
        ledger_other_bank = {'Hoja1': _hsbc_ledger_rows(currency_sheet=True)}
        self.assertFalse(hsbc_excel.detectar_excel(ledger_other_bank, Path('Banco X.xlsx')))
        self.assertTrue(hsbc_excel.detectar_excel(ledger_other_bank, Path('HSBC_2011-2019.xlsx')))

    def test_converted_into_the_hsbc_premier_accounts(self):
        import statements
        tmp = Path(tempfile.mkdtemp())
        old = (library.DEFAULT_ROOT, library.LOCATION_FILE)
        library.DEFAULT_ROOT, library.LOCATION_FILE = tmp / 'library', tmp / 'loc.txt'
        try:
            current = [r[:] for r in _hsbc_ledger_rows()]
            current[0][2] = 'HKD current'
            source = self._workbook(tmp / 'HSBC_A_2011-2019.xlsx', {
                'hkd savings': _hsbc_ledger_rows(), 'hkd current': current,
                'eur': _hsbc_ledger_rows(True), 'usd': _hsbc_ledger_rows(True)})
            log = []
            ok, bad = statements.convert([source], tmp / 'out', log.append, per_account=True)
            self.assertEqual((ok, bad), (1, 0), '\n'.join(log))
            self.assertEqual(sorted(p.name for p in (tmp / 'out').glob('*.csv')),
                             ['HSBC Premier_EUR_2011-01_to_2011-02.csv',
                              'HSBC Premier_HKD Current_2011-01_to_2011-02.csv',
                              'HSBC Premier_HKD Savings_2011-01_to_2011-02.csv',
                              'HSBC Premier_USD_2011-01_to_2011-02.csv'])
            rows = (tmp / 'out' / 'HSBC Premier_USD_2011-01_to_2011-02.csv').read_text().splitlines()
            self.assertEqual(rows[1], '03/01/2011,saldo inicial,1000.00')       # first row of the sheet
            self.assertEqual(rows[3:5], ['20/01/2011,transferencia,430.00', '20/01/2011,transferencia,-430.00'])
            self.assertEqual({(e['bank'], e['account']) for e in library.entries()},
                             {('HSBC Premier', a) for a in ('HKD Savings', 'HKD Current', 'EUR', 'USD')})
            # the Viewer only shows PDFs: the Excel is never offered as the statement of a row
            out_csv = (tmp / 'out' / 'HSBC Premier_USD_2011-01_to_2011-02.csv').resolve()
            self.assertTrue(all(p is None for p, _ in bank_registry.rows_for_csv(out_csv)))
        finally:
            library.DEFAULT_ROOT, library.LOCATION_FILE = old

    def test_old_xls_format(self):
        try:
            import xlwt
        except ImportError:
            self.skipTest('xlwt not installed')
        from bancos import hsbc_excel
        tmp = Path(tempfile.mkdtemp())
        book = xlwt.Workbook()
        sheet = book.add_sheet('hkd current')
        dates = xlwt.easyxf(num_format_str='dd/mm/yyyy')
        for r, row in enumerate(_hsbc_ledger_rows()):
            for c, value in enumerate(row):
                if isinstance(value, dt.datetime):
                    sheet.write(r, c, value, dates)
                elif value is not None:
                    sheet.write(r, c, value)
        book.save(str(tmp / 'HSBC.xls'))
        sheets = read_excel(tmp / 'HSBC.xls')
        self.assertTrue(hsbc_excel.detectar_excel(sheets, tmp / 'HSBC.xls'))
        [ext] = hsbc_excel.leer_excel(sheets)
        self.assertEqual(len(ext.movimientos), 8)
        self.assertEqual(ext.movimientos[0].fecha, '03/01/2011')


class ReaderFallbackAndProblemsTests(unittest.TestCase):
    """A reader created with Claude for another layout must not break PDFs that already worked, and
    every PDF that fails is kept in the problem list until it converts."""

    BAD_READER = """from decimal import Decimal
from bancos.comun import Extracto, Movimiento
NOMBRE = "Greedy Test Reader"


def detectar(texto):
    return "HSBC" in texto


def leer(lineas, ruta_pdf=None):
    ext = Extracto(banco=NOMBRE, cuenta="HKD Savings", saldo_inicial=Decimal("1"), saldo_final=Decimal("5"))
    ext.movimientos = [Movimiento("01/01/2021", "WRONG", Decimal("1"), None, "Page 1, line 1")]
    return ext
"""

    def test_fallback_and_problem_list(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest('reportlab not installed')
        import bancos
        import bank_registry
        import claude_reader as cr
        import library
        import statements
        tmp = Path(tempfile.mkdtemp())
        old = (cr.CUSTOM_DIR, library.DEFAULT_ROOT, library.LOCATION_FILE)
        cr.CUSTOM_DIR = tmp / 'custom_readers'
        library.DEFAULT_ROOT, library.LOCATION_FILE = tmp / 'library', tmp / 'loc.txt'
        try:
            cr.CUSTOM_DIR.mkdir()
            (cr.CUSTOM_DIR / 'greedy.py').write_text(self.BAD_READER, encoding='utf-8')
            bancos.recargar()
            self.assertEqual(bancos.BANCOS[0].NOMBRE, 'Greedy Test Reader (custom)')
            good = tmp / 'Statement_2021-01.pdf'
            _draw_pdf(good, HSBC_LINES)
            broken = tmp / 'Statement_2021-02.pdf'           # a balance that does not match
            _draw_pdf(broken, [l.replace('9 January 2021', '9 February 2021').replace(' Dec ', ' Jan ')
                               .replace('47,604.14', '47,999.14') for l in HSBC_LINES])
            unknown = tmp / 'Other_bank.pdf'
            _draw_pdf(unknown, ['===== PÁGINA 1 =====', 'SOME OTHER BANK', 'Date Description Amount'])
            log = []
            ok, bad = statements.convert([good, broken, unknown], tmp / 'out', log.append, per_account=True)
            self.assertEqual((ok, bad), (1, 2), '\n'.join(log))
            self.assertTrue(any('used HSBC Hong Kong' in l for l in log), '\n'.join(log))
            names = sorted(p.name for p in (tmp / 'out').glob('*.csv'))
            self.assertIn('HSBC Premier_HKD Savings_2020-12_INCOMPLETE.csv', names)
            self.assertIn('HSBC Premier_HKD Current_2020-12_to_2021-01.csv', names)
            probs = {p['name']: p for p in bank_registry.problems()}
            self.assertEqual(set(probs), {'Statement_2021-02.pdf', 'Other_bank.pdf'})
            self.assertEqual(probs['Statement_2021-02.pdf']['reason'], statements.DOES_NOT_ADD_UP)
            self.assertEqual(probs['Statement_2021-02.pdf']['accounts'], ['HKD Savings'])
            self.assertIn('balance does not match', probs['Statement_2021-02.pdf']['details'])
            self.assertIn('Greedy Test Reader', probs['Statement_2021-02.pdf']['details'])
            self.assertEqual(probs['Other_bank.pdf']['reason'], statements.NOT_RECOGNISED)
            # fixed: the PDF converts -> it leaves the list
            _draw_pdf(broken, [l.replace('9 January 2021', '9 February 2021').replace(' Dec ', ' Jan ')
                               for l in HSBC_LINES])
            log = []
            statements.convert([broken], tmp / 'out', log.append, per_account=True, retry=True)
            self.assertEqual([p['name'] for p in bank_registry.problems()], ['Other_bank.pdf'])
            names = sorted(p.name for p in (tmp / 'out').glob('*.csv'))
            self.assertEqual(names, ['HSBC Premier_HKD Current_2020-12_to_2021-01.csv',
                                     'HSBC Premier_HKD Savings_2020-12_to_2021-01.csv',
                                     'HSBC Premier_USD_2020-12_to_2021-01.csv'], '\n'.join(log))
            rows = (tmp / 'out' / names[1]).read_text().splitlines()
            self.assertEqual(len(rows), 7)                       # complete: December and January
        finally:
            cr.CUSTOM_DIR, library.DEFAULT_ROOT, library.LOCATION_FILE = old
            bancos.recargar()


class BankRegistryTests(unittest.TestCase):
    def setUp(self):
        import bank_registry as reg
        import claude_reader as cr
        self.reg, self.cr = reg, cr
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (reg.STATUS_FILE, reg.CUSTOM_DIR, reg.BACKUP_DIR, cr.CUSTOM_DIR)
        reg.STATUS_FILE = Path(self.tmp.name) / 'status.json'
        reg.CUSTOM_DIR = cr.CUSTOM_DIR = Path(self.tmp.name) / 'custom_readers'
        reg.BACKUP_DIR = reg.CUSTOM_DIR / 'backups'

    def tearDown(self):
        import bancos
        self.reg.STATUS_FILE, self.reg.CUSTOM_DIR, self.reg.BACKUP_DIR, self.cr.CUSTOM_DIR = self.old
        bancos.recargar()
        self.tmp.cleanup()

    def test_ticks_and_csv_pages(self):
        from bancos.comun import Movimiento
        reg = self.reg
        moves = [Movimiento('01/01/2022', 'A', D(1), None, 'Page 2, line 5'),
                 Movimiento('02/01/2022', 'B', D(1), None, 'line 9')]
        reg.record('HSBC Hong Kong', 'HKD Savings', Path('/x/a.pdf'), Path('/x/a.csv'), True, moves)
        reg.set_working('HSBC Hong Kong (custom)', True)
        reg.set_checked('HSBC Hong Kong', 'HKD Savings', True)
        [hsbc] = [r for r in reg.readers() if r['name'] == 'HSBC Hong Kong']
        self.assertTrue(hsbc['working'])
        self.assertEqual(hsbc['kind'], 'Built-in')
        self.assertTrue(hsbc['accounts'][0]['checked'])
        self.assertEqual(reg.pdf_for_csv(Path('/x/a.csv')), (None, [2, None]))    # PDF not on disk

    def test_fixed_builtin_replaces_it_and_restore_goes_back(self):
        import bancos
        from bancos import adcb
        reg = self.reg
        reg.CUSTOM_DIR.mkdir(parents=True)
        fixed = reg.CUSTOM_DIR / 'adcb.py'
        fixed.write_text(reg.reader_source(adcb), encoding='utf-8')
        bancos.recargar()
        self.assertNotIn(adcb, bancos.BANCOS)
        [r] = [r for r in reg.readers() if r['name'] == 'ADCB']
        self.assertEqual((r['kind'], r['can_restore']), ('Fixed with Claude', True))
        self.assertEqual(reg.restore_previous(fixed), 'The built-in reader is used again.')
        bancos.recargar()
        self.assertIn(adcb, bancos.BANCOS)
        self.assertEqual(self.cr.can_fix(adcb), '')
        from types import SimpleNamespace
        from bancos import citi, wio
        self.assertIn('opens the PDF directly', self.cr.can_fix(citi))
        self.assertIn('CSV', self.cr.can_fix(SimpleNamespace(detectar_csv=None, leer_csv=None)))
        self.assertEqual(self.cr.can_fix(wio), '')        # 3.0.9: Wio also has a PDF reader


class AnonymizerTests(unittest.TestCase):
    def test_structure_kept_values_changed(self):
        from openpyxl import Workbook, load_workbook
        from anonymize import anonymize_file
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / 'Acme Holdings.xlsx'
            wb = Workbook()
            sh = wb.active
            sh.append(['Date', 'Description', 'Balance', 'Account'])
            sh.append([dt.datetime(2022, 3, 15), 'Payment to John Smith', 1234.56, '12345678901'])
            sh.append([dt.datetime(2022, 3, 16), 'Payment to John Smith', 0, '12345678901'])
            sh.merge_cells('A5:B5')
            wb.save(src)
            out = anonymize_file(src, seed=1)
            self.assertNotIn('Acme', out.name)
            rows = list(load_workbook(out).worksheets[0].values)
            self.assertEqual(rows[0], ('Date', 'Description', 'Balance', 'Account'))
            date, desc, bal, acc = rows[1]
            self.assertEqual((date.year, date.month), (2022, 3))
            self.assertEqual(desc, 'Payment to Xxxx Xxxxx')
            self.assertNotEqual(bal, 1234.56)
            self.assertEqual(len(f'{bal:.2f}'), len('1234.56'))
            self.assertEqual(acc, 'X' * 11)
            self.assertEqual(rows[2][1], desc)      # same text -> same anonymized text
            self.assertEqual(rows[2][2], 0)         # zero stays zero


class StatementAnonymizerTests(unittest.TestCase):
    def test_csv(self):
        from anonymize import anonymize_csv
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / 'wio.csv'
            src.write_text('Account name,Account number,Date,Description,Amount\n'
                           'John Smith,9876543210,2022-01-05,Transfer from ACME,0.00\n', encoding='utf-8')
            rows = anonymize_csv(src, seed=2).read_text(encoding='utf-8').splitlines()
            self.assertEqual(rows[0], 'Account name,Account number,Date,Description,Amount')
            name, number, date, desc, amount = rows[1].split(',')
            self.assertEqual((name, number, desc, amount), ('Xxxx Xxxxx', 'X' * 10, 'Transfer from XXXX', '0.00'))
            self.assertTrue(date.startswith('2022-01-'))

    def test_csv_no_empty_lines(self):
        """Each row ends in a single \\r\\n (on Windows it used to be \\r\\r\\n: an empty line after each row)."""
        from anonymize import anonymize_csv
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / 'out.csv'
            src.write_bytes(b'Date,Description,Amount\r\n17/01/2011,Transfer,17840.99\r\n13/01/2011,,43071.30\r\n')
            data = anonymize_csv(src, seed=1).read_bytes()
            self.assertNotIn(b'\r\r', data)
            self.assertEqual(data.count(b'\r\n'), 3)

    def test_pdf(self):
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest('reportlab not installed (only needed for this test)')
        from anonymize import anonymize_pdf
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / 'Bank_2022.pdf'
            c = canvas.Canvas(str(pdf))
            c.drawString(30, 800, 'Statement for JOHN SMITH 05NOV22 account 12345678901')
            c.drawString(30, 780, '05/11/2022 TRANSFER 1,234.56 0.00')
            c.save()
            out = anonymize_pdf(pdf, seed=1)
            self.assertEqual(out.name, 'Bank_2022_ANONYMOUS.txt')
            text = out.read_text(encoding='utf-8')
            self.assertIn('===== PÁGINA 1 =====', text)
            self.assertNotIn('JOHN', text)
            self.assertNotIn('12345678901', text)
            self.assertNotIn('1,234.56', text)
            self.assertRegex(text, r'Statement for XXXX XXXXX \d\dNOV22 account X{11}')
            self.assertRegex(text, r'\d\d/11/2022 TRANSFER [1-9],\d{3}\.\d\d 0\.00')


CPB_LINES = [
    '===== PÁGINA 1 =====', '  2026 Transaction Report Mr Sample', '  Your Citi Private Bank Team:', '  Transaction Details', '   By Date',
    '  Trade Value Account Transaction Transaction Description       Txn. Exch.    Units Price in  Amount     Market',
    '  Date Date Number    Type     Number                           Ccy   Rate        Txn Ccy                Value',
    '  05Feb26 07Feb26 1/111111/111 Foreign Exchange - FX2602050001 BUY EUR 100,000.00 SELL USD EUR 0.925926 100,000.0000 EUR 100,000.00',
    '                      Buy                  108,000.00 DEAL RATE 1.0800000',
    '           0/555555/055                                                                   USD 108,000.00',
    '  05Feb26 07Feb26 1/111111/111 Foreign Exchange FX2602050001 BUY EUR 100000 SELL USD 108000 DEAL RATE 1.08',
    '                                           1.0800',
    '  05Feb26 07Feb26 1/111111/111 Foreign Exchange - FX2602050001 BUY EUR 100,000.00 SELL USD USD (108,000.0000) (108,000.00)',
    '                      Sell                 108,000.00 DEAL RATE 1.0800000',
    '           0/192384/059',
    '  20Feb26 20Feb26 1/111111/111 Xxxx Transfer - FT2605000001 PAYER LTD OWN USD 1,500.0000 1,500.00',
    '                      Incoming             ACCOUNT TRANSFER',
    '           0/192384/059',
    '                                                                                                        continued',
    '  Investment products are not insured by FDIC and may lose value.',
]


HSBC_LINES = """===== PÁGINA 1 =====
          MR JOHN SAMPLE                           Number :         123-456789-833
                                                   Branch :       CENTRAL BRANCH
                                                                    9 January 2021
          HSBC Premier - Deposits
===== PÁGINA 2 =====
          HSBC Premier Account Transaction History

          HKD Savings
          Date  Transaction Details             Deposit  Withdrawal  Balance
          8 Dec B/F BALANCE                                         52,557.23
          13 Dec CREDIT CARD PAYMENT
                4500123412341234                           953.10   51,604.13
          18 Dec CR TO 123-456789-001
                NC2012180001(16DEC20)                     4,000.00 47,604.13
          31 Dec CREDIT INTEREST                  0.01              47,604.14
          HKD Current
          Date  Transaction Details             Deposit  Withdrawal  Balance
          8 Dec B/F BALANCE                                          1,397.54
          18 Dec FROM SAMPLE J
                NC2012180002(15DEC20)           4,000.00            5,397.54
          Foreign Currency Savings
          CCY Date Transaction Details          Deposit  Withdrawal  Balance
          USD 8 Dec B/F BALANCE                                    2,677,429.23
             31 Dec CREDIT INTEREST               9.20             2,677,438.43
             31 Dec WITHDRAWAL                            33,438.43 2,644,000.00
          EUR 8 Dec B/F BALANCE                                        0.94
          Total Relationship Balance
          The Hongkong and Shanghai Banking Corporation Limited
""".splitlines()

SCPB_MONTH = """===== PÁGINA {p} =====
                    {stmt} Portfolio number Reference currency Client Statement Page
      Standard Chartered Private Bank
      Transaction          Summary
      Cash  Accounts   Transactions
                                                           Account Reference
                             Value                        currency  currency Weight
      Date  Description       date      Debit     Credit   balance balance (USD) (%)
      SINGLE IB ACCOUNT - 0123456789 - USD
            Opening Balance                             {opening}
                                          A
{rows}
===== PÁGINA {p2} =====
                    {stmt} Portfolio number Reference currency Client Statement Page
      Cash  Accounts   Transactions (continued)
      Date  Description       date      Debit     Credit   balance balance (USD) (%)
{rows2}
                                                         {closing}  {closing} 0.02
            Closing Balance      I                                     0.00
      Fixed-Term   Investments   Transactions
       Date Event      Period    Reference No Ccy   Rate   Principal Interest Total at Period End
       04 Feb 26 MATURED TIME 17 NOV 2025 - MM0123 USD 9.00000% 4,457,000.00 23,702.36 4,480,702.36
"""
SCPB_LINES = (SCPB_MONTH.format(p=1, p2=2, stmt="20 January 2026", opening="6,784.29", closing="6,784.31", rows=(
    "      05 Jan 26 CREDIT INTEREST 16 Jan 26          0.02    6,784.31"), rows2="")
    + SCPB_MONTH.format(p=3, p2=4, stmt="10 February 2026", opening="6,784.31", closing="64,484.31", rows=(
        "      02 Feb 26 MATURED TIME DEPOSIT 02 Feb 26 4,457,000.00 4,463,784.31\n"
        "            9% 17/11/2025-19/02/2026\n"
        "                                 I\n"
        "            MM0123456789\n"
        "      03 Feb 26 TIME DEPOSIT INTEREST 03 Feb 26 C23,702.36 4,487,486.67\n"
        "            9% 17/11/2025-19/02/2026       C\n"
        "\n"
        "        Please refer to the Important Information section at the end of this statement."),
        rows2=("      09 Feb 26 NEW DEPOSIT 09 Feb 26 4,423,000.00         64,486.67\n"
               "            9.1% 09/02/2026-09/05/2026\n"
               "      28 Feb 26 OD INTEREST 28 Feb 26 2.36             64,484.31"))).splitlines()


class HsbcTests(unittest.TestCase):
    def test_accounts_years_and_signs(self):
        from bancos import BANCOS, hsbc
        from bancos.comun import comprobar
        text = "\n".join(HSBC_LINES)
        self.assertEqual(next(b for b in BANCOS if b.detectar(text)), hsbc)
        result = {e.cuenta: e for e in hsbc.leer(HSBC_LINES)}
        self.assertEqual(list(result), ['HKD Savings', 'HKD Current', 'Foreign Currency Savings USD',
                                        'Foreign Currency Savings EUR'])
        for name in ('HKD Savings', 'HKD Current', 'Foreign Currency Savings USD'):
            self.assertEqual(comprobar(result[name]), [], name)
        sav = result['HKD Savings']
        self.assertEqual([(m.fecha, m.importe) for m in sav.movimientos],
                         [('13/12/2020', D('-953.10')), ('18/12/2020', D('-4000.00')), ('31/12/2020', D('0.01'))])
        self.assertEqual(sav.movimientos[1].descripcion, 'CR TO 123-456789-001 NC2012180001(16DEC20)')
        self.assertEqual((sav.saldo_inicial, sav.saldo_final), (D('52557.23'), D('47604.14')))
        self.assertEqual(result['HKD Current'].movimientos[0].importe, D('4000.00'))
        usd = result['Foreign Currency Savings USD']
        self.assertEqual([m.importe for m in usd.movimientos], [D('9.20'), D('-33438.43')])
        self.assertEqual(result['Foreign Currency Savings EUR'].movimientos, [])

    def test_replaces_the_custom_reader(self):
        import bancos
        self.assertIn('HSBC Hong Kong (Statement of Account)', bancos.SUSTITUIDOS)


HSBC_GLUED_LINES = """===== PÁGINA 1 =====
          MRJOHNSAMPLE                             Number :         123-456789-833
          www.hsbc.com.hk                                     Page1of 2
                                                                    31October2023
          HKDSavings
          Date  TransactionDetails              Deposit  Withdrawal  Balance
          6Sep  B/FBALANCE                                          1,000.00
          7Sep  CREDITCARDPAYMENT
                4500111122223333                             100.00   900.00
          5Oct  TRANSFER
                FROMSAMPLE                        50.00
                CHEQUEDEPOSIT
                NC2310050001(05OCT23)             25.00               975.00
          ForeignCurrencySavings
          CCY Date TransactionDetails           Deposit  Withdrawal  Balance
          USD 6Sep B/FBALANCE                                         500.00
             7Sep WITHDRAWAL                                   9.36
                  WITHDRAWAL                                 100.00   390.64
          TimeDeposits
          Deposit Currency PrincipalAmount Interest Start/ Maturity+Interest Balance MI
          0196 USD            162,000.00 5.340466% 2May2023/ 163,206.09  5
                                          10Nov2023                  162,000.00
          TheHongkongandShanghaiBankingCorporationLimited""".splitlines()

HSBC_CARD_LINES = """===== PÁGINA 1 =====
         MR JOHN SAMPLE                                Account number
         FLAT 1 SAMPLE BUILDING                        4500 1111 2222 3333
         HONG KONG                                     Card type        Credit limit
                                                       PREMIER CREDIT CARD HKD100,000.00
                                                Statement date Statement balance
                                                  12 JAN 2021     HKD1,250.40
         Post date Trans date        Description of transaction     Amount (HKD)
                   PREVIOUS BALANCE                                    2,000.00
                   4500 1111 2222 3333 JOHN SAMPLE 123-456789-001
         05JAN 05JAN PAYMENT BY AUTOPAY - THANK YOU                    2,000.00CR
         28DEC 26DEC SAMPLE SHOP        MADRID   ES EUR  20.00        190.80
                   *EXCHANGE RATE: 9.54000
                       Note: "CR" means Credit transaction / balance
           Account number    Card type
           4500 1111 2222 3333 PREMIER CREDIT CARD
            Statement date Statement balance PO BOX NO. 12345
              12 JAN 2021     HKD1,250.40   account number on the back of the cheque.
         Thank you for choosing HSBC.
===== PÁGINA 2 =====
                 Cardholder's name        Account number       Statement date
                  JOHN SAMPLE             4500 1111 2222 3333   12 JAN 2021
         Post date Trans date        Description of transaction     Amount (HKD)
                   4500 1111 4444 5555 M JANE SAMPLE
         30DEC 29DEC SAMPLE RESTAURANT  MADRID   ES EUR 110.00      1,049.60
                   MOBILE PAY-DEVICE:7387
         08JAN 07JAN SAMPLE STORE REFUND MADRID  ES EUR  10.00         90.00CR
         10JAN 09JAN LOCAL SHOP HONG KONG  HK                          100.00
                   STATEMENT BALANCE                                   1,250.40
                                ***** TRANSACTION SUMMARY *****
                   CREDIT/PAYMENT          :              2,090.00CR
                   PURCHASES AND ADVANCES  :              1,340.40""".splitlines()


HSBC_SPLIT_LINES = """===== PÁGINA 1 =====
          MR JOHN SAMPLE                           Number :         123-456789-833
          www.hsbc.com.hk
                                                                    28 March 2024
          HKD Savings
          Date  Transaction Details             Deposit  W ithdrawal Balance
          6 Mar B/F BALANCE                                         10,000.00
          4 Mar CREDIT CARD PAYMENT
                4500111122223333                           1,000.00 9,000.00
          10 Mar CREDIT INTEREST                  10.00
                CASH REBATE 3101
                CREDIT AS REBATE                   5.00
                POS HKD (17MAR24)S
                SAMPLE SHOP                                  500.00 8,515.00
          Im portant Notice""".splitlines()


class HsbcGluedTextTests(unittest.TestCase):
    """Some HSBC PDFs have no spaces between words and several transactions per date."""

    def test_glued_statement_with_several_transactions_per_date(self):
        from bancos import BANCOS, hsbc
        from bancos.comun import comprobar
        text = "\n".join(HSBC_GLUED_LINES)
        self.assertEqual([b for b in BANCOS if b.detectar(text)], [hsbc])
        result = {e.cuenta: e for e in hsbc.leer(HSBC_GLUED_LINES)}
        self.assertEqual(list(result), ['HKD Savings', 'Foreign Currency Savings USD'])
        for e in result.values():
            self.assertEqual(comprobar(e), [], e.cuenta)
        sav = result['HKD Savings']
        self.assertEqual([(m.fecha, m.importe) for m in sav.movimientos],
                         [('07/09/2023', D('-100.00')), ('05/10/2023', D('50.00')), ('05/10/2023', D('25.00'))])
        self.assertEqual(sav.movimientos[1].descripcion, 'TRANSFER FROMSAMPLE')
        self.assertEqual(sav.movimientos[2].descripcion, 'CHEQUEDEPOSIT NC2310050001(05OCT23)')
        usd = result['Foreign Currency Savings USD']
        self.assertEqual([m.importe for m in usd.movimientos], [D('-9.36'), D('-100.00')])

    def test_header_split_by_kerning_and_rebate_lines(self):
        from bancos import BANCOS, hsbc
        from bancos.comun import comprobar
        self.assertEqual([b for b in BANCOS if b.detectar("\n".join(HSBC_SPLIT_LINES))], [hsbc])
        [sav] = hsbc.leer(HSBC_SPLIT_LINES)
        self.assertEqual(comprobar(sav), [])
        self.assertEqual([(m.descripcion, m.importe) for m in sav.movimientos],
                         [('CREDIT CARD PAYMENT 4500111122223333', D('-1000.00')), ('CREDIT INTEREST', D('10.00')),
                          ('CASH REBATE 3101 CREDIT AS REBATE', D('5.00')),
                          ('POS HKD (17MAR24)S SAMPLE SHOP', D('-500.00'))])

    def test_rows_without_balance_that_cancel_out_and_time_deposits(self):
        """430.00 in and 430.00 out the same day (no balance on those rows) are both kept; the Time
        Deposits section (also with a transaction table) is never read."""
        from bancos import hsbc
        from bancos.comun import comprobar
        lines = """===== PAGE 1 =====
          MR JOHN SAMPLE                           Number :         123-456789-833
          www.hsbc.com.hk
                                                                    28 March 2024
          HKD Savings
          Date  Transaction Details             Deposit  Withdrawal  Balance
          6 Mar B/F BALANCE                                         10,000.00
          12 Mar FUND TRANSFER SAMPLE           430.00
                 FUND TRANSFER SAMPLE                     430.00
                 PAYMENT SHOP                             300.00     9,700.00
          20 Mar FUND TRANSFER
                 SAMPLE REF 1                   430.00
                 FUND TRANSFER
                 SAMPLE REF 1                             430.00
          21 Mar CREDIT INTEREST                  1.00               9,701.00
          Time Deposits
          Date  Transaction Details             Deposit  Withdrawal  Balance
          6 Mar B/F BALANCE                                        162,000.00
          15 Mar TIME DEPOSIT PLACEMENT       50,000.00             212,000.00
===== PAGE 2 =====
          Time Deposits (continued)
          Date  Transaction Details             Deposit  Withdrawal  Balance
          25 Mar MATURITY                                50,000.00  162,000.00
          HKD Current
          Date  Transaction Details             Deposit  Withdrawal  Balance
          6 Mar B/F BALANCE                                          1,000.00
          18 Mar TIME DEPOSIT INTEREST            5.00               1,005.00""".splitlines()
        result = {e.cuenta: e for e in hsbc.leer(lines)}
        self.assertEqual(list(result), ['HKD Savings', 'HKD Current'])
        sav = result['HKD Savings']
        self.assertEqual(comprobar(sav), [])
        self.assertEqual([m.importe for m in sav.movimientos],
                         [D('430.00'), D('-430.00'), D('-300.00'), D('430.00'), D('-430.00'), D('1.00')])
        self.assertEqual([m.importe for m in result['HKD Current'].movimientos], [D('5.00')])

    def test_time_deposit_accounts_are_left_out_and_not_joined(self):
        import account_names as an
        import statements
        from bancos.comun import Extracto
        self.assertEqual(an.account('HSBC Premier', 'Time Deposit USD'), 'Time Deposit USD')
        self.assertTrue(an.is_time_deposit('HSBC Premier Account', 'Time Deposits USD'))
        self.assertFalse(an.is_time_deposit('HSBC Premier', 'USD'))
        self.assertFalse(an.is_time_deposit('Standard Chartered', 'Time Deposit'))

        class Reader:
            NOMBRE = 'HSBC Premier (custom)'
        result = [Extracto(banco='HSBC Premier', cuenta='USD'), Extracto(banco='HSBC Premier', cuenta='Time Deposit USD')]
        self.assertEqual([e.cuenta for e in statements._without_time_deposits(Reader, result)], ['USD'])

    def test_time_deposits_section_is_removed_before_any_reader(self):
        """3.0.3: the Time Deposits section never reaches any reader (also readers created with Claude)."""
        from bancos import hsbc
        lines = """===== PAGE 3 =====
          Number              Branch                                 Page 3 of 3
                  123-456789-833      SAMPLE BRANCH
                                                                   9 November 2023
          CCY Date Transaction Details          Deposit  Withdrawal  Balance
          EUR 10 Oct CASH REBATE 4706             0.65
                  POS SAMPLE SHOP                          287.56   692,709.64
          Time Deposits
          Deposit Currency Principal Amount Interest Start/ Maturity + Interest Balance MI
          No.                            Maturity Date
          0455 USD            685,000.00 4.606796% 19 May 2023/ 170,321.07 4
                                          26 Nov 2023                685,000.00
          Total Relationship Balance
          The Hongkong and Shanghai Banking Corporation Limited""".splitlines()
        out = hsbc.sin_plazos(lines)
        self.assertFalse(any('685,000.00' in l or 'Deposit Currency' in l for l in out))
        self.assertTrue(any('692,709.64' in l for l in out))
        self.assertTrue(any('Total Relationship Balance' in l for l in out))
        # Time Deposits with its own transaction table (continued on another page), then HKD Current
        lines2 = """===== PAGE 1 =====
          HKD Savings
          Date  Transaction Details             Deposit  Withdrawal  Balance
          6 Mar B/F BALANCE                                         10,000.00
          Time Deposits
          Date  Transaction Details             Deposit  Withdrawal  Balance
          15 Mar TIME DEPOSIT PLACEMENT       50,000.00             212,000.00
===== PAGE 2 =====
          Time Deposits (continued)
          Date  Transaction Details             Deposit  Withdrawal  Balance
          25 Mar MATURITY                                50,000.00  162,000.00
          HKD Current
          Date  Transaction Details             Deposit  Withdrawal  Balance
          18 Mar TIME DEPOSIT INTEREST            5.00               1,005.00""".splitlines()
        out = hsbc.sin_plazos(lines2)
        self.assertEqual([l.strip() for l in out if l.strip()][-3:],
                         ['HKD Current', 'Date  Transaction Details             Deposit  Withdrawal  Balance',
                          '18 Mar TIME DEPOSIT INTEREST            5.00               1,005.00'])
        self.assertFalse(any('50,000.00' in l for l in out))
        self.assertEqual(sum(l.startswith('=====') for l in out), 2)

    def test_reader_made_with_claude_never_sees_time_deposits(self):
        import statements
        from unittest import mock
        from bancos.comun import Extracto
        seen = []

        class Custom:
            NOMBRE = 'HSBC Custom (custom)'
            detectar = staticmethod(lambda t: True)

            @staticmethod
            def leer(lines, path=None):
                seen.extend(lines)
                return Extracto(banco='HSBC', cuenta='USD')
        text = ['===== PAGE 1 =====', 'HSBC', '  Time Deposits', '  0455 USD  685,000.00 4.6%',
                '  Total Relationship Balance']
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(statements, 'extract_lines', return_value=text), \
                mock.patch.object(statements, 'BANCOS', [Custom]), \
                mock.patch.object(statements, '_save', return_value=True):
            statements.convert_file(tmp / 'x.pdf', tmp, log=lambda *a: None)
        self.assertTrue(seen)
        self.assertFalse(any('685,000.00' in l for l in seen))

    def test_builtin_hsbc_reader_goes_before_hsbc_readers_made_with_claude(self):
        import types
        from unittest import mock
        import bancos
        custom = [types.SimpleNamespace(NOMBRE=n) for n in
                  ('HSBC Premier (custom)', 'HSBC Premier Account (custom)', 'HSBC Credit Card (custom)', 'Other (custom)',
                   'HSBC Custom (custom)')]
        try:
            with mock.patch('claude_reader.load_custom_readers', return_value=custom):
                bancos.recargar()
                order = list(bancos.BANCOS)
        finally:
            bancos.recargar()
        self.assertEqual(order[:1], [custom[3]])
        i = order.index(bancos.hsbc)
        self.assertEqual(order[i + 1:i + 4], [custom[0], custom[1], custom[4]])
        j = order.index(bancos.hsbc_uae_card)           # HSBC card readers: after the built-in card readers
        self.assertEqual(order[j + 1], custom[2])

    def test_kerned_words_are_not_split(self):
        """A normal PDF (with spaces) whose letters have small gaps ('W' 'ithdrawal') stays as it is."""
        try:
            from reportlab.pdfbase.pdfmetrics import stringWidth
            from reportlab.pdfgen import canvas
            import pdfplumber
        except ImportError:
            self.skipTest('reportlab/pdfplumber not installed')
        from bancos.comun import texto_pagina
        tmp = Path(tempfile.mkdtemp())
        c = canvas.Canvas(str(tmp / 'kerned.pdf'))
        c.setFont('Helvetica', 8)
        for i in range(15):
            y = 800 - 12 * i
            c.drawString(50, y, 'Date Transaction Details Deposit')
            x = 50 + stringWidth('Date Transaction Details Deposit ', 'Helvetica', 8)
            for piece in ('W', 'ithdrawal', ' Balance Sum', 'm', 'ary'):
                c.drawString(x, y, piece)
                x += stringWidth(piece, 'Helvetica', 8) + 1.0      # kerning-like gap
        c.save()
        with pdfplumber.open(tmp / 'kerned.pdf') as pdf:
            first = next(l for l in texto_pagina(pdf.pages[0]).splitlines() if l.strip())
        self.assertIn('Deposit Withdrawal Balance Summary', first)

    def test_words_are_separated_when_extracting(self):
        try:
            from reportlab.pdfbase.pdfmetrics import stringWidth
            from reportlab.pdfgen import canvas
            import pdfplumber
        except ImportError:
            self.skipTest('reportlab/pdfplumber not installed')
        from bancos.comun import texto_pagina
        tmp = Path(tempfile.mkdtemp())
        for name, gap in (('glued.pdf', 1.8), ('normal.pdf', None)):
            c = canvas.Canvas(str(tmp / name))
            c.setFont('Helvetica', 8)
            for i in range(12):
                y, x = 800 - 12 * i, 50
                if gap is None:
                    c.drawString(x, y, '31 October 2023 CREDIT CARD PAYMENT')
                else:           # each word drawn apart, no space characters (as some bank PDFs do)
                    for w in ('31', 'October', '2023', 'CREDIT', 'CARD', 'PAYMENT'):
                        c.drawString(x, y, w)
                        x += stringWidth(w, 'Helvetica', 8) + gap
                c.drawString(300, y, '41,034.26')
            c.save()
            with pdfplumber.open(tmp / name) as pdf:
                first = next(l for l in texto_pagina(pdf.pages[0]).splitlines() if l.strip())
            self.assertIn('31 October 2023 CREDIT CARD PAYMENT', first, name)

    def test_anonymizer_keeps_glued_generic_words_and_valid_days(self):
        import anonymize
        from claude_reader import find_unsafe
        an = anonymize.Anonymizer(seed=3)
        self.assertEqual(an.text('Date  TransactionDetails'), 'Date  TransactionDetails')
        self.assertEqual(an.text('B/FBALANCE'), 'B/FBALANCE')
        self.assertEqual(an.text('MrJohnSmith'), 'MrXxxxXxxxx')
        out = an.text('         13DEC 31DEC SAMPLE SHOP   190.80')
        d1, d2 = int(out.split()[0][:2]), int(out.split()[1][:2])
        self.assertTrue(1 <= d1 <= 28 and 1 <= d2 <= 28, out)
        self.assertEqual(find_unsafe('Date TransactionDetails B/FBALANCE MrXxxxXxxxx', 'x'), [])
        self.assertEqual([i['item'] for i in find_unsafe('MrJohnSmith', 'x')], ['MrJohnSmith'])


class OcrTests(unittest.TestCase):
    """3.1.0: scanned pages read with the macOS OCR (Apple Vision). Vision only exists on a Mac, so here
    its answer is simulated; the layout and the whole path (convert / anonymize) are real."""

    def test_layout_puts_pieces_in_lines_and_columns(self):
        from bancos.ocr import colocar
        piezas = [  # (text, x0, top, x1, bottom) in points; second row slightly crooked
            ('Date', 36.0, 100.0, 60.0, 110.0), ('Description', 110.0, 100.5, 170.0, 110.5),
            ('Balance', 450.0, 99.6, 490.0, 109.6),
            ('15 Jul', 36.0, 120.0, 62.0, 130.0), ('SALARY', 110.0, 121.5, 150.0, 131.5),
            ('1,000.00', 450.0, 119.0, 490.0, 129.0),
            ('Total', 36.0, 300.0, 60.0, 310.0),
        ]
        lines = colocar(piezas, 595).splitlines()
        self.assertEqual(len(lines), 4)                     # 2 rows, an empty line for the gap, Total
        self.assertEqual(lines[0].split(), ['Date', 'Description', 'Balance'])
        self.assertEqual(lines[1].split(), ['15', 'Jul', 'SALARY', '1,000.00'])
        self.assertEqual(lines[0].index('Balance'), lines[1].index('1,000.00'))    # same column
        self.assertEqual(lines[0].index('Description'), lines[1].index('SALARY'))
        self.assertEqual(lines[2].strip(), '')
        self.assertEqual(colocar([], 595), '')

    def test_pieces_too_close_keep_a_space(self):
        from bancos.ocr import colocar
        line = colocar([('ABCDEFGHIJ', 0.0, 0.0, 30.0, 10.0), ('12.00', 20.0, 0.0, 40.0, 10.0)], 200)
        self.assertEqual(line.split(), ['ABCDEFGHIJ', '12.00'])

    def _scanned_pdf(self):
        try:
            from PIL import Image
            from reportlab.pdfgen import canvas
            import pdfplumber  # noqa: F401
        except ImportError:
            self.skipTest('reportlab/pdfplumber/Pillow not installed')
        tmp = Path(tempfile.mkdtemp())
        Image.new('RGB', (300, 420), 'white').save(tmp / 'scan.png')
        c = canvas.Canvas(str(tmp / 'scanned.pdf'), pagesize=(595, 842))
        c.drawImage(str(tmp / 'scan.png'), 0, 0, width=595, height=842)     # page 1: only a photo
        c.showPage()
        c.setFont('Helvetica', 9)
        c.drawString(50, 800, 'Legal notes of the bank, a normal text page')  # page 2: text
        c.save()
        return tmp / 'scanned.pdf'

    VISION = [  # what Vision answers: (text, x, y, w, h) normalised, origin at the bottom-left
        ('Date', 0.06, 0.88, 0.05, 0.012), ('Balance', 0.80, 0.88, 0.08, 0.012),
        ('15 Jul SALARY', 0.06, 0.86, 0.15, 0.012), ('1,000.00', 0.80, 0.86, 0.08, 0.012),
    ]

    def test_without_ocr_the_scanned_page_stays_empty(self):
        import pdfplumber
        from unittest import mock
        from bancos import ocr
        from bancos.comun import texto_pagina_info
        path = self._scanned_pdf()
        with mock.patch.object(ocr, 'disponible', return_value=False), pdfplumber.open(path) as pdf:
            self.assertTrue(ocr.parece_escaneada(pdf.pages[0]))
            self.assertFalse(ocr.parece_escaneada(pdf.pages[1]))
            self.assertEqual(texto_pagina_info(pdf.pages[0]), ('', False))
            self.assertIn('Legal notes', texto_pagina_info(pdf.pages[1])[0])

    def test_scanned_page_is_read_by_convert_and_anonymizer(self):
        from unittest import mock
        import anonymize
        import statements
        from bancos import ocr
        path = self._scanned_pdf()
        with mock.patch.object(ocr, 'disponible', return_value=True), \
                mock.patch.object(ocr, '_pyobjc', return_value=True), \
                mock.patch.object(ocr, '_vision', return_value=self.VISION) as vision:
            pages = []
            lines = statements.extract_lines(path, ocr_pages=pages)
            self.assertEqual(pages, [1])
            self.assertEqual(vision.call_count, 1)         # the text page is not sent to the OCR
            row = next(l for l in lines if 'SALARY' in l)
            self.assertEqual(row.split(), ['15', 'Jul', 'SALARY', '1,000.00'])
            head = next(l for l in lines if 'Balance' in l)
            self.assertEqual(head.index('Balance'), row.index('1,000.00'))
            self.assertLess(lines.index(head), lines.index(row))
            self.assertTrue(any('Legal notes' in l for l in lines))
            out = anonymize.anonymize_pdf(path, path.with_name('anon.txt'), seed=1)
        text = out.read_text(encoding='utf-8')
        self.assertIn('# Scanned pages read with the macOS OCR: [1]', text)
        self.assertNotIn('Pages without text', text)
        self.assertIn('Balance', text)

    def test_ocr_failure_does_not_stop_the_conversion(self):
        from unittest import mock
        import statements
        from bancos import ocr
        path = self._scanned_pdf()
        with mock.patch.object(ocr, 'disponible', return_value=True), \
                mock.patch.object(ocr, '_pyobjc', return_value=True), \
                mock.patch.object(ocr, '_vision', side_effect=RuntimeError('boom')), \
                mock.patch.object(ocr, '_vision_jxa', side_effect=RuntimeError('osascript: nope')):
            pages = []
            lines = statements.extract_lines(path, ocr_pages=pages)
        self.assertEqual(pages, [])
        self.assertTrue(any('Legal notes' in l for l in lines))
        self.assertIn('boom', ocr.ultimo_error)              # the reason is kept for the log / .txt
        self.assertIn('osascript: nope', ocr.ultimo_error)

    def test_without_pyobjc_vision_goes_through_osascript(self):
        """3.1.1: the client's .txt said 'the OCR could not read them' on every page. Without the
        pyobjc package (or while it is still installing) Vision is used through osascript."""
        from unittest import mock
        import statements
        from bancos import ocr
        path = self._scanned_pdf()
        with mock.patch.object(ocr, 'disponible', return_value=True), \
                mock.patch.object(ocr, '_pyobjc', return_value=False), \
                mock.patch.object(ocr, '_vision') as vision, \
                mock.patch.object(ocr, '_vision_jxa', return_value=self.VISION) as jxa:
            pages = []
            lines = statements.extract_lines(path, ocr_pages=pages)
        self.assertEqual(pages, [1])
        vision.assert_not_called()
        self.assertEqual(jxa.call_count, 1)
        self.assertTrue(any('SALARY' in l for l in lines))

    def test_osascript_answer_is_parsed(self):
        from unittest import mock
        from types import SimpleNamespace
        from bancos import ocr
        out = SimpleNamespace(returncode=0, stdout='[["15 Jul SALARY",0.06,0.86,0.15,0.012]]\n', stderr='')
        with mock.patch('subprocess.run', return_value=out) as run:
            self.assertEqual(ocr._vision_jxa(b'png'), [('15 Jul SALARY', 0.06, 0.86, 0.15, 0.012)])
        self.assertEqual(run.call_args[0][0][:3], [ocr.OSASCRIPT, '-l', 'JavaScript'])
        bad = SimpleNamespace(returncode=1, stdout='', stderr='execution error: Vision failed')
        with mock.patch('subprocess.run', return_value=bad), self.assertRaises(RuntimeError) as e:
            ocr._vision_jxa(b'png')
        self.assertIn('Vision failed', str(e.exception))

    def test_anonymized_txt_says_why_the_ocr_failed(self):
        from unittest import mock
        from types import SimpleNamespace
        import anonymize
        from bancos import ocr
        path = self._scanned_pdf()
        with mock.patch.object(ocr, 'disponible', return_value=True), \
                mock.patch.object(ocr, '_leer', side_effect=RuntimeError('Vision failed: test')), \
                mock.patch.object(anonymize, 'sys', SimpleNamespace(platform='darwin')):
            out = anonymize.anonymize_pdf(path, path.with_name('anon.txt'), seed=1)
        text = out.read_text(encoding='utf-8')
        self.assertIn('the OCR could not read them', text)
        self.assertIn('# OCR error: RuntimeError: Vision failed: test', text)

    def test_scan_saved_as_strips_counts_as_scanned(self):
        from types import SimpleNamespace
        from bancos.ocr import parece_escaneada
        strips = [{'x0': 0, 'x1': 595, 'top': i * 84.2, 'bottom': (i + 1) * 84.2} for i in range(10)]
        self.assertTrue(parece_escaneada(SimpleNamespace(width=595, height=842, images=strips), 0.8))

    def test_which_pages_need_ocr(self):
        from types import SimpleNamespace
        from bancos.ocr import necesita
        def page(cover):
            return SimpleNamespace(width=595, height=842, images=[
                {'x0': 0, 'x1': 595 * cover, 'top': 0, 'bottom': 842}] if cover else [])
        self.assertTrue(necesita(page(1.0), ''))
        self.assertTrue(necesita(page(0.5), ''))                              # a photo of half a page
        self.assertTrue(necesita(page(1.0), 'Statement of account  Page 1 of 3'))   # digital stamp on a scan
        self.assertFalse(necesita(page(0.5), 'Statement of account  Page 1 of 3'))
        self.assertTrue(necesita(page(0.0), ''))           # 3.1.1: no text -> always tried (strips, forms...)
        self.assertFalse(necesita(page(1.0), 'x' * 400))                      # a normal page with a background

    def test_vision_package_matches_pyobjc_core(self):
        from unittest import mock
        from bancos import ocr
        with mock.patch('importlib.metadata.version', return_value='11.1'):
            self.assertEqual(ocr.paquete(), 'pyobjc-framework-Vision==11.1')
        import sys as _sys
        if _sys.platform != 'darwin':
            self.assertFalse(ocr.instalar())               # never tries pip outside a Mac
        import updater
        self.assertIn('.ocr_install_tried', updater.KEEP)


class HiddenFilesTests(unittest.TestCase):
    def test_mac_metadata_files_are_ignored(self):
        import statements
        from bancos.comun import archivo_oculto
        self.assertTrue(archivo_oculto('/x/._Statement 2024.pdf'))
        self.assertTrue(archivo_oculto('~$book.csv'))
        self.assertFalse(archivo_oculto('/x/Statement 2024.pdf'))
        tmp = Path(tempfile.mkdtemp())
        (tmp / '._Statement.pdf').write_bytes(b'\x00\x05\x16\x07 Mac metadata')
        log = []
        self.assertEqual(statements.convert([tmp / '._Statement.pdf'], tmp / 'out', log.append), (0, 0))


class HsbcCardTests(unittest.TestCase):
    def test_card_statement(self):
        from bancos import BANCOS, hsbc_card
        from bancos.comun import comprobar
        text = "\n".join(HSBC_CARD_LINES)
        self.assertEqual([b for b in BANCOS if b.detectar(text)], [hsbc_card])
        [ext] = hsbc_card.leer(HSBC_CARD_LINES)
        self.assertEqual(comprobar(ext), [])
        self.assertEqual(ext.cuenta, 'Premier Credit Card 3333')
        self.assertEqual((ext.saldo_inicial, ext.saldo_final), (D('-2000.00'), D('-1250.40')))
        self.assertEqual([(m.fecha, m.importe) for m in ext.movimientos],
                         [('05/01/2021', D('2000.00')), ('28/12/2020', D('-190.80')),
                          ('30/12/2020', D('-1049.60')), ('08/01/2021', D('90.00')), ('10/01/2021', D('-100.00'))])
        self.assertEqual(ext.movimientos[1].descripcion, 'SAMPLE SHOP MADRID ES EUR 20.00')

    def test_2018_visa_statement_balance_not_readable(self):
        """2018 statements: the balance next to the date uses a font without text; card type without CARD."""
        from bancos import hsbc_card
        from bancos.comun import comprobar
        lines = [l.replace('PREMIER CREDIT CARD HKD100,000.00', 'HSBC VISA PLATINUM HKD100,000.00')
                  .replace('4500 1111 2222 3333 PREMIER CREDIT CARD', '4500 1111 2222 3333 HSBC VISA PLATINUM')
                 for l in HSBC_CARD_LINES]
        i = lines.index('                                                  12 JAN 2021     HKD1,250.40')
        lines[i:i + 1] = ['                                                  12 JAN 2021',
                          '                                                                  !"#/*,&&\'&&']
        j = next(k for k, l in enumerate(lines) if 'LOCAL SHOP' in l)
        lines.insert(j + 1, '                   CASH ADVANCE FEE')
        [ext] = hsbc_card.leer(lines)
        self.assertEqual(comprobar(ext), [])
        self.assertEqual(ext.cuenta, 'HSBC Visa Platinum 3333')
        self.assertEqual(ext.saldo_final, D('-1250.40'))                  # from STATEMENT BALANCE
        self.assertEqual(ext.movimientos[-1].descripcion, 'LOCAL SHOP HONG KONG HK CASH ADVANCE FEE')
        self.assertEqual(ext.movimientos[1].descripcion, 'SAMPLE SHOP MADRID ES EUR 20.00')

    def test_balance_in_credit_and_no_transactions(self):
        from bancos import hsbc_card
        import statements
        lines = [l for l in HSBC_CARD_LINES if not re.match(r'\s*\d{2}[A-Z]{3} ', l)]
        lines = [l.replace('HKD1,250.40', 'HKD717.28CR').replace('1,250.40', '717.28CR')
                  .replace('2,000.00', '717.28CR') for l in lines]
        [ext] = hsbc_card.leer(lines)
        self.assertEqual((ext.saldo_inicial, ext.saldo_final, ext.movimientos), (D('717.28'), D('717.28'), []))
        self.assertEqual(statements._failing_accounts([ext]), (0, 0))      # nothing to convert, not a problem

    def test_card_pdf_to_csv(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest('reportlab not installed')
        import library
        import statements
        tmp = Path(tempfile.mkdtemp())
        old = (library.DEFAULT_ROOT, library.LOCATION_FILE)
        library.DEFAULT_ROOT, library.LOCATION_FILE = tmp / 'library', tmp / 'loc.txt'
        try:
            pdf = tmp / 'Card_2021-01.pdf'
            _draw_pdf(pdf, HSBC_CARD_LINES)
            log = []
            ok, bad = statements.convert([pdf], tmp / 'out', log.append, per_account=True)
            self.assertEqual((ok, bad), (1, 0), '\n'.join(log))
            [csv_file] = (tmp / 'out').glob('*.csv')
            self.assertIn('Premier Credit Card 3333', csv_file.name)
            rows = csv_file.read_text().splitlines()
            self.assertEqual(rows[0], 'Date,Description,Amount')
            self.assertIn('28/12/2020,SAMPLE SHOP MADRID ES EUR 20.00,-190.80', rows)
            self.assertIn('05/01/2021,PAYMENT BY AUTOPAY - THANK YOU,2000.00', rows)
        finally:
            library.DEFAULT_ROOT, library.LOCATION_FILE = old


class StandardCharteredPrivateBankTests(unittest.TestCase):
    def test_months_joined_signs_from_balance(self):
        from bancos import BANCOS, scpb
        from bancos.comun import comprobar
        text = "\n".join(SCPB_LINES)
        self.assertEqual(next(b for b in BANCOS if b.detectar(text)), scpb)
        [ext] = scpb.leer(SCPB_LINES)
        self.assertEqual(ext.cuenta, '0123456789_USD')
        self.assertEqual(comprobar(ext), [])
        self.assertEqual([(m.fecha, m.importe) for m in ext.movimientos], [
            ('05/01/2026', D('0.02')), ('02/02/2026', D('4457000.00')), ('03/02/2026', D('23702.36')),
            ('09/02/2026', D('-4423000.00')), ('28/02/2026', D('-2.36'))])
        self.assertEqual(ext.movimientos[1].descripcion, 'MATURED TIME DEPOSIT 9% 17/11/2025-19/02/2026 MM0123456789')
        self.assertEqual(ext.movimientos[2].descripcion, 'TIME DEPOSIT INTEREST 9% 17/11/2025-19/02/2026')
        self.assertEqual(ext.movimientos[3].descripcion, 'NEW DEPOSIT 9.1% 09/02/2026-09/05/2026')
        self.assertEqual((ext.saldo_inicial, ext.saldo_final), (D('6784.29'), D('64484.31')))

    def test_missing_month_is_reported(self):
        from bancos import scpb
        from bancos.comun import comprobar
        lines = [l.replace('6,784.31', '6,999.99') if 'Opening' in l and i > 20 else l
                 for i, l in enumerate(SCPB_LINES)]
        [ext] = scpb.leer(lines)
        self.assertTrue(any('a month is missing' in a for a in comprobar(ext)))


class CitiPrivateBankTests(unittest.TestCase):
    def test_transaction_report(self):
        from bancos import BANCOS, citipb
        from bancos.comun import comprobar
        text = '\n'.join(CPB_LINES)
        self.assertEqual([b.NOMBRE for b in BANCOS if b.detectar(text)][0], 'Citi Private Bank')
        result = {e.cuenta: e for e in citipb.leer(CPB_LINES)}
        self.assertEqual(sorted(result), ['0-192384-059_USD', '0-555555-055_EUR'])
        usd = result['0-192384-059_USD']
        self.assertEqual(comprobar(usd), [])
        self.assertEqual([(m.fecha, m.importe) for m in usd.movimientos],
                         [('05/02/2026', D('-108000.00')), ('20/02/2026', D('1500.00'))])
        self.assertEqual(usd.movimientos[1].descripcion, 'Xxxx Transfer - Incoming PAYER LTD OWN ACCOUNT TRANSFER')
        eur = result['0-555555-055_EUR'].movimientos
        self.assertEqual((len(eur), eur[0].importe), (1, D('100000.00')))
        self.assertNotIn('FDIC', ' '.join(m.descripcion for e in result.values() for m in e.movimientos))

    def test_units_must_match_amount(self):
        from bancos import citipb
        from bancos.comun import comprobar
        lines = [l.replace('1,500.0000 1,500.00', '1,500.0000 1,600.00') for l in CPB_LINES]
        errors = [e for ext in citipb.leer(lines) for e in comprobar(ext)]
        self.assertTrue(any('do not match' in e for e in errors), errors)


CPS_LINES = [
    '===== PÁGINA 1 =====', '  Portfolio Account Summary', '  Your Citi Private Bank Team:',
    '===== PÁGINA 3 =====', '  Portfolio Account Summary', '  Transaction Details',
    '  Transaction Value Transaction Type Description        Transaction Number  Debit         Credit     Running Balance',
    '  Date    Date',
    '  4/111111/074 Current Account',
    '  US Dollar 0/111111/037 CALL DEPOSITS USD USD IBAN GB06 CITI 1234 5678 9012 02 SWIFT BIC CITIGB2L',
    '  01Jan25#                     Opening Balance                                                           1,000.00',
    '  05Feb25# 06Feb25 Transfer to Fixed Transfer to Fixed Deposit FT2503600001      500.00  1,500.00',
    '                  Deposit',
    '  10Feb25# 10Feb25 FT Outgoing Swift PAYEE LTD INVOICE 12 FT2504100002 (200.00)',
    '                               PAYMENT FOR SERVICES',
    '  10Feb25# 10Feb25 Cash Transfer Charges PAYEE LTD FT2504100003 (25.00) 1,275.00',
    '  28Feb25# 01Mar25 Credit Interest Credit Interest      CI20250228000000000001              4.50        1,279.50',
    '  31Dec25#                     Closing Balance                          (225.00)  504.50    1,279.50',
    '  Euro 0/111111/066 CALL DEPOSITS EUR EUR IBAN GB35 CITI 1234 5678 9012 03 SWIFT BIC CITIGB2L',
    '  01Jan25#                     Opening Balance                                                           0.00',
    '  31Dec25#                     Closing Balance                                                           0.00',
    '                                                                                                      continued',
    '  As a valued client, you are entitled to request a break-down of the fees.',
]


class CitiSummaryTests(unittest.TestCase):
    def test_account_summary(self):
        from bancos import BANCOS, citipb_summary
        from bancos.comun import comprobar
        self.assertEqual([b.NOMBRE for b in BANCOS if b.detectar('\n'.join(CPS_LINES))][0],
                         'Citi Private Bank (Account Summary)')
        result = {e.cuenta: e for e in citipb_summary.leer(CPS_LINES)}
        usd = result['0-111111-037_USD']
        self.assertEqual(comprobar(usd), [])
        self.assertEqual([(m.fecha, m.importe) for m in usd.movimientos],
                         [('05/02/2025', D('500.00')), ('10/02/2025', D('-200.00')),
                          ('10/02/2025', D('-25.00')), ('28/02/2025', D('4.50'))])
        self.assertEqual([m.descripcion for m in usd.movimientos],
                         ['Transfer to Fixed Deposit', 'FT Outgoing Swift PAYEE LTD INVOICE 12 PAYMENT FOR SERVICES',
                          'Cash Transfer Charges PAYEE LTD', 'Credit Interest'])
        self.assertEqual(result['0-111111-066_EUR'].movimientos, [])

    def test_page_breaks(self):
        from bancos import citipb_summary
        from bancos.comun import comprobar
        lines = list(CPS_LINES)
        cut = lines.index([x for x in lines if 'FT Outgoing Swift' in x][0]) + 1
        new_page = ['                                                                                                      continued',
                    '  As a valued client, you are entitled to request a break-down of the fees.',
                    '===== PÁGINA 4 =====', '  Portfolio Account Summary', '  Transaction Details', '                continued',
                    lines[6], lines[7], '  4/111111/074 Current Account continued', lines[9] + ' continued']
        lines = lines[:cut] + new_page + lines[cut:]
        usd = {e.cuenta: e for e in citipb_summary.leer(lines)}['0-111111-037_USD']
        self.assertEqual(comprobar(usd), [])
        self.assertEqual(usd.movimientos[1].descripcion,
                         'FT Outgoing Swift PAYEE LTD INVOICE 12 PAYMENT FOR SERVICES')   # continued on next page

    def test_wrong_balance_is_reported(self):
        from bancos import citipb_summary
        from bancos.comun import comprobar
        lines = [l.replace('(25.00) 1,275.00', '(25.00) 1,276.00') for l in CPS_LINES]
        usd = {e.cuenta: e for e in citipb_summary.leer(lines)}['0-111111-037_USD']
        self.assertTrue(any('does not match' in e for e in comprobar(usd)))


class ReviewTests(unittest.TestCase):
    def test_find_unsafe_mask_and_approve(self):
        import claude_reader as cr
        text = 'Account Group ERXXXXXXXXX-0657 Xxxxxxx BOX CORP 12345 and 99999999'
        issues = {i['item']: i['kind'] for i in cr.find_unsafe(text, 'ref 12345')}
        self.assertEqual(issues, {'BOX': 'word', 'CORP': 'word', '12345': 'number', '99999999': 'number'})
        self.assertNotIn('ERXXXXXXXXX', str(cr.find_unsafe(text, '')))     # letters + masked number: fine
        masked = cr.mask_in_text(text, 'BOX')
        self.assertIn('XXX CORP', masked)
        left = {i['item'] for i in cr.find_unsafe(masked, 'ref 12345', approved={'corp', '12345', '99999999'})}
        self.assertEqual(left, set())
        with self.assertRaises(cr.UnsafeText):
            cr.verify_client_text(text, 'ref 12345')
        cr.verify_client_text(masked, 'ref 12345', approved={'CORP', '12345', '99999999'})

    def test_remember_allowed(self):
        import anonymize
        import claude_reader as cr
        old = anonymize.EXTRA_WORDS_FILE
        with tempfile.TemporaryDirectory() as tmp:
            anonymize.EXTRA_WORDS_FILE = Path(tmp) / 'allowed_words.txt'
            anonymize.EXTRA_WORDS_FILE.write_text('# comment\nfoo\n', encoding='utf-8')
            try:
                cr.remember_allowed({'Foo', 'Placement', '12345'})
                self.assertEqual(anonymize.EXTRA_WORDS_FILE.read_text(encoding='utf-8'),
                                 '# comment\nfoo\nPlacement\n')
                self.assertEqual(anonymize.Anonymizer().text('New Placement'), 'New Placement')
            finally:
                anonymize.EXTRA_WORDS_FILE = old


class PasswordTests(unittest.TestCase):
    def setUp(self):
        try:
            from reportlab.lib.pdfencrypt import StandardEncryption
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest('reportlab not installed (only needed for this test)')
        self.folder = tempfile.TemporaryDirectory()
        self.pdf = Path(self.folder.name) / 'protected.pdf'
        c = canvas.Canvas(str(self.pdf), encrypt=StandardEncryption('1234', ownerPassword='o', strength=128))
        c.setFont('Courier', 8)
        for i, line in enumerate([
                'Statement of Account',
                'Date        Description              Chq/Ref No  Value Date   Debit      Credit      Balance',
                '01/01/2022  BALANCE B/F                          01/01/2022   0.00       0.00     10,000.00',
                '05/01/2022  INWARD REMITTANCE FROM ACME          05/01/2022   0.00   2,500.00     12,500.00',
                '31/01/2022  CLOSING BALANCE                      31/01/2022                       12,500.00']):
            c.drawString(30, 800 - 12 * i, line)
        c.save()
        from bancos import comun
        comun.CONTRASENAS.clear()

    def tearDown(self):
        self.folder.cleanup()

    def test_password_needed_wrong_and_right(self):
        from bancos.comun import PasswordRequired, probar_contrasenas
        with self.assertRaisesRegex(PasswordRequired, 'protected'):
            probar_contrasenas(self.pdf)
        with self.assertRaisesRegex(PasswordRequired, 'wrong password'):
            probar_contrasenas(self.pdf, ['bad'])
        self.assertEqual(probar_contrasenas(self.pdf, ['bad', '1234']), '1234')

    def test_convert_and_anonymize_protected(self):
        import statements
        from anonymize import anonymize_pdf
        log = []
        self.assertEqual(statements.convert([self.pdf], Path(self.folder.name) / 'out', log.append), (0, 1))
        self.assertIn('protected with a password', '\n'.join(log))
        self.assertEqual(statements.convert([self.pdf], Path(self.folder.name) / 'out', log.append,
                                            passwords=['1234']), (1, 0))
        out = anonymize_pdf(self.pdf, passwords=['1234'])
        self.assertIn('Statement of Account', out.read_text(encoding='utf-8'))


GOOD_READER = """import re
from decimal import Decimal
from bancos.comun import Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "Acme Test Bank"
RE_ROW = re.compile(r"^\\s*(\\d{2}/\\d{2}/\\d{4})\\s+(.*?)\\s+((?:[\\d,]+\\.\\d{2}\\s+)*)([\\d,]+\\.\\d{2})\\s*$")


def detectar(texto):
    return "Account Statement" in texto and bool(re.search(r"\\w{4} \\w{3}\\s+\\w{4} \\w{2}\\s+Balance", texto))


def leer(lineas, ruta_pdf=None):
    ext = Extracto(banco=NOMBRE)
    prev = None
    for n, l in enumerate(lineas, 1):
        m = RE_ROW.match(l)
        if not m:
            continue
        desc, saldo = limpiar(m.group(2)), leer_importe(m.group(4))
        if desc.lower().startswith("opening"):
            ext.saldo_inicial = prev = saldo
            continue
        if desc.lower().startswith("closing"):
            ext.saldo_final = saldo
            continue
        imp = leer_importe(m.group(3).split()[0])
        if SIGN and prev is not None and saldo < prev:
            imp = -imp
        ext.movimientos.append(Movimiento(m.group(1), desc, imp, saldo, f"Line {n}"))
        prev = saldo
    return ext
"""


class ClaudeReaderTests(unittest.TestCase):
    def setUp(self):
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest('reportlab not installed (only needed for this test)')
        import claude_reader
        self.cr = claude_reader
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (claude_reader.CUSTOM_DIR, claude_reader.REQUESTS_DIR)
        claude_reader.CUSTOM_DIR = Path(self.tmp.name) / 'custom_readers'
        claude_reader.REQUESTS_DIR = Path(self.tmp.name) / 'ai_requests'
        self.pdf = Path(self.tmp.name) / 'acme.pdf'
        c = canvas.Canvas(str(self.pdf))
        c.setFont('Courier', 8)
        for i, line in enumerate([
                'ACME BANK PLC          Account Statement',
                'Account holder: JOHN SMITH        Account number 12345678',
                'Date        Details                         Paid out    Paid in     Balance',
                '01/01/2022  Opening balance                                         10,417.23',
                '05/01/2022  PAYMENT TO JOHN SMITH            1,084.67                9,332.56',
                '20/01/2022  SALARY ACME                                  3,519.88   12,852.44',
                '31/01/2022  Closing balance                                         12,852.44']):
            c.drawString(30, 800 - 12 * i, line)
        c.save()

    def tearDown(self):
        self.cr.CUSTOM_DIR, self.cr.REQUESTS_DIR = self.old
        self.tmp.cleanup()

    def test_verify_blocks_real_words_and_numbers(self):
        v = self.cr.verify_client_text
        self.assertEqual(v('Date XXXX Xxxxx 1,234.56 Balance', 'x'), 'Date XXXX Xxxxx 1,234.56 Balance')
        with self.assertRaises(self.cr.UnsafeText):
            v('PAYMENT TO JOHN', 'x')
        with self.assertRaises(self.cr.UnsafeText):
            v('Account 55321', 'ref 55321 here')

    def test_validate_code(self):
        good = GOOD_READER.replace('SIGN and ', '')
        self.cr.validate_code(good)
        for bad in ('import os', 'x = open("a")', 'y = ().__class__', 'import socket', 'z = eval("1")'):
            with self.assertRaises(self.cr.UnsafeCode):
                self.cr.validate_code(good + '\n' + bad + '\n')

    def test_approved_items_are_sent_others_blocked(self):
        cr = self.cr
        real, anon_lines, anon, _ = cr.prepare(self.pdf)
        edited = anon_lines + ['   PLACEMENT note']
        reply = '```python\n' + GOOD_READER.replace('SIGN and ', '') + '```'
        with self.assertRaises(cr.UnsafeText):
            cr.generate_reader(self.pdf, real, edited, anon, 'k', lambda s: None, ask=lambda s, m: reply)
        sent = []
        cr.generate_reader(self.pdf, real, edited, anon, 'k', lambda s: None, approved={'PLACEMENT', 'note'},
                           ask=lambda s, m: (sent.append(m[-1]['content']), reply)[1])
        self.assertIn('PLACEMENT note', sent[0])

    def test_fix_reader_replaces_and_keeps_backup(self):
        import bank_registry as reg
        import importlib.util
        cr = self.cr
        old_dirs = (reg.CUSTOM_DIR, reg.BACKUP_DIR)
        reg.CUSTOM_DIR, reg.BACKUP_DIR = cr.CUSTOM_DIR, cr.CUSTOM_DIR / 'backups'
        try:
            real, anon_lines, anon, _ = cr.prepare(self.pdf)
            cr.CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
            current = cr.CUSTOM_DIR / 'acme_test_bank.py'
            current.write_text(GOOD_READER.replace('SIGN and ', 'True and '), encoding='utf-8')
            spec = importlib.util.spec_from_file_location('acme_cur', current)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            complaint = cr.prepare_complaint('JOHN SMITH payment 1,084.67 has the wrong sign', anon)
            self.assertNotIn('JOHN', complaint)
            self.assertIn('wrong sign', complaint)
            renamed = '```python\n' + GOOD_READER.replace('SIGN and ', '').replace('Acme Test Bank', 'Other') + '```'
            fixed = '```python\n' + GOOD_READER.replace('SIGN and ', '') + '```'
            sent, replies = [], iter([renamed, fixed])
            target, _ = cr.generate_reader(self.pdf, real, anon_lines, anon, 'k', lambda s: None,
                                           fix={'module': mod, 'complaint': complaint},
                                           ask=lambda s, m: (sent.append(m[-1]['content']), next(replies))[1])
            self.assertEqual(target, current)
            self.assertIn('This is the CURRENT reader', sent[0])
            self.assertIn('wrong sign', sent[0])
            self.assertNotIn('JOHN', ''.join(sent))
            self.assertIn('Keep NOMBRE = "Acme Test Bank"', sent[1])
            self.assertNotIn('True and', current.read_text())
            [copy] = reg.backups(current)
            self.assertIn('True and', copy.read_text())
            self.assertIn('Previous version restored', reg.restore_previous(current))
            self.assertIn('True and', current.read_text())
            self.assertEqual(len(reg.backups(current)), 1)          # the fixed one is kept too
        finally:
            reg.CUSTOM_DIR, reg.BACKUP_DIR = old_dirs

    def test_levels_choose_models(self):
        cr = self.cr
        listed = ['claude-sonnet-9-1', 'claude-opus-9-1', 'claude-haiku-9-1', 'claude-opus-8-0']
        old = (cr._available_models, cr.MODEL_FILE)
        cr._available_models = lambda key: listed
        cr.MODEL_FILE = Path(self.tmp.name) / 'no_model.txt'
        try:
            self.assertEqual(cr.models_for_attempts('k', 'fast', 2), ['claude-haiku-9-1'] * 2)
            self.assertEqual(cr.models_for_attempts('k', 'maximum', 1), ['claude-opus-9-1'])
            self.assertEqual(cr.models_for_attempts('k', 'auto', 4),
                             ['claude-sonnet-9-1', 'claude-sonnet-9-1', 'claude-opus-9-1', 'claude-opus-9-1'])
            cr._available_models = lambda key: []          # API list not available -> fallback ids
            self.assertEqual(cr.models_for_attempts('k', 'balanced', 1), ['claude-sonnet-5-5'])
        finally:
            cr._available_models, cr.MODEL_FILE = old

    def test_auto_level_switches_to_opus(self):
        cr = self.cr
        real, anon_lines, anon, _ = cr.prepare(self.pdf)
        old = (cr._available_models, cr.ask_claude, cr.MODEL_FILE)
        cr._available_models = lambda key: ['claude-sonnet-9-1', 'claude-opus-9-1']
        cr.MODEL_FILE = Path(self.tmp.name) / 'no_model.txt'
        used = []
        bad = '```python\nNOMBRE = "x"\ndef detectar(t):\n    return False\ndef leer(l, r=None):\n    return []\n```'
        good = '```python\n' + GOOD_READER.replace('SIGN and ', '') + '```'

        def fake(key, model, system, messages):
            used.append(model)
            return good if len(used) == 3 else bad
        cr.ask_claude = fake
        try:
            log = []
            cr.generate_reader(self.pdf, real, anon_lines, anon, 'k', log.append, level='auto')
        finally:
            cr._available_models, cr.ask_claude, cr.MODEL_FILE = old
        self.assertEqual(used, ['claude-sonnet-9-1', 'claude-sonnet-9-1', 'claude-opus-9-1'])
        self.assertIn('  Model: claude-opus-9-1', log)

    def test_full_flow_only_anonymized_data_is_sent(self):
        cr = self.cr
        real, anon_lines, anon, _ = cr.prepare(self.pdf)
        replies = iter([
            '```python\nimport os\nNOMBRE = "x"\ndef detectar(t): return True\ndef leer(l, r=None): return None\n```',
            '```python\n' + GOOD_READER.replace('SIGN and ', 'False and ') + '```',
            '```python\n' + GOOD_READER.replace('SIGN and ', '') + '```'])
        sent = []

        def fake_ask(system, messages):
            sent.append(messages[-1]['content'])
            return next(replies)

        log = []
        target, result = cr.generate_reader(self.pdf, real, anon_lines, anon, 'sk-test', log.append, ask=fake_ask)
        self.assertEqual(target.name, 'acme_test_bank.py')
        self.assertEqual(len(sent), 3)
        self.assertIn('Import not allowed: os', sent[1])
        self.assertIn('WRONG SIGN', sent[2])                      # real problem explained (no amounts)...
        self.assertIn('That line in the anonymized text', sent[2])
        everything = '\n'.join(sent)
        import re
        for secret in ('JOHN', 'SMITH', 'ACME', '12345678', '10,417.23', '9,332.56', '12,852.44', '10417.23',
                       '3,519.88', '1,084.67', '12852.44'):
            self.assertIsNone(re.search(r'(?<![\d,.])' + re.escape(secret) + r'(?![\d])', everything),
                              secret)                              # ...but never real data
        self.assertEqual(sum(a['n'] for a in result['accounts']), 2)
        files = sorted(p.name for p in next(cr.REQUESTS_DIR.iterdir()).iterdir())
        self.assertIn('sent_1.txt', files)

    def test_check_expected_rows(self):
        res = {'accounts': [{'rows': [['05/01/2022', '-1084.67'], ['20/01/2022', '3519.88']]}]}
        check = lambda real: self.cr.check_expected(res, [(real, 'SHOWN')])
        self.assertEqual(check('05/01/2022 PAYMENT -1,084.67'), [])
        self.assertEqual(check('PAYMENT 1,084.67'), [])                     # no sign given: any sign
        self.assertEqual(check('SALARY 3,519.88 CR'), [])
        self.assertIn('WRONG SIGN', check('PAYMENT 1,084.67 CR')[0])
        self.assertIn('WRONG SIGN', check('SALARY -3,519.88')[0])
        self.assertIn('another date', check('7/1/2022 PAYMENT -1,084.67')[0])
        self.assertIn('NOT in the result', check('FEE 12.00')[0])
        self.assertEqual(check('no amount here'), [])

    def test_instructions_and_expected_rows_are_sent_anonymized(self):
        cr = self.cr
        real, anon_lines, anon, _ = cr.prepare(self.pdf)
        told = cr.prepare_brief({'type': 'card', 'instructions': 'Payments to JOHN SMITH are money out.',
                                 'expected': '05/01/2022 PAYMENT TO JOHN SMITH -1084.67\n'
                                             '21/01/2022 SALARY ACME 3,519.88\n'}, anon)
        text = '\n'.join(told['lines'])
        for secret in ('JOHN', 'SMITH', 'ACME', '1,084.67', '1084.67', '3,519.88'):
            self.assertNotIn(secret, text)
        self.assertTrue(told['lines'][0].startswith(cr.BRIEF_TYPE_PREFIX + 'Credit card'))
        self.assertIn('money out', text)
        self.assertEqual(len(told['expected']), 2)
        head, rest = cr.split_brief(told['lines'] + anon_lines)
        self.assertEqual((head, rest), (told['lines'], anon_lines))
        good = '```python\n' + GOOD_READER.replace('SIGN and ', '') + '```'
        sent, systems = [], []

        def ask(system, messages):
            systems.append(system)
            sent.append(messages[-1]['content'])
            return good
        with self.assertRaises(cr.ClaudeError):    # the salary is on the 20th, not the 21st
            cr.generate_reader(self.pdf, real, anon_lines, anon, 'k', lambda s: None, ask=ask, max_attempts=2,
                               brief=head, expected=told['expected'])
        self.assertIn('Instructions from the user', sent[0])
        self.assertIn(cr.CARD_EXAMPLE_INTRO, systems[0])
        self.assertIn('with another date', sent[1])
        everything = '\n'.join(sent)
        for secret in ('JOHN', 'SMITH', 'ACME', '1,084.67', '3,519.88', '12,852.44'):
            self.assertNotIn(secret, everything)
        # the wrong example row deleted in the review -> it is not checked, the reader is saved
        keep = [l for l in head if 'ACME' not in l and not l.endswith(told['expected'][1][1])]
        target, _ = cr.generate_reader(self.pdf, real, anon_lines, anon, 'k', lambda s: None, ask=ask,
                                       brief=keep, expected=told['expected'])
        self.assertEqual(target.name, 'acme_test_bank.py')

    def test_cut_reply_is_explained(self):
        with self.assertRaises(self.cr.ClaudeError) as e:
            self.cr.extract_code('Here it is:\n```python\nimport re\nNOMBRE = "x"')
        self.assertIn('cut', str(e.exception))


class MacAppTests(unittest.TestCase):
    def test_bundle(self):
        import plistlib
        import subprocess
        import sys
        import mac_app
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            install = Path(tmp) / "Mr O'Brien BankTools"      # spaces and a quote in the path
            install.mkdir()
            (install / "VERSION").write_text("2.0.0")
            old = (sys.platform, mac_app.HERE, Path.home, mac_app.target_folder)
            sys.platform, mac_app.HERE = "darwin", install
            Path.home = classmethod(lambda cls: home)
            mac_app.target_folder = lambda: home / "Applications"
            (home / "Applications").mkdir()
            try:
                app = mac_app.create()
                info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
                launcher = app / "Contents" / "MacOS" / "BankTools"
                self.assertEqual((info["CFBundleExecutable"], info["CFBundleShortVersionString"]),
                                 ("BankTools", "2.0.0"))
                self.assertTrue(launcher.stat().st_mode & 0o111)
                self.assertEqual(subprocess.run(["bash", "-n", str(launcher)]).returncode, 0)
                out = subprocess.run(["bash", "-c", launcher.read_text().split("cd ")[0] + 'echo "$APP_DIR"'],
                                     capture_output=True, text=True).stdout.strip()
                self.assertEqual(out, str(install))
                self.assertTrue(mac_app.is_current(app))
                (install / "VERSION").write_text("2.1.0")
                self.assertFalse(mac_app.is_current(app))
                app2 = mac_app.create()
                self.assertEqual(plistlib.loads((app2 / "Contents" / "Info.plist").read_bytes())
                                 ["CFBundleShortVersionString"], "2.1.0")
            finally:
                sys.platform, mac_app.HERE, Path.home, mac_app.target_folder = old


class UpdaterTests(unittest.TestCase):
    def _zip(self, folder, version, files, top='BankTools/'):
        import zipfile
        z = Path(folder) / f'BankTools_{version}.zip'
        with zipfile.ZipFile(z, 'w') as zf:
            zf.writestr(top + 'VERSION', version + '\n')
            for name, content in files.items():
                zf.writestr(top + name, content)
        return z

    def test_github_release_download_and_custom_readers_kept(self):
        import hashlib
        import json
        import updater
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / 'installed'
            (app / 'custom_readers').mkdir(parents=True)
            (app / 'VERSION').write_text('2.0.0')
            (app / 'BankTools.py').write_text('old')
            (app / 'custom_readers' / 'my_bank.py').write_text('reader created with Claude')
            (app / 'library').mkdir()
            (app / 'library' / 'index.json').write_text('{}')
            z = self._zip(folder, '2.1.0', {'BankTools.py': 'new'})
            data = z.read_bytes()
            files = {
                updater.API_LATEST: json.dumps({'tag_name': 'v2.1.0', 'body': 'Faster.', 'html_url': 'page',
                                                'assets': [{'name': 'BankTools_2.1.0.zip', 'browser_download_url': 'Z'},
                                                           {'name': 'BankTools_2.1.0.zip.sha256',
                                                            'browser_download_url': 'S'}]}).encode(),
                'Z': data, 'S': (hashlib.sha256(data).hexdigest() + '  BankTools_2.1.0.zip\n').encode()}
            fetch = lambda url, **k: files[url]  # noqa: E731
            release = updater.update_available(fetch, app)
            self.assertEqual((release['version'], release['notes']), ('2.1.0', 'Faster.'))
            got = updater.download_release(release, app, fetch)
            updater.install_update(got, app, log=lambda s: None, run_pip=False)
            self.assertEqual((app / 'BankTools.py').read_text(), 'new')
            self.assertEqual((app / 'custom_readers' / 'my_bank.py').read_text(), 'reader created with Claude')
            self.assertTrue((app / 'library' / 'index.json').exists())
            self.assertIsNone(updater.update_available(fetch, app))          # now up to date
            files['S'] = b'0' * 64 + b'  BankTools_2.1.0.zip'                  # damaged download
            with self.assertRaisesRegex(updater.UpdateError, 'damaged'):
                updater.download_release(release, app, fetch)
            files[updater.API_LATEST] = json.dumps({'tag_name': 'v3.0.0', 'assets': []}).encode()
            with self.assertRaisesRegex(updater.UpdateError, 'no BankTools ZIP'):
                updater.latest_release(fetch)

    def test_update_keeps_local_data(self):
        import updater
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / 'installed'
            (app / 'bancos').mkdir(parents=True)
            (app / 'VERSION').write_text('1.0.0')
            (app / 'BankTools.py').write_text('old')
            (app / 'bancos' / 'old_bank.py').write_text('old bank')
            (app / 'requirements.txt').write_text('openpyxl')
            (app / '.venv').mkdir()
            (app / '.venv' / 'marker').write_text('libraries')
            (app / 'output').mkdir()
            (app / 'output' / 'result.csv').write_text('client data')
            (app / 'allowed_words.txt').write_text('mycolumn')
            z = self._zip(folder, '1.1.0', {'BankTools.py': 'new', 'bancos/new_bank.py': 'new bank',
                                            'requirements.txt': 'openpyxl', 'allowed_words.txt': '# empty',
                                            'output/should_not_be_copied.txt': 'x'})
            self.assertEqual(updater.inspect_update(z), ('1.1.0', 'BankTools/'))
            log = []
            self.assertEqual(updater.install_update(z, app, log.append, run_pip=False), '1.1.0')
            self.assertEqual((app / 'VERSION').read_text().strip(), '1.1.0')
            self.assertEqual((app / 'BankTools.py').read_text(), 'new')
            self.assertTrue((app / 'bancos' / 'new_bank.py').exists())
            self.assertFalse((app / 'bancos' / 'old_bank.py').exists())        # removed in new version
            self.assertEqual((app / '.venv' / 'marker').read_text(), 'libraries')
            self.assertEqual(sorted(p.name for p in (app / 'output').iterdir()), ['result.csv'])
            self.assertEqual((app / 'allowed_words.txt').read_text(), 'mycolumn')
            backups = [p for p in (app / 'backups').iterdir()]
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / 'BankTools.py').read_text(), 'old')
            self.assertIn('Libraries unchanged: nothing to install.', log)

    def test_rejects_bad_packages(self):
        import updater, zipfile
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder) / 'other.zip'
            with zipfile.ZipFile(other, 'w') as zf:
                zf.writestr('photo.jpg', 'x')
            with self.assertRaisesRegex(ValueError, 'not a BankTools package'):
                updater.inspect_update(other)
            evil = self._zip(folder, '9.9.9', {'../../evil.py': 'x', 'BankTools.py': 'x'})
            with self.assertRaisesRegex(ValueError, 'Unsafe path'):
                updater.inspect_update(evil)
            self.assertGreater(updater.version_tuple('1.10.0'), updater.version_tuple('1.9.3'))

    def test_restart_from_a_thread_ends_the_process(self):
        # The web window calls restart from a background thread while the main thread is busy with
        # the window. Before 3.0.4 that thread's sys.exit() left the old process hanging.
        import subprocess, sys
        here = Path(__file__).resolve().parent
        code = (
            'import sys, threading, subprocess\n'
            f'sys.path.insert(0, {str(here)!r})\n'
            'import updater\n'
            'started = []\n'
            'subprocess.Popen = lambda *a, **k: started.append(a)\n'
            'threading.Timer(0.2, updater.restart).start()\n'
            'threading.Event().wait()\n'       # the "window": never returns by itself
        )
        result = subprocess.run([sys.executable, '-c', code], timeout=30, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class StatementTests(unittest.TestCase):
    def test_adcb_pdf_to_csv(self):
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest('reportlab not installed (only needed for this test)')
        import statements
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / 'ADCB_Jan2022.pdf'
            c = canvas.Canvas(str(pdf))
            c.setFont('Courier', 8)
            lines = ['Statement of Account',
                     'Date        Description              Chq/Ref No  Value Date   Debit      Credit      Balance',
                     '01/01/2022  BALANCE B/F                          01/01/2022   0.00       0.00     10,000.00',
                     '05/01/2022  INWARD REMITTANCE FROM ACME          05/01/2022   0.00   2,500.00     12,500.00',
                     '20/01/2022  OUTWARD TRANSFER TO SUPPLIER, INC    20/01/2022 1,200.00     0.00     11,300.00',
                     '31/01/2022  CLOSING BALANCE                      31/01/2022                       11,300.00']
            for i, t in enumerate(lines):
                c.drawString(30, 800 - 12 * i, t)
            c.save()
            log = []
            ok, bad = statements.convert([pdf], Path(folder) / 'out', log.append)
            self.assertEqual((ok, bad), (1, 0), '\n'.join(log))
            data = (Path(folder) / 'out' / 'ADCB_Jan2022.csv').read_bytes()
            self.assertEqual(data, b'Date,Description,Amount\r\n05/01/2022,INWARD REMITTANCE FROM ACME,2500.00\r\n'
                                   b'20/01/2022,OUTWARD TRANSFER TO SUPPLIER INC,-1200.00\r\n')


class WebWindowTests(unittest.TestCase):
    """The 3.0 window: gui_web/api.py (what the page asks Python) and the Library tree, without a screen."""

    class FakeDialogs:
        def __init__(self):
            self.answers = {'open_files': [], 'folder': '', 'save': ''}

        def open_files(self, title='', types=(), multiple=True):
            return self.answers['open_files']

        def folder(self, title=''):
            return self.answers['folder']

        def save(self, title='', name='', types=()):
            return self.answers['save']

    def setUp(self):
        import library
        from gui_web import api as web_api
        self.lib, self.web = library, web_api
        self.tmp = Path(tempfile.mkdtemp())
        self.old_lib = (library.DEFAULT_ROOT, library.LOCATION_FILE)
        library.DEFAULT_ROOT, library.LOCATION_FILE = self.tmp / 'library', self.tmp / 'loc.txt'
        self.old_files = (web_api.MODE_FILE, web_api.GROUPS_FILE, web_api.CLASSIC_FILE, web_api.open_path)
        web_api.MODE_FILE, web_api.GROUPS_FILE = self.tmp / 'mode.txt', self.tmp / 'groups.json'
        web_api.CLASSIC_FILE = self.tmp / 'interface_tk.txt'
        self.opened = []
        web_api.open_path = self.opened.append                  # never opens Explorer / Finder in the tests
        self.dialogs = self.FakeDialogs()
        self.api = web_api.Api(self.dialogs)
        self.api._output = self.tmp / 'out'

    def tearDown(self):
        import shutil
        self.lib.DEFAULT_ROOT, self.lib.LOCATION_FILE = self.old_lib
        (self.web.MODE_FILE, self.web.GROUPS_FILE, self.web.CLASSIC_FILE, self.web.open_path) = self.old_files
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add(self, bank, account, name, *rows):
        from bancos.comun import Movimiento
        pdf = self.tmp / name
        pdf.write_bytes(b'%PDF ' + name.encode())
        moves = [Movimiento(d, desc, D(a), None, f'Page {n}, line 1') for n, (d, desc, a) in enumerate(rows, 1)]
        return self.lib.add_statement(bank, account, moves, pdf)

    def walk(self, nodes):
        for n in nodes:
            yield n
            yield from self.walk(n['children'])

    def test_library_tree_columns_sorting_and_gaps(self):
        from gui_web import library_view
        self.add('HSBC', 'Savings', 'jan.pdf', ('05/01/2022', 'A', '10.00'), ('06/01/2022', 'B', '-2.50'))
        self.add('HSBC', 'Savings', 'mar.pdf', ('05/03/2022', 'C', '1.00'))          # February missing
        self.add('ADCB', 'Current', 'x.pdf', ('01/02/2022', 'D', '-100.00'))
        nodes, by_node = library_view.build(self.lib, 'bank', True, '', problems=[])
        self.assertEqual([n['label'] for n in nodes], ['ADCB', 'HSBC'])
        hsbc = nodes[1]
        self.assertEqual((hsbc['rows'], hsbc['net'], hsbc['period']), (3, '8.50', '05/01/2022 – 05/03/2022'))
        account = hsbc['children'][0]
        self.assertEqual(account['check'], '⚠ missing 2022-02')
        self.assertEqual(len(by_node[account['id']]), 2)
        leaves = [n for n in self.walk(nodes) if n['leaf']]
        self.assertEqual(sorted(n['label'] for n in leaves), ['jan.pdf', 'mar.pdf', 'x.pdf'])
        self.assertEqual(library_view.used_columns(nodes), {'tags': False, 'check': True})
        nodes, _ = library_view.build(self.lib, 'bank', True, '', 'net', False, problems=[])
        self.assertEqual([n['label'] for n in nodes], ['ADCB', 'HSBC'])              # -100 before 8.50
        nodes, _ = library_view.build(self.lib, 'bank', True, '', 'rows', True, problems=[])
        self.assertEqual([n['label'] for n in nodes], ['HSBC', 'ADCB'])
        nodes, _ = library_view.build(self.lib, 'year', True, 'adcb', problems=[])
        self.assertEqual(nodes[0]['label'], '2022')
        self.assertEqual([n['label'] for n in self.walk(nodes) if n['leaf']], ['x.pdf'])
        problems = [{'bank': 'ADCB', 'accounts': ['Current']}]
        nodes, _ = library_view.build(self.lib, 'bank', True, '', problems=problems)
        self.assertEqual(nodes[0]['children'][0]['check'], '⚠ 1 PDF(s) in Problems')

    def test_library_actions_by_node(self):
        import json as _json
        self.add('HSBC', 'Savings', 'jan.pdf', ('05/01/2022', 'A', '10.00'))
        self.add('HSBC', 'Savings', 'feb.pdf', ('05/02/2022', 'B', '-1.00'))
        data = self.api.library()
        _json.dumps(data)                                         # everything can go to the page
        bank = data['nodes'][0]
        account = bank['children'][0]
        self.assertIn('2 statement(s)', data['summary'])
        self.assertIn('imported', self.api.library_set_sage([account['id']]))
        self.assertTrue(all(e.get('sage') for e in self.lib.entries()))
        self.api.library_set_sage([account['id']])               # toggle back
        self.assertFalse(any(e.get('sage') for e in self.lib.entries()))
        self.api.library_tags([bank['id']], 'Client A, Pending')
        self.api.library_tags([bank['id']], '-Pending')
        self.assertEqual(self.lib.all_tags(), ['Client A'])
        self.assertEqual(self.api.library_tags_info([bank['id']])['current'], ['Client A'])
        self.dialogs.answers['folder'] = str(self.tmp / 'sage')
        res = self.api.library_export([account['id']])
        self.assertEqual(res['files'], ['HSBC_Savings_2022-01_to_2022-02.csv: 2 rows, 05/01/2022 – 05/02/2022'])
        self.assertEqual(self.opened, [str(self.tmp / 'sage')])
        both = self.api.library_open([account['id']])
        self.assertTrue(both['csv'].endswith('.csv') and both['pdf'] == '')
        self.api.library()
        leaf = [n for n in self.walk(self.api.library()['nodes']) if n['leaf']][0]
        one = self.api.library_open([leaf['id']])
        self.assertTrue(one['pdf'].endswith('.pdf'))
        rows = self.api.viewer_load(one['csv'])
        self.assertEqual(len(rows['pages']), 1)
        info = self.api.library_rename_info([account['id']])
        self.assertEqual((info['bank'], info['account'], info['whole']), ('HSBC', 'Savings', True))
        self.assertEqual(self.api.library_rename([account['id']], 'Savings 001'), '2 month file(s) moved to Savings 001.')
        self.assertEqual(self.lib.accounts(), [('HSBC', 'Savings 001')])
        bank = self.api.library()['nodes'][0]
        self.api.library_remove([bank['id']])
        self.assertEqual(self.lib.entries(), [])
        with self.assertRaisesRegex(ValueError, 'Select an account'):
            self.api.library_set_sage([])

    def test_viewer_rows_and_totals(self):
        csv = self.tmp / 'x.csv'
        csv.write_bytes(b'Date,Description,Amount\r\n01/01/2022,"In, cash",100.00\r\n\r\n02/01/2022,Out,-30.50\r\n')
        res = self.api.viewer_load(str(csv))
        self.assertEqual([(r['description'], r['neg']) for r in res['rows']], [('In, cash', False), ('Out', True)])
        self.assertIn('in 100.00', res['info'])
        self.assertIn('net 69.50', res['info'])
        (self.tmp / 'out').mkdir()
        (self.tmp / 'out' / 'a.csv').write_text('x', encoding='utf-8')
        self.assertEqual([f['name'] for f in self.api.viewer_files()], ['a.csv'])

    def test_files_settings_and_lists(self):
        import json as _json
        folder = self.tmp / 'in'
        folder.mkdir()
        for name in ('a.pdf', 'b.CSV', '._a.pdf', 'notes.txt'):
            (folder / name).write_bytes(b'x')
        self.assertEqual([f['name'] for f in self.api.describe_files([str(folder)])], ['a.pdf', 'b.CSV'])
        self.assertEqual(self.api.locked_pdfs([str(folder / 'b.CSV')]), [])
        self.assertTrue(self.api.set_per_account(True))
        self.assertFalse(self.api.set_per_account(False))
        self.assertTrue(self.api.use_classic(True))
        self.assertTrue(self.web.CLASSIC_FILE.exists())
        self.assertFalse(self.api.use_classic(False))
        state = self.api.state()
        self.assertEqual(state['output'], str(self.tmp / 'out'))
        for value in (state, self.api.problems(), self.api.readers(), self.api.claude_levels()):
            _json.dumps(value)
        self.assertTrue(any(r['name'] for r in self.api.readers()))
        self.dialogs.answers['folder'] = str(self.tmp / 'elsewhere')
        self.assertEqual(self.api.choose_output(), str(self.tmp / 'elsewhere'))
        bad = self.tmp / 'bad.zip'
        bad.write_bytes(b'not a zip')
        self.assertIn('not a ZIP', self.api.inspect_zip(str(bad))['error'])

    def test_jobs_report_lines_and_errors(self):
        def work(job, n):
            job.log('first\nsecond')
            if n < 0:
                raise ValueError('negative')
            return {'n': n}
        res = self.api._wait(self.api._start(work, 3))
        self.assertEqual((res['lines'], res['result'], res['error']), (['first', 'second'], {'n': 3}, ''))
        self.assertEqual(self.api.job_poll('j1', 1)['lines'], ['second'])          # only the new lines
        res = self.api._wait(self.api._start(work, -1))
        self.assertEqual(res['error'], 'negative')
        self.assertTrue(self.api.job_poll('nope')['done'])

    def test_convert_job(self):
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest('reportlab not installed')
        pdf = self.tmp / 'ADCB_Jan2022.pdf'
        c = canvas.Canvas(str(pdf))
        c.setFont('Courier', 8)
        for i, t in enumerate(['Statement of Account',
                               'Date        Description              Chq/Ref No  Value Date   Debit      Credit      Balance',
                               '01/01/2022  BALANCE B/F                          01/01/2022   0.00       0.00     10,000.00',
                               '05/01/2022  INWARD REMITTANCE FROM ACME          05/01/2022   0.00   2,500.00     12,500.00',
                               '31/01/2022  CLOSING BALANCE                      31/01/2022                       12,500.00']):
            c.drawString(30, 800 - 12 * i, t)
        c.save()
        res = self.api._wait(self.api.convert([str(pdf)], False))
        self.assertEqual((res['result']['ok'], res['result']['bad']), (1, 0), '\n'.join(res['lines']))
        self.assertTrue((self.tmp / 'out' / 'ADCB_Jan2022.csv').exists())
        self.assertEqual(self.api.pdf_info(str(pdf))['pages'], 1)
        page = self.api.pdf_page(str(pdf), 1, 100)
        self.assertTrue(page.get('image', '').startswith('data:image/png;base64,') or 'text' in page)

    def test_page_only_calls_methods_that_exist(self):
        js = (Path(__file__).parent / 'gui_web' / 'app.js').read_text(encoding='utf-8')
        html = (Path(__file__).parent / 'gui_web' / 'index.html').read_text(encoding='utf-8')
        called = set(re.findall(r'\bapi\("(\w+)"', js)) | set(re.findall(r'pywebview\.api\.(\w+)\(', js))
        self.assertGreater(len(called), 40)
        missing = sorted(name for name in called if not callable(getattr(self.web.Api, name, None)))
        self.assertEqual(missing, [])
        self.assertIn('src="app.js"', html)
        self.assertIn('href="app.css"', html)
        self.assertNotRegex(html + js, r'https?://(?!github)')           # nothing from the Internet

    def test_start_chooses_window(self):
        import sys as _sys
        import updater
        import BankTools
        self.assertIn('interface_tk.txt', updater.KEEP)
        self.assertIn('.web_install_tried', updater.KEEP)
        self.assertIn('pywebview', (Path(__file__).parent / 'requirements-extra.txt').read_text())
        calls = []
        old = (BankTools.CLASSIC_FILE, BankTools.run_classic, BankTools.web_available, _sys.argv)
        BankTools.CLASSIC_FILE = self.tmp / 'interface_tk.txt'
        BankTools.run_classic = lambda: calls.append('tk')
        try:
            _sys.argv = ['BankTools.py', '--tk']
            BankTools.main()
            self.assertEqual(calls, ['tk'])
            _sys.argv = ['BankTools.py']
            BankTools.web_available = lambda: False
            BankTools.WEB_MARKER, old_marker = self.tmp / 'marker', BankTools.WEB_MARKER
            (self.tmp / 'marker').write_text('1')                  # already tried: nothing installed
            try:
                BankTools.main()
            finally:
                BankTools.WEB_MARKER = old_marker
            self.assertEqual(calls, ['tk', 'tk'])
            BankTools.CLASSIC_FILE.write_text('x')
            BankTools.web_available = lambda: self.fail('the classic window was chosen')
            BankTools.main()
            self.assertEqual(calls, ['tk', 'tk', 'tk'])
        finally:
            BankTools.CLASSIC_FILE, BankTools.run_classic, BankTools.web_available, _sys.argv = old


if __name__ == '__main__':
    unittest.main()
