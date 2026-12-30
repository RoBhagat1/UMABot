import sys
import types
from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def jb(monkeypatch):
    requests = types.ModuleType("requests")
    requests.get = requests.post = lambda *a, **k: pytest.fail("network call")
    monkeypatch.setitem(sys.modules, "requests", requests)
    sys.modules.pop("job_boards", None)
    import job_boards
    yield job_boards
    sys.modules.pop("job_boards", None)


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


NOW = datetime(2026, 12, 30, 20, tzinfo=timezone.utc)
RECENT = (NOW - timedelta(hours=1)).isoformat()
US = "Austin, TX"

# fetcher name, args before `now`, payload builder for one US job posted within the window
FETCHERS = [
    ("_fetch_greenhouse", ("Co", "co"), lambda t: {"jobs": [
        {"id": 1, "title": t, "first_published": RECENT, "location": {"name": US},
         "absolute_url": "https://x/1"}]}),
    ("_fetch_lever", ("Co", "co"), lambda t: [
        {"id": "1", "text": t, "createdAt": int((NOW - timedelta(hours=1)).timestamp() * 1000),
         "categories": {"location": US}, "hostedUrl": "https://x/1"}]),
    ("_fetch_amazon", (), lambda t: {"jobs": [
        {"id": "1", "title": t, "posted_date": "December 30, 2026", "job_path": "/1",
         "normalized_location": US, "country_code": "USA"}]}),
    ("_fetch_workable", ("Co", "co"), lambda t: {"jobs": [
        {"shortcode": "1", "title": t, "published_on": RECENT, "url": "https://x/1",
         "location": {"location_str": US}}]}),
    ("_fetch_ashby", ("Co", "co"), lambda t: {"jobs": [
        {"id": "1", "title": t, "publishedAt": RECENT, "jobUrl": "https://x/1", "location": US}]}),
    ("_fetch_career_site_api", ("Co", "careers.co"), lambda t: {"totalCount": 1, "jobs": [
        {"data": {"req_id": "1", "title": t, "posted_date": RECENT, "apply_url": "https://x/1",
                  "full_location": US}}]}),
    ("_fetch_workday", ("Co", "co", "wd1", "site"), lambda t: {"jobPostings": [
        {"externalPath": "/job/1", "title": t, "postedOn": "Posted Today", "locationsText": US}]}),
]


def fetch(jb, name, args, payload):
    jb.requests.get = jb.requests.post = lambda *a, **k: Response(payload)
    return getattr(jb, name)(*args, NOW)


def test_matched_levels(jb):
    assert jb._matched_levels("Legal Intern") == ["intern"]
    assert jb._matched_levels("Internal Auditor") == []
    assert jb._matched_levels("New Grad Legal Intern") == ["intern", "newgrad"]


@pytest.mark.parametrize("name,args,payload", FETCHERS, ids=[f[0] for f in FETCHERS])
def test_fetcher_keeps_uncategorized_intern_titles(jb, name, args, payload):
    [listing] = fetch(jb, name, args, payload("Legal Intern"))
    assert listing["levels"] == ["intern"]
    assert listing["categories"] == []


@pytest.mark.parametrize("name,args,payload", FETCHERS, ids=[f[0] for f in FETCHERS])
def test_fetcher_still_tags_categories(jb, name, args, payload):
    [listing] = fetch(jb, name, args, payload("Marketing New Grad"))
    assert listing["levels"] == ["newgrad"]
    assert listing["categories"] == ["marketing_newgrad"]


@pytest.mark.parametrize("name,args,payload", FETCHERS, ids=[f[0] for f in FETCHERS])
def test_fetcher_skips_titles_without_level(jb, name, args, payload):
    assert fetch(jb, name, args, payload("Marketing Manager")) == []
