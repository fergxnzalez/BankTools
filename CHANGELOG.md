# BankTools – changes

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
