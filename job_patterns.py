"""Title patterns shared by job_boards.py and jobs_v2.py (no third-party imports)."""
import re

# Matches "intern", "interns", "internship", "internships" as whole words —
# but not "internal", "international", "internet" (plain substring matching
# on "intern" false-positives on those; this regex requires the match to end
# at a word boundary, e.g. right after "intern" or right after "internship").
INTERN_PATTERN = re.compile(r"\bintern(s|ship|ships)?\b", re.IGNORECASE)
# New-grad-level roles never say "intern" — they use one of these instead.
NEW_GRAD_PATTERN = re.compile(
    r"\b(new grad(uate)?s?|recent grad(uate)?s?|early career|"
    r"entry[- ]level|class of 20\d{2}|university grad(uate)?s?|"
    r"campus hire)\b",
    re.IGNORECASE,
)
# Marketing-adjacent title keywords — a strict "marketing" only match misses
# real marketing-field roles titled things like "Communications Intern" or
# "Promotion & Publicity Intern" that don't literally say "marketing".
MARKETING_KEYWORDS_PATTERN = re.compile(
    r"\b(marketing|brand|branding|communications?|public relations|"
    r"social media|digital media|content|promotion|publicity|growth|"
    r"campaign|creative|advertising)\b",
    re.IGNORECASE,
)
PM_KEYWORDS_PATTERN = re.compile(
    r"\b(product manager|product management|product owner|"
    r"associate product manager|\bapm\b|technical product manager|"
    r"product analyst)\b",
    re.IGNORECASE,
)
DESIGN_KEYWORDS_PATTERN = re.compile(
    r"\b(design|designer|ux|ui|user experience|user interface)\b",
    re.IGNORECASE,
)

# Keys are the field/level values stored in subscriptions and job prefs.
FIELD_PATTERNS = {
    "marketing": MARKETING_KEYWORDS_PATTERN,
    "pm": PM_KEYWORDS_PATTERN,
    "design": DESIGN_KEYWORDS_PATTERN,
}
LEVEL_PATTERNS = {
    "intern": INTERN_PATTERN,
    "newgrad": NEW_GRAD_PATTERN,
}
