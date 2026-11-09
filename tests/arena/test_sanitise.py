from arena.sanitise import Sanitiser


def test_email():
    assert Sanitiser().clean("mail me at ana.k@example.org now") == "mail me at [email] now"


def test_url_http_and_www():
    s = Sanitiser()
    assert s.clean("see https://example.com/x?y=1 and www.bikes.test") == "see [url] and [url]"


def test_phone_run():
    assert Sanitiser().clean("call +44 20 7946 0958 today") == "call [number] today"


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


def test_url_followed_by_punctuation_is_fully_redacted():
    s = Sanitiser()
    for tail in (".", ",", "!", "?", ";"):
        out = s.clean(f"see https://example.com/deal{tail} ok")
        assert "example" not in out and "[url]" in out


def test_url_in_parentheses_keeps_closing_bracket():
    assert Sanitiser().clean("(see https://example.com/a) ok") == "(see [url]) ok"


def test_url_trailing_full_stop_is_kept():
    assert Sanitiser().clean("Visit https://example.com/deal. Then call.") == (
        "Visit [url]. Then call."
    )


def test_email_inside_sentence_with_trailing_full_stop():
    assert Sanitiser().clean("Write to ana.k@example.org. Thanks.") == "Write to [email]. Thanks."


def test_email_with_multi_label_domain_and_comma():
    assert Sanitiser().clean("ana@mail.example.co.uk, please") == "[email], please"


# --- review fixes (code-reviewer I4, M1) ---


def test_dates_ranges_and_price_lists_untouched():
    for text in ("between 1250 1300", "1250-1300", "350 360 370", "on 2026-11-09", "1200 - 1300"):
        assert Sanitiser().clean(text) == text


def test_phone_shapes_redacted():
    s = Sanitiser()
    assert s.clean("ring 020 7946 0958") == "ring [number]"
    assert s.clean("ring (555) 123-4567") == "ring [number]"
    assert s.clean("ring 555-123-4567") == "ring [number]"
    assert s.clean("acct 998877665544") == "acct [number]"


def test_service_account_email_fully_redacted():
    s = Sanitiser(project_terms=["demo-league-123"])
    out = s.clean("runs as arena-runner@demo-league-123.iam.gserviceaccount.com ok")
    assert out == "runs as [email] ok"
    url = s.clean("see https://console.example.test/demo-league-123/x")
    assert url == "see [url]"
