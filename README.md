# BankTools

Desktop app (Python, Windows and Mac) for an accounting team. Since 3.0 the window is a local web page
shown with [pywebview](https://pywebview.flowrl.com/) (`gui_web/`); without pywebview the classic
Tkinter window (`gui/`) opens instead.

- **Convert** bank statements (PDF, the bank's CSV, or the HSBC Premier Excel with one sheet per account) into `Date,Description,Amount` CSV files for the
  accounting program (one file per account), checking that every balance adds up. On a Mac, scanned
  PDF pages are read with the OCR built into macOS (Apple Vision, `bancos/ocr.py`), fully offline.
- **Library**: every statement and CSV archived by bank › account › year › month, tags, "imported in Sage"
  marks, export one CSV per account for any period. "Balances by year" shows the balance of an account
  by year and month and the first statement whose balance does not match the rows.
- **Viewer**: a CSV next to its PDF.
- **Average balances** report from the accounting Excel export (EUR with ECB / CBUAE official rates).
- **Banks**: bank readers; new or fixed readers can be written with the Claude API, which only ever
  receives an anonymized copy of the statement (the user reviews it first).

This repository contains only program code and public exchange rates – never client data.

User guide: [README.txt](README.txt) (also included in the app). Releases: see [RELEASING.md](RELEASING.md).
