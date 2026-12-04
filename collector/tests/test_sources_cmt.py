from datetime import datetime, timedelta
from pathlib import Path

import pytest

from fezfm import dedupe
from fezfm.model import Cmt, Report
from fezfm.sources import gcmt, isc

FIX = Path(__file__).parent / "fixtures"


def _close_plane(plane: tuple[float, float, float], refs: list[tuple[float, float, float]], tol: float = 1.5) -> bool:
    return any(all(abs(a - b) <= tol for a, b in zip(plane, r)) for r in refs)


def test_gcmt_psmeca_parse():
    cmts = gcmt.parse((FIX / "gcmt_psmeca.html").read_text())
    assert len(cmts) == 235
    first = cmts[0]
    assert first.name == "202601010153A"
    assert first.time_utc == datetime(2026, 1, 1, 1, 53)
    assert (first.lat, first.lon, first.depth_km) == (-45.57, 96.09, 12.0)
    # Official GCMT values for this event: Mw 6.0, planes 125/86/-176 and 35/86/-4.
    # The psmeca tensor is printed to 3 significant digits, so allow ~1 degree.
    assert first.mw == pytest.approx(6.0, abs=0.05)
    official = [(125, 86, -176), (35, 86, -4)]
    assert _close_plane((first.strike1, first.dip1, first.rake1), official)
    assert _close_plane((first.strike2, first.dip2, first.rake2), official)


def test_gcmt_psmeca_parse_old_name():
    # Before 2005 the catalog named events MMDDYY+letter instead of
    # YYYYMMDDHHMM+letter; both must parse (the 1990 seed needs the old form).
    line = "-74.24 -16.41 26 0.44 -0.01 -0.43 0.28 -0.88 0.32 24 X Y 122904A"
    (cmt,) = gcmt.parse(line)
    assert cmt.name == "122904A"
    assert cmt.time_utc == datetime(2004, 12, 29)
    assert cmt.source == "gcmt"


def test_tensor_to_sdr_strike_slip():
    # Left-lateral on a north-striking vertical plane (rake 0) and its
    # conjugate right-lateral east-west plane (rake 180), in either order.
    s1, d1, r1, s2, d2, r2 = gcmt.tensor_to_sdr(0, 0, 0, 0, 0, -1)
    planes = {(round(s1), round(d1), round(r1)), (round(s2), round(d2), round(r2))}
    assert planes == {(0, 90, 0), (270, 90, 180)}


def test_tensor_to_sdr_reverse():
    # Pure thrust: dip 45 to the east, strike north (0), rake 90, either order.
    s1, d1, r1, s2, d2, r2 = gcmt.tensor_to_sdr(1, 0, -1, 0, 0, 0)
    planes = {(round(s1), round(d1), round(r1)), (round(s2), round(d2), round(r2))}
    assert planes == {(0, 45, 90), (180, 45, 90)}


def test_isc_quakeml_parse():
    rows = isc.parse((FIX / "isc_quakeml.xml").read_text())
    assert len(rows) == 2
    first = rows[0]
    assert first.source_id == "645638550"
    assert first.time_utc == datetime(2026, 1, 1, 0, 1, 2)
    assert (first.lat, first.lon) == (37.4367, 37.0157)
    assert first.depth_km == 5.4  # 5400 m in the bulletin
    assert first.mag == 1.5 and first.mag_type == "ML"
    assert first.place == "Turkey"


def test_cmt_matching_attaches_solution():
    ev = [dedupe.Event([Report("usgs", "x", datetime(2026, 1, 1, 1, 53, 6), -45.6, 96.1, 10, 6.0, "mww", None, None)])]
    cmt = Cmt(
        name="202601010153A", time_utc=datetime(2026, 1, 1, 1, 53), lat=-45.57, lon=96.09, depth_km=12.0,
        mrr=-0.07, mtt=-1.36, mpp=1.43, mrt=-0.13, mrp=-0.04, mtp=-0.51, exp=25, mw=6.0,
        strike1=125, dip1=86, rake1=-176, strike2=35, dip2=86, rake2=-4,
    )
    rows = dedupe.to_rows(ev, [cmt])
    assert rows[0]["cmt_name"] == "202601010153A"
    assert rows[0]["cmt_mw"] == 6.0


def test_cmt_matching_rejects_far_solution():
    ev = [dedupe.Event([Report("usgs", "x", datetime(2026, 1, 1, 1, 53, 6), 0.0, 0.0, 10, 6.0, "mww", None, None)])]
    cmt = Cmt(
        name="202601010153A", time_utc=datetime(2026, 1, 1, 1, 53), lat=-45.57, lon=96.09, depth_km=12.0,
        mrr=-0.07, mtt=-1.36, mpp=1.43, mrt=-0.13, mrp=-0.04, mtp=-0.51, exp=25, mw=6.0,
        strike1=125, dip1=86, rake1=-176, strike2=35, dip2=86, rake2=-4,
    )
    rows = dedupe.to_rows(ev, [cmt])
    assert rows[0]["cmt_name"] is None


def _old_cmt(name: str, time_utc: datetime, lat: float, lon: float, mw: float) -> Cmt:
    return Cmt(
        name=name, time_utc=time_utc, lat=lat, lon=lon, depth_km=15.0,
        mrr=2.42, mtt=6.99, mpp=-9.41, mrt=-8.73, mrp=-1.22, mtp=6.4, exp=26, mw=mw,
        strike1=0, dip1=90, rake1=0, strike2=90, dip2=90, rake2=180,
    )


def test_cmt_matching_day_precision_solution():
    # Pre-2005 GCMT names date only the day, stored at midnight: the 1990
    # Manjil mainshock (21:00 UTC) carries the solution name 062090B, and the
    # day can be the local one (21 June) even for a 20 June UTC origin.
    ev = [dedupe.Event([Report("usgs", "x", datetime(1990, 6, 20, 21, 0, 9), 36.96, 49.41, 18.5, 7.4, "mw", None, None)])]
    cmts = [
        _old_cmt("062090B", datetime(1990, 6, 20), 36.95, 49.52, 7.36),
        _old_cmt("062190A", datetime(1990, 6, 21), 36.51, 49.77, 5.74),
    ]
    rows = dedupe.to_rows(ev, cmts)
    assert rows[0]["cmt_name"] == "062090B"
    assert rows[0]["cmt_mw"] == pytest.approx(7.36)


def test_cmt_matching_day_precision_too_far():
    ev = [dedupe.Event([Report("usgs", "x", datetime(1990, 6, 20, 21, 0, 9), 36.96, 49.41, 18.5, 7.4, "mw", None, None)])]
    rows = dedupe.to_rows(ev, [_old_cmt("062590B", datetime(1990, 6, 25), 36.95, 49.52, 7.36)])
    assert rows[0]["cmt_name"] is None


def test_isc_priority_world():
    # Outside the Iran region the order is USGS, EMSC, ISC.
    r_usgs = Report("usgs", "u", datetime(2026, 1, 1, 0, 0, 0), 0.0, 10.0, 10, 5.0, "mb", None, None)
    r_isc = Report("isc", "i", datetime(2026, 1, 1, 0, 0, 5), 0.0, 10.01, 10, 5.0, "MW", None, None)
    (row,) = dedupe.to_rows(dedupe.cluster([r_usgs, r_isc]))
    assert row["preferred_source"] == "usgs"
    assert row["sources"] == ["usgs", "isc"]
