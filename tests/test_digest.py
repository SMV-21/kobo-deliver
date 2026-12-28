import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import digest

NOW = datetime(2026, 7, 1, 4, 0, tzinfo=timezone.utc)
CONFIG = {"min_minutes": 10, "max_minutes": 15, "words_per_minute": 225, "lookback_days": 45,
          "timezone": "Europe/Lisbon", "gemini_models": ["one", "two"],
          "feeds": [{"name": "A", "url": "https://a.test/feed"}]}


class Reply:
    def __init__(self, status=200, body=b"", payload=None):
        self.status_code, self.content, self.payload = status, body, payload
        self.text = body.decode()

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise digest.requests.HTTPError(str(self.status_code))


def article(n, source="A", days=1, words=3000):
    return digest.Article(source, f"Post {n}", f"https://a.test/{n}", NOW - timedelta(days=days),
                          "<p>" + "word " * words + "</p>")


def gemini(words=600, engineering=True):
    sections = [{"heading": "", "paragraphs": ["word " * words]}] if engineering else []
    text = json.dumps({"is_engineering": engineering, "sections": sections})
    return Reply(payload={"status": "completed", "steps": [
        {"type": "thought", "signature": "x"},
        {"type": "model_output", "content": [{"type": "text", "text": text}]}]})


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(digest.time, "sleep", lambda s: None)


@pytest.fixture
def post(monkeypatch):
    calls, replies = [], []

    def fake(url, **kwargs):
        calls.append((url, kwargs))
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(digest.requests, "post", fake)
    fake.calls, fake.replies = calls, replies
    return fake


def compose(articles, state=None):
    state = state or {"issues": [], "seen": {}}
    return digest.compose(articles, CONFIG, state, NOW.date(), "key"), state


def test_clean_url_removes_only_tracking():
    assert digest.clean_url("https://x.test/p?source=rss&utm_a=1&id=7#top") == "https://x.test/p?id=7"


def test_parse_feed_rejects_unsafe_links():
    item = "<item><title>A &amp;amp; B</title><link>{}</link><pubDate>Mon, 29 Jun 2026 10:00:00 +0100</pubDate></item>"
    feed = "<rss version='2.0'><channel>" + item.format("https://a.test/1") + item.format("javascript:alert(1)") + "</channel></rss>"
    [only] = digest.parse_feed("A", feed.encode())
    assert only.title == "A & B" and only.published.hour == 9


def test_order_alternates_sources_and_skips_seen_and_old():
    by_source = {"A": [article(1, days=1), article(2, days=2), article(3, days=3)],
                 "B": [article(4, "B", days=9), article(5, "B", days=60)]}
    got = digest.order_candidates(by_source, {"https://a.test/2": "x"}, NOW - timedelta(days=45))
    assert [a.title for a in got] == ["Post 1", "Post 4", "Post 3"]


def test_issue_lands_in_reading_window(post):
    post.replies.append(gemini(600))
    chosen, state = compose([article(n) for n in range(10)])
    total = sum(a.summary_words for a in chosen) / 225
    assert 10 <= total <= 15
    assert len(state["seen"]) == len(chosen) == len(post.calls)


def test_oversized_summary_is_left_for_another_day(post):
    post.replies += [gemini(2000), gemini(2000), gemini(500)]
    chosen, state = compose([article(n) for n in range(3)])
    assert [a.title for a in chosen] == ["Post 0", "Post 2"]
    assert "https://a.test/1" not in state["seen"]


def test_non_engineering_is_dropped_and_not_retried(post):
    post.replies += [gemini(engineering=False), gemini(600)]
    chosen, state = compose([article(1), article(2)])
    assert [a.title for a in chosen] == ["Post 2"] and "https://a.test/1" in state["seen"]


def test_gemini_retries_then_falls_back(post):
    post.replies += [Reply(429), Reply(503), Reply(429), gemini(600)]
    chosen, _ = compose([article(1)])
    assert len(chosen) == 1
    assert [c[1]["json"]["model"] for c in post.calls] == ["one"] * 3 + ["two"]


def test_total_gemini_failure_and_bad_key_fail_the_run(post):
    post.replies.append(Reply(500))
    with pytest.raises(digest.DigestError):
        compose([article(n) for n in range(10)])
    assert len(post.calls) == 2 * 2 * 3  # stops after two articles, not all ten
    post.replies[:] = [Reply(403)]
    with pytest.raises(digest.DigestError, match="GEMINI_API_KEY"):
        compose([article(1)])


def test_render_has_all_fields_and_escapes():
    a = article(1, words=0)
    a.title, a.text = "<script>x</script>", "word " * 2250
    a.sections = [{"heading": "H", "paragraphs": ["1 < 2 " * 225]}]
    out = digest.render_issue("T", [a], 225)
    assert "<script>" not in out and "&lt;script&gt;" in out
    for expected in ("A · 30 June 2026 · 3 min read · ", '<a href="https://a.test/1">Read the original</a> (10 min)'):
        assert expected in out


def test_build_once_per_lisbon_day_then_force(tmp_path, post, monkeypatch):
    post.replies.append(gemini(600))
    pool = [article(n) for n in range(12)]
    monkeypatch.setattr(digest, "fetch_candidates",
                        lambda config, seen, now: [a for a in pool if a.url not in seen])
    late = datetime(2026, 6, 30, 23, 30, tzinfo=timezone.utc)  # already 1 July in Lisbon
    first = digest.build(tmp_path, CONFIG, late, "key")
    assert first["path"] == "issues/2026-07-01.html"
    assert digest.build(tmp_path, CONFIG, NOW, "key") is None
    second = digest.build(tmp_path, CONFIG, NOW, "key", force=True)
    assert second["path"] == "issues/2026-07-01-2.html"
    pages = [(tmp_path / "site" / i["path"]).read_text() for i in (first, second)]
    assert not any(a.title + "<" in pages[0] and a.title + "<" in pages[1] for a in pool)
    assert second["path"] in (tmp_path / "site/index.html").read_text()


def test_instapaper_success_and_retry(post):
    post.replies += [digest.requests.ConnectionError(), Reply(500), Reply(201)]
    digest.save_to_instapaper("https://p.test/1", "T", "me", "pässword€")
    url, kwargs = post.calls[-1]
    assert url == "https://www.instapaper.com/api/add" and len(post.calls) == 3
    assert kwargs["data"] == {"url": "https://p.test/1", "title": "T"}


def test_instapaper_bad_login_is_not_retried(post):
    post.replies.append(Reply(403))
    with pytest.raises(digest.DigestError, match="login"):
        digest.save_to_instapaper("https://p.test/1", "T", "me", "no")
    assert len(post.calls) == 1


def test_wait_until_live(monkeypatch):
    replies = [Reply(404), Reply(200, b"old"), Reply(200, b"<h1>T</h1>")]
    monkeypatch.setattr(digest.requests, "get", lambda *a, **k: replies.pop(0))
    digest.wait_until_live("https://p.test/1", "T")
    assert not replies
