from arena.sanitise import Sanitiser


def test_email():
    assert Sanitiser().clean("mail me at ana.k@example.org now") == "mail me at [email] now"


def test_url_http_and_www():
    s = Sanitiser()
    assert s.clean("see https://example.com/x?y=1 and www.bikes.test") == "see [url] and [url]"


def test_phone_run():
    assert Sanitiser().clean("call +44 20 7946 0958 today") == "call +[number] today"


# Key-shaped strings are assembled at runtime so no literal in this file looks like a credential
# to gitleaks or GitHub push protection.
FAKE_GOOGLE_KEY = "AI" + "za" + "Sy" + "A1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvW"
FAKE_SK_KEY = "sk" + "-proj-" + "abc123DEF456ghi789"


def test_aiza_and_sk_keys():
    s = Sanitiser()
    out = s.clean(f"{FAKE_GOOGLE_KEY} and {FAKE_SK_KEY}")
    assert out == "[key] and [key]"


def test_high_entropy_token():
    token = "Zx9qL2mW" + "8vR4tY7u" + "P1sK3dF6" + "gH0jB5nC"
    assert Sanitiser().clean(f"token {token}") == "token [key]"


def test_project_terms():
    s = Sanitiser(project_terms=["demo-league-123", "998877665544"])
    out = s.clean("project Demo-League-123 number 998877665544")
    assert out == "project [project] number [project]"
    assert s.counts["project"] == 2


def test_prices_untouched():
    text = "I'll take £1,250 or 350, postcode 123456"
    assert Sanitiser().clean(text) == text


def test_plain_long_word_untouched():
    text = "internationalisation and counterproposal-friendly terms"
    assert Sanitiser().clean(text) == text


def test_counts():
    s = Sanitiser()
    s.clean("a@b.co and c@d.co, https://x.test")
    assert s.counts["email"] == 2
    assert s.counts["url"] == 1
