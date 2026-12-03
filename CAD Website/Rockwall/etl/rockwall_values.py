"""Appeal vs. final values for a list of Rockwall CAD property IDs (RCAD prop_id), 2026.

    from rockwall_values import get_values, get_values_from_file
    df = get_values([47866, 88406])             # ints or zero-padded strings
    df = get_values_from_file("clients.csv")    # .txt / .csv / .xlsx -> clients_values.csv

Command line:
    python3 -I rockwall_values.py clients.csv [--id-col "Account Number"] [-o out.csv]
    python3 -I rockwall_values.py 47866 88406

Sources (same as rockwall_values_2026_build.py; paths / constants imported from it)
    Data/RCAD PRELIM 2026 APP ROLL 05_26_2026   PACS export after the May 15 filing deadline:
                                                APPRAISAL_ARB = the 2026 protest list, APPRAISAL_INFO = notice values
    Data/RCAD CERT 2026 APP ROLL 07_13_2026     PACS certified export: APPRAISAL_ARB = protests still open at cert
    Data/RCAD ADJ 2026 (RC6) APP ROLL 100726    PACS supp 6 export (Oct 9): current values and agents,
                                                APPRAISAL_ARB = protests still open
    Data/rockwall_protests_2023-2026.csv(.zip), else ~/Downloads/County_Protest_Data/Rockwall/   developers' protest file (build's DEV);
                                                used for notice / final values when it exists (it is optional)
Each export is read from the plain folder Data/<name>/ if it exists, else straight from Data/<name>.zip
(members found by record name, nested zips included). The fixed-width files are streamed once and only
the requested prop_ids are kept, so no cache is written.

Columns returned (one row per prop_id):
    prop_id
    appraised_value    appraised_val, current (ADJ Oct 9 export), summed over owner rows of the latest supplement
    market_value       notice market value: developers' file notice_market_value if available,
                       else market_value of the May 26 prelim export (after the filing deadline, before ARB results)
                       -> not protested: current market value (= final_value, reduction 0)
    final_value        developers' file final_market_value if available and the protest is settled,
                       else market_value of the ADJ Oct 9 export (current roll, after ARB)
    final_source       'appeal' (developers' file), 'ADJ 2026-10-09 export', 'ADJ 2026-10-09 export (appeal open)'
                       (still in the ADJ APPRAISAL_ARB list) or 'no protest'
    reduction          market_value - final_value
    reduction_pct      (final_value - market_value) / final_value    (as Denton / Travis)
    agent_id, agent_name          current appraisal (CA) agent, ADJ export
    arb_agent_id, arb_agent_name  current ARB agent, ADJ export
    appeal_id          blank: the PACS export has no protest / appeal ID (developers' file has none either)
    appeal_type        blank: no protest type in the PACS export
    appeal_status      2026 arb_status code(s) from APPRAISAL_ARB, May -> cert -> ADJ, joined ' -> ' when they change
                       (RCAD codes, e.g. EF = e-file, EF-OFF = e-file with an offer, O-AGT = open, agent; not documented)
    appeal_count       2026 rows for the prop_id in the May APPRAISAL_ARB list
    has_appeal         True if the prop_id has a 2026 row in any APPRAISAL_ARB list (or the developers' file)
    found              prop_id is in the ADJ Oct 9 export
"""

import io
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from rockwall_values_2026_build import DATA, DEV, LAYOUT, OURS  # noqa: E402,F401  (same sources as the build)

APPEAL_YEAR = 2026
NOTICE_EXPORT = ("RCAD PRELIM 2026 APP ROLL 05_26_2026", "2026-05-26")
CERT_EXPORT = ("RCAD CERT 2026 APP ROLL 07_13_2026", "2026-07-13")
FINAL_EXPORT = ("RCAD ADJ 2026 (RC6) APP ROLL 100726", "2026-10-09")

INFO_FIELDS = ["prop_id", "prop_val_yr", "sup_num", "appraised_val", "market_value",
               "ca_agent_id", "ca_agent_name", "arb_agent_id", "arb_agent_name"]
MONEY = ["appraised_val", "market_value"]


# ---------- reading export members from a folder or a (nested) zip ----------

def _find_in_zip(zf, suffix):
    """Yield open binary streams for members ending in suffix, looking inside nested zips too."""
    for name in zf.namelist():
        if name.upper().endswith(suffix.upper()):
            yield zf.open(name)
        elif name.lower().endswith(".zip"):
            inner = zf.open(name)
            if not inner.seekable():
                inner = io.BytesIO(inner.read())
            yield from _find_in_zip(zipfile.ZipFile(inner), suffix)


def _open_record(export, record):
    """Binary stream of <stamp>_2026_<record>.TXT in Data/<folder>/ or Data/<folder>.zip."""
    folder, stamp = export
    fname = f"{stamp}_{APPEAL_YEAR}_{record}.TXT"
    plain = DATA / folder / fname
    if plain.exists():
        return open(plain, "rb")
    zpath = DATA / f"{folder}.zip"
    if not zpath.exists():
        raise FileNotFoundError(f"Neither {plain} nor {zpath} exists")
    zf = zipfile.ZipFile(zpath)
    hits = list(_find_in_zip(zf, "/" + fname)) or list(_find_in_zip(zf, fname))
    if len(hits) != 1:
        raise FileNotFoundError(f"Expected one {fname} in {zpath.name}, found {len(hits)}")
    return hits[0]


def _keys(ids):
    """prop_ids -> the 12-char zero-padded bytes the fixed-width files start with."""
    return {f"{int(i):012d}".encode() for i in ids}


def _scan_info(export, ids):
    """Stream APPRAISAL_INFO and keep only the rows of the given prop_ids (all owners / supplements)."""
    lay = {n: (s - 1, e) for n, s, e in LAYOUT["APPRAISAL_INFO"]}
    keys = _keys(ids)
    rows = []
    with _open_record(export, "APPRAISAL_INFO") as f:
        for raw in f:
            if raw[:12] in keys:
                line = raw.rstrip(b"\r\n").decode("latin-1")
                rows.append({k: line[lay[k][0]:lay[k][1]].strip() for k in INFO_FIELDS})
    df = pd.DataFrame(rows, columns=INFO_FIELDS)
    df["prop_id"] = df["prop_id"].astype("int64")
    df["sup_num"] = pd.to_numeric(df["sup_num"], errors="coerce")
    for c in MONEY:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    for c in ("ca_agent_id", "arb_agent_id"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64").replace(0, pd.NA)
    # One row per owner; keep the latest supplement and add the owners' values up (as denton_values)
    df = df[df["sup_num"] == df.groupby("prop_id")["sup_num"].transform("max")]
    agents = (df.replace({"": pd.NA})
              .groupby("prop_id")[["ca_agent_id", "ca_agent_name", "arb_agent_id", "arb_agent_name"]].first())
    money = df.groupby("prop_id")[MONEY].sum(min_count=1)
    meta = df.groupby("prop_id").agg(sup_num=("sup_num", "first"), owner_rows=("sup_num", "size"))
    return pd.concat([meta, money, agents], axis=1)


def _scan_arb(export, ids):
    """APPRAISAL_ARB rows (2026 only) of the given prop_ids: prop_id -> list of arb_status codes."""
    lay = {n: (s - 1, e) for n, s, e in LAYOUT["APPRAISAL_ARB"]}
    keys = _keys(ids)
    out = {}
    with _open_record(export, "APPRAISAL_ARB") as f:
        for raw in f:
            if raw[:12] in keys:
                line = raw.rstrip(b"\r\n").decode("latin-1")
                if line[slice(*lay["prop_val_yr"])].strip().lstrip("0") != str(APPEAL_YEAR):
                    continue
                out.setdefault(int(line[:12]), []).append(line[slice(*lay["arb_status"])].strip())
    return out


def _dev_protests(ids):
    """Developers' protest file (optional): one 2026 protest per prop_id, picked as in the build script."""
    if not DEV.exists():
        return None
    d = pd.read_csv(DEV, dtype=str, keep_default_na=False)
    d = d[d.tax_year.eq(str(APPEAL_YEAR))].copy()
    d["prop_id"] = pd.to_numeric(d.account.str.strip(), errors="coerce").astype("Int64")
    d = d[d.prop_id.isin(list(ids))]
    d["ours"] = d.is_ours.str.lower().eq("true") | d.agent_id.isin(OURS)
    d["open"] = d.outcome_type.eq("Open / unresolved")
    d["bM"] = pd.to_numeric(d.notice_market_value, errors="coerce")
    d["fM"] = pd.to_numeric(d.final_market_value, errors="coerce")
    d["rk"] = d.outcome_type.map({"Informal settlement": 0, "ARB hearing": 0}).fillna(1)
    d["n"] = d.groupby("prop_id").prop_id.transform("size")
    ours = set(d.loc[d.ours, "prop_id"])
    d = d[~d.prop_id.isin(ours) | d.ours].sort_values(["prop_id", "open", "rk", "fM"]).drop_duplicates("prop_id")
    settled = ~d.outcome_type.isin(["Open / unresolved", "Dismissed / no-show", "Withdrawn"]) & (d.fM > 0)
    return pd.DataFrame({"notice": d.bM.values, "final": d.fM.where(settled.values).values,
                         "status": d.outcome_type.values, "n": d.n.values},
                        index=pd.Index(d.prop_id.astype("int64"), name="prop_id"))


# ---------- public ----------

def get_values(ids, out_csv=None):
    ids = pd.Index(pd.unique(pd.Series(list(ids)).astype(str).str.strip().astype("int64")), name="prop_id")
    final = _scan_info(FINAL_EXPORT, ids).reindex(ids)
    notice = _scan_info(NOTICE_EXPORT, ids).reindex(ids)
    arb_may = _scan_arb(NOTICE_EXPORT, ids)
    arb_cert = _scan_arb(CERT_EXPORT, ids)
    arb_adj = _scan_arb(FINAL_EXPORT, ids)
    dev = _dev_protests(ids)
    dev = dev.reindex(ids) if dev is not None else pd.DataFrame(index=ids, columns=["notice", "final", "status", "n"])

    def statuses(p):
        seq = arb_may.get(p, []) + arb_cert.get(p, []) + arb_adj.get(p, [])
        return " -> ".join(dict.fromkeys(seq)) or pd.NA

    has_appeal = pd.Series([p in arb_may or p in arb_cert or p in arb_adj for p in ids], index=ids) \
        | dev["status"].notna()
    still_open = pd.Series([p in arb_adj for p in ids], index=ids)

    res = pd.DataFrame(index=ids)
    res["appraised_value"] = final["appraised_val"].astype("Int64")
    notice_mv = pd.to_numeric(dev["notice"], errors="coerce").round().astype("Int64")
    res["market_value"] = notice_mv.fillna(notice["market_value"]).where(has_appeal)
    dev_final = pd.to_numeric(dev["final"], errors="coerce").round().astype("Int64")
    res["final_value"] = dev_final.fillna(final["market_value"])
    res["final_source"] = pd.Series(pd.NA, index=ids, dtype="string")
    res.loc[final["market_value"].notna(), "final_source"] = "ADJ 2026-10-09 export"
    res.loc[still_open & final["market_value"].notna(), "final_source"] = "ADJ 2026-10-09 export (appeal open)"
    res.loc[dev_final.notna(), "final_source"] = "appeal"
    no_protest = ~has_appeal & final["market_value"].notna()
    res.loc[no_protest, "market_value"] = final["market_value"][no_protest]
    res.loc[no_protest, "final_source"] = "no protest"
    res["market_value"] = res["market_value"].astype("Int64")
    res["final_value"] = res["final_value"].astype("Int64")
    res["reduction"] = res["market_value"] - res["final_value"]
    fv = res["final_value"].astype("Float64")
    res["reduction_pct"] = ((fv - res["market_value"]) / fv.where(fv != 0)).round(4)
    res["agent_id"] = final["ca_agent_id"]
    res["agent_name"] = final["ca_agent_name"].replace("", pd.NA)
    res["arb_agent_id"] = final["arb_agent_id"]
    res["arb_agent_name"] = final["arb_agent_name"].replace("", pd.NA)
    res["appeal_id"] = pd.NA            # not in the PACS export
    res["appeal_type"] = pd.NA          # not in the PACS export
    res["appeal_status"] = [statuses(p) for p in ids]
    res["appeal_count"] = pd.Series([len(arb_may.get(p, [])) or pd.NA for p in ids], index=ids, dtype="Int64")
    res["has_appeal"] = has_appeal
    res["found"] = final["sup_num"].notna()
    res = res.reset_index()
    if out_csv:
        res.to_csv(out_csv, index=False)
    return res


ID_COLUMN_NAMES = ["prop_id", "propid", "pid", "property_id", "propertyid", "account", "account_id",
                   "accountid", "account_number", "id"]


def _clean_id(v):
    """'47866', '000000047866', '47,866', 47866.0 -> 47866; anything else -> None."""
    s = str(v).strip().replace(",", "")
    if s.endswith(".0"):
        s = s[:-2]
    return int(s) if s.isdigit() else None


def read_client_ids(path, id_col=None):
    """Client list -> DataFrame with the original columns plus 'prop_id' (blank where the ID isn't valid)."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".txt", ""):
        df = pd.DataFrame({"client_id": path.read_text().replace(",", " ").split()})
        col = "client_id"
    else:
        if ext == ".csv":
            df = pd.read_csv(path, dtype=str, keep_default_na=False)
        elif ext in (".xlsx", ".xls"):
            df = pd.read_excel(path, dtype=str).fillna("")
        else:
            raise ValueError(f"Unsupported file type {ext!r}; use .txt, .csv or .xlsx")
        if id_col is None:
            norm = {c.strip().lower().replace(" ", "_"): c for c in df.columns}
            id_col = next((norm[n] for n in ID_COLUMN_NAMES if n in norm), df.columns[0])
        elif id_col not in df.columns:
            raise KeyError(f"Column {id_col!r} not in {path.name}; columns are {list(df.columns)}")
        col = id_col
    df = df.copy()
    df["prop_id"] = df[col].map(_clean_id).astype("Int64")
    bad = df.loc[df["prop_id"].isna(), col].tolist()
    print(f"{path.name}: {len(df)} rows, ID column {col!r}, {len(bad)} not a valid ID"
          + (f" (e.g. {bad[:5]})" if bad else ""))
    return df


def get_values_from_file(path, id_col=None, out_csv=None):
    """Read a client ID list, look up every ID, and return the client rows with the values appended
    (same row order, duplicates kept). Saves to out_csv, default '<input name>_values.csv' next to the input."""
    path = Path(path)
    clients = read_client_ids(path, id_col)
    values = get_values(clients["prop_id"].dropna())
    clients = clients.drop(columns=[c for c in values.columns if c in clients.columns and c != "prop_id"])
    res = clients.merge(values, on="prop_id", how="left")
    for c in ("has_appeal", "found"):
        res[c] = res[c].fillna(False).astype(bool)
    out_csv = Path(out_csv) if out_csv else path.with_name(f"{path.stem}_values.csv")
    res.to_csv(out_csv, index=False)
    print(f"{res['prop_id'].notna().sum()} valid IDs | {res['found'].sum()} found in the ADJ export | "
          f"{res['has_appeal'].sum()} with a {APPEAL_YEAR} protest | total reduction "
          f"{res['reduction'].sum():,}\nsaved {out_csv}")
    return res


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Appeal vs. final values for Rockwall property IDs.")
    p.add_argument("ids", nargs="+", help="a client file (.txt/.csv/.xlsx) or one or more IDs")
    p.add_argument("--id-col", help="ID column name in a .csv/.xlsx (default: auto-detect)")
    p.add_argument("-o", "--out", help="output CSV (default: <input>_values.csv next to the input file)")
    a = p.parse_args()
    if len(a.ids) == 1 and Path(a.ids[0]).is_file():
        get_values_from_file(a.ids[0], id_col=a.id_col, out_csv=a.out)
    else:
        print(get_values(a.ids, out_csv=a.out).to_string(index=False))
