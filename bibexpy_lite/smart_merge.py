"""Smart Merge — the run logic of BibexPy, without files and server.

normalize -> drop duplicates within a source -> candidate pairs -> one-to-one staged
match -> field merge -> sequential UID keys -> cited reference grammar.

The rules (normalizers, matching stages, field preferences, keys) are BibexPy's own
code, copied into `_bibexpy/` by tools/sync_from_bibexpy.py. This file only holds what
BibexPy does inside its merge job (apps/api/services/smart_merger.py,
_run_smart_merge) and follows it step by step.

The result is the dataset BibexPy would store and load again, with the UID column
moved to the front.
"""

from __future__ import annotations

import io
from collections import Counter
from dataclasses import dataclass

import pandas as pd

from ._bibexpy import pdcompat
from ._bibexpy.cr_normalize import count_refs, normalize_cr
from ._bibexpy.dataset import UID_COL, _coerce_for_parquet, _normalize_object_columns
from ._bibexpy.matching import (
    OTHER_AUTHOR_LIMIT, _assign_final_keys, _assign_source_ids, _cell_str, _issn_set,
    _to_str, dedup_within_source, generate_candidates, merge_pair_with_preferences,
    normalize_author_surname, normalize_doi, normalize_id_token, normalize_journal,
    normalize_title, normalize_year,
)


@dataclass
class SmartMergeResult:
    merged: pd.DataFrame          # final deduplicated dataset (UID = sequential key 1..N, first column)
    borderline: pd.DataFrame      # uncertain pairs kept separate (wos_uid/scp_uid = their UIDs in merged)
    conflicts: pd.DataFrame       # field-level conflicts resolved during merge
    lost_wos: pd.DataFrame        # WoS records with no match
    lost_scopus: pd.DataFrame     # Scopus records with no match
    stats: dict                   # summary counts
    match_stages: dict            # {stage_label: count} for definite matches


def _add_norm_columns(df: pd.DataFrame) -> None:
    # Built from a list with dtype=object, never with .apply(): pandas 3 would turn the
    # None of an empty identifier into NaN, which is truthy and merges unrelated records.
    def column(src: str, fn) -> pd.Series:
        raw = df[src] if src in df.columns else pd.Series([""] * len(df), index=df.index)
        return pd.Series([fn(v) for v in raw], index=df.index, dtype=object)

    df["_norm_doi"] = column("DI", normalize_doi)
    df["_norm_title"] = column("TI", normalize_title)
    df["_norm_year"] = column("PY", normalize_year)
    df["_norm_surname"] = column("AU", normalize_author_surname)
    # EI only widens what SN may equal: a row without a print ISSN vetoes nothing
    sn, ei = (df[c] if c in df.columns else [""] * len(df) for c in ("SN", "EI"))
    df["_norm_issn"] = pd.Series([_issn_set(a, b) if _issn_set(a) else None for a, b in zip(sn, ei)],
                                 index=df.index, dtype=object)
    df["_norm_pmid"] = column("PM", normalize_id_token)
    df["_norm_ut"] = column("UT", normalize_id_token)
    df["_norm_journal"] = column("SO", normalize_journal)
    for name in ("_norm_doi", "_norm_pmid", "_norm_ut"):
        if df[name].dtype != object:
            raise RuntimeError(f"merge_invariant_dtype: {name} dtype={df[name].dtype}")


def _borderline_row(pair_id: str, w: pd.Series, s: pd.Series, w_idx: int, s_idx: int, m: dict) -> dict:
    # Shown as compared: the article numbers when both sides have one
    both = all(_cell_str(r.get("AR", "")) for r in (w, s))
    w_page, s_page = (
        (not both and _cell_str(r.get("BP", ""))) or _cell_str(r.get("AR", ""))
        for r in (w, s))
    return {
        "pair_id": pair_id,
        # Temporary source ids; _assign_final_keys turns them into the final keys
        "wos_uid": _to_str(w.get(UID_COL, "")),
        "scp_uid": _to_str(s.get(UID_COL, "")),
        "wos_index": int(w_idx),
        "scp_index": int(s_idx),
        "jw_title": m["jw_title"],
        "year_diff": m["year_diff"],
        "surname_match": m["surname_match"],
        "doi_variant": bool(m.get("doi_variant", False)),
        "confidence": m["confidence"],
        "stage_label": m["stage_label"],
        "reason": m["reason"],
        "wos_doi": _to_str(w.get("DI", "")),
        "scp_doi": _to_str(s.get("DI", "")),
        "wos_ut": _to_str(w.get("UT", "")),
        "scp_ut": _to_str(s.get("UT", "")),
        "wos_title": _to_str(w.get("TI", ""))[:200],
        "scp_title": _to_str(s.get("TI", ""))[:200],
        "wos_year": w.get("_norm_year"),
        "scp_year": s.get("_norm_year"),
        "wos_surname": _to_str(w.get("_norm_surname", "")),
        "scp_surname": _to_str(s.get("_norm_surname", "")),
        "wos_journal": _to_str(w.get("SO", "")),
        "scp_journal": _to_str(s.get("SO", "")),
        "wos_volume": _cell_str(w.get("VL", "")),
        "scp_volume": _cell_str(s.get("VL", "")),
        "wos_issue": _cell_str(w.get("IS", "")),
        "scp_issue": _cell_str(s.get("IS", "")),
        "wos_page": w_page,
        "scp_page": s_page,
        "status": "pending",
    }


def _normalize_references(df: pd.DataFrame) -> tuple[int, int]:
    """Scopus cited references into WoS grammar, and NR where it is missing. IN PLACE."""
    if "CR" not in df.columns:
        return 0, 0
    before = pdcompat.text(df["CR"])
    after = before.map(normalize_cr)
    filled_cr = before.str.strip() != ""
    changed = filled_cr & (after != before)
    if changed.any():
        df["CR"] = df["CR"].astype(object)
        df.loc[changed, "CR"] = after[changed]
    if "NR" not in df.columns:
        df["NR"] = ""
    nr = df["NR"]
    blank = nr.isna() | nr.astype(str).str.strip().isin(("", "nan", "NaN", "None"))
    fill = (blank | changed) & filled_cr
    if fill.any():
        df["NR"] = df["NR"].astype(object)
        df.loc[fill, "NR"] = after[fill].map(count_refs)
    return int(changed.sum()), int(fill.sum())


def _as_stored(df: pd.DataFrame) -> pd.DataFrame:
    """The frame as BibexPy gets it back after storing it (merged.parquet)."""
    buf = io.BytesIO()
    try:
        df.to_parquet(buf, index=False)
    except (ValueError, TypeError, OverflowError):
        buf = io.BytesIO()
        _coerce_for_parquet(df).to_parquet(buf, index=False)
    buf.seek(0)
    return _normalize_object_columns(pd.read_parquet(buf))


def _uid_first(df: pd.DataFrame) -> pd.DataFrame:
    if UID_COL not in df.columns:
        return df
    return df[[UID_COL] + [c for c in df.columns if c != UID_COL]]


def _without_norm(df: pd.DataFrame) -> pd.DataFrame:
    return df.drop(columns=[c for c in df.columns if c.startswith("_norm_")], errors="ignore")


def smart_merge(wos_df: pd.DataFrame, scp_df: pd.DataFrame) -> SmartMergeResult:
    """Merge + deduplicate a WoS and a Scopus DataFrame.

    Inputs are bibliographic frames with standard 2-letter columns, as read_wos() and
    read_scopus() return them. Nothing is written to disk.
    """
    wos_df = wos_df.copy().reset_index(drop=True)
    scp_df = scp_df.copy().reset_index(drop=True)
    wos_df["DB"] = "ISI"
    scp_df["DB"] = "SCOPUS"

    _assign_source_ids(wos_df, scp_df)
    _add_norm_columns(wos_df)
    _add_norm_columns(scp_df)

    wos_raw_n, scp_raw_n = len(wos_df), len(scp_df)
    wos_df, intra_wos_removed = dedup_within_source(wos_df)
    scp_df, intra_scp_removed = dedup_within_source(scp_df)

    # One-to-one assignment, best candidate first
    matches: list[dict] = []
    borderline: list[dict] = []
    matched_wos: set[int] = set()
    matched_scp: set[int] = set()
    stage_counts: dict[str, int] = {}
    other_authors: Counter = Counter()
    left_out = 0
    pair_counter = 0
    for _conf, w_idx, s_idx, m in generate_candidates(wos_df, scp_df):
        if w_idx in matched_wos or s_idx in matched_scp:
            continue
        if m.get("other_author"):
            sides = (("w", w_idx), ("s", s_idx))
            if any(other_authors[side] >= OTHER_AUTHOR_LIMIT for side in sides):
                left_out += 1
                continue
            other_authors.update(sides)
        pair_counter += 1
        pair_id = f"p{pair_counter:06d}"
        if m["stage"] == "5_borderline":
            borderline.append(_borderline_row(
                pair_id, wos_df.loc[w_idx], scp_df.loc[s_idx], w_idx, s_idx, m))
        else:
            matched_wos.add(w_idx)
            matched_scp.add(s_idx)
            stage_counts[m["stage_label"]] = stage_counts.get(m["stage_label"], 0) + 1
            matches.append({
                "pair_id": pair_id,
                "wos_tmp": _to_str(wos_df.at[w_idx, UID_COL]),
                "scp_tmp": _to_str(scp_df.at[s_idx, UID_COL]),
                "wos_index": int(w_idx),
                "scp_index": int(s_idx),
                "stage": m["stage"],
                "stage_label": m["stage_label"],
            })

    all_columns = pdcompat.ordered_union(wos_df.columns, scp_df.columns)
    conflicts: list[dict] = []
    merged_rows: list[dict] = []
    for match in matches:
        merged_row, pair_conflicts = merge_pair_with_preferences(
            match["pair_id"],
            wos_df.loc[match["wos_index"]].to_dict(),
            scp_df.loc[match["scp_index"]].to_dict(),
            all_columns,
        )
        merged_rows.append(merged_row)
        conflicts.extend(pair_conflicts)

    wos_not_matched = _without_norm(wos_df.loc[~wos_df.index.isin(matched_wos)].copy())
    scp_not_matched = _without_norm(scp_df.loc[~scp_df.index.isin(matched_scp)].copy())
    parts = [_without_norm(pd.DataFrame(merged_rows)), wos_not_matched, scp_not_matched]
    if not wos_raw_n or not scp_raw_n:
        # One source only: an empty part would turn the whole-number columns into floats
        parts = [p for p in parts if len(p)] or parts
    final_df = pd.concat(parts, ignore_index=True)
    _assign_final_keys(final_df, matches, borderline, wos_not_matched, scp_not_matched)

    # A lost or doubled record stops the run instead of reaching a file
    expected = (wos_raw_n - intra_wos_removed) + (scp_raw_n - intra_scp_removed) - len(matches)
    if len(final_df) != expected:
        raise RuntimeError(f"merge_lineage_mismatch: expected {expected} records, got {len(final_df)}")

    cr_normalized, nr_filled = _normalize_references(final_df)
    final_df = _uid_first(_as_stored(final_df))

    total_input = wos_raw_n + scp_raw_n
    duplicates = len(matches) + intra_wos_removed + intra_scp_removed
    stats = {
        "wos_input": int(wos_raw_n),
        "scopus_input": int(scp_raw_n),
        "total_input": int(total_input),
        "merged_count": int(len(final_df)),
        "duplicates_removed": int(duplicates),
        "dedup_rate": round(duplicates / total_input, 4) if total_input else 0.0,
        "matched_pairs": int(len(matches)),
        "intra_wos_removed": int(intra_wos_removed),
        "intra_scopus_removed": int(intra_scp_removed),
        "borderline_count": int(len(borderline)),
        "borderline_left_out": left_out,
        "lost_wos_count": int(len(wos_not_matched)),
        "lost_scopus_count": int(len(scp_not_matched)),
        "conflict_count": int(len(conflicts)),
        "cr_normalized": cr_normalized,
        "nr_filled": nr_filled,
    }
    return SmartMergeResult(
        merged=final_df,
        borderline=pd.DataFrame(borderline),
        conflicts=pd.DataFrame(conflicts),
        lost_wos=_uid_first(wos_not_matched),
        lost_scopus=_uid_first(scp_not_matched),
        stats=stats,
        match_stages=stage_counts,
    )
