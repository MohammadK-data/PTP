"""Appeal vs. final values for a list of Dallas (DCAD) account numbers -- same interface as tarrant_values.py /
travis_values.py.

DCAD account numbers are 17-character strings and many contain letters (e.g. 480036200M0240000): they are kept as
strings, only whitespace is removed and letters upper-cased. Never zero-strip or int-convert them.

Sources (CAD Website/Dallas/Data; each read straight from its zip when the plain file isn't there -- see
dallas_values_2026_build.open_source):
    dcad_download_20261114/ARB_CURRENT/ARB_CURRENT.csv   DCAD protest file of Nov 9 2026 (wins per account)
    dcad_download_20261114/ARB_ARCHIVE/ARB_ARCHIVE.CSV   DCAD protest file closed by Jul 20 2026
    DCAD2026_CURRENT/ACCOUNT_APPRL_YEAR.CSV              2026 roll of Oct 30 2026 (latest roll value, agent of record)
    DCAD2026_CERTIFIED_07232026/ACCOUNT_APPRL_YEAR.CSV   fallback for accounts the current roll leaves out
    MAIL{1,2,3}_APPRAISAL_NOTICE_DATA_2026               2026 appraisal notices (Mar 30 / May 20 / Jun 1 mailings;
                                                         MAIL1 is tab-delimited with no header, MAIL2/3 are xlsx)
    DCAD2027_CURRENT/ACCOUNT_APPRL_YEAR.CSV              only to say an account exists (found) when it is in no
                                                         2026 file -- its values are not 2026 facts and are not used
    Market Analysis/work/dallas/tax_rep_names.csv        tax rep ID -> name
Protest selection and outcome rules are dallas_values_2026_build's (read_arb, protest_rows, pick_protests,
classify), imported, not copied.

    from dallas_values import get_values, get_values_from_file
    df = get_values(["00000749185000000", "480036200M0240000"])
    df = get_values_from_file("clients.csv")      # .txt / .csv / .xlsx -> clients_values.csv

Command line:
    .venv/bin/python "CAD Website/Dallas/etl/dallas_values.py" clients.csv [--id-col "Account Number"] [-o out.csv]
    .venv/bin/python "CAD Website/Dallas/etl/dallas_values.py" 00000749185000000 480036200M0240000

Columns returned (one row per prop_id = the normalized 17-character account number):
    prop_id
    appraised_value    2026 notice appraised value (after the homestead / circuit-breaker cap) = market_value
                       limited by the cap ceiling: the notice's APPRAISED_VAL where it is below the notice TOT_VAL
                       (latest mailing for the account), else the roll's HMSTD_CAP_VAL where below roll TOT_VAL
    appraised_source   'notice cap', 'roll cap' or 'market (no cap)'
    market_value       protest NOTIFIED_VAL = 2026 notice market value
                       -> 0/missing on the protest: notice-file TOT_VAL, else the roll value
                       -> not protested: market_value = final_value = latest roll value (reduction 0);
                          not in either 2026 roll: market_value = notice-file TOT_VAL, final_value blank
    final_value        closed protest: build rules -- ARB: PANEL_VAL (else NEW_VAL, else notice); Informal / Withdrawn:
                       NEW_VAL (else notice); Dismissed / no-show: notice
                       -> Dismissed / Withdrawn and the roll is more than $3 below that: the roll value (DCAD lowered
                          the value anyway; confirmed on dcad.org)
                       -> protest still open: latest roll value (roll_value)
    final_appraised_value  current roll HMSTD_CAP_VAL (capped appraised value on the Oct 30 / Jul 23 roll)
    final_source       'appeal', 'roll (lowered after dismissal / withdrawal)', 'roll (case open)' or 'no protest'
    reduction          market_value - final_value
    reduction_pct      (final_value - market_value) / final_value   (same convention as the other counties)
    agent_id, agent_name   AUTH_TAX_REP_ID on the account's 2026 protest rows (ours first, ' | ' if several):
                       who filed / is authorized on the protest; names from tax_rep_names.csv
                       -> no rep ID on the protest rows: the roll's agent of record (agent_source says which)
    agent_source       'protest' or 'agent of record'
    is_ours            a protest row has rep 306, or the roll's TAXPAYER_REP is 306
    appeal_id          BLANK -- the DCAD protest file has no case / protest number
    appeal_type        Owner / Agent (OWNER_PROTEST_IND Y = owner filed) on the deciding row
    appeal_status      DCAD codes of the deciding row as RESOLVED_CDX/CONSENT_CDX/PROTEST_WD_CDX (blank = ' '),
                       e.g. 'F/ / ' = ARB order, ' /P/ ' = consented informal, 'X/ /W' = withdrawn
    appeal_count       2026 protest rows on the account (DCAD has one row per protest filing, not per case)
    path               ARB, Informal, Withdrawn, Dismissed, Open (dallas_values_2026_build.classify)
    property_type      RES / COM / BPP (protest ACCT_TYPE, else roll DIVISION_CD)
    roll_value         latest 2026 roll TOT_VAL: Oct 30 current roll, else Jul 23 certified roll
    roll_source        'current Oct 30' or 'certified Jul 23'
    post_final_change  closed protest whose final_value differs from roll_value by more than $3 (final_value kept)
    agent_of_record_id/name   roll TAXPAYER_REP ('UNASSIGNED' -> blank)
    check_values       protested and market_value missing/<=0, or final more than 25% above notice -> look by hand
    has_appeal, found  False if no counted 2026 protest / account in none of the 2026 files, the 2027 roll or the
                       protest file

25.25 motions are not protests (build rules). Exemption-only protests (PROTEST_RCVD_CDX X) are not either, unless the
row still changed the value (closed, final differs from the notice), e.g. 003414000E05A0900. An account whose only
2026 rows are those that don't count is treated as not protested.
"""

import io
import re
import sys
import time
import zipfile
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))           # so the build script imports when used from another folder
import dallas_values_2026_build as build  # noqa: E402
from dallas_values_2026_build import DATA, OUR, REPS, YEAR, num, open_source  # noqa: E402

APPEAL_YEAR = int(YEAR)
ROLL_COLS = ["ACCOUNT_NUM", "TOT_VAL", "HMSTD_CAP_VAL", "TAXPAYER_REP", "DIVISION_CD"]
ROLLS = [("DCAD2026_CURRENT/ACCOUNT_APPRL_YEAR.CSV", "current Oct 30"),
         ("DCAD2026_CERTIFIED_07232026/ACCOUNT_APPRL_YEAR.CSV", "certified Jul 23")]
NEXT_ROLL = "DCAD2027_CURRENT/ACCOUNT_APPRL_YEAR.CSV"
NOTICES = [f"MAIL{i}_APPRAISAL_NOTICE_DATA_{YEAR}" for i in (1, 2, 3)]
NOTICE_COLS = ["ACCOUNT_NUM", "MAILING_NUMBER", "TOT_VAL", "APPRAISED_VAL"]
# MAIL1 2026 has no header row; positions (0-based) of the 94-column layout shared by the other notice files
NOTICE_POS = {"ACCOUNT_NUM": 1, "MAILING_NUMBER": 2, "TOT_VAL": 3, "APPRAISED_VAL": 85}
ACCOUNT_RE = re.compile(r"^[0-9A-Z]{17}$")


def norm_id(v):
    """Account number as DCAD writes it: all whitespace removed, upper case. Not zero-padded or stripped."""
    return re.sub(r"\s+", "", str(v)).upper()


def _log(msg, t0=[time.time()]):
    print(f"[{time.time() - t0[0]:6.1f}s] {msg}", flush=True)


# ---------- readers (filter to the requested accounts while streaming) ----------

def _read_filtered(src, ids, usecols, **kw):
    parts = []
    for ch in pd.read_csv(src, dtype=str, keep_default_na=False, usecols=usecols, chunksize=500_000, **kw):
        ch["ACCOUNT_NUM"] = ch["ACCOUNT_NUM"].str.strip().str.upper()
        parts.append(ch[ch["ACCOUNT_NUM"].isin(ids)])
    return pd.concat(parts, ignore_index=True)


def _roll(ids):
    """account -> latest 2026 roll row (current, else certified)."""
    out = []
    for rel, label in ROLLS:
        r = _read_filtered(open_source(rel), ids, ROLL_COLS).apply(lambda s: s.str.strip())
        r = r.drop_duplicates("ACCOUNT_NUM")
        r["roll_source"] = label
        out.append(r[~r.ACCOUNT_NUM.isin(set().union(*[set(o.ACCOUNT_NUM) for o in out]))])
        _log(f"{rel}: {len(r):,} of the accounts")
    r = pd.concat(out, ignore_index=True).set_index("ACCOUNT_NUM")
    for c in ("TOT_VAL", "HMSTD_CAP_VAL"):
        r[c] = num(r[c])
    return r


def _notice_member(name):
    for ext in (".csv", ".xlsx", ".csv.xlsx"):
        try:
            return open_source(f"{name}/{name}{ext}"), ext
        except FileNotFoundError:
            pass
    return None, None


def _notices(ids):
    """account -> TOT_VAL / APPRAISED_VAL of the latest 2026 notice mailing (MAIL3 > MAIL2 > MAIL1)."""
    out = []
    for name in NOTICES:
        f, ext = _notice_member(name)
        if f is None:
            _log(f"{name}: not found, skipped")
            continue
        if ext.endswith(".xlsx"):
            data = f.read() if hasattr(f, "read") else Path(f).read_bytes()
            x = pd.read_excel(io.BytesIO(data), engine="calamine", dtype=str, usecols=NOTICE_COLS).fillna("")
            x["ACCOUNT_NUM"] = x["ACCOUNT_NUM"].str.strip().str.upper()
            x = x[x.ACCOUNT_NUM.isin(ids)]
        else:
            # MAIL1 2026: tab-delimited, no header (2024/2025 have one: detect it)
            raw = f if hasattr(f, "read") else open(f, "rb")
            head = raw.peek(4096)[:4096].decode("utf-8-sig", "replace") if hasattr(raw, "peek") else ""
            sep = "\t" if "\t" in head.split("\n")[0] else ","
            if head.lstrip("﻿").startswith("APPRAISAL_YR"):
                x = _read_filtered(raw, ids, NOTICE_COLS, sep=sep, encoding="utf-8-sig")
            else:
                pos = sorted(NOTICE_POS.items(), key=lambda kv: kv[1])
                parts = []
                for ch in pd.read_csv(raw, sep=sep, header=None, dtype=str, keep_default_na=False,
                                      usecols=[p for _, p in pos], chunksize=500_000, encoding="utf-8-sig"):
                    ch.columns = [k for k, _ in pos]
                    ch["ACCOUNT_NUM"] = ch["ACCOUNT_NUM"].str.strip().str.upper()
                    parts.append(ch[ch.ACCOUNT_NUM.isin(ids)])
                x = pd.concat(parts, ignore_index=True)
        x = x[NOTICE_COLS].copy()
        x["mailing"] = int(name[4])
        out.append(x)
        _log(f"{name}{ext}: {len(x):,} of the accounts")
    if not out:
        return pd.DataFrame(columns=["TOT_VAL", "APPRAISED_VAL", "mailing"], index=pd.Index([], name="ACCOUNT_NUM"))
    n = pd.concat(out, ignore_index=True)
    for c in ("TOT_VAL", "APPRAISED_VAL"):
        n[c] = num(n[c].str.strip())
    n = n.sort_values(["ACCOUNT_NUM", "mailing"]).drop_duplicates("ACCOUNT_NUM", keep="last")
    return n.set_index("ACCOUNT_NUM")[["TOT_VAL", "APPRAISED_VAL", "mailing"]]


def _in_next_roll(ids):
    if not ids:
        return set()
    return set(_read_filtered(open_source(NEXT_ROLL), ids, ["ACCOUNT_NUM"]).ACCOUNT_NUM)


def _protests(ids):
    """(one deciding row per protested account, all counted rows, accounts whose 2026 rows were all dropped)."""
    arch = build.read_arb(open_source("dcad_download_20261114/ARB_ARCHIVE/ARB_ARCHIVE.CSV"), "archive Jul 20")
    cur = build.read_arb(open_source("dcad_download_20261114/ARB_CURRENT/ARB_CURRENT.csv"), "current Nov 9")
    for d in (arch, cur):
        d["ACCOUNT_NUM"] = d["ACCOUNT_NUM"].str.upper()
    arch, cur = arch[arch.ACCOUNT_NUM.isin(ids)], cur[cur.ACCOUNT_NUM.isin(ids)]
    any_row = set(arch.ACCOUNT_NUM) | set(cur.ACCOUNT_NUM)
    a = build.protest_rows(cur, arch, keep_changed_exempt=True)
    p = build.pick_protests(a).set_index("ACCOUNT_NUM")
    return p, a, any_row - set(p.index)


def _rep_names():
    if not REPS.exists():
        return {}
    r = pd.read_csv(REPS, dtype=str, keep_default_na=False)
    return dict(zip(r.rep_id.str.strip(), r.name.str.strip()))


# ---------- public ----------

COLS = ["prop_id", "appraised_value", "appraised_source", "market_value", "final_value", "final_appraised_value",
        "final_source", "reduction", "reduction_pct", "agent_id", "agent_name", "agent_source", "is_ours", "appeal_id",
        "appeal_type", "appeal_status", "appeal_count", "path", "property_type", "roll_value", "roll_source",
        "post_final_change", "agent_of_record_id", "agent_of_record_name", "check_values", "has_appeal", "found"]


def get_values(ids, out_csv=None):
    ids = pd.Index(pd.unique(pd.Series([norm_id(i) for i in ids], dtype=str)), name="prop_id")
    ids = ids[ids != ""]
    idset = set(ids)
    _log(f"{len(ids):,} accounts")
    p, rows, dropped_only = _protests(idset)
    _log(f"protests: {len(p):,} accounts ({len(dropped_only)} with only exemption / 25.25 rows, not counted)")
    roll = _roll(idset).reindex(ids)
    notice = _notices(idset).reindex(ids)
    p = p.reindex(ids)
    names = _rep_names()

    res = pd.DataFrame(index=ids)
    has = p["path"].notna()
    rv = roll["TOT_VAL"]
    res["roll_value"] = rv.astype("Int64")
    res["roll_source"] = roll["roll_source"]
    res["final_appraised_value"] = roll["HMSTD_CAP_VAL"].astype("Int64")

    pn = p["notice"].where(p["notice"] > 0)
    nv = notice["TOT_VAL"].where(notice["TOT_VAL"] > 0)
    mv = pn.where(pn.notna(), nv.where(nv.notna(), rv)).where(has, rv.where(rv.notna(), nv))
    closed = has & p["path"].ne("Open")
    fv = p["final"].where(closed & (p["final"] > 0), rv)
    # Dismissed / Withdrawn keep the notice (or NEW_VAL) as final by the build rules, but DCAD often lowered the
    # value anyway and the roll carries it (checked on dcad.org: 26117600030140000 notice 505,000 -> certified
    # 484,250 after a dismissal) -> use the roll value when it is more than $3 below that final
    no_result = closed & p["path"].isin(["Dismissed", "Withdrawn"]) & rv.notna() & (rv < fv - 3).fillna(False)
    fv = fv.where(~no_result, rv)
    res["market_value"] = mv.astype("Int64")
    res["final_value"] = fv.astype("Int64")
    res["final_source"] = pd.Series(pd.NA, index=ids, dtype="string")
    res.loc[closed & p["final"].gt(0), "final_source"] = "appeal"
    res.loc[no_result, "final_source"] = "roll (lowered after dismissal / withdrawal)"
    res.loc[has & ~closed & rv.notna(), "final_source"] = "roll (case open)"
    res.loc[~has & rv.notna(), "final_source"] = "no protest"

    # notice appraised = notice market limited by the cap ceiling (notice file first, else current roll)
    n_cap = notice["APPRAISED_VAL"].where(notice["APPRAISED_VAL"] < notice["TOT_VAL"])
    r_cap = roll["HMSTD_CAP_VAL"].where(roll["HMSTD_CAP_VAL"] < roll["TOT_VAL"])
    in_n = notice["TOT_VAL"].notna()
    ceiling = n_cap.where(in_n, r_cap)
    res["appraised_value"] = mv.where(ceiling.isna() | (mv <= ceiling).fillna(True), ceiling).astype("Int64")
    res["appraised_source"] = pd.Series(pd.NA, index=ids, dtype="string")
    res.loc[mv.notna(), "appraised_source"] = "market (no cap)"
    res.loc[mv.notna() & in_n & n_cap.notna(), "appraised_source"] = "notice cap"
    res.loc[mv.notna() & ~in_n & r_cap.notna(), "appraised_source"] = "roll cap"

    # closed protest whose final (build rules) differs from the latest roll by more than $3, e.g. a Dismissed row
    # where DCAD still set NEW_VAL below the notice and the roll carries NEW_VAL; final_value is kept as is
    res["post_final_change"] = (res["final_source"].eq("appeal") & ((fv - rv).abs() > 3).fillna(False)).astype(bool)
    res["reduction"] = (res["market_value"] - res["final_value"]).astype("Int64")
    f = res["final_value"].astype("Float64")
    res["reduction_pct"] = ((f - res["market_value"]) / f.where(f != 0)).round(4)

    # agents on the protest rows (ours first) and the roll's agent of record
    rep_rows = rows[rows.AUTH_TAX_REP_ID.ne("")]
    agent_ids = rep_rows.groupby("ACCOUNT_NUM").AUTH_TAX_REP_ID.agg(
        lambda s: sorted(set(s), key=lambda x: (x != OUR, x))).reindex(ids)
    res["agent_id"] = agent_ids.map(lambda l: " | ".join(l) if isinstance(l, list) and l else pd.NA)
    res["agent_name"] = agent_ids.map(
        lambda l: (" | ".join(names[x] for x in l if names.get(x)) or pd.NA) if isinstance(l, list) else pd.NA)
    rep = roll["TAXPAYER_REP"].fillna("")
    rep = rep.where(~rep.str.upper().str.startswith("UNASSIGNED"), "")
    res["agent_of_record_id"] = rep.str.extract(r"^(\S+)")[0].replace("", pd.NA)
    res["agent_of_record_name"] = rep.str.extract(r"^\S+\s+(.*)$")[0].str.strip().replace("", pd.NA)
    res["is_ours"] = (p["our_row"].fillna(False).astype(bool) | res["agent_of_record_id"].eq(OUR).fillna(False))
    # many agent-filed protest rows carry no AUTH_TAX_REP_ID -> fall back to the roll's agent of record
    no_rep = res["agent_id"].isna() & res["agent_of_record_id"].notna()
    res.loc[no_rep, "agent_id"] = res.loc[no_rep, "agent_of_record_id"]
    res.loc[no_rep, "agent_name"] = res.loc[no_rep, "agent_of_record_name"]
    res["agent_source"] = pd.Series(pd.NA, index=ids, dtype="string")
    res.loc[res["agent_id"].notna(), "agent_source"] = "protest"
    res.loc[no_rep, "agent_source"] = "agent of record"

    res["appeal_id"] = pd.NA
    res["appeal_type"] = p["OWNER_PROTEST_IND"].map({"Y": "Owner", "N": "Agent"}).where(has)
    blank = lambda s: s.fillna("").replace("", " ")
    res["appeal_status"] = (blank(p["RESOLVED_CDX"]) + "/" + blank(p["CONSENT_CDX"]) + "/"
                            + blank(p["PROTEST_WD_CDX"])).where(has)
    res["appeal_count"] = num(p["n_rows"]).where(has).astype("Int64")      # all counted rows, any rep
    res["path"] = p["path"]
    res["property_type"] = p["ACCT_TYPE"].replace("", pd.NA).where(has).fillna(roll["DIVISION_CD"].replace("", pd.NA))
    m = res["market_value"].astype("Float64")
    res["check_values"] = has & (m.isna() | (m <= 0).fillna(False) | (f > m * 1.25).fillna(False))
    res["has_appeal"] = has

    known = set(p.index[has]) | set(roll.index[roll["TOT_VAL"].notna() | roll["roll_source"].notna()]) \
        | set(notice.index[notice["TOT_VAL"].notna()]) | dropped_only
    missing = [i for i in ids if i not in known]
    nxt = _in_next_roll(set(missing))
    _log(f"{NEXT_ROLL}: {len(nxt)} of {len(missing)} accounts missing from the 2026 files")
    res["found"] = res.index.isin(known | nxt)
    res = res.reset_index()[COLS]
    if out_csv:
        res.to_csv(out_csv, index=False)
    return res


ID_COLUMN_NAMES = ["prop_id", "account_#", "account_num", "account", "account_id", "accountid", "account_number",
                   "propid", "pid", "property_id", "propertyid", "id"]


def read_client_ids(path, id_col=None):
    """Client list -> DataFrame with the original columns plus 'prop_id' (blank where the ID isn't a 17-character
    DCAD account number after removing whitespace)."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".txt", ""):
        df = pd.DataFrame({"client_id": path.read_text().replace(",", " ").split()})
        col = "client_id"
    else:
        if ext == ".csv":
            df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        elif ext in (".xlsx", ".xls"):
            df = pd.read_excel(path, dtype=str, engine="calamine").fillna("")
        else:
            raise ValueError(f"Unsupported file type {ext!r}; use .txt, .csv or .xlsx")
        if id_col is None:
            normc = {c.strip().lower().replace(" ", "_"): c for c in df.columns}
            id_col = next((normc[n] for n in ID_COLUMN_NAMES if n in normc), df.columns[0])
        elif id_col not in df.columns:
            raise KeyError(f"Column {id_col!r} not in {path.name}; columns are {list(df.columns)}")
        col = id_col
    df = df.copy()
    ids = df[col].map(norm_id)
    df["prop_id"] = ids.where(ids.str.match(ACCOUNT_RE), pd.NA)
    bad = df.loc[df["prop_id"].isna(), col].tolist()
    print(f"{path.name}: {len(df)} rows, ID column {col!r}, {len(bad)} not a valid ID"
          + (f" (e.g. {bad[:5]})" if bad else ""))
    return df


def get_values_from_file(path, id_col=None, out_csv=None):
    """Client rows (same order, duplicates kept) with the values appended; saved to out_csv,
    default '<input name>_values.csv' next to the input."""
    path = Path(path)
    clients = read_client_ids(path, id_col)
    values = get_values(clients["prop_id"].dropna())
    clients = clients.drop(columns=[c for c in values.columns if c in clients.columns and c != "prop_id"])
    res = clients.merge(values, on="prop_id", how="left")
    res["valid_id"] = res["prop_id"].notna()
    for c in ("has_appeal", "found", "is_ours", "check_values", "post_final_change"):
        res[c] = res[c].fillna(False).astype(bool)

    out_csv = Path(out_csv) if out_csv else path.with_name(f"{path.stem}_values.csv")
    res.to_csv(out_csv, index=False)
    print(f"{res['valid_id'].sum()} valid IDs | {res['found'].sum()} found | {res['has_appeal'].sum()} with a "
          f"{APPEAL_YEAR} protest ({res['is_ours'].sum()} ours) | {res['check_values'].sum()} to check | total "
          f"reduction {res['reduction'].sum():,}\nsaved {out_csv}")
    return res


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Appeal vs. final values for Dallas (DCAD) account numbers.")
    ap.add_argument("ids", nargs="+", help="a client file (.txt/.csv/.xlsx) or one or more account numbers")
    ap.add_argument("--id-col", help="ID column name in a .csv/.xlsx (default: auto-detect)")
    ap.add_argument("-o", "--out", help="output CSV (default: <input>_values.csv next to the input file)")
    a = ap.parse_args()
    if len(a.ids) == 1 and Path(a.ids[0]).is_file():
        get_values_from_file(a.ids[0], id_col=a.id_col, out_csv=a.out)
    else:
        pd.set_option("display.width", 250)
        pd.set_option("display.max_columns", 30)
        print(get_values(a.ids, out_csv=a.out).to_string(index=False))
