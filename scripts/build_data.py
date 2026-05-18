"""
Build data/childcare-toronto.geojson — the artifact the web map consumes.

INPUTS (under data/raw/)
  Neighbourhoods - 4326.geojson                  Open Data Toronto, 158-model polygons (WGS84)
  neighbourhood-profiles-2021-158-model.xlsx     Open Data Toronto, Census 2021 profile per nb
  Child care centres - 4326.csv                  Open Data Toronto, May 2026 daycare CSV with
                                                 geometry, TOTSPACE, cwelcc_flag

OUTPUT (per neighbourhood feature)
  lfp                         participation rate, % (Census 2021, 15+, both sexes)
  employment_rate             employment rate, % (Census 2021)
  unemployment_rate           unemployment rate, % (Census 2021)
  median_household_income     median total household income 2020, $
  daycare_count_5km           active licensed centres within 5 km of nb centroid
  daycare_seats_5km           total licensed seats within 5 km
  cwelcc_seats_5km            seats covered by the $10/day (CWELCC) program
  cwelcc_share                cwelcc_seats / daycare_seats
  lfp_class, daycare_class    tercile (1=low / 2=med / 3=high)
  bv_class                    3×3 bivariate code (a1..c3)
  action, priority            HR / benefits-design recommendation
"""

import json
import math
import os
import re
from collections import Counter

import pandas as pd

# ── Paths ─────────────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW  = os.path.join(ROOT, "data", "raw")
OUT  = os.path.join(ROOT, "data", "childcare-toronto.geojson")

NB_FILE   = os.path.join(RAW, "Neighbourhoods - 4326.geojson")
PROF_XLSX = os.path.join(RAW, "neighbourhood-profiles-2021-158-model.xlsx")
DC_CSV    = os.path.join(RAW, "Child care centres - 4326.csv")

RADIUS_KM = 5.0   # buffer used to count daycare around a neighbourhood centroid


# ── Helpers ───────────────────────────────────────────────────────────
def km(lat1, lon1, lat2, lon2):
    """Equirectangular distance; accurate enough at city scale."""
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371.0 * math.hypot(dlat, dlon)


def norm(s):
    """Soft normalisation — collapse internal whitespace."""
    if s is None:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def match_key(s):
    """Aggressive normalisation for cross-file name matching.

    Toronto Open Data publishes neighbourhood names with inconsistent
    punctuation between the shapefile and the Profile XLSX, e.g.:
        shapefile: "Cabbagetown-South St.James Town"
        profile:   "Cabbagetown-South St. James Town"
        shapefile: "O'Connor-Parkview"
        profile:   "O`Connor Parkview"
        shapefile: "Danforth East York"
        profile:   "Danforth-East York"
    This collapses all the variants to the same lookup key.
    """
    s = norm(s).lower()
    # unify the three apostrophe glyphs, then drop them
    s = s.replace("`", "'").replace("’", "'").replace("‘", "'").replace("'", "")
    # turn periods, hyphens into spaces (so St.Clair == St. Clair == St-Clair)
    s = s.replace(".", " ").replace("-", " ")
    return re.sub(r"\s+", " ", s).strip()


def centroid_of_geometry(geom):
    """Mean of all coordinates — good enough for a 5 km buffer count."""
    pts = []
    def visit(arr):
        if isinstance(arr[0][0], (int, float)):
            pts.extend(arr)
        else:
            for sub in arr:
                visit(sub)
    visit(geom["coordinates"])
    lat = sum(p[1] for p in pts) / len(pts)
    lon = sum(p[0] for p in pts) / len(pts)
    return lat, lon


def tercile_thresholds(vals):
    s = sorted(vals)
    n = len(s)
    return s[n // 3], s[2 * n // 3]


def tercile(t1, t2, x):
    if x < t1: return 1
    if x < t2: return 2
    return 3


def hr_action(l_cls, d_cls, cwelcc_share):
    """Map (LFP tercile, Daycare tercile, CWELCC share) → (action text, priority)."""
    if l_cls == 3 and d_cls == 1:
        return ("Onsite daycare or direct childcare stipend — public supply does not match workforce demand.",
                "mismatch")
    if l_cls == 3 and d_cls == 2:
        return ("Negotiated childcare partnership or top-up to subsidised seats.",
                "mismatch")
    if l_cls == 2 and d_cls == 1:
        return ("Childcare gap likely; signal for retention work and flexible scheduling.",
                "mismatch")
    if l_cls == 3 and d_cls == 3:
        if cwelcc_share < 0.55:
            return ("Daycare supply is high but $10/day enrolment is low — consider topping up out-of-pocket costs as a benefit.",
                    "balanced")
        return ("Local childcare ecosystem strong — keep flexible scheduling, no direct subsidy needed.",
                "balanced")
    if l_cls == 2 and d_cls >= 2:
        return ("Balanced market — monitor; benefits design can stay generic here.",
                "balanced")
    if l_cls == 1 and d_cls == 3:
        return ("Childcare supply is strong but participation lags — look at transit, language, wage levers.",
                "low-priority")
    if l_cls == 1:
        return ("Lower participation — workforce constraint may be transit / mobility, not childcare alone.",
                "low-priority")
    return ("Monitor; no immediate intervention indicated.", "balanced")


# ── 1. Neighbourhood polygons → centroid lookup ───────────────────────
with open(NB_FILE) as f:
    nb_geo = json.load(f)

centroid_by_name = {
    norm(ft["properties"]["AREA_NAME"]): centroid_of_geometry(ft["geometry"])
    for ft in nb_geo["features"]
}
print(f"loaded {len(centroid_by_name)} neighbourhoods")


# ── 2. Neighbourhood Profiles XLSX → per-nb labour + income ───────────
prof = pd.read_excel(PROF_XLSX, sheet_name="hd2021_census_profile")
labels = prof.iloc[:, 0].astype(str).str.strip()

PARTI_ROW = labels[labels.str.lower() == "participation rate"].index[0]
EMPL_ROW  = labels[labels.str.lower() == "employment rate"].index[0]
UNEM_ROW  = labels[labels.str.lower() == "unemployment rate"].index[0]

income_match = labels[labels.str.contains("median total income", case=False, na=False)
                      & labels.str.contains("household", case=False, na=False)]
INCOME_ROW = income_match.index[0] if len(income_match) else None


def _cell(row_idx, col_loc):
    try:
        return float(prof.iat[row_idx, col_loc])
    except (TypeError, ValueError):
        return None


# Key Profile data by match_key so apostrophe / period / hyphen variants line up.
parti, empl, unem, income = {}, {}, {}, {}
for col in prof.columns[1:]:
    loc = prof.columns.get_loc(col)
    key = match_key(col)
    parti[key] = _cell(PARTI_ROW, loc)
    empl[key]  = _cell(EMPL_ROW,  loc)
    unem[key]  = _cell(UNEM_ROW,  loc)
    if INCOME_ROW is not None:
        income[key] = _cell(INCOME_ROW, loc)

print(f"participation rate joined for {sum(v is not None for v in parti.values())} neighbourhoods")
if INCOME_ROW is not None:
    print(f"income row: '{labels.iat[INCOME_ROW]}'")


# ── 3. Daycare CSV → list of (lat, lon, seats, cwelcc) ────────────────
def parse_geom(s):
    try:
        g = json.loads(s)
        lon, lat = g["coordinates"][0]
        return lat, lon
    except (TypeError, ValueError, KeyError):
        return None, None


dc = pd.read_csv(DC_CSV)
dc[["lat", "lon"]] = dc["geometry"].apply(lambda s: pd.Series(parse_geom(s)))
dc = dc.dropna(subset=["lat", "lon"]).copy()
dc["TOTSPACE"]    = pd.to_numeric(dc["TOTSPACE"], errors="coerce").fillna(0).astype(int)
dc["cwelcc_flag"] = dc["cwelcc_flag"].astype(str).str.upper().str.strip()
print(f"daycares with coords: {len(dc)} | CWELCC-enrolled: {(dc.cwelcc_flag == 'Y').sum()}")
print(f"total licensed seats: {dc['TOTSPACE'].sum():,}")

daycare_pts = list(zip(
    dc["lat"].values,
    dc["lon"].values,
    dc["TOTSPACE"].values,
    (dc["cwelcc_flag"] == "Y").astype(int).values,
))


# ── 4. Count daycare within RADIUS_KM of each neighbourhood centroid ──
nb_metrics = {}
for nb, (lat, lon) in centroid_by_name.items():
    count = seats = cw_seats = 0
    for dlat, dlon, sp, cw in daycare_pts:
        if km(lat, lon, dlat, dlon) <= RADIUS_KM:
            count   += 1
            seats   += sp
            cw_seats += sp if cw else 0
    nb_metrics[nb] = (count, seats, cw_seats)


# ── 5. Tercile each axis ──────────────────────────────────────────────
lfp_vals = [v for v in parti.values() if v is not None]
dc_vals  = [m[0] for m in nb_metrics.values()]

lfp_t1, lfp_t2 = tercile_thresholds(lfp_vals)
dc_t1,  dc_t2  = tercile_thresholds(dc_vals)
print(f"lfp terciles:     <{lfp_t1:.1f} | <{lfp_t2:.1f} | rest")
print(f"daycare terciles: <{dc_t1} | <{dc_t2} | rest")


# ── 6. Build output features ──────────────────────────────────────────
out_feats = []
dropped = []
for ft in nb_geo["features"]:
    p = ft["properties"]
    name = norm(p["AREA_NAME"])
    key  = match_key(name)
    lfp_v = parti.get(key)
    if lfp_v is None:
        dropped.append(name)
        continue

    count, seats, cw_seats = nb_metrics[name]
    cw_share = round(cw_seats / seats, 3) if seats else 0.0

    l_cls = tercile(lfp_t1, lfp_t2, lfp_v)
    d_cls = tercile(dc_t1,  dc_t2,  count)
    bv    = "abc"[l_cls - 1] + str(d_cls)

    action, priority = hr_action(l_cls, d_cls, cw_share)

    out_feats.append({
        "type": "Feature",
        "geometry": ft["geometry"],
        "properties": {
            "nb_id":                   p["AREA_SHORT_CODE"],
            "nb_name":                 name,
            "nb_full":                 p["AREA_DESC"],
            "classification":          p.get("CLASSIFICATION", ""),
            "lfp":                     round(lfp_v, 1),
            "employment_rate":         round(empl[key],  1) if empl.get(key)  else None,
            "unemployment_rate":       round(unem[key],  1) if unem.get(key)  else None,
            "median_household_income": int(income[key])     if income.get(key) else None,
            "daycare_count_5km":       count,
            "daycare_seats_5km":       seats,
            "cwelcc_seats_5km":        cw_seats,
            "cwelcc_share":            cw_share,
            "lfp_class":               l_cls,
            "daycare_class":           d_cls,
            "bv_class":                bv,
            "action":                  action,
            "priority":                priority,
        },
    })

if dropped:
    print(f"warning: dropped {len(dropped)} neighbourhoods without a Profile match: {dropped}")

fc = {
    "type": "FeatureCollection",
    "name": "childcare_workforce_toronto",
    "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
    "metadata": {
        "description": "Toronto childcare access × labour-force participation by neighbourhood (158-model).",
        "as_of": "Daycare snapshot May 2026, Census labour data 2021.",
        "sources": {
            "boundaries": "City of Toronto Open Data — Neighbourhoods (158)",
            "labour":     "Statistics Canada Census 2021 via City of Toronto Neighbourhood Profiles (158-model)",
            "daycare":    "City of Toronto Open Data — Licensed Child Care Centres (May 2026)",
        },
        "method": {
            "lfp":        "Census 2021 participation rate, population 15+, both sexes (sex-disaggregated not aggregated to neighbourhood level in this release).",
            "daycare":    f"Active licensed centres within {RADIUS_KM:g} km of each neighbourhood centroid; seats summed from TOTSPACE; CWELCC seats summed where cwelcc_flag = Y.",
            "thresholds": {"lfp": [round(lfp_t1, 1), round(lfp_t2, 1)], "daycare": [dc_t1, dc_t2]},
        },
    },
    "features": out_feats,
}


# numpy scalars coming through pandas need coercion for json.dump
def _coerce(o):
    if hasattr(o, "item"):
        return o.item()
    return str(o)


with open(OUT, "w") as f:
    json.dump(fc, f, separators=(",", ":"), default=_coerce)


# ── 7. Console summary ────────────────────────────────────────────────
bv_dist  = dict(sorted(Counter(f["properties"]["bv_class"] for f in out_feats).items()))
pri_dist = dict(Counter(f["properties"]["priority"] for f in out_feats))
seats_all = sum(f["properties"]["daycare_seats_5km"] for f in out_feats)
cw_all    = sum(f["properties"]["cwelcc_seats_5km"]  for f in out_feats)

print()
print("=== output ===")
print(f"neighbourhoods written: {len(out_feats)}")
print(f"bivariate distribution: {bv_dist}")
print(f"priority distribution:  {pri_dist}")
print(f"cwelcc share (all nb buffers): {cw_all / seats_all:.1%}")
print(f"file size: {os.path.getsize(OUT) / 1024:.1f} kb")
