import pytest

from jobs_v2 import (
    format_digest, format_prefs, matches, matching_listings, parse_terms,
    slack_escape, validate_prefs,
)


def prefs(levels=("intern",), fields=(), keywords=(), excludes=(), **extra):
    return {"levels": list(levels), "fields": list(fields),
            "keywords": list(keywords), "excludes": list(excludes), **extra}


def job(title, company="X", levels=("intern",)):
    return {"title": title, "company": company, "levels": list(levels)}


def test_parse_terms():
    assert parse_terms(" Legal, brand ,,Social Media\nlegal") == ["legal", "brand", "social media"]
    assert parse_terms("") == []
    assert parse_terms(None) == []  # Slack sends null for an empty optional input


def test_keyword_whole_word_and_phrase():
    p = prefs(keywords=["pr", "social media"])
    assert not matches(job("Product Intern"), p)
    assert matches(job("PR Intern"), p)
    assert matches(job("Social Media Intern"), p)


def test_special_chars_match_literally():
    p = prefs(keywords=["c++", "r&d"])
    assert matches(job("R&D Intern"), p)
    assert matches(job("C++ Intern"), p)
    assert not matches(job("C Intern"), p)


def test_field_level_exclude_company():
    p = prefs(levels=["newgrad"], fields=["marketing"], keywords=["nike"], excludes=["sales"])
    assert matches(job("Brand Associate, New Grad", levels=["newgrad"]), p)
    assert not matches(job("Marketing Intern"), p)
    assert matches(job("Analyst New Grad", company="Nike", levels=["newgrad"]), p)
    assert not matches(job("Sales & Marketing New Grad", levels=["newgrad"]), p)
    assert not matches(job("Marketing New Grad", company="Sales Co", levels=["newgrad"]), p)


def test_field_patterns_ignore_company_name():
    assert not matches(job("Finance Intern", company="Brand Co"), prefs(fields=["marketing"]))


def test_matching_listings_filters_in_order():
    listings = [job("PM Intern"), job("Legal Intern"), job("Design Intern")]
    got = matching_listings(listings, prefs(fields=["design"], keywords=["pm"]))
    assert [l["title"] for l in got] == ["PM Intern", "Design Intern"]


def test_validate_prefs():
    assert validate_prefs([], ["marketing"], [], []).keys() == {"level"}
    assert validate_prefs(["intern"], [], [], []).keys() == {"fields"}
    assert validate_prefs([], [], [], []).keys() == {"level", "fields"}
    assert validate_prefs(["intern"], [], [f"k{i}" for i in range(16)], []).keys() == {"keywords"}
    assert validate_prefs(["intern"], [], ["x" * 41], []).keys() == {"keywords"}
    assert validate_prefs(["intern"], [], [f"k{i}" for i in range(15)], []) == {}
    assert validate_prefs(["intern"], [], ["x" * 40], []) == {}
    assert validate_prefs(["intern"], ["pm"], [], []) == {}


def listing(i):
    return {"title": f"T{i}", "company": "C", "location": "L", "redirect_url": f"https://u{i}"}


def test_digest_lines():
    assert format_digest([listing(1)]) == (
        "📋 *New jobs matching your alerts (posted in the last 24 hours):*\n\n"
        "• *T1* at C (L)\n  https://u1\n\n"
        "Change your alerts: DM me `jobs`."
    )


def test_digest_cap():
    text = format_digest([listing(i) for i in range(25)])
    assert text.count("•") == 20 and "+5 more" in text and "DM me `jobs`" in text
    assert "more" not in format_digest([listing(i) for i in range(20)])


def test_slack_escape():
    assert slack_escape("a & <b> &lt;") == "a &amp; &lt;b&gt; &amp;lt;"
    assert slack_escape("one\r\ntwo\nthree\rfour") == "one two three four"
    assert slack_escape(None) == ""


def test_digest_escapes_job_text():
    text = format_digest([{**listing(1), "title": "<!channel> Intern",
                           "company": "A&B", "location": "<!here>"}])
    assert "• *&lt;!channel&gt; Intern* at A&amp;B (&lt;!here&gt;)\n  https://u1" in text


@pytest.mark.parametrize("url", ["javascript:x", "https://a|b", "https://a<b", "https://a>b",
                                 "https://a b", "https://a\nb", "", None])
def test_digest_omits_unsafe_link(url):
    text = format_digest([{**listing(1), "redirect_url": url}])
    assert "• *T1* at C (L)\n\nChange your alerts" in text


@pytest.mark.parametrize("url", ["https://example.com/j?a=1&b=2", "http://example.com/j"])
def test_digest_keeps_web_link(url):
    assert f"(L)\n  {url}\n\n" in format_digest([{**listing(1), "redirect_url": url}])


def test_format_prefs():
    p = prefs(levels=["intern", "newgrad"], fields=["marketing", "pm"],
              keywords=["legal", "brand"], excludes=["sales"], active=True)
    assert format_prefs(p) == (
        "Internships and new grad roles in marketing, product management "
        "+ your keywords: legal, brand. Excluding: sales. Alerts: on."
    )
    assert format_prefs(prefs(levels=["newgrad"], keywords=["legal"], active=False)) == (
        "New grad roles matching your keywords: legal. Alerts: paused."
    )
    assert format_prefs(prefs(fields=["design"])) == "Internships in design. Alerts: on."


def test_validate_caps_excludes():
    many = [f"k{i}" for i in range(16)]
    assert validate_prefs(["intern"], ["pm"], [], many) == {"excludes": "Use up to 15 exclude words."}
    assert validate_prefs(["intern"], ["pm"], [], ["x" * 41]) == {
        "excludes": "Keep each exclude word to 40 characters or fewer."}
    assert validate_prefs(["intern"], ["pm"], [], many[:15]) == {}
    assert validate_prefs(["intern"], ["pm"], [], ["x" * 40]) == {}


@pytest.mark.parametrize("term", ["-", "&&", "_"])
def test_validate_rejects_terms_without_a_letter_or_number(term):
    assert validate_prefs(["intern"], [], ["legal", term], []) == {
        "keywords": f"Keywords need at least one letter or number: {term}"}
    assert validate_prefs(["intern"], ["pm"], [], [term]) == {
        "excludes": f"Exclude words need at least one letter or number: {term}"}


def test_validate_allows_terms_with_punctuation():
    assert validate_prefs(["intern"], [], ["c++", "r&d", "3d"], ["-ish"]) == {}
