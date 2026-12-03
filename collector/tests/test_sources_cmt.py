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


def test_isc_priority_world():
    # Outside the Iran region the order is USGS, EMSC, ISC.
    r_usgs = Report("usgs", "u", datetime(2026, 1, 1, 0, 0, 0), 0.0, 10.0, 10, 5.0, "mb", None, None)
    r_isc = Report("isc", "i", datetime(2026, 1, 1, 0, 0, 5), 0.0, 10.01, 10, 5.0, "MW", None, None)
    (row,) = dedupe.to_rows(dedupe.cluster([r_usgs, r_isc]))
    assert row["preferred_source"] == "usgs"
    assert row["sources"] == ["usgs", "isc"]
