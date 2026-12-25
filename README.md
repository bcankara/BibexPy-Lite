<p align="center">
  <a href="https://colab.research.google.com/github/bcankara/BibexPy-Lite/blob/main/BibexPy_Lite.ipynb">
    <img src=".github/assets/bibexpy-lite-header.png" alt="BibexPy-Lite — Smart Merge for Web of Science + Scopus" width="760">
  </a>
</p>

<p align="center">
  <a href="https://colab.research.google.com/github/bcankara/BibexPy-Lite/blob/main/BibexPy_Lite.ipynb">
    <img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open In Colab" height="36">
  </a>
</p>

<p align="center">
  <a href="https://www.gnu.org/licenses/gpl-3.0"><img src="https://img.shields.io/badge/License-GPL--3.0-4f1964.svg" alt="License: GPL-3.0"></a>
  <a href="https://doi.org/10.1016/j.softx.2025.102098"><img src="https://img.shields.io/badge/DOI-10.1016%2Fj.softx.2025.102098-0f766e" alt="DOI (SoftwareX)"></a>
  <a href="https://github.com/bcankara/BibexPy"><img src="https://img.shields.io/badge/companion%20to-BibexPy-0c2847" alt="Companion to BibexPy"></a>
</p>

<p align="center">
  <strong>▶ Merge Web of Science + Scopus in Google Colab — nothing to install.</strong><br>
  <a href="https://colab.research.google.com/github/bcankara/BibexPy-Lite/blob/main/BibexPy_Lite.ipynb"><b>Open the notebook</b></a> → run step 1 (Setup) → run step 3 (Merge) → pick your project.
</p>

A **lightweight, terminal / Colab** tool that merges **Web of Science + Scopus**
exports into a single deduplicated dataset using BibexPy's **Smart Merge**
algorithm (DOI-determinative deduplication).

It is the "just merge" companion to the full [BibexPy](https://github.com/bcankara/BibexPy)
app: same merge algorithm, no web UI, no API/ML enrichment — ideal for a quick
run in Google Colab or a terminal, the way BibexPy v1 worked.

> **What it does:** read raw WoS `.txt` + Scopus `.csv` → merge & deduplicate →
> write a biblioshiny-ready `Merged.xlsx` and a VOSviewer / biblioshiny-ready
> `Merged_Vos.txt`.
> **What it does NOT do:** enrichment, APIs, filtering, harmonization, reporting.
> For those, use the full BibexPy app.

---

**Version 1.5.0** — the code is copied from BibexPy 2.4.4.

## What changed in 1.5.0

- The shared code is now copied from BibexPy by a script instead of by hand.
- Conversion: accented and non-Latin letters are kept; name suffixes (Jr, III) stay with
  the name; every column of every Scopus file is kept; `;` inside a DOI in a cited
  reference no longer splits it.
- Matching: without a shared DOI or PMID, a different volume or issue, another journal or a
  correction / reply notice now keeps a pair from being merged automatically.
- Outputs: the same writers as BibexPy's "wos" and "xlsx" exports. `C1` in `Merged_Vos.txt`
  lists the addresses of a record; no author is made up for an address.
- A file that holds no records is refused with its name, not skipped.
- WoS files ending in `.isi` are read too.
- The Scopus columns `Art. No.`, `ISSN`, `Page start`, `Page end` and `PubMed ID` of
  `Merged.xlsx` are now in the standard columns `AR`, `SN` (`EI` for an electronic ISSN),
  `BP`, `EP` and `PM`.
- `Merged_Vos.txt` now also carries pages, issue, PubMed id, open access, ORCID and
  ResearcherID. Most empty tags are gone; an empty `AU`, `DE` or `ID` line can remain.
- `pyarrow` is a new requirement.

Results differ from 1.4.0 on the same input.

## Smart Merge in short

Records are matched in stages: **DOI → PMID → title + year + first author →
journal + volume + pages → borderline**. **DOI is determinative**: two records whose
normalized DOIs differ are never the same publication. The one exception is a DOI that two
indexers wrote with different separators, such as `jogh.12-05057` vs `JOGH.12.05057`: the
DOI then does not count, and the pair must match on the other evidence. Candidate pairs are
compared across neighbouring years. Field values are combined with fixed per-field source
preferences (abstract and authors from Scopus, citations from Web of Science).

Uncertain pairs are **kept separate** and written to `Borderline_Uncertain.xlsx` for you to
review. When many records share one title under different first authors, at most three such
pairs are listed per record; the console says how many were left out.

**Cited references are normalized:** Scopus references are rewritten into Web of Science
grammar (`AUTHOR IN, YEAR, SOURCE, Vn, Pn`), so VOSviewer can match references across both
sources. Missing `NR` (reference counts) are filled in.

---

## ▶ Run in Google Colab (recommended — no install)

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/bcankara/BibexPy-Lite/blob/main/BibexPy_Lite.ipynb)

1. Click the badge → the notebook opens in Colab.
2. Run step 1 (Setup), then step 3 (Merge) and pick your project from the menu.
3. Try the bundled **Sample Project**. To use your own WoS `.txt` + Scopus `.csv` files,
   run step 2 (optional) before step 3. Step 4 downloads the results.

Results are saved under `Workspace/<project>/Analysis_<timestamp>/`.

## Use in a terminal

```bash
git clone https://github.com/bcankara/BibexPy-Lite.git
cd BibexPy-Lite
pip install -r requirements.txt
python merge.py
```

### Project layout

Put your raw exports under `Workspace/<Your Project>/Data/`:

```
Workspace/
  My Project/
    Data/
      savedrecs.txt      # Web of Science plain-text export(s) — one or more
      scopus.csv         # Scopus CSV export(s) — one or more
```

Run `python merge.py`, pick your project from the numbered menu, and the
results are written to `Workspace/My Project/Analysis_<timestamp>/`:

| File | Description |
|------|-------------|
| `Merged.xlsx` | Final deduplicated dataset (includes `SR` / `SR_FULL`, so biblioshiny can import it directly). Starts with a `UID` column: a sequential record key 1..N, assigned once per run (the same numbers as in BibexPy 2.4.4; BibexPy 2.4.3 and older number differently) |
| `Merged_Vos.txt` | WoS-tagged text for VOSviewer / biblioshiny (BibexPy's "wos" export) |
| `Borderline_Uncertain.xlsx` | Uncertain pairs kept separate (review); `wos_uid` / `scp_uid` are the `UID`s of both rows in `Merged.xlsx` |
| `Conflict_Log.xlsx` | Field conflicts resolved during merge |
| `Lost_WoS.xlsx` / `Lost_Scopus.xlsx` | Records with no match (`UID` = their key in `Merged.xlsx`) |
| `Statistics.xlsx` | Summary counts |

## Use as a library

```python
from bibexpy_lite import read_wos, read_scopus, smart_merge, write_excel, write_vosviewer

wos = read_wos("Workspace/My Project/Data/savedrecs.txt")
scp = read_scopus("Workspace/My Project/Data/scopus.csv")
res = smart_merge(wos, scp)

write_excel(res.merged, "merged.xlsx")          # adds SR for biblioshiny
write_vosviewer(res.merged, "merged_vos.txt")   # WoS-tagged text for VOSviewer
print(res.stats)            # counts: duplicates_removed, merged_count, ...
print(res.borderline)       # uncertain pairs
```

---

## Python and pandas support

BibexPy-Lite 1.5.0 runs on both pandas 2.2+ and pandas 3 and gives identical results on either. pandas 2 is no longer developed
(the last release, 2.3.3, came out in September 2025) and has no installers for Python 3.15
and later. This is a transition period: 1.5.x keeps supporting pandas 2 for now, but a later
Lite release, together with BibexPy 2.5, will require pandas 3 and therefore Python 3.11 or
newer. If you are on Python 3.10, you can keep using 1.5.x.

## Relationship to the main BibexPy

`bibexpy_lite/_bibexpy/` holds code copied from
[BibexPy](https://github.com/bcankara/BibexPy): the two parsers, the matching rules, the
CR normalization and the two export writers. Do not edit it here. After a change in BibexPy:

```bash
python tools/sync_from_bibexpy.py <path to the BibexPy repository>          # copy
python tools/sync_from_bibexpy.py <path to the BibexPy repository> --check  # compare only
python -m pytest                                                            # needs pytest
```

Whole files are copied with only their import lines changed; from BibexPy's server modules
the script takes the functions it needs by name, source text unchanged, and stops if a name
is gone, a needed one is missing or an imported module is not copied. The order of the merge
steps (`bibexpy_lite/smart_merge.py`), the reading (`parsers.py`) and the writing
(`export.py`) follow BibexPy by hand; the script reports "Flow changed" when the BibexPy
function behind one of them has changed.

Compared with BibexPy on five real dataset pairs and the sample project, on pandas 2.2 and
3: the same records, pairs, review pairs and cell values, a byte-identical "wos" text file
and a cell-by-cell equal xlsx. The one intended difference: Lite puts `UID` in the first
column. With only one source (WoS or Scopus) the two differ: Lite still removes duplicates
within that source, BibexPy takes it as it is.

## Citation

BibexPy-Lite uses the BibexPy Smart Merge algorithm. If you use it in your research, please cite:

> Kara, B. C., Şahin, A., & Dirsehan, T. (2025). BibexPy: Harmonizing the bibliometric
> symphony of Scopus and Web of Science. *SoftwareX*, 30, 102098.
> https://doi.org/10.1016/j.softx.2025.102098

```bibtex
@article{bibexpy2025,
  title   = {BibexPy: Harmonizing the bibliometric symphony of {Scopus} and {Web of Science}},
  author  = {Kara, Burak Can and {\c{S}}ahin, Alperen and Dirsehan, Ta{\c{s}}k{\i}n},
  journal = {SoftwareX},
  volume  = {30},
  pages   = {102098},
  year    = {2025},
  doi     = {10.1016/j.softx.2025.102098}
}
```

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
