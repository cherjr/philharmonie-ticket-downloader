import asyncio
import io
import os
import re
import subprocess
import time
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

from dotenv import load_dotenv
from playwright.async_api import async_playwright, Error as PlaywrightError


load_dotenv()

BASE_DIR = Path(__file__).resolve().parent


def resolve_local_path(value: str) -> str:
    path = Path(value)

    if path.is_absolute():
        return str(path)

    return str((BASE_DIR / path).resolve())


# The login page. When you are already logged in, it redirects to your
# account home page.
PHILHARMONIE_URL = os.getenv(
    "PHILHARMONIE_URL",
    "https://philharmoniedeparis.fr/fr/account/login",
)

CDP_HOST = os.getenv("CDP_HOST", "localhost")
CDP_PORT = int(os.getenv("CDP_PORT", "9226"))
CDP_URL = os.getenv("CDP_URL", f"http://{CDP_HOST}:{CDP_PORT}")

OUT_DIR = Path(resolve_local_path(os.getenv("OUT_DIR", "pdfs")))

AUTO_START_CHROME = os.getenv("AUTO_START_CHROME", "true").lower() in {
    "1",
    "true",
    "yes",
    "on",
}

CHROME_PATH = os.getenv(
    "CHROME_PATH",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)

CHROME_USER_DATA_DIR = resolve_local_path(
    os.getenv("CHROME_USER_DATA_DIR", ".chrome-profile")
)

REQUEST_DELAY_MS = int(os.getenv("REQUEST_DELAY_MS", "1000"))
PAGE_TIMEOUT_MS = int(os.getenv("PAGE_TIMEOUT_MS", "90000"))
LOGIN_TIMEOUT_SECONDS = int(os.getenv("LOGIN_TIMEOUT_SECONDS", "300"))
CHROME_START_TIMEOUT_SECONDS = int(os.getenv("CHROME_START_TIMEOUT_SECONDS", "30"))


SITE_HOST = "philharmoniedeparis.fr"

# HTML fragment (JSON {"content": "<html>"}) that the "Mes billets" page loads
# for its list of upcoming tickets, 15 per page. Pages start at 1. Past
# tickets ("Mes billets passés") have no PDF on the site.
TICKETS_LIST_URL = "/fr/async/account/{account_id}/tickets?page={page}"

# Stops the page loop if the site keeps returning tickets.
MAX_LIST_PAGES = 50

# Link of the "Mon billet" button. The PDF comes from the billetterie
# (ticketing) host, with the session created by the site login:
#   https://billetterie.philharmoniedeparis.fr/account/order/ticket/
#     ticket-<DD-MM-YYYY>-<holder>-<ticket number>.pdf?support=ETICKET&id=<id>
PDF_LINK_PART = "/account/order/ticket/"

# Logged-in pages link to /fr/account/<account id>/home.
ACCOUNT_HOME_RE = re.compile(r"/account/(\d+)/home$")


def is_cdp_available() -> bool:
    try:
        with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def start_chrome_if_needed():
    if is_cdp_available():
        print(f"Chrome DevTools already available at {CDP_URL}")
        return None

    if not AUTO_START_CHROME:
        raise RuntimeError(
            f"Chrome DevTools is not available at {CDP_URL}. "
            "Start Chrome manually or set AUTO_START_CHROME=true in .env."
        )

    chrome_exe = Path(CHROME_PATH)

    if not chrome_exe.exists():
        raise RuntimeError(
            f"Chrome was not found at: {CHROME_PATH}\n"
            "Edit CHROME_PATH in .env."
        )

    Path(CHROME_USER_DATA_DIR).mkdir(parents=True, exist_ok=True)

    print("Starting automation Chrome...")
    print(f"Chrome path: {CHROME_PATH}")
    print(f"Chrome profile: {CHROME_USER_DATA_DIR}")
    print(f"Debug port: {CDP_PORT}")

    chrome_process = subprocess.Popen(
        [
            CHROME_PATH,
            f"--remote-debugging-port={CDP_PORT}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={CHROME_USER_DATA_DIR}",
            "--no-first-run",
            "--new-window",
            PHILHARMONIE_URL,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    deadline = time.time() + CHROME_START_TIMEOUT_SECONDS

    while time.time() < deadline:
        if is_cdp_available():
            print(f"Chrome DevTools is available at {CDP_URL}")
            return chrome_process

        time.sleep(0.5)

    raise RuntimeError(
        f"Chrome started, but DevTools did not become available at {CDP_URL}.\n"
        f"Expected URL: {CDP_URL}/json/version\n"
        f"Chrome profile used: {CHROME_USER_DATA_DIR}"
    )


def terminate_started_chrome(chrome_process) -> None:
    if chrome_process is None or chrome_process.poll() is not None:
        return

    print("Closing automation Chrome...")
    chrome_process.terminate()
    chrome_process.wait(timeout=10)


async def close_browser(browser, chrome_process) -> None:
    if browser is None:
        terminate_started_chrome(chrome_process)
        return

    if chrome_process is None:
        await browser.close()
        return

    print("Closing automation Chrome...")
    cdp_session = await browser.new_browser_cdp_session()
    await cdp_session.send("Browser.close")
    chrome_process.wait(timeout=10)


def safe_filename(name: str) -> str:
    name = unquote(name or "")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1F]', "_", name)
    name = name.strip().strip(".")
    return name[:180] or "philharmonie-billet.pdf"


def short_title(title: str, max_length: int = 60) -> str:
    """
    "Orchestre de Paris / Klaus Mäkelä " -> "Orchestre-de-Paris-Klaus-Mäkelä"

    Characters not allowed in Windows filenames become spaces, spaces become
    "-", and the result is cut at a word boundary to max_length characters.
    """
    text = re.sub(r'[<>:"/\\|?*\x00-\x1F]', " ", title or "")
    words = text.split()
    result = ""

    for word in words:
        candidate = f"{result}-{word}" if result else word

        if len(candidate) > max_length:
            break

        result = candidate

    if not result and words:
        result = words[0][:max_length]

    return result.strip("-.") or "Billet"


def extract_ticket_number(pdf_url: str):
    """
    The ticket number ("Billet" on the ticket page) is the digit group at the
    end of the PDF filename:
      .../ticket-05-11-2026-Jane-DOE-12345678901.pdf?support=ETICKET&id=...
    Returns None if the link has no such number.
    """
    filename = urlparse(pdf_url or "").path.rsplit("/", 1)[-1]
    match = re.search(r"-(\d{8,})\.pdf$", filename, re.IGNORECASE)
    return match.group(1) if match else None


def holder_from_link(pdf_url: str) -> str:
    """
    The ticket holder is the part of the PDF filename between the date and
    the ticket number, already as "First-LAST":
      .../ticket-05-11-2026-Jane-DOE-12345678901.pdf -> "Jane-DOE"
      .../ticket-05-11-2026---12345678901.pdf        -> ""
    Returns "" if the link has no holder.
    """
    filename = urlparse(pdf_url or "").path.rsplit("/", 1)[-1]
    match = re.search(r"\d{2}-\d{2}-\d{4}-(.*)-\d{8,}\.pdf$", filename, re.IGNORECASE)
    return unquote(match.group(1)).strip("-") if match else ""


def normalize_holder(name: str) -> str:
    """
    "DUPONT Marie" -> "Marie-DUPONT": first names first, then the last name
    (the all-uppercase words), joined by "-".
    """
    words = (name or "").split()
    first_names = [word for word in words if not word.isupper()]
    last_names = [word for word in words if word.isupper()]
    return "-".join(first_names + last_names)


# Column headers that the PDF text glues to the end of the holder line.
PDF_HEADERS_RE = re.compile(
    r"\s*(?:Place|Contrôle|Etage|Étage|Porte)(?:\s*(?:Place|Contrôle|Etage|Étage|Porte))*\s*$"
)


def holder_from_pdf_text(text: str) -> str:
    """
    In the PDF text, the holder line comes just before the first line with
    "Catégorie", as "<LAST> <First>" followed by column headers:
      DUPONT MariePlaceContrôle Etage Porte -> "Marie-DUPONT"
    Returns "" if there is no such line.
    """
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]

    for i, line in enumerate(lines):
        if "Catégorie" in line:
            if i == 0:
                return ""

            words = PDF_HEADERS_RE.sub("", lines[i - 1]).split()

            # Without an all-uppercase last name, rely on the PDF order:
            # "Dupont Marie" -> "Marie-Dupont".
            if len(words) == 2 and not any(word.isupper() for word in words):
                words.reverse()

            return normalize_holder(" ".join(words))

    return ""


def holder_from_pdf(body: bytes) -> str:
    """
    Reads the ticket holder from the PDF content. Returns "" if the PDF text
    cannot be read or has no holder.
    """
    # Imported here so that the tests do not need pypdf.
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(body))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:
        return ""

    return holder_from_pdf_text(text)


def event_day(pdf_url: str):
    """
    The PDF filename starts with the event date as DD-MM-YYYY.
    Returns None if it is missing.
    """
    filename = urlparse(pdf_url or "").path.rsplit("/", 1)[-1]
    match = re.search(r"(\d{2})-(\d{2})-(\d{4})", filename)

    if not match:
        return None

    day, month, year = match.groups()

    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def event_time(text: str) -> str:
    """
    "20h00" or "20h" -> "20-00". Returns "" if there is no time.
    """
    match = re.search(r"(\d{1,2})\s*h\s*(\d{2})?", text or "")

    if not match:
        return ""

    return f"{int(match.group(1)):02d}-{match.group(2) or '00'}"


def ticket_filename(day, time_part: str, title: str, ticket_number: str, holder: str = "") -> str:
    """
    Returns
    "YYYY-MM-DD_HH-MM_Philharmonie_<short title>_<holder>_<ticket number>.pdf".
    The time part is left out if the time is unknown, the holder part if the
    holder is unknown.
    """
    parts = [day.isoformat() if day else "unknown-date"]

    if time_part:
        parts.append(time_part)

    parts += ["Philharmonie", short_title(title)]

    if holder:
        # Cut so that a long name never pushes the ticket number past the
        # 180 character limit of safe_filename.
        parts.append(holder[:40])

    parts.append(ticket_number)
    return safe_filename("_".join(parts) + ".pdf")


class TicketCardParser(HTMLParser):
    """
    Reads the ticket cards from the "Mes billets" HTML fragment:
      <div class="AccountCard AccountCard--ticket">
        <div class="AccountCard-title"><a>Event title</a></div>
        <a href="https://billetterie.../account/order/ticket/....pdf?...">
        <div class="time">20h00</div>
        <div class="date">5 novembre 2026</div>
        <div class="place">Grande salle Pierre Boulez - Philharmonie</div>
      </div>
    Each card has the text fields "title", "time", "date", "place" and
    "pdf_url".
    """

    TEXT_CLASSES = {"AccountCard-title": "title", "time": "time", "date": "date", "place": "place"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cards = []
        self.card = None
        self.div_depth = 0
        self.card_depth = 0
        self.field = None
        self.field_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()

        if tag == "div":
            self.div_depth += 1

            if "AccountCard--ticket" in classes:
                self.card = {"title": "", "time": "", "date": "", "place": "", "pdf_url": ""}
                self.card_depth = self.div_depth
                return

            if self.card is not None and self.field is None:
                for css_class, field in self.TEXT_CLASSES.items():
                    if css_class in classes:
                        self.field = field
                        self.field_depth = self.div_depth
                        break

        if self.card is None or tag != "a":
            return

        href = attrs.get("href") or ""

        if PDF_LINK_PART in href and not self.card["pdf_url"]:
            self.card["pdf_url"] = href

    def handle_endtag(self, tag):
        if tag != "div":
            return

        if self.field is not None and self.div_depth == self.field_depth:
            self.field = None

        if self.card is not None and self.div_depth == self.card_depth:
            for key in ("title", "time", "date", "place"):
                self.card[key] = " ".join(self.card[key].split())

            self.cards.append(self.card)
            self.card = None

        self.div_depth -= 1

    def handle_data(self, data):
        if self.card is not None and self.field is not None:
            self.card[self.field] += data


def parse_ticket_cards(html: str) -> list:
    parser = TicketCardParser()
    parser.feed(html or "")
    parser.close()
    return parser.cards


def extract_tickets(html: str) -> list:
    """
    Returns one dict per ticket card that has a PDF link, with filename like:
      2026-11-05_20-00_Philharmonie_Orchestre-de-Paris_Jane-DOE_12345678901.pdf
    "ticket_number" is None if the PDF link has no ticket number. "holder" is
    "" if the PDF link has no holder; the filename then has no holder part.
    """
    tickets = []

    for card in parse_ticket_cards(html):
        if not card["pdf_url"]:
            continue

        number = extract_ticket_number(card["pdf_url"])
        day = event_day(card["pdf_url"])
        time_part = event_time(card["time"])
        holder = holder_from_link(card["pdf_url"])

        tickets.append(
            {
                "ticket_number": number,
                "date": day,
                "time": time_part,
                "title": card["title"],
                "holder": holder,
                "pdf_url": card["pdf_url"],
                "filename": ticket_filename(day, time_part, card["title"], number or "unknown-number", holder),
            }
        )

    return tickets


def account_id_from_links(hrefs) -> str:
    """
    Returns the account id from a link to /fr/account/<id>/home, or "" if
    there is none (not logged in).
    """
    for href in hrefs or []:
        match = ACCOUNT_HOME_RE.search(urlparse(href or "").path)

        if match:
            return match.group(1)

    return ""


def login_state(url: str, account_id: str) -> str:
    """
    Next step while waiting for the login, from the page URL and the account
    id found in the page:
      "ready"       a philharmoniedeparis.fr page of a logged-in user
      "login_page"  the login page, not logged in yet
      "wait"        another page: logged out, still loading, or the
                    billetterie login (SSO) pages

    Only the host is checked for "ready": after the login the site can show
    any page, e.g. the account home or /fr/system/403.
    """
    parsed = urlparse(url or "")
    host = parsed.hostname or ""

    if host not in {SITE_HOST, f"www.{SITE_HOST}"}:
        return "wait"

    if account_id:
        return "ready"

    if parsed.path.rstrip("/").endswith("/account/login"):
        return "login_page"

    return "wait"


def numbers_in_filename(name: str) -> set:
    """
    All whole digit groups of 8 or more digits in a filename.
    "ticket-05-11-2026---12345678901 - Copie.pdf" -> {"12345678901"}
    """
    return set(re.findall(r"(?<!\d)(\d{8,})(?!\d)", name or ""))


def existing_ticket_numbers(out_dir: Path) -> set:
    """
    Digit groups in the names of all PDFs in out_dir and its subfolders. A
    ticket is already saved when its ticket number is one of them, whatever
    the rest of the filename is (for example the site's own
    "ticket-<date>-<holder>-<ticket number>.pdf").
    """
    numbers = set()

    if not out_dir.is_dir():
        return numbers

    for path in out_dir.rglob("*"):
        if path.is_file() and path.suffix.lower() == ".pdf":
            numbers |= numbers_in_filename(path.name)

    return numbers


def is_already_saved(ticket: dict, out_dir: Path, known_numbers: set) -> bool:
    if (out_dir / ticket["filename"]).exists():
        return True

    return bool(ticket["ticket_number"]) and ticket["ticket_number"] in known_numbers


FETCH_JSON_JS = """
async (url) => {
    const response = await fetch(url, {
        headers: { Accept: "application/json", "X-Requested-With": "XMLHttpRequest" },
    });
    const contentType = response.headers.get("content-type") || "";

    if (!response.ok || !contentType.includes("json")) {
        return { status: response.status, data: null };
    }

    return { status: response.status, data: await response.json() };
}
"""

ACCOUNT_LINKS_JS = """
() => [...document.querySelectorAll('a[href*="/account/"]')].map((a) => a.getAttribute("href"))
"""


async def close_extra_pages(context, keep_page):
    for p in context.pages:
        if p != keep_page:
            try:
                await p.close()
            except Exception:
                pass


async def open_start_page(page) -> None:
    await page.goto(PHILHARMONIE_URL, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    await page.wait_for_timeout(3000)


async def accept_cookies_if_present(page) -> None:
    """
    Best-effort cookie popup handling.
    The site uses a Didomi consent banner; it tries its accept button, then
    common French/English accept button texts. If nothing is present, it
    does nothing.
    """
    selectors = [
        "#didomi-notice-agree-button",
        "button:has-text('Accepter & Fermer')",
        "button:has-text('Tout accepter')",
        "button:has-text('Accepter')",
        "button:has-text('Accept all')",
    ]

    for selector in selectors:
        try:
            locator = page.locator(selector)
            if await locator.count() > 0:
                first = locator.first
                if await first.is_visible(timeout=1000):
                    print(f"Cookie popup: clicking selector {selector}")
                    await first.click(timeout=3000)
                    await page.wait_for_timeout(1000)
                    return
        except Exception:
            pass


async def read_account_id(page) -> str:
    try:
        hrefs = await page.evaluate(ACCOUNT_LINKS_JS)
    except PlaywrightError:
        # For example "Execution context was destroyed" during navigation.
        return ""

    return account_id_from_links(hrefs)


async def wait_for_login(page) -> str:
    """
    Waits up to LOGIN_TIMEOUT_SECONDS for a logged-in philharmoniedeparis.fr
    page. Opens the login page once if Chrome shows another page of the site
    while you are logged out. Returns the account id, or "" on timeout.
    """
    deadline = time.time() + LOGIN_TIMEOUT_SECONDS
    opened_login = False

    while time.time() < deadline:
        account_id = await read_account_id(page)
        state = login_state(page.url, account_id)

        if state == "ready":
            return account_id

        if state == "wait" and not opened_login and SITE_HOST in (urlparse(page.url).hostname or ""):
            # A logged-out site page, e.g. "Accès refusé" on the tickets URL.
            opened_login = True

            try:
                await open_start_page(page)
            except PlaywrightError:
                pass

        if state == "login_page":
            opened_login = True

        await page.wait_for_timeout(2000)

    return ""


async def list_tickets(page, account_id: str) -> tuple:
    """
    Reads all pages of the upcoming tickets list. Returns (tickets, status)
    where status is the HTTP status of the first page that failed, or None.
    """
    tickets = []
    seen_urls = set()

    for page_number in range(1, MAX_LIST_PAGES + 1):
        url = TICKETS_LIST_URL.format(account_id=account_id, page=page_number)
        reply = await page.evaluate(FETCH_JSON_JS, url)
        data = reply.get("data") if reply else None

        if not isinstance(data, dict):
            return tickets, reply.get("status") if reply else None

        page_tickets = [t for t in extract_tickets(data.get("content") or "") if t["pdf_url"] not in seen_urls]

        # An empty page, or the same tickets again, is the end of the list.
        if not page_tickets:
            break

        for ticket in page_tickets:
            seen_urls.add(ticket["pdf_url"])
            tickets.append(ticket)

    return tickets, None


async def download_ticket_pdf(context, ticket: dict):
    """
    Returns the PDF content, or None if the response is not a PDF.
    """
    # The context request uses the browser's cookies, including the
    # billetterie session created by the site login.
    response = await context.request.get(ticket["pdf_url"], timeout=PAGE_TIMEOUT_MS)
    content_type = response.headers.get("content-type", "")

    if not response.ok or "pdf" not in content_type.lower():
        print(f"Not a PDF response (status {response.status}, content-type {content_type}).")
        return None

    body = await response.body()

    if not body.startswith(b"%PDF"):
        print("Response does not start with %PDF, not saving.")
        return None

    return body


def save_pdf(body: bytes, target_path: Path) -> None:
    # "xb" never overwrites an existing file.
    with open(target_path, "xb") as pdf_file:
        pdf_file.write(body)

    print(f"Saved PDF: {target_path}")


async def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    chrome_process = start_chrome_if_needed()

    async with async_playwright() as p:
        browser = None

        try:
            print(f"Connecting to Chrome at {CDP_URL}...")
            browser = await p.chromium.connect_over_cdp(CDP_URL)

            if not browser.contexts:
                raise RuntimeError("Connected to Chrome, but no browser context was found.")

            context = browser.contexts[0]

            page = None
            for candidate in context.pages:
                if urlparse(candidate.url).hostname in {SITE_HOST, f"www.{SITE_HOST}"}:
                    page = candidate
                    break

            if page is None:
                page = context.pages[0] if context.pages else await context.new_page()
                await open_start_page(page)

            # Our Chrome restores the previous session's tabs; keep only this one.
            # Never close tabs of a browser this script did not start.
            if chrome_process is not None:
                await close_extra_pages(context, page)
            await accept_cookies_if_present(page)

            print()
            print("Log in to the Philharmonie de Paris in the opened Chrome window if needed.")
            print("The script continues automatically once you are logged in.")

            account_id = await wait_for_login(page)

            if not account_id:
                print(f"Not logged in after {LOGIN_TIMEOUT_SECONDS} seconds. Run the script again and log in in the Chrome window.")
                return

            print("Logged in.")
            await accept_cookies_if_present(page)

            tickets, status = await list_tickets(page, account_id)

            print()
            print(f"Found {len(tickets)} tickets with a PDF on the account.")

            if status is not None:
                print(f"Could not read the whole ticket list (status {status}). Make sure you are logged in.")

            if not tickets:
                return

            known_numbers = existing_ticket_numbers(OUT_DIR)

            saved = 0
            skipped = 0
            failed = 0

            for i, ticket in enumerate(tickets):
                print(f"\nProcessing {i + 1}/{len(tickets)}: {ticket['filename']}")

                if not ticket["ticket_number"]:
                    print("No ticket number in the PDF link, not downloading.")
                    failed += 1
                    continue

                if is_already_saved(ticket, OUT_DIR, known_numbers):
                    print("Already in the PDF folder (same ticket number), skipping without downloading.")
                    skipped += 1
                    continue

                try:
                    body = await download_ticket_pdf(context, ticket)
                    ok = body is not None

                    if ok:
                        # Some links have no holder; then it is read from the PDF.
                        holder = ticket["holder"] or holder_from_pdf(body)
                        filename = ticket_filename(
                            ticket["date"], ticket["time"], ticket["title"], ticket["ticket_number"], holder
                        )
                        save_pdf(body, OUT_DIR / filename)
                except Exception as error:
                    print(f"Download error: {error}")
                    ok = False

                if ok:
                    saved += 1
                    known_numbers.add(ticket["ticket_number"])
                else:
                    failed += 1
                    print(f"Could not download PDF for ticket {i + 1}.")

                await page.wait_for_timeout(REQUEST_DELAY_MS)

            print()
            print(f"Done. Saved: {saved}. Skipped: {skipped}. Failed: {failed}.")
            print(f"PDF folder: {OUT_DIR.resolve()}")
        finally:
            await close_browser(browser, chrome_process)


if __name__ == "__main__":
    asyncio.run(main())
