BANKTOOLS
=========
One window with six pages, chosen in the dark sidebar on the left. Everything runs on this computer
(no Internet needed once installed):
  Convert            bank PDFs (or the bank's CSV) into the CSV for the accounting program
                     (one CSV per account for Sage); every statement is also kept in the Library
  Library            every statement and CSV by bank > account > year > month; tags, "imported in
                     Sage" marks, "Export for Sage" = ONE CSV per account for any period
  Viewer             a CSV next to its PDF, to check the result (click a row = its PDF page)
  Average balances   annual / quarterly average balances report from an Excel file
  Banks              Problems (every PDF that could not be converted, until it converts) and
                     Readers (the banks BankTools reads, Working / Checked ticks); create or fix a
                     reader with Claude - ONLY anonymized text is sent
  Settings           Claude API key, updates, Library folder, tools (Anonymize a file..., install
                     update from ZIP, user guide, about) and the choice of window
Keyboard: Ctrl/Cmd+O add statements, Ctrl/Cmd+1 ... 6 go to a page.
Each page has a "Help" link (top right) with the details. Secondary actions are in the "More" button
and in the right-click menu of each list. A red number next to "Banks" = PDFs in Problems.

THE WINDOW (version 3)
Since 3.0 the window is a page drawn by the computer's own web engine (WebView2 on Windows, WebKit on
a Mac) with the library pywebview. It is still 100 % local: nothing is loaded from the Internet.
If pywebview is not installed yet (e.g. after updating from version 2 without Internet), BankTools
opens the classic window (the one of version 2, with the same functions and a menu bar) and installs
pywebview in the background once; the new window opens from the next start.
To always use the classic window: Settings > Window > "Open the classic window next time" (or start
BankTools.py --tk). The classic window has Settings > Window > "Use the new window" to come back.

INSTALLATION ON WINDOWS (Windows 10/11, 64-bit)
1. Extract the whole ZIP into a permanent folder (for example C:\BankTools).
2. Double-click Install_Windows.bat. It needs Internet the first time.
   - If Python is missing, it downloads the official Python from python.org, checks its signature
     and installs it for your user only.
   - It installs the libraries in a private environment (.venv) and creates a desktop shortcut.
3. Afterwards: use the BankTools shortcut on the desktop (with the BankTools icon) or Open_Windows.bat.
   If the computer has no Internet: Open_Windows.bat also works without installing, as long as the
   Python already installed has these libraries: tkinter, openpyxl, xlrd, xlwt, pdfplumber.

INSTALLATION ON MAC (macOS 11 or later)
1. Extract the whole ZIP into a permanent folder.
2. Double-click Install_Mac.command (needs Internet the first time).
   If macOS blocks it: open Terminal, type /bin/bash and a space, drag Install_Mac.command into
   Terminal and press Enter. Gatekeeper is not disabled.
3. The installer creates BankTools.app in Applications (or in your user's Applications folder).
   From then on, open BankTools like any Mac program: Launchpad, Spotlight (Cmd+Space, type
   BankTools) or the Applications folder. Drag it to the Dock to keep it there.
   The app uses this BankTools folder: do not move or delete the folder. If you do move it, open
   Open_Mac.command once from the new place and the app is updated automatically.
   (BankTools.app is also created/updated automatically every time BankTools starts.)

PDF support (only for the Bank statements tab) is installed separately (requirements-pdf.txt).
If it cannot be installed (for example on an older Mac without Apple developer tools), the
installer shows a WARNING and continues: Average balances and Anonymize Excel work normally.
To add it later on a Mac: in Terminal run  xcode-select --install , accept, wait until it
finishes, and run Install_Mac.command again.

Do not move the folder after installing. If you move it, delete the .venv folder and install again.

------------------------------------------------------------------------------------------------
1. BANK STATEMENTS -> CSV
------------------------------------------------------------------------------------------------
- Add the PDF / CSV files (Add files... or Add folder...). Banks, months and years can be mixed.
- Choose the output folder (by default the "output" folder inside BankTools) and press Convert.
- Output format (always): Date,Description,Amount
    comma separator, header, date DD/MM/YYYY, decimal point without thousands separator,
    payments negative, UTF-8, CRLF, description max. 90 characters, no opening/closing rows.
- One CSV per account. Files with several accounts give NAME_<account>.csv.
- Every statement is checked (previous balance + amount = balance, closing balance, totals).
  If it does not add up, no CSV is created: NAME_ERRORS.txt explains why (it only contains
  amounts and positions, so it can be shared for support).

Supported banks
  ADCB                 digital PDF
  Emirates NBD         digital PDF; scanned PDFs are read with the local AI model (see below)
  Citigold             digital PDF, one CSV per account
  Citi Private Bank    "Transaction Report" PDF (Transaction Details - By Date), one CSV per
                       account and currency (NAME_<account>_<CURRENCY>.csv). This report has no
                       balances, so it is checked row by row instead: Units must equal Amount and
                       every line of the table must be understood. "Foreign Exchange" rows without
                       amounts (deal information) are skipped; the two legs (Buy / Sell) are kept.
  Standard Chartered   scanned PDF with OCR (USD, AED, EUR), one CSV per account number.
                       If OCR made an amount unreadable, it is deduced from the balances only when
                       it fits what was read; the log shows "Check: ..." so it can be verified.
  Citi Private Bank    "Account Summary" PDF (Transaction Details by account), one CSV per account
                       and currency. Checked with the opening balance, every balance shown, the
                       closing balance and the debit/credit totals of the closing row.
  Standard Chartered   Private Bank (Singapore) "Statement of Accounts" PDF, also several months in
  Private Bank         one PDF: the "Cash Accounts Transactions" of every month are joined into one
                       CSV per account and currency (NAME_<account>_<CURRENCY>.csv). Debit/credit
                       comes from the balances; each month's opening balance must be the previous
                       closing balance (otherwise the report says a month is missing).
  HSBC Hong Kong       Premier / Advance statement PDF, one CSV per account (HKD Savings, HKD Current)
                       and one per currency of "Foreign Currency Savings". The year comes from the
                       statement date (December rows in a January statement = previous year).
                       It replaces the HSBC reader created with Claude (that one is no longer used).
                       Also PDFs without spaces between words and with several transactions per date.
  HSBC Hong Kong       credit card statement PDF (Premier Credit Card, Visa...), one CSV per card
  Credit Card          account. Purchases and charges are negative, "CR" lines (payments to the card,
                       refunds) positive. Date = post date. The amount in foreign currency stays in
                       the description. Previous balance + transactions = statement balance.
  HSBC UAE             credit card statement PDF (e.g. Emirates Skywards Infinite Credit Card), one CSV
  Credit Card          per card ("... Credit Card 1234"). One row per transaction with the Total Amount
                       in AED (foreign currency fees and VAT included); date = posting date. Purchases
                       and fees negative, "CR" (payments, refunds) positive. Opening balance + rows =
                       total outstanding of page 1. Tried before the HSBC card readers made with Claude.
  Wio                  the monthly statement PDF or the bank's CSV, one CSV per account: AED / USD / EUR Current and
                       AED / USD Savings (all savings accounts of a currency joined)

Scanned statements on a Mac (OCR, since 3.1.0)
- Pages that are only a picture are read with the text recognizer built into macOS (Apple Vision).
  Nothing to download or set up: BankTools installs the small package it needs the first time it
  opens on a Mac (Internet needed that once). Nothing leaves the Mac.
- The text keeps its lines and columns, so the readers, the anonymizer and "Create reader with
  Claude" use it like a normal PDF. The Convert log shows "[OCR]" for those pages.
- A bank still needs its reader. For a new scanned bank: anonymize one statement and send the text.
- On Windows there is no OCR: scanned pages stay without text.

Scanned Emirates NBD statements (local AI)
- Open LM Studio, load a vision model and set the server to Running (Developer tab,
  http://localhost:1234). Load only that model. Recommended context length: 32768.
- Each page is sent as an image, one page per request. Pages already read are kept in the
  "cache" folder, so if the process stops, running it again only repeats the missing pages.
- Nothing leaves the computer: the program only connects to localhost.

The converter can also run without the window: put the files in "input" and run
  py statements.py      (the CSVs appear in "output")

------------------------------------------------------------------------------------------------
2. AVERAGE BALANCES
------------------------------------------------------------------------------------------------
1. Select (or drop) the .xls or .xlsx file and choose the sheet with the records.
2. Write the year to analyse.
3. Choose the results: annual average, quarterly averages (all quarters or only the last one,
   Q4), opening/closing balances, detail by account, By account (EUR) and calculation periods.
4. Press Generate Excel report and choose name, folder and format (.xlsx or .xls).
   The input file is never overwritten.

Input: two layouts are recognised automatically
(A) Accounting program export (.xls as it comes from the program):
      Bank Account | Debit | Credit | Balance, one block per account:
      "BANK - ACCOUNT CURRENCY" header, "Opening Balance as at: dd/mm/yyyy", one row per
      transaction (date, Debit or Credit, running Balance), "Closing Balance as at: ...".
    - Bank = text before " - ". Account = text between " - " and the currency. Any text after
      the currency is added to the account name.
    - Opening/closing in the Debit column = positive, in the Credit column = negative.
    - Checks: every balance = previous balance +/- the transaction, closing balance = last
      balance. If something does not add up the report is not created and the row is shown.
    - If the same account appears twice, it is reported separately as "ACCOUNT (2)" and a
      warning is shown before creating the report.
(B) Simple table with five columns: Bank, Account, Currency, Date, Balance (the Spanish headers
    Banco, Cuenta, Moneda, Fecha, Saldo are also accepted). One row per balance change.
    Balance = the account balance AFTER each transaction, not the transaction amount.
    Use the template (Create input template) if needed.
- Dates: Excel date cell, dd/mm/yyyy or yyyy-mm-dd. Account: store it as TEXT to keep leading
  zeros. Amounts: preferably numeric cells; texts 1.234,56 and 1,234.56 are accepted. With a
  single point it is a decimal point. No currency symbols in the balance cells.
- Files exported as "Excel" that are really HTML or XML tables are also read.

Filter groups (optional) - one sheet per group
- Press "+ Add filter group". Each group has a "Sheet name" and one or more filters
  ("Contains: ..."; "+ Add filter" adds another one, "Remove" deletes it; "Remove group" deletes
  the whole group).
- Each group creates ONE sheet with the transactions of the selected year whose
  "Account / Customer / Supplier" contains ANY of the group's filters (upper/lower case and
  accents do not matter). Example: group "Acme and interest" with filters "acme" and "interest"
  lists every transaction with acme OR interest, in the order of the input file.
- Columns: Bank, Account, Currency, Date, Description, Reference, Transaction type,
  Account / Customer / Supplier, Matched filter (which filter(s) found it), Debit, Credit, Balance,
  and the EUR conversion of each transaction: Rate source, Rate publication used, EUR per unit,
  Debit EUR, Credit EUR. Last row: Total (EUR).
- EUR = amount converted with the official rate of the DATE OF THE TRANSACTION (USD: ECB,
  AED: CBUAE, EUR not converted; weekends / holidays: the latest earlier publication).
- The groups are remembered on this computer (filter_groups.json, kept by updates).
- Needs the accounting export with the column "Account / Customer / Supplier". Empty filters and
  groups without filters are ignored.
- The input sheet with a recognised layout is selected automatically when the file is loaded.

Sheets in EUR - official rates of each movement date (option on by default)
- Summary (EUR): same as "Summary" (one row per currency), but with the values in EUR: each
  account is converted to EUR day by day (rate of each movement date) and then the accounts of
  the same currency are added up. Last row "Total (EUR)" = all currencies together (all in EUR).
- By account (EUR): same columns as "By account", all in EUR. Each balance is converted with the official rate of
  the DATE OF THE MOVEMENT that produced that balance (the opening balance: the date of its
  movement, even if it is from the previous year).
- USD -> EUR: European Central Bank (ECB) euro reference rate, US dollar/Euro
  (https://www.ecb.europa.eu/stats/eurofxref/). The ECB gives USD per 1 EUR: EUR = USD / rate.
  Example: 100 USD on 01/01/2022 -> ECB 31/12/2021 = 1.1326 -> 88.29 EUR.
- AED -> EUR: Central Bank of the UAE (https://centralbank.ae/en/forex-eibor/exchange-rates/),
  EUR series (AED per 1 EUR): EUR = AED / rate.
- EUR accounts are not changed.
- EXCEPTION - Closing balance (EUR) (Spanish practice): the closing balance is converted with the
  rate of 31 DECEMBER of the year (if there is no publication that day, the latest earlier one,
  e.g. 30/12/2022), not with the rate of its movement date. Summary (EUR) adds up these values.
  Example: closing 1,000 USD at 31/12/2022 -> ECB 30/12/2022 = 1.0666 -> 937.56 EUR.
  The rate used for each currency is shown in Criteria ("Closing rate USD", ...).
- Weekends / holidays (no publication that day): the latest earlier publication of that source
  is used.
- EUR averages = sum(balance in EUR x days) / days. With "Detail of periods" ticked, the
  Balance periods sheet shows, for each period, the movement date, the rate source (ECB/CBUAE),
  the publication used, the EUR-per-unit factor and the balance in EUR, to check every figure.
- The rates are INCLUDED in BankTools (nothing is downloaded):
  ECB USD/EUR from 04/01/1999 to 12/11/2026 (assets/ecb, file downloaded from the ECB) and
  CBUAE EUR from 18/04/2018 to 12/11/2026 (assets/cbuae, file downloaded from CBUAE).
  Other currencies (GBP, JPY, CHF...) or later dates need a new BankTools version with those
  official files; the report explains it if they are needed.

Calculation
- Average balance = sum(daily closing balance x days) / days in the period. Calendar quarters.
  Leap years are taken into account.
- The last record of each day is used (in file order).
- The balance on 1 January (or the last earlier balance) is used. An account opened during the
  year needs a zero balance on 1 January. A balance is never invented.
- If there are no records after the last balance, it is kept until the end of the year.
- Negative balances are included with their sign.
- The summary adds up the accounts of the same currency; different currencies are never mixed.
- The program cannot detect missing records: provide the complete list.
- Results are VALUES, not Excel formulas. Change the input and generate again to update.
- Old .xls: max. 65,536 rows and 256 columns; use .xlsx for more.

------------------------------------------------------------------------------------------------
3. ANONYMIZE FILES
------------------------------------------------------------------------------------------------
To add a new bank (or a new Excel layout), send an anonymized copy instead of the real file.
The copy is created next to the original with the name anonymized too; the original is not changed.
- Bank statements (PDF / CSV)...  select one or several files:
    PDF -> NAME_ANONYMOUS.txt : the text of every page with its layout (positions), exactly as the
           bank readers see it. Scanned pages without text are listed at the top.
    CSV -> NAME_ANONYMOUS.csv : same separator, header row kept, every other cell anonymized.
- Excel file...  -> NAME_ANONYMOUS.xlsx : sheets, rows, columns, cell types, number formats,
           merged cells, bold and column widths kept. Formulas are replaced by their values;
           comments, author and other hidden data are not copied.
Rules (all files):
- Generic words are kept (Date, Balance, Debit, Credit, months, currencies, bank names...).
- Other words become XXXX (same length). Numbers with 8+ digits (accounts, cards): XXXX.
- Amounts: random digits with the same shape (1,234.56 -> 7,051.92); zero stays zero.
- Dates keep their format, year and month, with a random valid day (05NOV22, 05/11/2022...).
  Years on their own (2022) are kept.
- The same original value always gives the same anonymized value.
- To keep a non-sensitive word (for example a column name), add it to allowed_words.txt.
Always open the anonymized file and check it before sending it.

PASSWORD-PROTECTED PDFs (both tabs: Bank statements and Anonymize files)
- When a PDF needs a password, BankTools asks for it before processing (characters hidden).
  Cancel skips that file. If the password is wrong, it asks again.
- A password that works is tried automatically on the next protected PDFs (banks usually use
  the same one), so it is typed only once.
- Passwords are only kept in memory while BankTools is open: never saved to disk, never shown in
  the log or in the anonymized files.
- PDFs that only have restrictions (print / copy) open without a password.
Without the window:  py anonymize.py "statement.pdf" "bank.csv" "file.xls"
                     (protected PDFs: add --password=THE_PASSWORD)

------------------------------------------------------------------------------------------------
4. WHEN A PDF FAILS: BANKS > PROBLEMS
------------------------------------------------------------------------------------------------
- Every PDF that does not convert is listed in the Banks > Problems (and stays there, also after
  closing BankTools) until it converts: file, bank, reason, account, date. Select it to see the
  details (which balances do not match, which readers were tried, the last Claude attempt).
  Reasons: "Bank / layout not recognised" (no reader), "Does not add up" (a reader read it but the
  balances do not match), "Could not be read" (password, scanned without text, error).
- Every reader that recognises a PDF is tried; the first one whose result adds up is used. So a
  reader created for one layout of a bank can never break other layouts of the same bank.
- "Create / fix reader with Claude...": for "Does not add up" BankTools offers to fix the existing
  reader (the problem is filled in) or to create a new reader only for that layout. In the review
  window you choose the model (Haiku / Sonnet / Opus / Automatic). If Claude does not manage, BankTools
  offers to try again with Opus (same anonymized text).
- After a new or fixed reader: "Convert all again" re-converts every PDF of the list; the ones that
  work leave the list.
- Account files: if a statement of an account failed, its account file ends in _INCOMPLETE (do not
  import it in Sage yet). When that statement is converted later, the complete file is rebuilt from
  the Library for the whole period and the _INCOMPLETE file is removed.
- Library, column Check: "⚠ 1 PDF(s) in Problems" and "missing 2022-03" (months without statement
  between the first and the last month of the account).
- PDFs that failed in versions before 1.20 are not in the list: convert them again once.

5. ONE CSV PER ACCOUNT AND THE LIBRARY
------------------------------------------------------------------------------------------------
Bank statements -> CSV, under the output folder:
- "One CSV per account (for Sage)" (default): every statement of the same account converted at the
  same time is joined into ONE file sorted by date: BANK_ACCOUNT_2021-12_to_2022-06.csv.
  If two statements contain the same row (same period twice), the log warns.
  Statements whose account number cannot be read keep their own CSV (and go to "Account not
  identified" in the Library, where "Rename account..." puts them in the right account).
  A statement that does not add up is NOT included (see its _ERRORS.txt).
- "One CSV per statement": as before.
- "Keep in the Library" (default on): every statement is also stored in the Library.
- At the end a window shows the result with: Open Library, Open output folder, Close (and
  "Create reader with Claude" if a PDF could not be converted).

Library tab (folder "library", kept by updates; "Library folder..." moves it, e.g. to Documents)
- Real folders:  library/<Bank>/<Account>/<Year>/<Month>/<YYYY-MM>__<statement>.csv
                 library/<Bank>/Statements/<Year>/<statement>.pdf   (each PDF once)
  A statement covering several months is split by month. Converting the same PDF again replaces it.
- View it as Bank > Account > Year > Month or Year > Month > Bank > Account, newest or oldest
  first, and search by bank, account or file name. Each line shows rows, net amount and dates.
- "Export for Sage...": select an account, a year, one or several months (Ctrl / Cmd + click) or a
  whole bank -> ONE CSV per account with the selected rows, sorted by date.
- "Open in Viewer" (or double-click): the CSV next to its PDF; for several months each row opens
  the PDF it comes from. "Show in folder", "Remove" (the original PDFs are not touched).
- Columns: Rows, Net, Dates, Sage (✓ = imported in Sage; "2/5" = 2 of 5 months), Tags.
  Click a column title to sort by it (again = reverse).
- "Tags...": your own labels (e.g. Client A, Pending) on any selection; "-Pending" removes one.
  View "Tag > Bank > Account > Year > Month" to see the library grouped by your tags.
- "Sage ✓ / ✗": marks the selected months as imported in Sage (or not). After "Export for Sage"
  BankTools offers to mark them, so nothing is imported twice. Tags and marks are kept when the
  same PDF is converted again.
- "Rename account...": a clearer name for an account, or move some months to another account
  (an existing name joins them). BankTools remembers it when the same PDF is converted again.
- Statements converted before version 1.18 are not in the Library: convert them again to add them.

6. BANKS > READERS AND VIEWER
------------------------------------------------------------------------------------------------
Banks > Readers
- Every reader in use: Built-in, Created with Claude, or Fixed with Claude. Under each bank, the
  accounts already converted (last date, last PDF; "did NOT add up" if its last PDF failed).
- Click the box in the OK column: on a bank = "Working", on an account = "Checked". The ticks are
  saved on this computer (banks_status.json, kept by updates).
- Double-click an account (or "Open in Viewer") to see its last CSV next to its PDF.
- "Fix with Claude...": select the bank (or one of its accounts), choose the PDF and describe the
  problem in English ("a transaction is missing", "wrong sign"...). The description is anonymized
  like the PDF and shown in the review window with everything else. Claude gets the current reader
  and the anonymized text; the corrected reader must work on the real PDF here before it is saved.
  It REPLACES the old one, and the old one is kept in custom_readers/backups/.
  "Restore previous" goes back (the current one is kept too). For a built-in bank, the fixed reader
  is saved in custom_readers/ and used instead of the built-in one; "Restore previous" goes back to
  the built-in one. Readers that open the PDF directly (scanned / OCR: Emirates NBD, Standard
  Chartered OCR, Citigold) and CSV-only readers cannot be fixed with Claude.
- Unknown bank: after a conversion with problems, BankTools offers to create the reader.
- "New reader with Claude...": choose any PDF (e.g. a credit card statement nobody reads yet).
- Before the text is shown, a form asks (in English):
    * what document it is (bank account / credit card / other);
    * what must be read: filled in for the type, change it as needed (which date, which amount
      column, what to skip...);
    * example transactions (optional, the most useful): a few rows copied from the PDF as they must
      be in the CSV, e.g. "28/07/2026  POS LA BOTIGA  -81.73". They are anonymized like the PDF and
      ALSO checked on the real PDF here: the reader is not saved until it reads them (amount, sign
      and date). Delete a row in the review window and it is not checked.

Viewer tab
- The CSV files of the output folder (newest first), "Open CSV..." for any other, "Open PDF...".
- A CSV made by BankTools opens with its PDF; clicking a row shows the PDF page of that transaction.
  ◀ ▶ change page, − + zoom. Negative amounts in red; totals at the bottom.
  New window: mouse wheel = zoom where the mouse is; drag with the mouse = move around the page.

Creating / fixing a reader with Claude
When a bank statement PDF cannot be converted (unknown bank or new layout), Claude (Anthropic API)
can write a reader for it. After a conversion with problems, BankTools offers it automatically.

PRIVACY - Claude NEVER receives the original document or real data:
- Only the text of the PDF AFTER anonymization is sent (same rules as Anonymize files).
- Before sending, the program checks that every word is generic or masked (XXXX) and that no long
  number of the original appears. Nothing is sent until every item found is masked or you
  explicitly decide to send it.
- You see exactly what will be sent and must press "Send to Claude". In that window:
    * anything that does not look anonymized is highlighted in yellow and listed on the right;
    * "Mask selected" / "Mask all" hide it (XXXX); you can also edit the text directly;
    * "Not sensitive (send as is)" keeps it (for harmless words, e.g. a product name);
    * if something is still highlighted when you press Send, BankTools asks before sending it;
    * "Remember 'not sensitive' words" adds them to allowed_words.txt for next time.
- Claude never has to make the anonymized amounts add up (they are random): the balances are checked
  on the REAL PDF here. If they do not match, Claude gets an explanation WITHOUT amounts (e.g. "at
  Page 2, line 84: the amount has the wrong sign") and the anonymized line, so it can correct it.
- The reader Claude writes is checked before running: it can only process text (no files, no
  Internet, no system access). It is tested on the anonymized text, then on the real PDF ON THIS
  COMPUTER. If the real test fails, Claude only receives anonymized error reports (same fake
  numbers as the anonymized document), never real values or local folder names.
- Everything sent and received is saved in the "ai_requests" folder, to check it at any time.
- Scanned PDFs (images without text) cannot be anonymized as text, so they are never sent.

Setup (once): get an API key at console.anthropic.com (recommended: a key only for this computer,
with a spending limit), paste it in Settings > Claude API key and press "Save key". It is saved
only on this computer (claude_api_key.txt) and is kept by updates. Usage is charged to that key.
"Test key" checks the saved key with a free request. If the key is rejected (401): it was deleted
or disabled in the Console, copied incomplete, or it is not an API key (a Claude subscription /
Claude Code token starts with sk-ant-oat and does not work). Create a new key, Save key, Test key.
Spaces, line breaks and quotes copied with the key are removed automatically.
Both key types work: classic (sk-ant-api...) and the current Console keys (sk-ant-usr..., service
account keys); the key is sent in the way the API accepts it.
Intelligence level (in the tab; saved on this computer, kept by updates):
  Fast       Haiku  - cheapest and fastest, for simple statements
  Balanced   Sonnet - recommended (default)
  Maximum    Opus   - most capable, most expensive
  Automatic  Sonnet for the first 2 attempts, Opus only if the reader still does not work
If the tab says the secure connection (SSL certificate) could not be verified: install the
latest update with Internet connected (it installs the certificates). The connection is always
verified; BankTools uses the computer's own certificates. In company networks that inspect secure
connections, IT must allow api.anthropic.com.
The newest model of each family is used. To force one exact model, write its id in claude_model.txt
(this ignores the level).
New readers are saved in "custom_readers" (kept by updates) and are used automatically, before
the built-in ones. To remove one, delete its file.

------------------------------------------------------------------------------------------------
UPDATES
------------------------------------------------------------------------------------------------
New versions are published on GitHub (https://github.com/fergxnzalez/BankTools/releases; only the
program code, never data). When BankTools opens it checks quietly; if there is a new version, the
bottom bar shows "Update to X.Y.Z" (and "What's new"). Press it:
   - the ZIP is downloaded and checked (SHA-256),
   - a backup of the current version is saved in the "backups" folder,
   - the program files are replaced,
   - NOTHING of this computer is touched: banks created or fixed with Claude (custom_readers),
     Library, output, Problems list, Working / Checked ticks, API key, settings, filter groups,
     installed libraries (.venv),
   - only if the new version needs different libraries, they are installed (needs Internet).
Then answer Yes to restart. Settings > "Check for updates" checks again at any time.
Without Internet: Settings > "Install update from ZIP..." with the ZIP of the release.
To go back to a previous version: install its ZIP the same way, or copy the files from its folder
in "backups".

------------------------------------------------------------------------------------------------
FILES
------------------------------------------------------------------------------------------------
BankTools.py           starts the window: the new one (gui_web\) or, without pywebview, the classic one
gui_web\               the window of version 3: index.html, app.css, app.js (the page), api.py (what
                       the page asks Python), library_view.py (Library tree), app.py (opens it)
gui\                   the classic window (one file per tab): convert_tab, library_tab, viewer_tab, balances_tab, banks_tab,
                       problems_panel, settings_tab, update_bar, anonymize_tab, common
statements.py          bank statements -> CSV (tries every reader that recognises a PDF)
bancos\                built-in readers (adcb, enbd, enbd_ia, ia_local, scpb, scb, hsbc, hsbc_card, hsbc_uae_card,
                       citipb,
                       citipb_summary, citi, wio) and comun.py (balance checks, CSV format)
library.py             the Library (archive by bank / account / year / month)
account_names.py       one name per account whatever reader read it (HSBC Premier: HKD Savings, ...)
bank_registry.py       Working / Checked ticks, Problems list, CSV <-> PDF links
balances.py            average balances engine
anonymize.py           anonymizer (PDF, CSV, Excel)
cbuae_rates.py         official rates included: ECB USD (assets/ecb), CBUAE AED (assets/cbuae)
updater.py             updates from GitHub Releases (or from a ZIP)
net.py                 secure (verified) HTTPS connections
claude_reader.py       create / fix bank readers with Claude (anonymized text only)
custom_readers\        readers created or fixed with Claude (kept by updates)
library\               the Library (kept by updates; can be moved in Settings)
ai_requests\           everything sent to / received from Claude (kept by updates)
VERSION                installed version
allowed_words.txt      extra words the anonymizer keeps
ui_theme.py            look of the window (colours, fonts)
mac_app.py             creates BankTools.app on a Mac
assets\                icons and official exchange rates
requirements.txt       libraries, fixed versions (requirements-pdf.txt: PDF support)
Install_* / Open_* / install_windows.ps1   installation and start

DRAG AND DROP
Drag files (or folders, for bank statements) from Finder / Explorer onto the window: on Convert they
are added to the list, on Average balances the Excel file is loaded, on Settings a BankTools ZIP is
installed, and on the Anonymize window they are anonymized. The Add / Select buttons still work too.
In the classic window drag and drop uses the optional library tkinterdnd2; the new window needs
pywebview (both in requirements-extra.txt). If they cannot be installed, only the buttons work.

UNINSTALL
Delete the BankTools folder and the desktop shortcut. Python, if it was installed, is separate.
