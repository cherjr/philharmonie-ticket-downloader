import unittest
import sys
import tempfile
import types
from datetime import date
from pathlib import Path


dotenv = types.ModuleType("dotenv")
dotenv.load_dotenv = lambda: None
sys.modules["dotenv"] = dotenv

playwright = types.ModuleType("playwright")
playwright_async_api = types.ModuleType("playwright.async_api")
playwright_async_api.async_playwright = None
playwright_async_api.TimeoutError = TimeoutError
playwright_async_api.Error = Exception
sys.modules["playwright"] = playwright
sys.modules["playwright.async_api"] = playwright_async_api

from download_philharmonie import (
    account_id_from_links,
    event_day,
    event_time,
    existing_ticket_numbers,
    extract_ticket_number,
    extract_tickets,
    holder_from_link,
    holder_from_pdf_text,
    is_already_saved,
    login_state,
    normalize_holder,
    numbers_in_filename,
    parse_ticket_cards,
    short_title,
    ticket_filename,
)


# Synthetic data only.
PDF_BASE = "https://billetterie.philharmoniedeparis.fr/account/order/ticket/"


def pdf_url(filename: str, movement_id: str = "10000000000001") -> str:
    return f"{PDF_BASE}{filename}?support=ETICKET&amp;id={movement_id}"


def card(title: str, link: str, time_text: str = "20h00") -> str:
    """
    Shortened copy of one ticket card of the "Mes billets" HTML fragment.
    """
    return f"""
    <div class="AccountCard AccountCard--ticket bg-white Grid--col1--s">
      <div class="AccountCard-left">
        <div class="AccountCard-title">
          <a href="/fr/concert/123-example?itemId=1">{title} </a>
        </div>
        <div class="AccountCard-subtitle no-border mb-4">Synthetic Ensemble - direction</div>
        <div class="AccountCard-buttons d-flex align-items-center">
          {link}
          <button data-url="/fr/account/calendar-modal?title=x" class="Button use-ajax-button">
            <img class="icon icon-left" src="/sprite.svg#add-calendar" aria-hidden="true"> Ajouter
          </button>
          <div data-neostore-language="fr" data-neostore-addToWalletButton></div>
        </div>
      </div>
      <div class="AccountCard-right bg-light-grey">
        <div class="AccountCard-date d-flex mb-4">
          <div class="AccountCard-datecol d-flex flex-column mr-1">
            <div class="day">jeudi</div>
            <div class="time">{time_text}</div>
          </div>
          <div class="AccountCard-datecol d-flex flex-column">
            <div class="date">5 novembre 2026</div>
            <div class="place">Grande salle - Philharmonie</div>
          </div>
        </div>
        <div class="AccountCard-buttons d-flex align-items-center">
          <a href="/fr/account/10001/tickets/10000000000001" class="button-ticket Card-button">
            <span>Détail du billet</span>
          </a>
        </div>
      </div>
    </div>
    """


def pdf_link(filename: str) -> str:
    return (
        f'<a href="{pdf_url(filename)}" target="_blank" class="button-ticket mr-2">'
        '<img class="icon icon-left" src="/sprite.svg#ticket" alt=""><span>Mon billet<br></span></a>'
    )


LIST_HTML = f"""
<div class="account-content account-orders">
  <div class="account-tickets-list">
    <div class="Grid tickets">
      {card("Orchestre Synthétique / Jane Example", pdf_link("ticket-05-11-2026---10000000001.pdf"))}
      {card("Quatuor &amp; Amis", pdf_link("ticket-24-01-2027-Jane-EXAMPLE-10000000002.pdf"), "16h30")}
      {card("Sans billet électronique", "")}
    </div>
    <div class="Pagination">
      <a href="/fr/account/10001/tickets?page=2">2</a>
    </div>
  </div>
</div>
"""


class ParseTicketCardsTest(unittest.TestCase):
    def test_reads_each_card_with_its_text_fields_and_pdf_link(self):
        cards = parse_ticket_cards(LIST_HTML)

        self.assertEqual(len(cards), 3)
        self.assertEqual(cards[0]["title"], "Orchestre Synthétique / Jane Example")
        self.assertEqual(cards[0]["time"], "20h00")
        self.assertEqual(cards[0]["date"], "5 novembre 2026")
        self.assertEqual(cards[0]["place"], "Grande salle - Philharmonie")
        self.assertEqual(
            cards[0]["pdf_url"],
            f"{PDF_BASE}ticket-05-11-2026---10000000001.pdf?support=ETICKET&id=10000000000001",
        )
        self.assertEqual(cards[1]["title"], "Quatuor & Amis")
        self.assertEqual(cards[2]["pdf_url"], "")

    def test_empty_fragment_has_no_cards(self):
        self.assertEqual(parse_ticket_cards(""), [])
        self.assertEqual(parse_ticket_cards('<div class="account-content"></div>'), [])


class ExtractTicketsTest(unittest.TestCase):
    def test_builds_filenames_and_skips_cards_without_pdf(self):
        tickets = extract_tickets(LIST_HTML)

        self.assertEqual(len(tickets), 2)
        self.assertEqual(
            [t["filename"] for t in tickets],
            [
                "2026-11-05_20-00_Philharmonie_Orchestre-Synthétique-Jane-Example_10000000001.pdf",
                "2027-01-24_16-30_Philharmonie_Quatuor-&-Amis_Jane-EXAMPLE_10000000002.pdf",
            ],
        )
        self.assertEqual([t["ticket_number"] for t in tickets], ["10000000001", "10000000002"])
        self.assertEqual([t["holder"] for t in tickets], ["", "Jane-EXAMPLE"])
        self.assertEqual(tickets[0]["date"], date(2026, 11, 5))
        self.assertEqual(tickets[1]["time"], "16-30")


class TicketNumberTest(unittest.TestCase):
    def test_number_is_the_last_digit_group_of_the_pdf_filename(self):
        self.assertEqual(extract_ticket_number(pdf_url("ticket-05-11-2026---10000000001.pdf")), "10000000001")
        self.assertEqual(
            extract_ticket_number(f"{PDF_BASE}ticket-05-11-2026-Jean-Example-10000000003.pdf?support=ETICKET&id=1"),
            "10000000003",
        )

    def test_missing_number_returns_none(self):
        self.assertIsNone(extract_ticket_number(f"{PDF_BASE}ticket-05-11-2026.pdf?id=10000000000001"))
        self.assertIsNone(extract_ticket_number(""))


class HolderTest(unittest.TestCase):
    def test_holder_is_between_the_date_and_the_ticket_number(self):
        self.assertEqual(holder_from_link(pdf_url("ticket-05-11-2026-Marie-DUPONT-10000000001.pdf")), "Marie-DUPONT")
        self.assertEqual(
            holder_from_link(pdf_url("ticket-05-11-2026-Jean-Paul-MARTIN-10000000001.pdf")),
            "Jean-Paul-MARTIN",
        )

    def test_link_without_holder(self):
        self.assertEqual(holder_from_link(pdf_url("ticket-05-11-2026---10000000001.pdf")), "")
        self.assertEqual(holder_from_link(pdf_url("ticket-05-11-2026-10000000001.pdf")), "")
        self.assertEqual(holder_from_link(""), "")

    def test_normalize_puts_the_uppercase_last_name_last(self):
        self.assertEqual(normalize_holder("DUPONT Marie"), "Marie-DUPONT")
        self.assertEqual(normalize_holder("MARTIN LEROY Jean Paul"), "Jean-Paul-MARTIN-LEROY")
        self.assertEqual(normalize_holder("Marie DUPONT"), "Marie-DUPONT")
        self.assertEqual(normalize_holder(""), "")

    def test_holder_line_is_before_the_first_categorie_line(self):
        text = "\n".join(
            [
                "PHILHARMONIE DE PARIS",
                "Orchestre Synthétique",
                "  DUPONT MariePlaceContrôle Etage Porte  ",
                "",
                "Catégorie 2 Plein tarif",
                "Catégorie 2",
            ]
        )

        self.assertEqual(holder_from_pdf_text(text), "Marie-DUPONT")

    def test_holder_line_with_other_header_spellings(self):
        self.assertEqual(holder_from_pdf_text("MARTIN JeanPlace Contrôle Étage Porte\nCatégorie 1"), "Jean-MARTIN")
        self.assertEqual(holder_from_pdf_text("MARTIN Jean\nCatégorie 1"), "Jean-MARTIN")
        self.assertEqual(holder_from_pdf_text("Dupont MariePlaceContrôle Etage Porte\nCatégorie 1"), "Marie-Dupont")

    def test_pdf_text_without_holder(self):
        self.assertEqual(holder_from_pdf_text("DUPONT Marie\nPlace 12"), "")
        self.assertEqual(holder_from_pdf_text("Catégorie 1\nDUPONT Marie"), "")
        self.assertEqual(holder_from_pdf_text("PlaceContrôle Etage Porte\nCatégorie 1"), "")
        self.assertEqual(holder_from_pdf_text(""), "")


class DateTimeTest(unittest.TestCase):
    def test_event_day_comes_from_the_pdf_filename(self):
        self.assertEqual(event_day(pdf_url("ticket-24-01-2027---10000000002.pdf")), date(2027, 1, 24))
        self.assertIsNone(event_day(pdf_url("ticket---10000000002.pdf")))
        self.assertIsNone(event_day(pdf_url("ticket-31-02-2027---10000000002.pdf")))

    def test_event_time(self):
        self.assertEqual(event_time("20h00"), "20-00")
        self.assertEqual(event_time(" 9h30 "), "09-30")
        self.assertEqual(event_time("11h"), "11-00")
        self.assertEqual(event_time(""), "")


class FilenameTest(unittest.TestCase):
    def test_short_title_is_cut_at_a_word_boundary(self):
        title = "Une soirée très longue avec beaucoup de musiciens et un titre interminable"
        result = short_title(title, max_length=30)

        self.assertEqual(result, "Une-soirée-très-longue-avec")
        self.assertLessEqual(len(result), 30)

    def test_short_title_removes_forbidden_characters(self):
        self.assertEqual(short_title('Bach: "Messe" / Partie 1?'), "Bach-Messe-Partie-1")
        self.assertEqual(short_title(""), "Billet")

    def test_filename_without_time(self):
        self.assertEqual(
            ticket_filename(date(2026, 11, 5), "", "Récital", "10000000001"),
            "2026-11-05_Philharmonie_Récital_10000000001.pdf",
        )

    def test_filename_with_holder(self):
        self.assertEqual(
            ticket_filename(date(2026, 11, 5), "20-00", "Récital", "10000000001", "Marie-DUPONT"),
            "2026-11-05_20-00_Philharmonie_Récital_Marie-DUPONT_10000000001.pdf",
        )
        self.assertEqual(
            ticket_filename(date(2026, 11, 5), "20-00", "Récital", "10000000001", ""),
            "2026-11-05_20-00_Philharmonie_Récital_10000000001.pdf",
        )

    def test_long_title_keeps_the_ticket_number(self):
        name = ticket_filename(date(2026, 11, 5), "20-00", "Mot " * 100, "10000000001")

        self.assertTrue(name.endswith("_10000000001.pdf"))
        self.assertLessEqual(len(name), 180)

    def test_long_title_and_holder_keep_the_ticket_number(self):
        name = ticket_filename(date(2026, 11, 5), "20-00", "Mot " * 100, "10000000001", "Marie-" * 50 + "DUPONT")

        self.assertTrue(name.endswith("_10000000001.pdf"))
        self.assertLessEqual(len(name), 180)


class SkipRuleTest(unittest.TestCase):
    def test_numbers_in_filename_are_whole_digit_groups(self):
        self.assertEqual(numbers_in_filename("ticket-05-11-2026---10000000001 - Copie.pdf"), {"10000000001"})
        self.assertEqual(numbers_in_filename("facture 123456789012345678.pdf"), {"123456789012345678"})
        self.assertEqual(numbers_in_filename("2026-11-05 notes.pdf"), set())

    def test_existing_files_with_other_names_are_recognised(self):
        tickets = extract_tickets(LIST_HTML)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            (out_dir / "ticket-05-11-2026---10000000001.pdf").write_bytes(b"%PDF-1.4")
            (out_dir / "old").mkdir()
            (out_dir / "old" / "concert Jane 10000000002 - Copie.PDF").write_bytes(b"%PDF-1.4")
            (out_dir / "10000000009.txt").write_text("not a pdf")

            numbers = existing_ticket_numbers(out_dir)

            self.assertEqual(numbers, {"10000000001", "10000000002"})
            self.assertTrue(is_already_saved(tickets[0], out_dir, numbers))
            self.assertTrue(is_already_saved(tickets[1], out_dir, numbers))

    def test_number_inside_a_longer_number_does_not_match(self):
        tickets = extract_tickets(LIST_HTML)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            (out_dir / "releve_9910000000001.pdf").write_bytes(b"%PDF-1.4")

            numbers = existing_ticket_numbers(out_dir)

            self.assertFalse(is_already_saved(tickets[0], out_dir, numbers))

    def test_exact_new_filename_is_skipped(self):
        tickets = extract_tickets(LIST_HTML)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            (out_dir / tickets[1]["filename"]).write_bytes(b"%PDF-1.4")

            self.assertTrue(is_already_saved(tickets[1], out_dir, set()))
            self.assertFalse(is_already_saved(tickets[0], out_dir, set()))

    def test_missing_out_dir_has_no_numbers(self):
        self.assertEqual(existing_ticket_numbers(Path(tempfile.gettempdir()) / "does-not-exist-philharmonie"), set())


class LoginStateTest(unittest.TestCase):
    def test_account_id_from_home_link(self):
        links = ["/fr/account/10001/tickets", "/fr/account/10001/home", "/en/account/10001/home"]

        self.assertEqual(account_id_from_links(links), "10001")
        self.assertEqual(account_id_from_links(["https://philharmoniedeparis.fr/fr/account/10001/home"]), "10001")
        self.assertEqual(account_id_from_links(["/fr/account/login", "/fr/account/forgotten-password-modal"]), "")
        self.assertEqual(account_id_from_links(None), "")

    def test_logged_in_site_page_is_ready(self):
        self.assertEqual(login_state("https://philharmoniedeparis.fr/fr/account/10001/home", "10001"), "ready")
        self.assertEqual(login_state("https://philharmoniedeparis.fr/fr/system/403?check_logged_in=1", "10001"), "ready")
        self.assertEqual(login_state("https://www.philharmoniedeparis.fr/fr", "10001"), "ready")

    def test_login_page_without_account(self):
        self.assertEqual(login_state("https://philharmoniedeparis.fr/fr/account/login", ""), "login_page")
        self.assertEqual(login_state("https://philharmoniedeparis.fr/en/account/login/", ""), "login_page")

    def test_logged_out_or_other_hosts_wait(self):
        self.assertEqual(login_state("https://philharmoniedeparis.fr/fr/account/10001/tickets", ""), "wait")
        self.assertEqual(login_state("https://billetterie.philharmoniedeparis.fr/account/login", "10001"), "wait")
        self.assertEqual(
            login_state("https://example.com/?next=https://philharmoniedeparis.fr/fr/account/10001/home", "10001"),
            "wait",
        )
        self.assertEqual(login_state("about:blank", ""), "wait")
        self.assertEqual(login_state("", ""), "wait")


if __name__ == "__main__":
    unittest.main()
