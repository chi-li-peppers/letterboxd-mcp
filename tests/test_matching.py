from __future__ import annotations

from letterboxd_mcp.matching import (
    best_candidate,
    compare_lists,
    film_key,
    normalize_title,
    normalize_year,
)


def test_normalisation_ignores_case_punctuation_and_spacing() -> None:
    assert normalize_title("  In the Mood for LOVE! ") == "in the mood for love"
    assert normalize_title("Amélie") == "amelie"
    assert normalize_title("Fast & Furious") == "fast and furious"
    # Vulgar fractions expand through NFKD ("½" -> "1⁄2"), the slash is dropped as punctuation.
    assert normalize_title("8½") == "81 2"
    assert normalize_title(None) == ""


def test_year_normalisation() -> None:
    assert normalize_year("1995-12-15") == 1995
    assert normalize_year(1995) == 1995
    assert normalize_year("nope") is None
    assert normalize_year("1234") is None


def test_tmdb_id_wins_over_title() -> None:
    row = {"name": "Heat", "year": "1995", "tmdb_id": 949}
    assert film_key(row) == ("tmdb", "949")


def test_title_and_year_key_when_no_tmdb_id() -> None:
    assert film_key({"name": "Heat", "year": "1995"}) == ("title", "heat", "1995")


def test_lists_match_by_title_and_year() -> None:
    first = [{"name": "Heat", "year": "1995"}, {"name": "Stalker", "year": "1979"}]
    second = [{"name": "HEAT!", "year": "1995"}, {"name": "The Thing", "year": "1982"}]
    result = compare_lists(first, second)
    assert result["counts"]["shared"] == 1
    assert result["shared"][0]["name"] == "Heat"
    assert result["only_first"][0]["name"] == "Stalker"
    assert result["only_second"][0]["name"] == "The Thing"


def test_same_title_different_year_is_not_a_match() -> None:
    first = [{"name": "The Thing", "year": "1982"}]
    second = [{"name": "The Thing", "year": "2011"}]
    assert compare_lists(first, second)["counts"]["shared"] == 0


def test_duplicate_titles_are_reported_as_ambiguous() -> None:
    first = [{"name": "Solaris", "year": "1972"}, {"name": "Solaris", "year": "1972"}]
    second = [{"name": "Solaris", "year": "1972"}]
    result = compare_lists(first, second)
    # A duplicated title+year is never resolved by picking a row: it leaves `shared`.
    assert result["counts"]["shared"] == 0
    assert result["counts"]["ambiguous"] == 1
    assert len(result["ambiguous"][0]["first"]) == 2
    assert len(result["ambiguous"][0]["second"]) == 1


def test_best_candidate_prefers_exact_year() -> None:
    candidates = [
        {"id": 1, "title": "The Thing", "release_date": "1982-06-25"},
        {"id": 2, "title": "The Thing", "release_date": "2011-10-14"},
    ]
    assert best_candidate("The Thing", 2011, candidates)["id"] == 2


def test_best_candidate_refuses_ambiguity() -> None:
    candidates = [
        {"id": 1, "title": "Solaris", "release_date": "1972-03-20"},
        {"id": 2, "title": "Solaris", "release_date": "1972-09-01"},
    ]
    assert best_candidate("Solaris", 1972, candidates) is None


def test_best_candidate_accepts_single_title_without_year() -> None:
    candidates = [{"id": 5, "title": "Stalker", "release_date": "1979-05-25"}]
    assert best_candidate("Stalker", None, candidates)["id"] == 5


def test_duplicate_in_only_first_is_reported_as_ambiguous() -> None:
    first = [{"name": "Solaris", "year": "1972"}, {"name": "Solaris", "year": "1972"}]
    second = [{"name": "Heat", "year": "1995"}]
    result = compare_lists(first, second)
    assert result["counts"]["only_first"] == 0
    assert result["counts"]["ambiguous"] == 1
    assert len(result["ambiguous"][0]["first"]) == 2
    assert result["ambiguous"][0]["second"] == []
