import pytest
from inline_snapshot import snapshot

from booksy.load import load

HEADER = "Title,Author,Genre,Year,Condition,total,last,rating,owner,email,isbn,comment\n"


def test_sample_issues(data_csv):
    books, issues = load(data_csv)
    assert len(books) == 20
    assert issues == snapshot(['row 3: missing title, excluded from ranking, email needs review', 'row 3: missing isbn', 'row 3: missing year', 'row 8: no rating, using prior', '14 of 20 rows: every lifetime borrow was last month, so lifetime adds little beyond demand'])


@pytest.mark.parametrize(
    "row,expected",
    [
        ("A,B,Fantasy,2000,Good,3,1,4.0,O,o@x,1,ok", []),
        (",B,Fantasy,2000,Good,3,1,4.0,O,o@x,1,ok", ["row 1: missing title, excluded from ranking, email needs review"]),
        ("A,B,Fantasy,2000,Mint,3,1,4.0,O,o@x,1,ok", ["row 1: unknown condition 'Mint', scored as Good"]),
        ("A,B,Fantasy,2000,Good,1,3,4.0,O,o@x,1,ok", ["row 1: borrowed last month exceeds total"]),
        ("A,B,Fantasy,,Good,0,0,,O,,,", ["row 1: missing isbn", "row 1: missing year", "row 1: no rating, using prior", "row 1: missing owner email"]),
        ("A,B,Fantasy", ["row 1: expected 12 columns, got 3, skipped"]),
        ("A,B,Fantasy,2000,Good,ten,1,4.0,O,o@x,1,ok", ["row 1: times borrowed 'ten' is not a number, treated as missing", "row 1: borrowed last month exceeds total"]),
        ("A,B,Fantasy,2000,Good,3,-1,4.0,O,o@x,1,ok", ["row 1: borrowed last month -1 out of range, treated as missing"]),
        ("A,B,Fantasy,2000,Good,3,1,9.9,O,o@x,1,ok", ["row 1: rating 9.9 out of range, treated as missing", "row 1: no rating, using prior"]),
        ("A,B,Fantasy,MMX,Good,3,1,4.0,O,o@x,1,ok", ["row 1: year 'MMX' is not a number, treated as missing", "row 1: missing year"]),
    ],
)
def test_row_issues(tmp_path, row, expected):
    p = tmp_path / "d.csv"
    p.write_text(HEADER + row + "\n")
    assert load(p)[1] == expected


def test_empty_file(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text(HEADER)
    assert load(p) == ([], [])
