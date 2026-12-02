import pytest

from backend.app.api import ApiError
from backend.app.config import Settings
from backend.app.csv_io import parse_csv, spreadsheet_safe
from backend.app.store import fingerprint

CONFIG = Settings(_env_file=None)


def test_fingerprint_normalizes_unicode_and_whitespace_only():
    assert fingerprint("  Cafe\u0301\r\n ask\t now! ") == fingerprint("Café ask now!")
    assert fingerprint("Café ask now!") != fingerprint("Café ask now.")
    assert fingerprint("Café ask now!") != fingerprint("café ask now!")


def test_bom_multiline_quotes_and_isolated_bad_rows():
    rows = parse_csv(
        '\ufeffsource,raw_text,external_id\r\nemail,"Hello,\r\ncan you ""quote"" this?",one\r\n'
        "bad,text,two\r\nform, ,three\r\ndm,no-id\r\ntranscript,valid,last\r\n".encode("utf-8"), CONFIG,
    )
    assert [r.number for r in rows] == [2, 3, 4, 5, 6]
    assert rows[0].lead.raw_text == 'Hello,\r\ncan you "quote" this?'
    assert rows[0].lead.external_id == "one"
    assert [r.error for r in rows] == [None, "invalid_source", "invalid_raw_text", "invalid_column_count", None]


@pytest.mark.parametrize(("data", "code"), [
    (b"source,source,raw_text\nemail,email,test", "invalid_csv_headers"),
    (b"source,external_id\nemail,1", "invalid_csv_headers"),
    (b"source,raw_text,extra\nemail,text,x", "invalid_csv_headers"),
    (b"source,raw_text\n", "empty_csv"),
    (b"source,raw_text\nemail,\xff", "invalid_csv_encoding"),
    (b'source,raw_text\nemail,"bad\nform,next', "invalid_csv_structure"),
])
def test_file_errors(data, code):
    with pytest.raises(ApiError) as caught:
        parse_csv(data, CONFIG)
    assert caught.value.detail.code == code


def test_limits_on_file_rows_and_individual_fields():
    limits = Settings(_env_file=None, max_csv_bytes=100, max_csv_rows=2, max_external_id_chars=3)
    with pytest.raises(ApiError, match="csv_too_large"):
        parse_csv(b"a" * 101, limits)
    with pytest.raises(ApiError, match="too_many_csv_rows"):
        parse_csv(b"source,raw_text\nemail,a\nemail,b\nemail,c", limits)
    rows = parse_csv(b"source,raw_text,external_id\nemail,a,too-long\nemail,b,ok", limits)
    assert rows[0].error == "external_id_too_long"
    assert rows[1].lead.raw_text == "b"


@pytest.mark.parametrize("value", ["=1+1", " +1", "-1", "@value", "\tname", "\rname", "\nname", "＝1"])
def test_spreadsheet_formula_cells_are_neutralized(value):
    assert spreadsheet_safe(value) == "'" + value


def test_spreadsheet_export_preserves_ordinary_cells():
    assert spreadsheet_safe("A, B") == "A, B"
    assert spreadsheet_safe(None) == ""
