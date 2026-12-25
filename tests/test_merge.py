"""Conversion, matching and both outputs on made-up records."""

import csv

import openpyxl
import pandas as pd
import pytest

from bibexpy_lite import read_scopus, read_wos, smart_merge, write_excel, write_vosviewer
from bibexpy_lite.export import write_table

ABSTRACTS = {"wos": "Short.", "scopus": "A longer abstract."}
TITLE = "Soil moisture sensing in alpine meadows"


def wos_record(au="Müller, K", ti=TITLE, so="Journal of Made Up Results", vl="12", bp="100",
               di="10.1234/abc", dt="Article", extra=()):
    lines = [
        "PT J", f"AU {au}", f"AF {au}", f"TI {ti}", f"SO {so}", f"DT {dt}",
        "C1 [Müller, K] Univ Zürich, Zürich, Switzerland.", f"VL {vl}", f"BP {bp}",
        "PY 2020", "CR Smith J, 2001, J Test, V1, P2", *extra,
    ]
    if di:
        lines.append(f"DI {di}")
    return "\n".join(lines + ["ER", ""])


def scopus_row(**over):
    row = {
        "Authors": "Müller K.", "Author full names": "Müller, Karl (57000000001)", "Title": TITLE,
        "Year": "2020", "Source title": "Journal of Made Up Results", "Volume": "12",
        "Page start": "100", "DOI": "10.1234/abc", "Affiliations": "University of Zürich, Zürich, Switzerland",
        "References": "Smith, J., A study, (2001) Journal of Tests, 1, p. 2", "Cited by": "3",
        "Abstract": ABSTRACTS["scopus"], "Document Type": "Article", "Source": "Scopus", "EID": "2-s2.0-1",
    }
    row.update(over)
    return row


@pytest.fixture
def merge(tmp_path):
    def run(wos_records, scopus_rows):
        wos = tmp_path / "savedrecs.txt"
        wos.write_text("FN Test\nVR 1.0\n" + "\n".join(wos_records) + "EF\n", encoding="utf-8")
        scopus = tmp_path / "scopus.csv"
        with open(scopus, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(scopus_rows[0]))
            writer.writeheader()
            writer.writerows(scopus_rows)
        return smart_merge(read_wos(str(wos)), read_scopus(str(scopus)))
    return run


def test_same_doi_is_merged_and_umlauts_stay(merge):
    res = merge([wos_record()], [scopus_row()])
    assert res.stats["merged_count"] == 1 and list(res.merged.columns)[0] == "UID"
    record = res.merged.iloc[0]
    assert record["AU"] == "MÜLLER K"
    assert "ZÜRICH" in record["C1"]
    assert record["AB"] == ABSTRACTS["scopus"].upper()


def test_name_suffix_stays_with_the_name(merge):
    res = merge([wos_record(au="Marchetti, MJ, Jr", di="")],
                [scopus_row(Authors="Marchetti M.J., Jr.", DOI="")])
    assert res.merged.iloc[0]["AU"] == "MARCHETTI MJ JR"


@pytest.mark.parametrize("wos, scopus, borderline", [
    ({"di": "10.1234/abc"}, {"DOI": "10.1234/xyz"}, 0),            # two DOIs: two publications
    ({"di": "", "vl": "11"}, {"DOI": ""}, 1),                      # another volume
    ({"di": "", "so": "Proceedings of a Made Up Meeting", "bp": "7"}, {"DOI": ""}, 1),  # another journal
    ({"di": "", "dt": "Correction"}, {"DOI": ""}, 1),              # a correction notice
])
def test_guards(merge, wos, scopus, borderline):
    res = merge([wos_record(**wos)], [scopus_row(**scopus)])
    assert res.stats["matched_pairs"] == 0 and res.stats["merged_count"] == 2
    assert res.stats["borderline_count"] == borderline
    if borderline:
        pair = res.borderline.iloc[0]
        assert {pair["wos_uid"], pair["scp_uid"]} == {1, 2}


def test_without_a_doi_title_year_and_author_match(merge):
    assert merge([wos_record(di="")], [scopus_row(DOI="")]).stats["matched_pairs"] == 1


def test_both_outputs(merge, tmp_path):
    res = merge([wos_record(extra=("AR 0001",))], [scopus_row()])
    write_vosviewer(res.merged, str(tmp_path / "out.txt"))
    write_excel(res.merged, str(tmp_path / "out.xlsx"))
    text = (tmp_path / "out.txt").read_text(encoding="utf-8")
    assert "\nAU MÜLLER K\n" in text and "\nAR 0001\n" in text and "\nTC 3\n" in text
    assert "\nC1 UNIVERSITY OF ZÜRICH, ZÜRICH, SWITZERLAND.\n" in text
    rows = list(openpyxl.load_workbook(tmp_path / "out.xlsx").active.values)
    record = dict(zip(rows[0], rows[1]))
    assert record["DB"] == "ISI" and record["DB_Original"] == "ISI; SCOPUS"
    assert record["SR"].startswith("MÜLLER K, 2020, ")


def test_a_file_without_records_is_refused(tmp_path):
    bad = tmp_path / "notes.txt"
    bad.write_text("just some notes\n", encoding="utf-8")
    with pytest.raises(ValueError, match="notes.txt"):
        read_wos(str(bad))


def test_one_source_keeps_whole_numbers(tmp_path):
    wos = tmp_path / "savedrecs.txt"
    wos.write_text("FN Test\nVR 1.0\n" + wos_record() + "EF\n", encoding="utf-8")
    res = smart_merge(read_wos(str(wos)), pd.DataFrame())
    assert res.merged["PY"].dtype.kind == "i"


def test_pairs_over_the_limit_are_counted(merge):
    rows = [scopus_row(Authors=f"{name} A.", DOI="", EID=f"2-s2.0-{i}", **{"Author full names": "", "Volume": "", "Page start": ""})
            for i, name in enumerate(["Adams", "Baker", "Clark", "Davis", "Evans"])]
    stats = merge([wos_record(di="", vl="", bp="")], rows).stats
    assert stats["borderline_count"] == 3 and stats["borderline_left_out"] == 2


def test_review_tables_keep_text_and_count_cut_cells(tmp_path):
    out = tmp_path / "lost.xlsx"
    assert write_table(pd.DataFrame({"TI": ["=1+1", "x" * 40000]}), str(out)) == 1
    assert openpyxl.load_workbook(out).active["A2"].data_type == "s"
