[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24992042.svg)](https://doi.org/10.5281/zenodo.24992042)
[![Architecture diagram](https://gitdiagram.com/diagram-badge.svg)](https://gitdiagram.com/feztool-team/fezfm?utm_source=readme&utm_medium=badge)
[![Architecture diagram of feztool-team/fezfm](https://gitdiagram.com/feztool-team/fezfm/diagram.png)](https://gitdiagram.com/feztool-team/fezfm?utm_source=readme&utm_medium=picture)

# FEZfm

Fault and geohazard monitoring, part of [FEZtool](https://feztool.com/). Live at **[fezfm.feztool.com](https://fezfm.feztool.com/)**; overview at [feztool.com/fezfm](https://feztool.com/fezfm/).

FEZfm v1 is an earthquake and fault-zone monitor. Every 30 minutes it collects reports from USGS, EMSC and the ISC Bulletin, merges them, stores them in DuckDB, and publishes a feed, a map of focal-mechanism beach balls, monthly news reports, statistical seismology (Gutenberg-Richter and Omori fits, ETAS aftershock forecasts, depth cross-sections along the fault zones) and downloadable data to GitHub Pages. It needs no server.

| Source | Coverage | How |
|---|---|---|
| USGS | Worldwide | FDSN event service |
| EMSC | Worldwide; also relays regional agencies | FDSN event service at seismicportal.eu |
| ISC | Worldwide, reviewed bulletin (recent events unreviewed) | FDSN event service at isc.ac.uk |
| USGS moment tensors | Worldwide, about M4.5+ | Product pages of the events USGS locates; published within hours |
| GCMT | Worldwide, M5+ solutions | Global CMT catalog; reviewed, weeks to months behind |
| IRSC, Iranian Seismological Center (University of Tehran) | Its region box (24-41 N, 42-64 E), M2.5+ | Off by default, see below |

Every event inside the region box is kept; elsewhere M2.5 and above. Each event is tagged with its country (or the nearest one within about 150 km offshore) for the site's country filter, which accepts several countries at once for regional studies.

The stored catalogue reaches back to 1990. Live collection keeps the M2.5 worldwide floor, and the historical seed used the catalogue's uniform worldwide completeness, M4.5, back to 1990 (the Iran region is stored at every magnitude each source reports). EMSC's own catalogue starts in 1998; IRSC is not part of the historical seed because its online bulletin starts in 2006 and its site is unreachable from GitHub's runners.

## How it works

```
Monitor workflow, GitHub Actions (every 30 min)
  ├─ download fezfm.duckdb from the "data-latest" release
  ├─ fezfm collect     fetch the last 2 days from USGS, EMSC and ISC (one failing source never stops the others)
  │                    fetch moment tensors: USGS product pages (hours) and GCMT (weeks to months)
  │                    merge reports of the same quake (45 s, 80 km, 1 magnitude unit)
  │                    attach CMT solutions, tag fault zones, significant events, active sequences
  ├─ upload fezfm.duckdb back to the release
  ├─ fezfm mechanisms  USGS moment tensors for the stored history, attached to old events
  ├─ fezfm waveforms   one trace plot per significant event (nearest stations), data/waveforms/<id>.png
  ├─ fezfm export      web/public/data: latest.json, feed.xml, CSV / JSON / GeoJSON / Parquet downloads,
  │                    monthly archive (archive/YYYY-MM.json and .csv, plus the density grids
  │                    archive/YYYY-MM.grid.json and per-viewport cells archive/cells/), monthly news reports
  │                    (news/YYYY-MM.json), beach balls (beachballs/<source>-<name>.svg), stats.json,
  │                    zone profiles (zones.json, zones/<NAME>.csv)
  └─ nuxt generate  →  GitHub Pages
```

- **Merging.** Inside IRSC's region box (24-41 N, 42-64 E) the priority is IRSC, USGS, EMSC, ISC; worldwide USGS, EMSC, ISC, IRSC.
- **Beach balls.** USGS and GCMT moment tensors are matched one-to-one within 150 s and a magnitude-dependent distance window, GCMT first. The site draws them as lower-hemisphere equal-area beach balls (the SVG in `collector/fezfm/beachball.py`); events without a mechanism get a neutral ball. The event popup links to the USGS or GCMT solution.
- **Significant.** M5+, or M4+ inside a monitored fault zone.
- **Active sequence.** 5 or more events within 25 km in 6 hours.
- **Fault zones.** The 21 FEZfm core zones (buffer widths of 20, 40 or 50 km) plus published traces of 16 regional systems from GEM Global Active Faults and EDSF13 (SHARE), grouped into East Asia, Middle East, Europe and America.

The core-zone traces in `collector/fezfm/data/fault_zones.geojson` are approximate until the FEZfm KML files are added (see below); the regional traces are rebuilt by `collector/scripts/build_zones.py` from the reference catalogs.

## Monitoring windows

Each run re-reads a window behind the newest report, so late and revised reports are picked up. The window is not a fixed constant: a source resumes from **its own last successful run** (`source_runs.last_ok`), which means a delayed or skipped run heals on the next one. `FEZFM_MAX_GAP_DAYS` caps that catch-up; a longer outage needs the Backfill workflow.

| Variable | Default | What it does |
|---|---|---|
| `FEZFM_LOOKBACK_HOURS` | 48 | Minimum window re-read from each source |
| `FEZFM_OVERLAP_HOURS` | 6 | Extra overlap before the last success, for revised reports |
| `FEZFM_MAX_GAP_DAYS` | 30 | Cap on automatic catch-up; older gaps need Backfill |
| `FEZFM_ISC_LOOKBACK_DAYS` | 30 | ISC's wider window (its entries arrive over weeks) |
| `FEZFM_REBUILD_DAYS` | 30 | Events rebuilt each run; extended to cover the fetch |
| `FEZFM_CMT_LOOKBACK_DAYS` | 60 | Moment-tensor fetch window |
| `FEZFM_CMT_ATTACH_DAYS` | 120 | Late solutions re-attached to already built events |

The defaults reproduce the behaviour before the parameters existed. In the Monitor workflow they are mapped from repository variables of the same name (**Settings → Secrets and variables → Actions → Variables**), so no code change is needed to tune them. For a one-off local run, export the variable first:

```bash
FEZFM_MAX_GAP_DAYS=90 uv run fezfm collect
```

What the parameters do by scenario:

- Normal run: the 2-day lookback applies, unchanged.
- GitHub skips or delays runs for hours: the next run starts at the last success minus the overlap.
- One source fails for days: only that source's window widens; the others stay at 2 days.
- The pause is longer than `FEZFM_MAX_GAP_DAYS`: the run logs a warning, covers the cap, and the Backfill workflow fills the rest.

**Manual catch-up.** Actions → **Monitor** → *Run workflow* → `days` = length of the gap (for example `60`). A non-empty value replaces the normal resume with `fezfm backfill --days N` over 7-day windows, then the site is published as usual. Leave it empty for an ordinary run. This is the way to force a window: `FEZFM_MAX_GAP_DAYS` only caps the automatic resume, so it cannot make a run re-read a period whose sources succeeded recently.

## Fault-zone profiles

Every zone has a profile page (`/zones/VAN-TABRIZ/`) built from the stored catalogue. Each event inside a zone's buffer is projected onto the zone trace, so `x` is the distance in km from the first vertex of the trace. Each page shows:

- a **plan map** on the site's own GEBCO relief, with the trace, the other zones for context, and the events sized by magnitude and coloured by depth;
- a **time section**, distance along the trace against time, the figure that reveals migration of activity along the system (the dashed lines are the segment kinks of the trace);
- a **depth section**, hypocentres against distance along the trace, to read off the seismogenic depth range and any dip.

`data/zones.json` carries all 37 profiles (trace, segment kinks in km, and the projected events with time, depth, magnitude and along-trace distance), and `data/zones/<NAME>.csv` has one row per event (`time_utc, lat, lon, depth_km, mag, along_km`). The zone index at `/zones/` groups the zones into the four regions, each headed by a regional plan map of its traces and events.

## News reports

Every calendar month gets a report page (`/news/2026-12/`): the month's totals, the largest event worldwide and in the monitored fault zones, the active sequences with their Omori fits, a table of activity in the monitored fault zones, and the notable events. Months with fewer than 100 stored events stay out of the sitemap.

## Statistics

The statistics page (`/stats/`) fits the stored catalogue, for the monitored fault zones and worldwide, and draws a depth cross-section along any zone. Magnitudes are binned with width Δm = 0.1. The formulas are typeset with KaTeX.

Gutenberg-Richter, log10 N = a − bM above the completeness magnitude Mc:

$$b = \log_{10}(e) \ / \ (\bar{m} - (M_c - \Delta m/2))$$

the Aki (1965) maximum-likelihood b-value with the Utsu binning correction, with its standard error after Shi and Bolt (1982),

$$\sigma_b = 2.30 \ b^2 \sqrt{\sum_i (m_i - \bar{m})^2 \ / \ (n (n - 1))}, \qquad a = \log_{10} n + b (M_c - \Delta m/2)$$

Mc is the lowest magnitude whose predicted distribution reproduces at least 90% of the observed counts (goodness of fit, Wiemer and Wyss 2000), falling back to maximum curvature.

Modified Omori law. Mainshocks of M4.5 and above collect aftershocks inside the Utsu windows

$$R = 10^{0.5M - 1.8} \ \mathrm{km}, \qquad T = 10^{0.17 + 0.32M} \ \mathrm{days}$$

and the rate n(t) = K / (t + c)^p is fit by the Ogata (1983) profile log-likelihood with K profiled out. The cumulative count is

$$\Lambda(T) = K \ [\ (T + c)^{1-p} - c^{1-p} \ ] \ / \ (1 - p)$$

and the standard error of p is closed form from the observed Fisher information,

$$\sigma_p = 1 / \sqrt{n \ \mathrm{Var}[\ln(t + c)]}$$

Sequences with at least 10 aftershocks get an Omori fit; sequences with fewer are listed without one.

ETAS forecasts. The temporal ETAS model (Ogata 1988) is fit to the stored catalogue at and above M0 = 4.0, with the conditional intensity

$$\lambda(t \mid H_t) = \mu + \sum_{i:\ t_i < t} K \ e^{\alpha (M_i - M_0)} \ (t - t_i + c)^{-p}$$

alpha, c and p are held at standard global values (1.0, 0.01 days, 1.1) because a short catalogue window cannot separate the background rate from long-memory triggering; mu and K are fitted by maximum likelihood (L-BFGS-B with closed-form gradients) over the last 45 days of targets, with every earlier stored event as a trigger. The statistics page shows the expected number of events worldwide over the next 1, 7 and 30 days with 95% delta-method intervals from the observed Fisher information, and each mainshock-aftershock sequence gets its own forecast with mu = 0 conditioned on the sequence's events.

## Waveforms

Significant events get a trace plot: the nearest broadband stations within 500 km, 60 s before to 600 s after the origin, drawn by the EarthScope timeseriesplot service and stacked into `data/waveforms/<event_id>.png`, which the event popup and card link to. `fezfm waveforms --limit 20` writes up to 20 plots per run for events that do not have one yet. The plotter does not show data from stations without open access (it answers 404/403); such stations are skipped.

To download the miniSEED itself (local tool, not part of the site):

```bash
cd collector
uv run fezfm --db fezfm.duckdb waveform usgs:us6000uei4 --out waveforms
```

This writes `waveforms/usgs_us6000uei4/` with one miniSEED file per channel (`NET.STA.LOC.CHA.mseed`), the raw `stations.txt`, and a `manifest.json` listing which stations had data, which were empty (HTTP 204) and which failed. Options: `--before`, `--after` (seconds), `--radius` (km), `--channel` (repeatable), `--max-stations`.

## Repository layout

```
collector/   Python 3.12 package "fezfm" (DuckDB, httpx), tests in collector/tests
web/         Nuxt 3 static site, FEZhome design tokens, Leaflet map with a self-hosted basemap
.github/     monitor.yml (schedule + Pages), backfill.yml (manual), ci.yml (tests + build)
```

## Run locally

Collector (needs [uv](https://docs.astral.sh/uv/)):

```bash
cd collector
uv run pytest -q
uv run fezfm backfill --days 7                  # creates fezfm.duckdb
uv run fezfm backfill --start 1990-01-01 --minmag 4.5   # historical seed to 1990
uv run fezfm collect                # what the schedule runs
uv run fezfm export                 # writes ../web/public/data
```

Site:

```bash
cd web
npm install
npm run dev                         # http://localhost:3036
```

## Publish on GitHub Pages

1. Push to `main` on GitHub. The repository must be public for free, unlimited Actions minutes.
2. Under **Settings → Pages**, set **Source** to **GitHub Actions**.
3. Under **Actions → Monitor**, choose **Run workflow**. The first run backfills 30 days, creates the `data-latest` release and deploys the site. It is served at the custom domain set under **Settings → Pages**, https://fezfm.feztool.com/, which is also the `--site-url` the workflow gives `fezfm export` for the Atom feed.

After that the schedule runs every 30 minutes. GitHub pauses schedules in repositories with no activity for 60 days; the workflow re-enables itself on each run to prevent that.

## IRSC

IRSC is not collected by default. irsc.ut.ac.ir cannot be reached from GitHub's runners, so they time out on it. Events in its region come from EMSC, which relays regional agencies, and USGS. They carry fewer small events than IRSC: in one week of October 2026, IRSC listed 44 events in the region box and EMSC and USGS 11.

IRSC events collected earlier stay in the database. The IRSC source (`collector/fezfm/sources/irsc.py`) still works from a machine that can reach it:

```bash
uv run fezfm --db irsc.duckdb collect --source irsc
```

`fezfm collect --snapshot irsc.duckdb` merges such a snapshot into the main database.

## Core fault zones from KML

Each core zone is read from `~/GMTdata/KML/Time_Section/<Name>.kml` (first `<coordinates>` block). With those files:

```bash
cd collector
uv run fezfm import-kml ~/GMTdata/KML/Time_Section
```

This replaces the approximate traces and clears the "approximate" note on the site. The regional GEM and EDSF13 zones are left untouched.

## Data credits

- Earthquake reports: USGS, EMSC and the ISC (International Seismological Centre, isc.ac.uk); earlier events also from IRSC (Institute of Geophysics, University of Tehran).
- Focal mechanisms: USGS moment-tensor products and the Global Centroid-Moment-Tensor (GCMT) project, globalcmt.org.
- Waveforms: IRIS/EarthScope (service.iris.edu station service, service.earthscope.org timeseriesplot).
- Active faults: [GEM Global Active Faults Database](https://github.com/GEMScienceTools/gem-global-active-faults), CC BY-SA 4.0, and the European Database of Seismogenic Faults [EDSF13](https://edsf13.ingv.it/) (SHARE), CC BY 4.0.
- Plate boundaries: Bird (2003), [PB2002](https://github.com/fraxen/tectonicplates), ODC-BY 1.0.
- Relief: [GEBCO Grid](https://www.gebco.net/) shaded relief, GEBCO Compilation Group; tiles built once by `collector/scripts/gebco_tiles.py`.
- Country outlines: [Natural Earth](https://www.naturalearthdata.com/), public domain.

FEZfm is a research tool, not an official earthquake warning service.

## License

Code under Apache-2.0 (see `LICENSE`). Documentation under CC BY 4.0.
