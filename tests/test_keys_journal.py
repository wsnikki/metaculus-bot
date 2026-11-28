from datetime import date

import pytest

from bot import config, journal, keys


# ---------------------------------------------------------------- secrets

@pytest.fixture
def empty_keychain(monkeypatch):
    stored = {}
    for name in list(keys.REQUIRED) + list(keys.ASKNEWS_PAIR) + [keys.ASKNEWS_API_KEY, "GITHUB_ACTIONS"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(keys, "_from_keychain", stored.get)
    return stored


def test_each_missing_secret_gives_one_instruction_line(empty_keychain):
    problems = keys.missing()
    assert len(problems) == 2 and all("\n" not in line for line in problems)
    assert problems[0] == ('Missing secret metaculus-bot-token: run this in Terminal and paste the value when asked: '
                           'security add-generic-password -U -s metaculus-bot-token -a "$USER" -w')
    assert any("-s openrouter-api-key " in line for line in problems)
    assert not any("asknews" in line for line in problems)
    with pytest.raises(SystemExit) as stopped:
        keys.load()
    assert str(stopped.value).count("Missing secret") == 2


def test_secrets_come_from_the_keychain_into_the_environment(empty_keychain, monkeypatch):
    empty_keychain.update({"metaculus-bot-token": "m", "openrouter-api-key": "shared", "asknews-client-id": "id",
                           "asknews-secret": "s"})
    import os
    assert keys.missing() == []
    assert os.environ["METACULUS_TOKEN"] == "m" and os.environ["OPENROUTER_API_KEY"] == "shared"
    for name in keys.REQUIRED:
        monkeypatch.delenv(name, raising=False)


def test_the_key_from_metaculus_is_preferred_over_the_shared_one(empty_keychain, monkeypatch):
    import os
    empty_keychain.update({"metaculus-bot-openrouter-key": "donated", "openrouter-api-key": "shared"})
    keys.missing(["OPENROUTER_API_KEY"])
    assert os.environ["OPENROUTER_API_KEY"] == "donated"
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)


def test_environment_wins_and_placeholders_do_not_count(empty_keychain, monkeypatch):
    monkeypatch.setenv("METACULUS_TOKEN", "REPLACE_ME")
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
    problems = keys.missing(["METACULUS_TOKEN", "OPENROUTER_API_KEY"])
    assert len(problems) == 1 and "metaculus-bot-token" in problems[0]


def test_asknews_is_optional_and_needs_both_halves_of_the_pair(empty_keychain, monkeypatch):
    assert keys.load_asknews() is False
    empty_keychain["asknews-client-id"] = "id"
    assert keys.load_asknews() is False
    empty_keychain["asknews-secret"] = "s"
    assert keys.load_asknews() is True
    for name in keys.ASKNEWS_PAIR:
        monkeypatch.delenv(name, raising=False)


def test_an_asknews_api_key_replaces_the_id_and_secret(empty_keychain, monkeypatch):
    empty_keychain["asknews-api-key"] = "one-key"
    assert keys.load_asknews() is True
    monkeypatch.delenv(keys.ASKNEWS_API_KEY, raising=False)


def test_on_github_the_instruction_names_the_repository_secret(empty_keychain, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert keys.missing(["METACULUS_TOKEN"])[0].startswith("Missing secret METACULUS_TOKEN: add it in the GitHub repository")


# ---------------------------------------------------------------- season dates

def test_scored_tournaments_open_on_their_dates():
    season = config.load_season()
    assert season.cap_usd == 100.0
    assert season.tournaments_open_on(date(2026, 12, 13)) == []
    assert season.tournaments_open_on(date(2026, 12, 14)) == ["minibench"]
    assert season.tournaments_open_on(date(2027, 1, 7)) == ["minibench", "current"]


# ---------------------------------------------------------------- journal

def record(question, final, base, resolution=None, **more):
    return {"post": question, "question": question, "type": "binary", "mode": "tournament", "published": True,
            "final": final, "base": base, "resolution": resolution,
            "panel": [{"model": "lab/a", "used": final}, {"model": "lab/b", "used": base}], **more}


def test_resolve_fills_only_what_has_resolved(tmp_path):
    path = tmp_path / "journal.jsonl"
    for item in (record(1, 0.8, 0.5), record(2, 0.3, 0.5), record(3, 0.6, 0.5, published=False)):
        journal.append(path, item)
    assert journal.resolve(path, {1: "yes", 2: None, 3: "no"}.get) == 1
    assert [r["resolution"] for r in journal.read(path)] == ["yes", None, None]
    assert journal.resolve(path, {2: "no"}.get) == 1
    assert journal.published_questions(path) == {1, 2}


def test_score_compares_the_forecast_with_its_own_base_rate():
    records = [record(1, 0.8, 0.5, "yes"), record(2, 0.2, 0.5, "no"), record(3, 0.9, 0.5, "annulled"),
               record(4, 0.5, 0.5), {"type": "numeric", "resolution": "4.4", "final": []}]
    report = journal.score(records)
    assert report["forecasts"] == 5 and report["binary_resolved"] == 2
    assert report["final"]["brier"] == pytest.approx(0.04)
    assert report["against_base_rate"]["base_brier"] == pytest.approx(0.25)
    assert report["against_base_rate"]["skill"] == pytest.approx(1 - 0.04 / 0.25)
    assert report["by_model"]["lab/a"]["brier"] == pytest.approx(0.04)
    assert report["by_model"]["lab/b"]["brier"] == pytest.approx(0.25)


def test_score_with_nothing_resolved():
    assert journal.score([record(1, 0.8, 0.5)]) == {"forecasts": 1, "binary_resolved": 0}
