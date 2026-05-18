# The Childcare × Workforce Map

A bivariate web map for HR, DEI, and benefits-design teams in Toronto.
Each of the City's 158 neighbourhoods is encoded on two axes at once —
**labour-force participation** and **licensed daycare access within 5 km** —
so the cells where the two **don't** match are the cells where employer-funded
childcare benefit has the strongest business case.

Live data covers ~85,000 licensed daycare seats and the full Census 2021
labour profile for the City of Toronto.

---

## Why this exists

Canada's **$10/day childcare program** (CWELCC, 2022–) lowers the *price* of a
licensed daycare seat. It does not increase the *supply* of seats. In
neighbourhoods where the workforce wants to work but local daycare supply is
thin, **HR — not government — has to close the gap** through onsite daycare,
childcare stipends, or reserved-seat partnerships.

This map identifies those neighbourhoods, ranks them, and translates the
spatial signal into a concrete HR action.

---

## The bivariate logic

```
y-axis : Labour force participation rate (Census 2021)         a → c
x-axis : Licensed daycare centres within 5 km (May 2026)       1 → 3

         low daycare   med daycare   high daycare
high LFP    c1            c2            c3
med  LFP    b1            b2            b3
low  LFP    a1            a2            a3
```

- **c1** — high LFP, low daycare → **the killer cell.** Employer-funded
  childcare benefit makes the strongest ROI case here.
- **c3** — high LFP, high daycare → market is serving the workforce; flexible
  scheduling is enough.
- **a3** — low LFP, high daycare → childcare is *not* the binding
  constraint; look at transit, language, or wage levers.
- The diagonal **a1 / b2 / c3** is the "expected" pattern. The off-diagonal
  cells are where decisions live.

---

## Data sources

| File | Source | What we use |
|---|---|---|
| `Neighbourhoods - 4326.geojson` | [City of Toronto Open Data — Neighbourhoods](https://open.toronto.ca/dataset/neighbourhoods/) | 158-neighbourhood polygons |
| `neighbourhood-profiles-2021-158-model.xlsx` | [City of Toronto — Neighbourhood Profiles 2021](https://open.toronto.ca/dataset/neighbourhood-profiles/) | Participation / employment / unemployment rates and median household income, aggregated from Census 2021 |
| `Child care centres - 4326.csv` | [City of Toronto Open Data — Licensed Child Care Centres](https://open.toronto.ca/dataset/licensed-child-care-centres/) | Daycare location, total licensed seats, **CWELCC ($10/day) enrolment flag** |

All datasets are published under the Open Government Licence — Toronto, and
were retrieved May 2026.

**Note on the participation-rate variable.** The City of Toronto's 158-model
Neighbourhood Profile aggregates only the *combined-sex* participation rate
at the neighbourhood level. Tract-level female-only participation is
available from the StatCan Census Profile (`98-401-X2021006`) and can be
joined in by replacing the LFP column in `data/childcare-toronto.geojson`.

---

## Build pipeline

```
data/raw/    →   scripts/build_data.py   →   data/childcare-toronto.geojson
```

The build script:

1. loads the 158-neighbourhood polygon set;
2. pulls **Participation rate** out of the Census Profile XLSX and joins it
   by neighbourhood name;
3. parses the daycare CSV (`geometry` column → lat/lon), counts active
   licences within a 5 km Haversine buffer of each neighbourhood centroid,
   and sums **TOTSPACE** and **CWELCC-flagged seats** separately;
4. terciles each axis and emits a `bv_class` code (`a1` … `c3`);
5. maps that code, plus the CWELCC share, to a concrete HR action and
   priority tier.

Re-run any time real data refreshes:

```bash
pip install pandas openpyxl
python3 scripts/build_data.py
```

---

## Run locally

The site is one HTML file with CDN dependencies — no build step.

```bash
# from the repo root
python3 -m http.server 8000
# then open http://localhost:8000
```

Dependencies (all CDN-loaded, no API keys):

- [Leaflet 1.9](https://leafletjs.com/) — map engine
- [CARTO Light tiles](https://carto.com/help/building-maps/basemap-list/) — basemap
- OpenStreetMap — attribution

---

## Project structure

```
serena-childcare/
├── index.html                          ← single-page web map
├── data/
│   ├── childcare-toronto.geojson       ← built output, served by the page
│   └── raw/                            ← original source files
│       ├── Neighbourhoods - 4326.geojson
│       ├── neighbourhood-profiles-2021-158-model.xlsx
│       ├── Child care centres - 4326.csv
│       └── child_care_facilities_open_data_mar_2026_.xlsx
└── scripts/
    └── build_data.py                   ← raw → built pipeline
```

---

## Methodology notes

- **5 km buffer.** A 5-kilometre radius around each neighbourhood centroid
  approximates the realistic commute-and-drop-off distance for a daycare seat.
  Larger radii smooth the signal; smaller radii under-count neighbourhoods
  whose nearest centre lies in the adjoining block.
- **Tercile classification.** Each axis is split at the 33rd and 67th
  percentiles of the observed Toronto distribution, so "low / med / high"
  is local to the city, not absolute.
- **CWELCC share.** A neighbourhood with high daycare *count* but a low
  CWELCC share is a soft-mismatch — the seats exist, but the public
  subsidy hasn't reached them, so employer top-ups may still be warranted.
- **Census 2021 baseline.** This is the most recent labour data published at
  this geography. Census 2026 will republish in 2027–2028; the same pipeline
  can be re-run for a before/after view of the $10/day program's spatial
  impact.

---

## Roadmap

- [ ] Swap in sex-disaggregated LFP at tract level (StatCan 98-401-X2021006)
- [ ] Expand from City of Toronto to the full GTA CMA
- [ ] Add a downloadable per-neighbourhood action sheet (PDF)
- [ ] Build a "site selection" mode: select an address → land in nearest tract
      → show ranked benefit recommendations
- [ ] After Census 2026 release, add a time toggle to compare 2021 vs 2026

---

## Author

**Serena Xie** · [LinkedIn](https://linkedin.com/in/serena-xie-203477286)

This project sits at the intersection of GIS, HR strategy, and benefits
design. It is part of a portfolio exploring how spatial analysis becomes
actionable inside people functions.

## License

Code: MIT. Data: Open Government Licence — Toronto. See linked source pages.
