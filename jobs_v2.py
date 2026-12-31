"""UMA Jobs v2: match listings against a member's prefs and format messages. No Slack, no DB."""
import re
from typing import Dict, List

from job_patterns import FIELD_PATTERNS

MAX_KEYWORDS = 15
MAX_KEYWORD_LENGTH = 40
MAX_DIGEST_JOBS = 20

FIELD_NAMES = {"marketing": "marketing", "pm": "product management", "design": "design"}
LEVEL_NAMES = {"intern": "internships", "newgrad": "new grad roles"}


def parse_terms(text: str) -> List[str]:
    """Splits form input on commas/newlines into unique lowercase terms."""
    terms = (t.strip().lower() for t in re.split(r"[,\n]", text or ""))
    return list(dict.fromkeys(t for t in terms if t))


def validate_prefs(levels, fields, keywords, excludes) -> Dict[str, str]:
    """Returns {form block_id: error text}, empty when the prefs can be saved."""
    errors = {}
    if not levels:
        errors["level"] = "Pick at least one level."
    if not fields and not keywords:
        errors["fields"] = "Pick at least one field, or add your own keyword below."
    for block_id, terms, plural, singular in (
            ("keywords", keywords, "keywords", "keyword"),
            ("excludes", excludes, "exclude words", "exclude word")):
        error = _terms_error(terms, plural, singular)
        if error:
            errors[block_id] = error
    return errors


def _terms_error(terms, plural, singular):
    if len(terms) > MAX_KEYWORDS:
        return f"Use up to {MAX_KEYWORDS} {plural}."
    if any(len(t) > MAX_KEYWORD_LENGTH for t in terms):
        return f"Keep each {singular} to {MAX_KEYWORD_LENGTH} characters or fewer."
    for term in terms:
        # Something like "-" would match nearly every title.
        if not re.search(r"[^\W_]", term):
            return f"{plural.capitalize()} need at least one letter or number: {term}"
    return None


def _contains_term(text, terms):
    # Lookarounds rather than \b, so terms like "c++" still match as whole words.
    return any(
        re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.IGNORECASE)
        for term in terms
    )


def matches(listing: dict, prefs: dict) -> bool:
    """Right level, a wanted field or keyword, and no excluded word."""
    if not set(listing["levels"]) & set(prefs["levels"]):
        return False
    text = f"{listing['title']} {listing['company']}"
    if _contains_term(text, prefs["excludes"]):
        return False
    return (
        any(FIELD_PATTERNS[f].search(listing["title"]) for f in prefs["fields"])
        or _contains_term(text, prefs["keywords"])
    )


def matching_listings(listings, prefs) -> List[dict]:
    return [listing for listing in listings if matches(listing, prefs)]


def slack_escape(text) -> str:
    """Makes third-party text safe to put in Slack mrkdwn, on one line."""
    text = (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"[\r\n]+", " ", text)


def format_listing(listing) -> str:
    """One digest bullet. The link is left out unless it's a plain web URL."""
    line = (
        f"• *{slack_escape(listing['title'])}* at {slack_escape(listing['company'])} "
        f"({slack_escape(listing['location'])})"
    )
    url = listing["redirect_url"] or ""
    if re.fullmatch(r"https?://[^<>|\s]*", url):
        line += f"\n  {url}"
    return line


def format_digest(listings) -> str:
    blocks = ["📋 *New jobs matching your alerts (posted in the last 24 hours):*"]
    blocks += [format_listing(listing) for listing in listings[:MAX_DIGEST_JOBS]]
    extra = len(listings) - MAX_DIGEST_JOBS
    if extra > 0:
        blocks.append(f"+{extra} more. Narrow your alerts to see fewer.")
    blocks.append("Change your alerts: DM me `jobs`.")
    return "\n\n".join(blocks)


def format_prefs(prefs) -> str:
    """One-line summary for the DM reply, Home tab and save confirmation."""
    summary = " and ".join(LEVEL_NAMES[level] for level in prefs["levels"])
    summary = summary[:1].upper() + summary[1:]
    keywords = ", ".join(prefs["keywords"])
    if prefs["fields"]:
        summary += " in " + ", ".join(FIELD_NAMES[f] for f in prefs["fields"])
        if keywords:
            summary += f" + your keywords: {keywords}"
    else:
        summary += f" matching your keywords: {keywords}"
    summary += "."
    if prefs["excludes"]:
        summary += f" Excluding: {', '.join(prefs['excludes'])}."
    status = "on" if prefs.get("active", True) else "paused"
    return f"{summary} Alerts: {status}."
