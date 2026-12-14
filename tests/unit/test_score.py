import pytest
from inline_snapshot import snapshot

from booksy.load import load
from booksy.score import family, pick, score


@pytest.mark.parametrize(
    "genre,expected",
    [
        ("Classic Science Fiction", "science fiction"),
        ("Mystery Thriller", "thriller"),
        ("Cozy Mystery", "mystery"),
        ("Mythology/Fantasy", "fantasy"),
        ("Memoir", "memoir"),
    ],
)
def test_family(genre, expected):
    assert family(genre) == expected


def test_sample_ranking(data_csv):
    scored = score(load(data_csv)[0])
    assert len(scored) == 19
    assert [(s.book.title, s.score) for s in scored[:8]] == snapshot([('Klara and the Sun', 0.8421), ('Project Hail Mary', 0.778), ('The Thursday Murder Club', 0.7543), ('The Seven Husbands of Evelyn Hugo', 0.7), ('The Song of Achilles', 0.6825), ('The Housemaid', 0.6205), ('Educated', 0.6056), ('Dune', 0.5696)])
    assert [s.book.title for s in pick(scored)] == snapshot(['Klara and the Sun', 'Project Hail Mary', 'The Thursday Murder Club', 'The Seven Husbands of Evelyn Hugo', 'The Song of Achilles'])


def test_genre_cap(data_csv):
    kept = pick(score(load(data_csv)[0]), cap=1)
    assert len({s.family for s in kept}) == 5


def test_empty():
    assert score([]) == []
    assert pick([]) == []
