"""
Build childcare-toronto.geojson from raw files:
  - Neighbourhoods - 4326.geojson
  - neighbourhood-profiles-2021-158-model.xlsx
  - Child care centres - 4326.csv  (Open Data Toronto, has real lat/lon + TOTSPACE + cwelcc_flag)

Per-neighbourhood outputs:
  lfp                  – participation rate from Census 2021 (15+, both sexes)
  daycare_count_5km    – active licensed centres within 5km of nb centroid
  daycare_seats_5km    – total licensed seats within 5km
  cwelcc_seats_5km     – seats covered by the $10/day program (CWELCC-enrolled centres)
  cwelcc_share         – cwelcc_seats / daycare_seats
  bv_class             – 3x3 bivariate code (a/b/c × 1/2/3)
  action, priority     – HR/benefits-design recommendation
"""

import json, math, re, os
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW  = os.path.join(ROOT, "data", "raw")
OUT  = os.path.join(ROOT, "data", "childcare-toronto.geojson")

NB_FILE   = os.path.join(RAW, "Neighbourhoods - 4326.geojson")
PROF_XLSX = os.path.join(RAW, "neighbourhood-profiles-2021-158-model.xlsx")
DC_CSV    = os.path.join(RAW, "Child care centres - 4326.csv")

def km(lat1, lon1, lat2, lon2):
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2)/2))
    return R * math.hypot(dlat, dlon)

def norm(s):
    if s is None: return ""
    return re.sub(r"\s+", " ", str(s)).strip()

# 1. neighbourhoods + centroids ──────────────────────────────────────────
with open(NB_FILE) as f:
    nb_geo = json.load(f)

def centroid_of_geometry(geom):
    pts = []
    def visit(arr):
        if isinstance(arr[0][0], (int, float)):
            pts.extend(arr)
        else:
            for sub in arr: visit(sub)
    visit(geom["coordinates"])
    lat = sum(p[1] for p in pts)/len(pts)
    lon = sum(p[0] for p in pts)/len(pts)
    return lat, lon

centroid_by_name = {}
for ft in nb_geo["features"]:
    name = norm(ft["properties"]["AREA_NAME"])
    centroid_by_name[name] = centroid_of_geometry(ft["geometry"])
print(f"loaded {len(centroid_by_name)} neighbourhoods")

# 2. profiles xlsx → participation rate ─────────────────────────────────
prof = pd.read_excel(PROF_XLSX, sheet_name="hd2021_census_profile")
labels = prof.iloc[:, 0].astype(str).str.strip()
PARTI_ROW = labels[labels.str.lower() == "participation rate"].index[0]
EMPL_ROW  = labels[labels.str.lower() == "employment rate"].index[0]
UNEM_ROW  = labels[labels.str.lower() == "unemployment rate"].index[0]

# find a "Median total income" row as supplementary metric (for tooltip color)
income_candidates = labels[labels.str.contains("median total income", case=False, na=False)
                           & labels.str.contains("household", case=False, na=False)]
INCOME_ROW = income_candidates.index[0] if len(income_candidates) else None

parti, empl, unem, income = {}, {}, {}, {}
for col in prof.columns[1:]:
    n = norm(col)
    def safe(row):
        try:    return float(prof.iat[row, prof.columns.get_loc(col)])
        except: return None
    parti[n] = safe(PARTI_ROW)
    empl[n]  = safe(EMPL_ROW)
    unem[n]  = safe(UNEM_ROW)
    if INCOME_ROW is not None:
        income[n] = safe(INCOME_ROW)
print(f"pulled participation rate for {sum(v is not None for v in parti.values())} neighbourhoods")
if INCOME_ROW is not None:
    print(f"income row label: '{labels.iat[INCOME_ROW]}'")

# 3. daycare csv → list of (lat, lon, seats, cwelcc) ────────────────────
dc = pd.read_csv(DC_CSV)
def parse_geom(s):
    try:
        g = json.loads(s)
        c = g["coordinates"][0]
        return c[1], c[0]   # (lat, lon)
    except: return None, None
dc[["lat","lon"]] = dc["geometry"].apply(lambda s: pd.Series(parse_geom(s)))
dc = dc.dropna(subset=["lat","lon"]).copy()
dc["TOTSPACE"]    = pd.to_numeric(dc["TOTSPACE"], errors="coerce").fillna(0).astype(int)
dc["cwelcc_flag"] = dc["cwelcc_flag"].astype(str).str.upper().str.strip()
print(f"daycares with coords: {len(dc)} | CWELCC-enrolled: {(dc.cwelcc_flag=='Y').sum()}")
print(f"total licensed seats in Toronto: {dc['TOTSPACE'].sum():,}")

dpts = list(zip(dc["lat"].values, dc["lon"].values, dc["TOTSPACE"].values,
                (dc["cwelcc_flag"]=="Y").astype(int).values))

# 4. compute per-neighbourhood metrics ──────────────────────────────────
RADIUS = 5.0
nb_metrics = {}
for name, (lat, lon) in centroid_by_name.items():
    cnt = seats = cwseats = 0
    for dlat, dlon, sp, cw in dpts:
        if km(lat, lon, dlat, dlon) <= RADIUS:
            cnt += 1
            seats += sp
            if cw: cwseats += sp
    nb_metrics[name] = (cnt, seats, cwseats)

# tercile helpers
def tercile_of(vals):
    s = sorted(vals)
    n = len(s)
    return s[n//3], s[2*n//3]
def cls(t1, t2, x):
    if x < t1: return 1
    if x < t2: return 2
    return 3

lfp_vals = [v for v in parti.values() if v is not None]
dc_vals  = [m[0] for m in nb_metrics.values()]

lfp_t1, lfp_t2 = tercile_of(lfp_vals)
dc_t1,  dc_t2  = tercile_of(dc_vals)
print(f"lfp terciles:     <{lfp_t1:.1f} | <{lfp_t2:.1f} | rest")
print(f"daycare terciles: <{dc_t1} | <{dc_t2} | rest")

# 5. HR action logic ────────────────────────────────────────────────────
def hr_action(l_cls, d_cls, cwelcc_share):
    if l_cls == 3 and d_cls == 1:
        return ("Onsite daycare or direct childcare stipend — public supply does not match workforce demand.", "mismatch")
    if l_cls == 3 and d_cls == 2:
        return ("Negotiated childcare partnership or top-up to subsidised seats.", "mismatch")
    if l_cls == 2 and d_cls == 1:
        return ("Childcare gap likely; signal for retention work and flexible scheduling.", "mismatch")
    if l_cls == 3 and d_cls == 3:
        if cwelcc_share < 0.55:
            return ("Daycare supply is high but $10/day enrolment is low — consider topping up out-of-pocket costs as a benefit.", "balanced")
        return ("Local childcare ecosystem strong — keep flexible scheduling, no direct subsidy needed.", "balanced")
    if l_cls == 2 and d_cls >= 2:
        return ("Balanced market — monitor; benefits design can stay generic here.", "balanced")
    if l_cls == 1 and d_cls == 3:
        return ("Childcare supply is strong but participation lags — look at transit, language, wage levers.", "low-priority")
    if l_cls == 1:
        return ("Lower participation — workforce constraint may be transit / mobility, not childcare alone.", "low-priority")
    return ("Monitor; no immediate intervention indicated.", "balanced")

# 6. write geojson ──────────────────────────────────────────────────────
out_feats = []
for ft in nb_geo["features"]:
    p = ft["properties"]
    name = norm(p["AREA_NAME"])
    lfp_v = parti.get(name)
    if lfp_v is None: continue
    cnt, seats, cwseats = nb_metrics[name]
    cwshare = round(cwseats / seats, 3) if seats else 0.0
    l_cls = cls(lfp_t1, lfp_t2, lfp_v)
    d_cls = cls(dc_t1, dc_t2,   cnt)
    bv = "abc"[l_cls-1] + str(d_cls)
    action, priority = hr_action(l_cls, d_cls, cwshare)
    out_feats.append({
        "type": "Feature",
        "geometry": ft["geometry"],
        "properties": {
            "nb_id":           p["AREA_SHORT_CODE"],
            "nb_name":         name,
            "nb_full":         p["AREA_DESC"],
            "classification":  p.get("CLASSIFICATION", ""),
            "lfp":             round(lfp_v, 1),
            "employment_rate": round(empl.get(name, 0), 1) if empl.get(name) else None,
            "unemployment_rate": round(unem.get(name, 0), 1) if unem.get(name) else None,
            "median_household_income": int(income.get(name)) if income.get(name) else None,
            "daycare_count_5km": cnt,
            "daycare_seats_5km": seats,
            "cwelcc_seats_5km":  cwseats,
            "cwelcc_share":      cwshare,
            "lfp_class":     l_cls,
            "daycare_class": d_cls,
            "bv_class":      bv,
            "action":        action,
            "priority":      priority,
        },
    })

fc = {
    "type": "FeatureCollection",
    "name": "childcare_workforce_toronto",
    "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
    "metadata": {
        "description": "Toronto childcare access × labour force participation by neighbourhood (158-model).",
        "as_of": "Daycare snapshot May 2026, Census labour data 2021.",
        "sources": {
            "boundaries": "City of Toronto Open Data — Neighbourhoods (158)",
            "labour":     "Statistics Canada Census 2021 via City of Toronto Neighbourhood Profiles 2021 (158-model)",
            "daycare":    "City of Toronto Open Data — Licensed Child Care Centres (4326 CSV, May 2026)",
        },
        "method": {
            "lfp":           "Census 2021 participation rate (population 15+, both sexes; sex-disaggregated data is not aggregated to neighbourhood level in this release).",
            "daycare":       "Active licensed centres within 5 km of each neighbourhood centroid; seats summed from TOTSPACE; CWELCC seats summed where cwelcc_flag = Y.",
            "thresholds":    {"lfp": [round(lfp_t1,1), round(lfp_t2,1)], "daycare": [dc_t1, dc_t2]},
        },
    },
    "features": out_feats,
}

with open(OUT, "w") as f:
    json.dump(fc, f, separators=(",", ":"), default=lambda o: int(o) if hasattr(o,"item") else str(o))

from collections import Counter
print()
print("=== output ===")
print(f"neighbourhoods written: {len(out_feats)}")
print(f"bivariate distribution: {dict(sorted(Counter(f['properties']['bv_class'] for f in out_feats).items()))}")
print(f"priority distribution:  {dict(Counter(f['properties']['priority']  for f in out_feats))}")
seats_all = sum(f['properties']['daycare_seats_5km'] for f in out_feats)
cw_all    = sum(f['properties']['cwelcc_seats_5km']  for f in out_feats)
print(f"cwelcc share across all nb buffers: {cw_all/seats_all:.1%}")
print(f"file size: {os.path.getsize(OUT)/1024:.1f} kb")
