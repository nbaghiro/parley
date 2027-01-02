"""Reading candidates from what a recruiter brings from LinkedIn (`.docs/product.md`, A search over
its life).

Three sources, each turned into `Imported` people with a `Profile`:

- **Pasted profile text** (`parse_profile_text`): what LinkedIn's profile page gives when it's
  selected and copied. The name comes first, then the headline and location; each role in the
  Experience section is its title, then the company (often with " · Full-time"), then the dates.
  A paste that is only LinkedIn profile URLs, one per line, becomes one person per URL with the
  name read from the address, to be filled in by enrichment.
- **The profile PDF** LinkedIn generates ("Save to PDF", `parse_linkedin_pdf`), after text
  extraction: a sidebar (Contact, Top Skills, Languages, ...) and then the name, headline,
  location, Summary, Experience and Education. Each role is the company, then the title, then
  the dates.
- **A CSV export** from LinkedIn Recruiter, Sales Navigator (through a lead list export) or the
  connections export (`parse_csv`). Columns are matched by name, so the order doesn't matter,
  and preamble lines above the header are skipped.

Every email address a source gives is kept, personal and work alike (`.docs/product.md`, Privacy and
compliance); which one Parley writes to is decided when it sends (`app.addresses`). LinkedIn URLs
are normalised to `https://www.linkedin.com/in/<slug>`, which is what de-duplication within a search
keys on.

These parsers are deterministic and are what the tests check. Pasted text and PDFs go through
them first; when the parse comes back thin, the model reads the text with a structured-output
request (`app.agents.profiles`).
"""

import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import unquote, urlsplit

from app.shapes import CareerItem, Profile
from app.tables import EmailKind

Kind = Literal["paste", "pdf", "export"]

MAX_ROWS = 1000

FREE_MAIL = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "yahoo.ca",
        "ymail.com",
        "hotmail.com",
        "hotmail.ca",
        "outlook.com",
        "live.com",
        "live.ca",
        "msn.com",
        "icloud.com",
        "me.com",
        "mac.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "gmx.com",
        "gmx.net",
        "mail.com",
        "zoho.com",
        "yandex.com",
        "fastmail.com",
        "hey.com",
        "rogers.com",
        "shaw.ca",
        "sympatico.ca",
        "bell.net",
        "telus.net",
        "videotron.ca",
        "comcast.net",
        "verizon.net",
        "att.net",
        "sbcglobal.net",
    }
)


@dataclass
class Imported:
    name: str
    emails: list[str]
    linkedin: str | None
    profile: Profile
    kind: Kind
    # The kind of each address the source labels (a CSV's personal or work email column).
    # Unlabelled ones are guessed from their domain when stored (`app.addresses.kind_of`).
    kinds: dict[str, EmailKind] = field(default_factory=dict)


@dataclass
class Parsed:
    people: list[Imported] = field(default_factory=list)
    # Written for the recruiter: rows that couldn't be read, repeats, and so on.
    problems: list[str] = field(default_factory=list)


_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LINKEDIN = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[^\s)>\]\"',]+", re.I)


def normalize_linkedin(value: str | None) -> str | None:
    """`https://www.linkedin.com/in/<slug>` for a LinkedIn profile URL, else None."""
    if not value:
        return None
    match = _LINKEDIN.search(value.strip())
    if not match:
        return None
    raw = match.group(0)
    if not raw.lower().startswith("http"):
        raw = "https://" + raw
    path = urlsplit(raw).path
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2 or parts[0].lower() != "in":
        return None
    slug = unquote(parts[1]).strip().lower()
    if not slug:
        return None
    return f"https://www.linkedin.com/in/{slug}"


def email_address(value: str | None) -> str | None:
    """The first email address in the value, lower-cased; None when there isn't one."""
    if not value:
        return None
    match = _EMAIL.search(value.strip())
    return match.group(0).lower().strip(".") if match else None


def is_free_mail(value: str | None) -> bool:
    email = email_address(value)
    return email is not None and email.rsplit("@", 1)[1] in FREE_MAIL


def emails_in(values: Iterable[str | None]) -> list[str]:
    """Every address among the values, lower-cased, each once, in order."""
    return list(dict.fromkeys(e for e in map(email_address, values) if e is not None))


def labelled(*, work: Iterable[str | None], personal: Iterable[str | None]) -> dict[str, EmailKind]:
    """The kind a source gives each address. One it lists as both is taken as personal."""
    kinds: dict[str, EmailKind] = dict.fromkeys(emails_in(work), "work")
    kinds.update(dict.fromkeys(emails_in(personal), "personal"))
    return kinds


def name_from_slug(url: str) -> str:
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    # LinkedIn appends a random suffix to common names: jane-doe-4a7b2c91.
    words = [w for w in slug.split("-") if w and not re.fullmatch(r"[0-9a-f]*\d[0-9a-f]*", w)]
    return " ".join(w.capitalize() for w in words) or slug


def _clean_lines(text: str) -> list[str]:
    out: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = " ".join(raw.replace("\u00a0", " ").split())
        if not line:
            continue
        if re.fullmatch(r"Page \d+ of \d+", line):
            continue
        # LinkedIn's page repeats some text for screen readers, so a copy has it twice in a row.
        if out and out[-1] == line:
            continue
        out.append(line)
    return out


MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for m in names
}
_WHEN = r"(?:(?:[A-Z][a-z]{2,8}\.?)\s+)?\d{4}"
_DATES = re.compile(
    rf"^(?P<from>{_WHEN})\s*[-\u2013\u2014]\s*(?P<to>{_WHEN}|Present|present|Current|current)"
    r"(?:\s*(?:·|\(|·).*)?$"
)
_DURATION = re.compile(r"^(?:\d+\s+(?:yrs?|years?|mos?|months?)\s*)+(?:\)|$)", re.I)
_EMPLOYMENT = re.compile(
    r"\s+·\s+(Full-time|Part-time|Contract|Contractor|Self-employed|Freelance|Internship|"
    r"Seasonal|Apprenticeship|Permanent)\b.*$",
    re.I,
)
_LOCATION_HINT = re.compile(
    r"(,|\bArea\b|\bRemote\b|\bCanada\b|\bUnited States\b|\bOntario\b|\bQuebec\b|"
    r"\bBritish Columbia\b|\bAlberta\b|\bCalifornia\b|\bNew York\b|\bHybrid\b|\bOn-site\b)"
)


def _year_month(value: str) -> tuple[int, int] | None:
    match = re.search(r"(?:([A-Za-z]{3,9})\.?\s+)?(\d{4})", value)
    if not match:
        return None
    month = MONTHS.get((match.group(1) or "").lower(), 1)
    return int(match.group(2)), month


def _years_since(career: list[CareerItem], now: datetime | None = None) -> float | None:
    starts = [ym for c in career if c.from_ and (ym := _year_month(c.from_))]
    if not starts:
        return None
    year, month = min(starts)
    today = now or datetime.now(UTC)
    months = (today.year - year) * 12 + (today.month - month)
    return round(max(0, months) / 12, 1)


def _looks_like_location(line: str) -> bool:
    if " at " in line or "|" in line or "@" in line or _DATES.match(line):
        return False
    return bool(_LOCATION_HINT.search(line)) and len(line) <= 80


def _split_headline(headline: str) -> tuple[str, str]:
    """`Staff Engineer at Lumen Pay` -> (`Staff Engineer`, `Lumen Pay`)."""
    match = re.match(r"^(.+?)\s+(?:at|@)\s+(.+)$", headline)
    if not match:
        return headline, ""
    company = re.split(r"\s+[|·]\s+", match.group(2))[0]
    return match.group(1).strip(), company.strip()


def _section(lines: list[str], names: tuple[str, ...], stops: tuple[str, ...]) -> list[str]:
    lowered = [ln.lower() for ln in lines]
    for name in names:
        if name in lowered:
            start = lowered.index(name) + 1
            end = len(lines)
            for i in range(start, len(lines)):
                if lowered[i] in stops:
                    end = i
                    break
            return lines[start:end]
    return []


def _is_duration(line: str) -> bool:
    """`5 years 2 months`, or `Full-time · 5 yrs` (a company's total above its roles)."""
    return bool(_DURATION.match(line)) or bool(
        re.match(r"^(Full-time|Part-time|Contract|Self-employed|Freelance)\s*·\s*\d", line, re.I)
    )


def _is_tail(line: str) -> bool:
    """A line that ends the previous role (its location or a sentence of its description)
    rather than naming the next one."""
    return _looks_like_location(line) or len(line) > 70 or line.endswith(".")


def _experience(block: list[str], *, company_first: bool) -> list[CareerItem]:
    """Roles from an Experience section. Each role is anchored on its dates line; its title and
    company are the lines just above, in the order the source uses (the PDF puts the company
    first, the profile page the title). A company with several roles names itself once, with
    its total time, above the first of them."""
    dated = [i for i, line in enumerate(block) if _DATES.match(line)]
    heads: list[tuple[int, str, str]] = []
    last_company = ""
    for n, i in enumerate(dated):
        prev = dated[n - 1] if n else -1
        above = block[prev + 1 : i]
        a1 = above[-1] if above else ""
        a2 = above[-2] if len(above) >= 2 else ""
        a3 = above[-3] if len(above) >= 3 else ""
        if company_first:
            if a2 and _is_duration(a2):
                company, title, used = a3 or last_company, a1, 3 if a3 else 2
            elif a2 and not _is_tail(a2):
                company, title, used = a2, a1, 2
            else:
                company, title, used = last_company, a1, 1
        else:
            if a1 and _EMPLOYMENT.search(a1):
                title, company, used = a2, _EMPLOYMENT.sub("", a1), 2
            elif a2 and _is_duration(a2):
                title, company, used = a1, a3 or last_company, 3 if a3 else 2
            elif a2 and not _is_tail(a2):
                title, company, used = a2, a1, 2
            else:
                title, company, used = a1, last_company, 1
        company = re.sub(r"\s+·\s+.*$", "", company).strip()
        last_company = company or last_company
        heads.append((i - min(used, len(above)), title, company))

    items: list[CareerItem] = []
    for n, (i, (_, title, company)) in enumerate(zip(dated, heads, strict=True)):
        match = _DATES.match(block[i])
        assert match is not None
        end = heads[n + 1][0] if n + 1 < len(heads) else len(block)
        detail = block[i + 1 : max(i + 1, end)]
        if detail and _looks_like_location(detail[0]):
            detail = detail[1:]
        to = match.group("to")
        items.append(
            CareerItem(
                **{
                    "from": match.group("from"),
                    "to": None if to.lower() in ("present", "current") else to,
                    "title": title[:200],
                    "company": company[:200],
                    "detail": " ".join(detail)[:1000],
                }
            )
        )
    return items


def _profile(
    *,
    headline: str,
    location: str,
    summary: str,
    skills: list[str],
    career: list[CareerItem],
    now: datetime | None = None,
) -> Profile:
    title, company = (career[0].title, career[0].company) if career else ("", "")
    if not title and headline:
        title, head_company = _split_headline(headline)
        company = company or head_company
    return Profile(
        title=title[:200],
        company=company[:200],
        location=location[:200],
        years=_years_since(career, now),
        summary=(summary or headline)[:2000],
        skills=[s[:80] for s in skills][:30],
        career=career[:20],
    )


SIDEBAR = (
    "contact",
    "top skills",
    "languages",
    "certifications",
    "honors-awards",
    "honors & awards",
    "publications",
    "patents",
    "volunteering",
)
MAIN = ("summary", "experience", "education", "licenses & certifications", "skills")


def parse_linkedin_pdf(text: str, *, now: datetime | None = None) -> Imported | None:
    """One person from the text of LinkedIn's profile PDF, or None when it isn't one."""
    lines = _clean_lines(text)
    lowered = [ln.lower() for ln in lines]
    anchor = next((i for i, ln in enumerate(lowered) if ln in ("summary", "experience")), None)
    if anchor is None or anchor < 2:
        return None
    # Above the first main heading: name, headline and (usually) location.
    if _looks_like_location(lines[anchor - 1]) and anchor >= 3:
        name, headline, location = lines[anchor - 3], lines[anchor - 2], lines[anchor - 1]
    else:
        name, headline, location = lines[anchor - 2], lines[anchor - 1], ""
    if not _is_name(name):
        return None

    joined = "\n".join(lines)
    # The sidebar wraps a long profile URL onto a second line: join the pieces back.
    unwrapped = re.sub(
        r"(linkedin\.com/in/[\w%-]+)\s*\n\s*([\w%-]+)\s*\n?\s*\(LinkedIn\)", r"\1\2", joined
    )
    linkedin = normalize_linkedin(unwrapped)
    emails = emails_in(_EMAIL.findall(joined))

    skills = _section(lines, ("top skills",), (*SIDEBAR, *MAIN, name.lower()))
    summary = " ".join(_section(lines, ("summary",), MAIN))
    experience = _section(lines, ("experience",), ("education", "licenses & certifications"))
    career = _experience(experience, company_first=True)
    return Imported(
        name=name,
        emails=emails,
        linkedin=linkedin,
        profile=_profile(
            headline=headline,
            location=location,
            summary=summary,
            skills=skills,
            career=career,
            now=now,
        ),
        kind="pdf",
    )


# Lower-case words a name can hold ("Ana de la Cruz", "Pieter van der Berg").
_PARTICLES = frozenset(
    {
        "de",
        "del",
        "della",
        "der",
        "den",
        "da",
        "das",
        "do",
        "dos",
        "du",
        "la",
        "le",
        "van",
        "von",
        "bin",
        "ibn",
        "al",
        "el",
        "y",
        "e",
        "di",
        "ter",
        "ten",
        "st",
    }
)
# First words that start an instruction or a note, never a name: "Add Maya Okafor", "Here's one".
_NOT_A_NAME_START = frozenset(
    {
        "add",
        "adding",
        "find",
        "here",
        "here's",
        "heres",
        "this",
        "these",
        "that",
        "please",
        "show",
        "import",
        "look",
        "search",
        "source",
        "can",
        "could",
        "would",
        "try",
        "hi",
        "hello",
        "hey",
        "thanks",
        "thank",
        "check",
        "score",
        "use",
        "get",
        "send",
        "new",
        "more",
        "another",
        "and",
        "also",
        "the",
        "a",
        "an",
        "what",
        "who",
        "why",
        "how",
        "is",
        "are",
        "i",
        "i'm",
        "we",
        "my",
        "our",
        "need",
        "want",
    }
)


def _is_name(line: str) -> bool:
    """Whether a line reads as a person's name: one to six words, each capitalised apart from
    particles such as "de" or "van", with no digits, address, colon or question."""
    bare = re.sub(r"\s*\(.*?\)\s*$", "", line).strip()
    words = bare.split()
    if not (1 <= len(words) <= 6) or len(line) > 80:
        return False
    if _EMAIL.search(line) or "linkedin" in line.lower() or any(ch.isdigit() for ch in line):
        return False
    if any(ch in bare for ch in ":?!|@/"):
        return False
    if words[0].lower().strip(",.") in _NOT_A_NAME_START:
        return False
    return all(w[0].isupper() or w.lower() in _PARTICLES for w in words if w[0].isalpha())


_NOISE = re.compile(
    r"^(?:·\s*)?(?:1st|2nd|3rd\+?|3rd|He/Him|She/Her|They/Them|Contact info|Message|More|"
    r"Connect|Follow|Open to|\d+\+? connections|\d[\d,]* followers|Show all.*|"
    r"Talks about.*|Verified)$",
    re.I,
)
PASTE_MAIN = ("about", "experience", "education", "skills", "activity", "licenses & certifications")


def parse_profile_text(text: str, *, now: datetime | None = None) -> Parsed:
    """People from pasted text: one profile copied from LinkedIn, or a list of profile URLs."""
    lines = _clean_lines(text)
    if not lines:
        return Parsed(problems=["There's no profile text to read."])
    urls = [normalize_linkedin(ln) for ln in lines]
    if all(u is not None and len(ln) <= len(u) + 20 for u, ln in zip(urls, lines, strict=True)):
        unique = list(dict.fromkeys(u for u in urls if u))
        return Parsed(
            people=[
                Imported(
                    name=name_from_slug(u), emails=[], linkedin=u, profile=Profile(), kind="paste"
                )
                for u in unique[:MAX_ROWS]
            ],
            problems=[f"Only the first {MAX_ROWS} people were read."]
            if len(unique) > MAX_ROWS
            else [],
        )

    content = [ln for ln in lines if not _NOISE.match(ln)]
    lowered = [ln.lower() for ln in content]
    first_section = next((i for i, ln in enumerate(lowered) if ln in PASTE_MAIN), len(content))
    top = content[:first_section]
    # A leading line such as "Add Maya Okafor" or a note from the recruiter isn't the name.
    while top and not _is_name(top[0]):
        top.pop(0)
    if not top:
        return Parsed(problems=["Parley couldn't find a name in that profile."])
    name = re.sub(r"\s*\(.*?\)\s*$", "", top[0]).strip()
    rest = top[1:]
    headline = next((ln for ln in rest if not _looks_like_location(ln)), "")
    location = next((ln for ln in rest if _looks_like_location(ln)), "")
    location = re.sub(r"\s*Contact info$", "", location)

    joined = "\n".join(lines)
    linkedin = normalize_linkedin(joined)
    emails = emails_in(_EMAIL.findall(joined))

    about = " ".join(_section(content, ("about",), PASTE_MAIN))
    experience = _section(content, ("experience",), PASTE_MAIN)
    career = _experience(experience, company_first=False)
    skills = [
        s
        for s in _section(content, ("skills",), PASTE_MAIN)
        if len(s) <= 60 and not re.search(r"endorsement|experiences? at|linkedin|@|\d", s, re.I)
    ]
    person = Imported(
        name=name,
        emails=emails,
        linkedin=linkedin,
        profile=_profile(
            headline=headline,
            location=location,
            summary=about,
            skills=skills,
            career=career,
            now=now,
        ),
        kind="paste",
    )
    return Parsed(people=[person])


COLUMNS: dict[str, tuple[str, ...]] = {
    "first": ("firstname", "first", "givenname"),
    "last": ("lastname", "last", "surname", "familyname"),
    "name": ("name", "fullname", "candidatename", "leadname", "contactname"),
    "title": (
        "currenttitle",
        "title",
        "position",
        "jobtitle",
        "currentposition",
        "currentjobtitle",
        "currentrole",
    ),
    "company": (
        "currentcompany",
        "company",
        "companyname",
        "organization",
        "organisation",
        "currentemployer",
        "employer",
        "account",
        "accountname",
    ),
    "headline": ("headline",),
    "location": ("location", "geography", "currentlocation", "city", "region", "geo"),
    "email": ("emailaddress", "email"),
    "work_email": ("workemail", "businessemail", "workemailaddress"),
    "personal_email": ("personalemail", "personalemailaddress", "homeemail", "otheremail"),
    "linkedin": (
        "profileurl",
        "linkedinurl",
        "linkedinprofileurl",
        "publicprofileurl",
        "linkedinprofile",
        "personlinkedinurl",
        "linkedin",
        "url",
        "publicurl",
    ),
    "summary": ("summary", "about"),
    "years": ("yearsofexperience", "totalyearsofexperience", "years", "yearsexperience"),
    "skills": ("skills", "topskills"),
}


def person_key(name: str, company: str) -> str | None:
    """Who someone is when there's no LinkedIn URL or email to go on: their name and current
    company, ignoring case and spacing. None without a company, since a name alone is too
    common to match on."""
    company = " ".join(company.lower().split())
    if not company:
        return None
    return f"{' '.join(name.lower().split())}|{company}"


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def _columns(header: list[str]) -> dict[str, int]:
    keys = [_key(h) for h in header]
    found: dict[str, int] = {}
    for field_name, aliases in COLUMNS.items():
        for alias in aliases:
            if alias in keys:
                found[field_name] = keys.index(alias)
                break
    return found


def _is_header(row: list[str]) -> bool:
    cols = _columns(row)
    has_name = "name" in cols or ("first" in cols and "last" in cols)
    return has_name and len(cols) >= 2


def parse_csv(text: str) -> Parsed:
    """People from a LinkedIn Recruiter, Sales Navigator or connections CSV export."""
    sample = text[:4096]
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    header_at = next((i for i, row in enumerate(rows[:20]) if _is_header(row)), None)
    if header_at is None:
        return Parsed(
            problems=[
                (
                    "Parley couldn't find the column headings in that CSV. It needs a name column "
                    "(or first and last name) and at least one of title, company or profile URL."
                )
            ]
        )
    cols = _columns(rows[header_at])
    out = Parsed()
    seen: set[str] = set()
    repeated = 0
    for number, row in enumerate(rows[header_at + 1 :], start=header_at + 2):
        if not any(cell.strip() for cell in row):
            continue

        def cell(field_name: str, row: list[str] = row) -> str:
            i = cols.get(field_name)
            return row[i].strip() if i is not None and i < len(row) else ""

        name = cell("name") or " ".join(p for p in (cell("first"), cell("last")) if p)
        name = " ".join(name.split())
        if not name:
            out.problems.append(f"Row {number} has no name, so it was skipped.")
            continue
        if len(out.people) >= MAX_ROWS:
            out.problems.append(f"Only the first {MAX_ROWS} people were read.")
            break
        emails = emails_in([cell("email"), cell("work_email"), cell("personal_email")])
        kinds = labelled(work=[cell("work_email")], personal=[cell("personal_email")])
        linkedin = normalize_linkedin(cell("linkedin"))
        title, company = cell("title"), cell("company")
        headline = cell("headline")
        if headline and not (title and company):
            head_title, head_company = _split_headline(headline)
            title = title or head_title
            company = company or head_company
        # The same person twice in one file is read once. Without a URL or email, that takes
        # the same name at the same company; a name alone is too common to go on.
        dedupe = linkedin or next(iter(emails), None) or person_key(name, company)
        if dedupe is not None:
            if dedupe in seen:
                repeated += 1
                continue
            seen.add(dedupe)
        years: float | None = None
        if raw_years := cell("years"):
            match = re.search(r"\d+(?:\.\d+)?", raw_years)
            years = float(match.group(0)) if match else None
        skills = [s.strip() for s in re.split(r"[,;|]", cell("skills")) if s.strip()]
        out.people.append(
            Imported(
                name=name[:200],
                emails=emails,
                linkedin=linkedin,
                profile=Profile(
                    title=title[:200],
                    company=company[:200],
                    location=cell("location")[:200],
                    years=years,
                    summary=(cell("summary") or headline)[:2000],
                    skills=skills[:30],
                ),
                kind="export",
                kinds=kinds,
            )
        )
    if repeated:
        rows_were = "row repeats" if repeated == 1 else "rows repeat"
        out.problems.append(
            f"{repeated} {rows_were} someone listed earlier in the file, so each person was "
            "read once."
        )
    if not out.people and not out.problems:
        out.problems.append("That CSV has no people in it.")
    return out
