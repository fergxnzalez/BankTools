# BankTools – changes

## 3.1.5
- HSBC UAE credit card: transactions dated in September ("17-Sept-26", HSBC writes the month with
  4 letters) were not read, so those statements did not add up. Now they are.
- HSBC UAE credit card: a statement with "NO TRANSACTIONS" (opening and outstanding 0.00) is now
  recognised and accepted (no CSV, nothing to fix) instead of failing with "No transactions found".

## 3.1.4
- New built-in reader: HSBC UAE credit card statements (e.g. Emirates Skywards Infinite Credit Card).
  One CSV per card; one row per transaction with the Total Amount in AED (foreign currency fees and
  VAT included), posting date, purchases negative and payments / refunds (CR) positive. Checked with
  the opening balance and the total outstanding of the statement. Readers of HSBC cards made with
  Claude are now tried after the built-in ones.
- Create / fix a reader with Claude: before the text is shown, a form asks what document it is
  (bank account / credit card / other), what must be read (filled in for the type) and, optionally,
  example transactions as they must be in the CSV. Everything is anonymized like the PDF and shown in
  the review window. The examples are also checked on the real PDF here: the reader is only saved if
  it reads them with the right amount, sign and date. New button "New reader with Claude..." in
  Banks > Readers.
- Better readers from Claude: it now thinks before writing (adaptive thinking, high effort), has
  room for longer readers, gets the rules for credit cards and an example card reader, and a reply
  cut before the end is explained to it instead of failing.

## 3.1.3
- HSBC UAE: two (or more) transactions on the same date where only the last one shows a balance are
  now all read, each with its own amount. Before, the one without a balance could be lost when the
  OCR placed its amount under the Balance column, put both rows on one line, dropped its decimals or
  when the table went on to a new page; then the closing balance did not add up and no CSV was made.
- HSBC UAE: when the OCR moves an amount to the wrong column, its sign is corrected with the
  balances. A row with amounts but no date before it is reported instead of being skipped silently.

## 3.1.2
- New built-in reader: HSBC UAE (HSBC Bank Middle East, Premier / Private Banking). These statements
  are usually scanned: on the Mac they are read with the macOS OCR (3.1.1). Reads "Details of Your
  Accounts" (one account per name and currency, e.g. "Global Money Account AED"), the balance brought
  forward, the closing balance and the "Transaction Summary" totals, and checks that every row adds up.
  Each transaction is its own row, also several on the same day; tables that go on to the next page
  stay in the same account. The portfolio summary and the credit cards are not read.

## 3.1.1
- Scanned PDFs on the Mac: fixed "the OCR could not read them". The OCR no longer depends on an extra
  package: if pyobjc-framework-Vision is not installed (or is still installing in the background),
  Apple Vision is used through osascript, which comes with macOS. Nothing to install, no Internet.
- The OCR was turned off for the whole session if a PDF was opened while its package was still being
  installed in the background; now it is checked again for every page.
- Pages scanned as several image strips (no single big picture) and pages with no text at all are
  now always sent to the OCR.
- If the OCR still fails, the reason is written in the Convert log and in the anonymized text
  ("# OCR error: ...").

## 3.1.0
- Scanned PDFs (pages that are only a picture) are read on the Mac with the text recognizer built
  into macOS (Apple Vision): no model to download, no server, nothing leaves the Mac. The text is
  put back in lines and columns like a normal PDF, so Convert, the anonymizer and "Create reader
  with Claude" all work with it. The Convert log says which pages were read with OCR ([OCR]) and the
  anonymized text says it in its first lines.
- The OCR needs the small package pyobjc-framework-Vision: BankTools installs it by itself in the
  background the first time it opens on a Mac (needs Internet once).
- On Windows there is no OCR: scanned pages stay without text, as before.
- A bank still needs its reader: this version only makes the scanned text readable. Anonymize the
  scanned statement and send the text so its reader can be made.

## 3.0.9
- Wio: BankTools now reads the monthly statement PDF itself (before, only the Wio CSV had a built-in
  reader and the PDF said "bank not recognised. A reader for it is needed"). Every account of the PDF
  (current, savings, fixed deposit) is read with its opening / closing balance; a table that goes on
  to the next page stays in the same account, and every transaction is its own row.
- Wio: fixed the 3.0.8 joining into the 5 accounts, which never ran for PDFs (a broken pattern in the
  code). Convert the Wio PDFs again.

## 3.0.8
- Wio: always the same 5 accounts, whatever the reader: AED Current, USD Current, EUR Current,
  AED Savings and USD Savings. The numbers of each statement's "Summary of Accounts" (current accounts)
  and "Summary of Savings" (the savings accounts the bank opens and closes with new numbers) tell
  which is which; every savings account of one currency is joined into "<currency> Savings", each
  transaction on its own row. Each savings account is still checked against its own balances first.
  Each account's own header in the PDF (currency, account type, name, number) is also used, so the
  current accounts are told even though Summary of Accounts only shows their IBAN, and readers that
  name the accounts by their name ("USD account") work too. Fixed deposits listed in Summary of
  Savings go into the savings account of their currency.
  An account that is in neither summary keeps its name (the Convert log says so).
  Convert the Wio statements again: in the Library, the accounts stored with their numbers are
  replaced by these 5.

## 3.0.7
- HSBC Premier Excel: the first row with an amount ("Saldo inicial") is now a transaction in the CSV
  and the Library. Before, it was only used as the opening balance and was missing, so the account
  did not add up to the bank balance. Convert the Excel again.
- Library > "Balances by year" (also with right click): for the selected account, the balance at the
  start and end of every year and month, money in / out and net, from all its rows. It also compares
  every statement with the opening and closing balance the statement itself shows, and points to the
  first statement where they differ (rows missing or repeated before it). "Save as CSV..." saves it.
  The statement check needs the statements converted with 3.0.7 or newer (convert them again).

## 3.0.6
- CSV files are now safe for Sage: the Description only has plain ASCII characters (accents are
  removed, broken characters like "√≥" are repaired, "€" becomes "EUR"), with no commas, quotes or
  ";", and runs of "??" are removed. An empty description becomes "No description". This applies to
  every bank, also the CSVs exported from the Library (export them again; no need to convert again).
- Anonymizer: anonymized CSV files no longer have an empty line between rows on Windows.

## 3.0.5
- Convert now also reads Excel files (.xls / .xlsx) of HSBC Premier accounts with one sheet per
  account (HKD Savings, HKD Current, EUR, USD...) and the columns fecha / concepto / debe / haber.
  DEBE is money in, HABER money out; every row is its own transaction (nothing is added together).
  The "saldo inicial" row is the opening balance, and the totals / SALDOS at the bottom are not
  transactions. The rows go into the same HSBC Premier accounts as the PDF statements.
- Add the Excel file in Convert like a PDF (Add files, Add folder or drag and drop).

## 3.0.4
- Restart after an update: the old version no longer crashes or stays open (on Mac, Python had to be
  force quit). It now closes by itself and the new version opens. Note: the update TO 3.0.4 still
  restarts with the old code, so that one time it may still be necessary to force quit.

## 3.0.3
- HSBC Premier: the "Time Deposits" section is now removed from the statement before ANY reader
  reads it, also the readers created with Claude (in 3.0.2 they could still put the time deposit
  into the USD / EUR accounts). Convert the HSBC statements again once (they are replaced, not
  duplicated).
- Every HSBC reader created with Claude (whatever its name, except credit cards) now goes after the
  reader that comes with BankTools.

## 3.0.2
- HSBC Premier: the "Time Deposits" section is never converted. Before, its amounts could end up
  in the USD / EUR / HKD accounts. Time deposits already stored in the Library are removed by itself.
- HSBC Premier: transactions without a balance are no longer lost (e.g. 430.00 in and 430.00 out
  on the same day, with the balance only on the next row). The reader that comes with BankTools
  is now tried first for these statements; readers created with Claude are used only when it
  does not add up. Convert the HSBC statements again once to fix the ones already stored (they
  are replaced, not duplicated).
- Readers created with Claude from now on are told to keep rows without balance and to skip
  time deposit sections.

## 3.0.1
First public version of BankTools 3 (3.0.0 was only a test version).
- New window. Same six pages (Convert, Library, Viewer, Average balances, Banks, Settings) with a
  cleaner, sharper look that is the same on Windows and Mac. Everything still runs on this computer.
- Drag and drop everywhere: statements on Convert, the Excel file on Average balances, an update ZIP
  on Settings, files to anonymize on the Anonymize window.
- Library: Shift + click selects a range of lines; the Tags / Check columns appear only when used.
- Viewer: the PDF page fits the width of its panel. Mouse wheel = zoom where the mouse is (instant),
  drag with the mouse = move around the page; − / + still work.
- HSBC Hong Kong accounts: always ONE bank "HSBC Premier" with HKD Savings, HKD Current and one account
  per foreign currency (USD, EUR...), whatever reader read each PDF. Before, statements read by
  different readers appeared twice (e.g. under "HSBC Premier" and "HSBC Premier Account"). The
  Library joins the ones already stored by itself; names chosen with Rename account are kept.
- Settings: Anonymize a file..., Install update from ZIP, user guide and About are there (the new
  window has no menu bar). Ctrl/Cmd+O and Ctrl/Cmd+1…6 still work.
- The classic window is still included: it opens when the new one cannot (the library pywebview is
  installed automatically the first time, Internet needed), or always with Settings > Window.

## 2.2.1
- Library: much faster with many statements. The library index is read once and kept in memory (read
  again only when it changes), instead of once for every line of the Library window. The difference is
  biggest with the library on a network or cloud drive.

## 2.2.0
- New look: sidebar on the left (with a red number when there are Problems), rounded buttons, fields and
  cards, cleaner tables and drawn icons that look the same on Mac and Windows.
- No more big empty boxes: "Drop your bank statements here" until files are added, "No problems" when
  everything converted, the Library and the Viewer show a message or the latest CSV.
- Fewer buttons: the main actions stay visible, the rest are in "More" and in the right-click menu.
- Convert: the log is hidden until a conversion runs ("Show details").
- Viewer: Amount column before Description, so it is always visible.

## 2.1.3
- HSBC credit cards: 2018 statements (HSBC Visa Platinum) are read. Their statement balance next to the
  date cannot be read (font without text), so the year comes from the date alone and the balance from
  the STATEMENT BALANCE line. Card type without the word "CARD" is recognised, and a line under a
  transaction such as "CASH ADVANCE FEE" goes into its description.

## 2.1.2
- Files starting with "._" (metadata the Mac creates next to each file on shared disks and folders)
  are ignored: they are no longer added, converted or listed in Problems.

## 2.1.1
- Fix: since 2.1.0 some PDFs came out with words split in two ("W ithdrawal", "Sum m ary"), so HSBC
  statements were not recognised. The text is now only re-separated when it really comes out glued.
- HSBC Hong Kong: cash rebate lines and several transactions per date are read in every statement.

## 2.1.0
- New: HSBC Hong Kong credit card statements (Premier Credit Card, Visa…) → the usual CSV.
  Purchases and charges negative, "CR" (payments to the card, refunds) positive; the balance is checked
  (previous balance + transactions = statement balance).
- HSBC Hong Kong account statements: PDFs whose words come out glued together ("31October2023") and
  with several transactions on the same date are now read. The time deposits table no longer causes
  an error.
- Text of PDFs without spaces between words is now separated correctly (for every bank).
- Anonymizer: dates like "13DEC" stay valid dates; generic words glued together are kept.

## 2.0.1
- Menu bar (on a Mac, at the top of the screen):
  File (add statements, open a CSV, open the output / Library folder), View (go to any tab, Problems),
  Tools (Anonymize a file…, convert the Problems again, check for updates, install from ZIP),
  Help (user guide, what's new, about).
- Keyboard shortcuts: Ctrl/Cmd+O add statements, Ctrl/Cmd+1…6 change tab.

## 2.0.0
- Updates from GitHub: when a new version exists, the bottom bar shows "Update to …" (and "What's new").
  One click downloads it, checks it and installs it. Banks created with Claude, the Library, results,
  API key and settings are always kept.
- Simpler window, six tabs: Convert, Library, Viewer, Average balances, Banks, Settings.
- Banks tab: Problems (every PDF that could not be converted) and Readers together. "Anonymize a file…"
  is there too.
- Settings tab: Claude API key, updates and Library folder.
- Every converted statement is always kept in the Library.
- The model chosen when sending to Claude is remembered for the next time.
- Removed: "Merge CSV" (use one CSV per account or Library > Export for Sage) and "Customize the app"
  (improvements now arrive as updates).

## 1.20.1
- Anonymized dates without year (e.g. "13 Dec") always stay valid dates.
- When a reader fails on the real PDF, Claude gets an explanation without amounts and the anonymized line.

## 1.20.0
- Problems list, every reader that recognises a PDF is tried, _INCOMPLETE account files,
  model choice and "try again with Opus".
