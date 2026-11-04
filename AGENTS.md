# AGENTS.md

## Project boundaries

This is a Windows Python/PowerShell browser workflow. `README.md` is the
operator source of truth.

- Project-scoped Python development and validation commands are allowed.
  Do not replace normal shell inspection or file editing with ad hoc Python.
- Treat the Philharmonie de Paris account, account id, names, addresses,
  order, ticket and movement numbers, seats, barcodes, cookies, session
  tokens, browser profile, `.env`, tickets, PDFs, page captures, and logs as
  sensitive. Never commit or expose them.
- The dedicated automation profile is an intentional project exception to the
  normal-profile browser default. Do not substitute the user's everyday Chrome
  profile.
- Run or verify the real download workflow in its documented Windows/PowerShell
  environment. Do not assume a Linux browser session proves Windows behavior.
- Inspect the live "Mes billets" page and its requests
  (`/fr/async/account/<id>/tickets?page=<n>`, the
  `billetterie.philharmoniedeparis.fr/account/order/ticket/...pdf` links)
  before changing endpoints, parameters, selectors, or timing assumptions.
- Preserve duplicate skipping by ticket number: a ticket is skipped when any
  PDF filename in `OUT_DIR` (subfolders included) has its ticket number as a
  whole digit group, or when its exact new filename exists. Existing files may
  have hand-made names. Never overwrite, delete, rename, or move existing PDFs
  in `OUT_DIR`.
- Stop only the dedicated automation Chrome instance started by this project;
  never kill unrelated user browsers.
- Tests use synthetic data only. Never put real names, addresses, account ids,
  order, ticket or seat numbers, barcodes, or event bookings in code, tests, or
  docs.
- The focused test entry point is
  `python -m unittest tests/test_extract_ticket_data.py`.
- Do not commit, push, publish, or perform account/browser mutations outside the
  explicitly requested workflow. Never buy, exchange, transfer, resell, or
  cancel tickets, and never change account, newsletter, consent, payment, or
  profile settings.
