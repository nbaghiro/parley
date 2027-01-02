"""The import parsers on samples shaped like what LinkedIn produces (`.docs/testing.md`).

The samples in tests/fixtures/imports/ are invented people in LinkedIn's real layouts: the text
pypdf extracts from the profile PDF, a profile page copied from the browser (with the repeated
lines and buttons that come with it), a Recruiter project export, a Sales Navigator lead export
with semicolons, and the connections export with its notes above the header.
"""

from datetime import UTC, datetime
from pathlib import Path

from app import imports
from app.extract import extract
from tests.helpers import pdf_bytes

SAMPLES = Path(__file__).parents[1] / "fixtures" / "imports"
NOW = datetime(2024, 12, 1, tzinfo=UTC)


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def test_linkedin_urls_are_normalised() -> None:
    expected = "https://www.linkedin.com/in/jane-doe"
    for raw in [
        "https://www.linkedin.com/in/jane-doe/",
        "http://linkedin.com/in/Jane-Doe?trk=public",
        "ca.linkedin.com/in/jane-doe",
        "www.linkedin.com/in/jane-doe (LinkedIn)",
    ]:
        assert imports.normalize_linkedin(raw) == expected, raw
    assert imports.normalize_linkedin("https://www.linkedin.com/company/acme") is None
    assert imports.normalize_linkedin("https://www.linkedin.com/sales/lead/ACwAA1") is None
    assert imports.normalize_linkedin("") is None


def test_every_address_is_kept_once() -> None:
    assert imports.email_address("Maya.Okafor@LumenPay.com") == "maya.okafor@lumenpay.com"
    assert imports.email_address("Someone@Gmail.com") == "someone@gmail.com"
    assert imports.email_address("not an address") is None
    assert imports.is_free_mail("x@icloud.com")
    assert not imports.is_free_mail("x@acme.com")
    assert imports.emails_in(["Maya@Gmail.com", "maya@lumenpay.com", "maya@gmail.com"]) == [
        "maya@gmail.com",
        "maya@lumenpay.com",
    ]
    assert imports.emails_in([None, "nothing here"]) == []


def test_a_pasted_profile_with_both_addresses_keeps_both() -> None:
    text = sample("profile-paste.txt").replace(
        "daniel@gmail.com", "daniel@gmail.com\ndaniel.reyes@brightledger.example"
    )
    [person] = imports.parse_profile_text(text, now=NOW).people
    assert person.emails == ["daniel@gmail.com", "daniel.reyes@brightledger.example"]


def test_a_csv_with_a_personal_email_column_keeps_both_addresses() -> None:
    parsed = imports.parse_csv(
        "First Name,Last Name,Email,Personal Email,Company\n"
        "Ana,Silva,ana@quill.example,ana.silva@gmail.com,Quill\n"
    )
    [person] = parsed.people
    assert person.emails == ["ana@quill.example", "ana.silva@gmail.com"]


def test_a_csv_keeps_the_kind_its_columns_give_each_address() -> None:
    parsed = imports.parse_csv(
        "First Name,Last Name,Email,Work Email,Personal Email,Company\n"
        "Ana,Silva,ana@silva.example,ana@quill.example,ana@silva.fr,Quill\n"
    )
    [person] = parsed.people
    # The personal column holds a custom domain no list would know; the plain column is left
    # for the domain to decide when it's stored.
    assert person.kinds == {"ana@quill.example": "work", "ana@silva.fr": "personal"}


def test_the_profile_pdf() -> None:
    person = imports.parse_linkedin_pdf(sample("linkedin-pdf.txt"), now=NOW)
    assert person is not None
    assert person.name == "Maya Okafor"
    assert person.emails == ["maya.okafor@lumenpay.com"]
    # The sidebar wraps the URL onto a second line; the parser joins it back.
    assert person.linkedin == "https://www.linkedin.com/in/maya-okafor-4a7b2c"
    p = person.profile
    assert (p.title, p.company, p.location) == (
        "Staff Engineer, Payments",
        "Lumen Pay",
        "Toronto, Ontario, Canada",
    )
    assert p.skills == ["Payments", "Go", "Distributed Systems"]
    assert p.summary.startswith("I build ledgers")
    assert [(c.title, c.company, c.from_, c.to) for c in p.career] == [
        ("Staff Engineer, Payments", "Lumen Pay", "March 2022", None),
        ("Senior Software Engineer", "Lumen Pay", "March 2020", "March 2022"),
        ("Backend Engineer", "Brightledger", "June 2016", "February 2020"),
    ]
    assert p.career[0].detail.startswith("Led the rewrite")
    assert p.years == 8.5  # June 2016 to December 2024
    assert person.kind == "pdf"


def test_the_profile_pdf_through_extraction() -> None:
    lines = sample("linkedin-pdf.txt").splitlines()
    data = pdf_bytes([lines[:30], lines[30:]])
    text = extract("Profile.pdf", data).text
    person = imports.parse_linkedin_pdf(text, now=NOW)
    assert person is not None
    assert person.name == "Maya Okafor"
    assert len(person.profile.career) == 3


def test_the_profile_pdf_fixture_the_e2e_specs_attach() -> None:
    """linkedin-profile.pdf is the same file as web/e2e/fixtures/linkedin-profile.pdf: two pages,
    with the profile URL wrapped onto a second line the way LinkedIn's sidebar does."""
    extracted = extract("Profile.pdf", (SAMPLES / "linkedin-profile.pdf").read_bytes())
    assert extracted.content_type == "application/pdf"
    assert extracted.pages == 2
    person = imports.parse_linkedin_pdf(extracted.text, now=NOW)
    assert person is not None
    assert person.name == "Kwabena Asante"
    assert person.linkedin == "https://www.linkedin.com/in/kwabena-asante-e2e"
    assert person.emails == ["kwabena.asante@harbourline.example"]
    assert (person.profile.title, person.profile.company) == (
        "Staff Engineer, Payments",
        "Harbourline",
    )
    assert [c.company for c in person.profile.career] == [
        "Harbourline",
        "Harbourline",
        "Coastal Credit Union",
    ]


def test_a_pdf_that_isnt_a_profile() -> None:
    assert imports.parse_linkedin_pdf("Senior Backend Engineer\nWe are hiring.") is None


def test_a_copied_profile_page() -> None:
    parsed = imports.parse_profile_text(sample("profile-paste.txt"), now=NOW)
    [person] = parsed.people
    assert person.name == "Daniel Reyes"
    assert person.linkedin == "https://www.linkedin.com/in/daniel-reyes-dev"
    # The only address in it is personal, and it's kept.
    assert person.emails == ["daniel@gmail.com"]
    assert parsed.problems == []
    p = person.profile
    assert (p.title, p.company) == ("Senior Backend Engineer", "Brightledger")
    assert p.location == "Vancouver, British Columbia, Canada"
    assert p.skills == ["Go", "Postgres", "Payments"]
    assert [(c.title, c.company) for c in p.career] == [
        ("Senior Backend Engineer", "Brightledger"),
        ("Software Engineer", "Coastline Bank"),
    ]
    assert p.career[0].detail == "Owns the settlement service in Go."
    assert p.years == 7.3


def test_a_list_of_profile_urls() -> None:
    parsed = imports.parse_profile_text(
        "https://www.linkedin.com/in/jane-doe-4a7b2c91\n\nlinkedin.com/in/sam-lee/\n"
        "https://www.linkedin.com/in/jane-doe-4a7b2c91"
    )
    assert [(p.name, p.linkedin) for p in parsed.people] == [
        ("Jane Doe", "https://www.linkedin.com/in/jane-doe-4a7b2c91"),
        ("Sam Lee", "https://www.linkedin.com/in/sam-lee"),
    ]


def test_more_profile_urls_than_can_be_read_says_so() -> None:
    urls = "\n".join(f"https://www.linkedin.com/in/person-{n}" for n in range(imports.MAX_ROWS + 1))
    parsed = imports.parse_profile_text(urls)
    assert len(parsed.people) == imports.MAX_ROWS
    assert parsed.problems == [f"Only the first {imports.MAX_ROWS} people were read."]


def test_text_with_no_profile() -> None:
    assert imports.parse_profile_text("   ").problems == ["There's no profile text to read."]


def test_an_instruction_or_a_note_isnt_read_as_a_name() -> None:
    for line in (
        "Find more people like this",
        "Add Maya Okafor from Lumen",
        "Add Maya Okafor",
        "Here is one more",
        "Can you score her?",
        "Note: strong referral",
    ):
        assert imports.parse_profile_text(line).people == [], line
    for name in ("Rosa Delgado", "Ana de la Cruz", "Jean-Luc Moreau", "Seán O'Neil (He/Him)"):
        [person] = imports.parse_profile_text(name).people
        assert person.name == name.removesuffix(" (He/Him)")


def test_a_recruiter_export() -> None:
    parsed = imports.parse_csv(sample("recruiter-export.csv"))
    assert [(p.name, p.emails, p.linkedin) for p in parsed.people] == [
        (
            "Priya Natarajan",
            ["priya@coastline.example"],
            "https://www.linkedin.com/in/priya-natarajan",
        ),
        (
            "Tomás Alvarez",
            ["tomas.alvarez@gmail.com"],
            "https://www.linkedin.com/in/tomas-alvarez",
        ),
        ("Hannah Lee", [], "https://www.linkedin.com/in/hannah-lee"),
    ]
    priya = parsed.people[0].profile
    assert (priya.title, priya.company) == ("Backend Lead", "Coastline")
    assert parsed.people[2].profile.title == "Senior Backend Engineer, Payments"
    assert parsed.problems == [
        "Row 7 has no name, so it was skipped.",
        "1 row repeats someone listed earlier in the file, so each person was read once.",
    ]
    assert all(p.kind == "export" for p in parsed.people)


def test_a_sales_navigator_export_with_semicolons() -> None:
    parsed = imports.parse_csv(sample("sales-navigator.csv"))
    assert [(p.name, p.profile.company, p.linkedin) for p in parsed.people] == [
        ("Kwame Mensah", "Trellis Payments", "https://www.linkedin.com/in/kwame-mensah"),
        ("Sofia Rossi", "Quill", "https://www.linkedin.com/in/sofia-rossi"),
    ]


def test_the_connections_export_skips_its_notes() -> None:
    parsed = imports.parse_csv(sample("connections.csv"))
    assert [(p.name, p.profile.title, p.emails) for p in parsed.people] == [
        ("Grace Kim", "Senior Backend Engineer", ["grace.kim@northbeam.example"]),
        ("Ethan Brooks", "Backend Engineer", []),
    ]


def test_a_csv_without_the_columns_it_needs() -> None:
    parsed = imports.parse_csv("colour,size\nred,large\n")
    assert parsed.people == []
    assert parsed.problems[0].startswith("Parley couldn't find the column headings")


def test_headline_fills_title_and_company() -> None:
    parsed = imports.parse_csv("Name,Headline\nAda Lee,Staff Engineer at Quill | Payments\n")
    [ada] = parsed.people
    assert (ada.profile.title, ada.profile.company) == ("Staff Engineer", "Quill")


def test_two_people_with_one_name_at_different_companies_are_both_kept() -> None:
    parsed = imports.parse_csv(
        "First Name,Last Name,Current Company,Current Title\n"
        "John,Smith,Acme,Engineer\n"
        "John,Smith,Globex,Staff Engineer\n"
    )
    assert [(p.name, p.profile.company) for p in parsed.people] == [
        ("John Smith", "Acme"),
        ("John Smith", "Globex"),
    ]
    assert parsed.problems == []


def test_a_row_without_a_url_email_or_company_is_never_merged_by_name() -> None:
    parsed = imports.parse_csv("Name,Title\nJohn Smith,Engineer\nJohn Smith,Designer\n")
    assert [p.profile.title for p in parsed.people] == ["Engineer", "Designer"]


def test_the_same_person_twice_in_one_file_is_read_once_and_reported() -> None:
    parsed = imports.parse_csv(
        "Name,Company,Profile URL\n"
        "Ada Lee,Quill,https://www.linkedin.com/in/ada-lee\n"
        "Ada Lee,Quill,https://linkedin.com/in/ada-lee/\n"
        "Ben Ortiz,Harbour Bank,\n"
        "ben  ortiz,harbour bank,\n"
    )
    assert [p.name for p in parsed.people] == ["Ada Lee", "Ben Ortiz"]
    assert parsed.problems == [
        "2 rows repeat someone listed earlier in the file, so each person was read once."
    ]
