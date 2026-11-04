# Philharmonie de Paris Ticket Downloader

Downloads the e-ticket PDFs ("Mon billet") of your Philharmonie de Paris
account ("Mon compte > Mes billets"). Tickets you already have are skipped,
also when you saved them by hand under another filename.

The site offers e-tickets only for upcoming events. Past tickets ("Mes billets
passés") have no PDF on the site, so the script cannot download them. PDFs you
saved earlier stay untouched.

## Requirements

- Windows
- Python 3.9 or later
- Google Chrome
- A Philharmonie de Paris account

## Setup (once)

1. Install the dependencies (Playwright, pypdf, python-dotenv):

   ```powershell
   python -m pip install --user -r requirements.txt
   ```

   You do not need `python -m playwright install`: the script uses your
   installed Chrome.

2. Create your configuration file:

   ```powershell
   Copy-Item .env.example .env
   ```

3. Optional: in `.env`, set `OUT_DIR` to the folder for your PDFs (default
   `pdfs` in the project folder). For example:

   ```dotenv
   OUT_DIR=C:\Users\me\Dropbox\tickets
   ```

The script uses its own Chrome profile in `.chrome-profile` (an automation
profile), not your everyday Chrome profile. You log in to the Philharmonie in
that profile, and your normal Chrome stays untouched.

## Running

1. Run the script:

   ```powershell
   python .\download_philharmonie.py
   ```

2. A Chrome automation window opens on the Philharmonie login page.
3. Log in if the site asks you to, and let Chrome save the password.
4. The script continues by itself once you are logged in and prints
   `Logged in.`
5. Wait for the summary. If the script started Chrome, it closes it.

If you are not logged in within `LOGIN_TIMEOUT_SECONDS` (default 300), the
script stops.

Example summary:

```text
Found 12 tickets with a PDF on the account.
...
Done. Saved: 4. Skipped: 8. Failed: 0.
PDF folder: C:\Users\me\philharmonie-ticket-downloader\pdfs
```

`Saved` = new downloads, `Skipped` = tickets you already had, `Failed` =
downloads that did not work.

## Output

```text
pdfs\
  2026-11-05_20-00_Philharmonie_Orchestre-de-Paris-Symphonie-n°5_Marie-DUPONT_10000000001.pdf
  2027-01-24_16-30_Philharmonie_Quatuor-Example_Jean-MARTIN_10000000002.pdf
```

Filename: `<event date>_<start time>_Philharmonie_<event title>_<holder>_<ticket number>.pdf`

- The date is `YYYY-MM-DD` and the time `HH-MM`, as shown on the ticket.
- The event title is shortened to 60 characters.
- The holder is the name on the ticket as `First-LAST`. It comes from the
  "Mon billet" link. Some links have no name; then the script reads it from
  the downloaded PDF. If no name is found, the filename has no holder part.
- The ticket number is the "Billet" number on the ticket. Each PDF is one
  ticket (one seat), so an order with several seats gives several PDFs.

Duplicates: before each download, the script looks at the names of all PDFs
in `OUT_DIR` and its subfolders. If one of them contains the ticket number
(for example a file saved by hand from the site as
`ticket-05-11-2026---10000000001.pdf`), or the exact new filename already
exists, the ticket is skipped without downloading. Existing files are never
overwritten, renamed, or moved.

## Configuration

All settings are in `.env`. The defaults come from `.env.example`.

| Key | Default | Meaning |
| --- | --- | --- |
| `PHILHARMONIE_URL` | Philharmonie login page | Page that Chrome opens. When you are logged in, it opens your account. |
| `CDP_HOST` | `localhost` | Host for the default `CDP_URL`. |
| `CDP_PORT` | `9226` | Debug port that the automation Chrome listens on. |
| `CDP_URL` | `http://localhost:9226` | Address the script connects to. Keep it on the same port as `CDP_PORT`. |
| `OUT_DIR` | `pdfs` | Output folder. A relative path is relative to the project folder. |
| `AUTO_START_CHROME` | `true` | Start the automation Chrome if nothing listens on `CDP_URL`. With `false`, you must start Chrome with the debug port yourself. |
| `CHROME_PATH` | `C:\Program Files\Google\Chrome\Application\chrome.exe` | Path to Chrome. |
| `CHROME_USER_DATA_DIR` | `.chrome-profile` | Automation Chrome profile folder. |
| `CHROME_START_TIMEOUT_SECONDS` | `30` | Time to wait for the started Chrome to accept connections. |
| `REQUEST_DELAY_MS` | `1000` | Pause after each download. |
| `PAGE_TIMEOUT_MS` | `90000` | Time to wait for a page or a PDF to load. |
| `LOGIN_TIMEOUT_SECONDS` | `300` | Time to wait for you to log in before the script stops. |

## How it works

- Connects to the automation Chrome over the Chrome DevTools Protocol (CDP).
  If the script started that Chrome, it closes the extra tabs that Chrome
  restored from the last session.
- Waits until a Philharmonie page shows that you are logged in (a link to
  your account), and reads your account number from that link.
- Reads all pages of the "Mes billets" list the way the page itself does.
- Downloads each new ticket through its "Mon billet" link with the browser's
  login, and saves it only if the content starts with `%PDF`. If the link has
  no holder name, it reads the name from the PDF text with pypdf.
- Writes each file in a mode that never overwrites an existing file.

## Troubleshooting

**The Chrome window does not open, or the script uses the wrong browser.**
Another browser already listens on the debug port. Then the script prints
`Chrome DevTools already available at http://localhost:9226` and connects to
that browser instead (its tabs are left alone). Stop the script (Ctrl+C),
then set a free port in `.env`, for example:

```dotenv
CDP_PORT=9227
CDP_URL=http://localhost:9227
```

Do not use 9222 or 9225: the Monoprix and EDF downloaders use them. If no
window opens and there is no such message, check `CHROME_PATH`.

**The site asks for the password every time.**
If the login form offers to stay logged in, use it. In the automation Chrome,
open `chrome://settings/onStartup` and choose "Continue where you left off".
Also let Chrome save the password.

**`Not logged in after 300 seconds.`**
Run again and log in in the Chrome window, or increase
`LOGIN_TIMEOUT_SECONDS`. On a slow connection, also increase
`PAGE_TIMEOUT_MS` (for example `150000`).

**`Found 0 tickets` and `Could not read the whole ticket list (status 200).`**
The site session has expired although the page still looks logged in (the
list request is sent to the site's auto-login page). In the Chrome window,
reload the page (F5), log in if asked, then run again.

**Some downloads fail (`Failed` is not 0).**
Run again: existing files are skipped. If you see `Not a PDF response`, the
ticket office login has expired: in the Chrome window, open "Mes billets",
click one "Mon billet" button, log in if asked, then run again. If it
continues, increase `REQUEST_DELAY_MS` (for example `3000`).

**A past concert is missing.**
The site has no PDF for past events. Only tickets of upcoming events can be
downloaded.

**`ModuleNotFoundError`.**
Install the dependencies again (see [Setup](#setup-once)).

## Privacy

Never commit or share `.env`, `.chrome-profile`, PDFs, or logs. They contain
your Philharmonie login session and personal data. `.gitignore` excludes them.

## Development

```powershell
python -m unittest tests/test_extract_ticket_data.py
```

The tests use synthetic data only. Playwright is stubbed, so they do not need
Chrome or a Philharmonie login. They do not need pypdf either.
