# BankTools

Desktop app (Python / Tkinter, Windows and Mac) for an accounting team:

- **Convert** bank statements (PDF or the bank's CSV) into `Date,Description,Amount` CSV files for the
  accounting program (one file per account), checking that every balance adds up.
- **Library**: every statement and CSV archived by bank › account › year › month, tags, "imported in Sage"
  marks, export one CSV per account for any period.
- **Viewer**: a CSV next to its PDF.
- **Average balances** report from the accounting Excel export (EUR with ECB / CBUAE official rates).
- **Banks**: bank readers; new or fixed readers can be written with the Claude API, which only ever
  receives an anonymized copy of the statement (the user reviews it first).

This repository contains only program code and public exchange rates – never client data.

User guide: [README.txt](README.txt) (also included in the app). Releases: see [RELEASING.md](RELEASING.md).
