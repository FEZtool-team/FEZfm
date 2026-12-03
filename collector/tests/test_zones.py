from datetime import datetime

from fezfm import faults, geo, zones


def test_project_onto_straight_line():
    # Two degrees along the equator: 2 * 111.19 km.
    line = [(50.0, 0.0), (52.0, 0.0)]
    perp, along = geo.project_to_polyline_km(0.0, 51.0, line)
    assert abs(perp) < 1.0
    assert abs(along - 111.19) < 1.0
    # One degree north of the midpoint: perpendicular ~111.19 km, same along distance.
    perp, along = geo.project_to_polyline_km(1.0, 51.0, line)
    assert abs(perp - 111.19) < 1.0
    assert abs(along - 111.19) < 1.0
    # Past the end of the line the projection clamps to the last vertex.
    perp, along = geo.project_to_polyline_km(0.0, 53.0, line)
    assert abs(along - 2 * 111.19) < 1.0
    assert abs(perp - 111.19) < 1.0


def test_polyline_cum_km():
    line = [(50.0, 0.0), (51.0, 0.0), (51.0, 1.0)]
    cum = geo.polyline_cum_km(line)
    assert len(cum) == 3 and cum[0] == 0.0
    assert abs(cum[1] - 111.19) < 1.0
    assert abs(cum[2] - 2 * 111.19) < 1.0


def test_zone_profiles_shape():
    z = faults.Zone("TEST", 20.0, ((50.0, 0.0), (52.0, 0.0)), True)
    rows = [
        (datetime(2026, 1, 3), 0.0, 51.0, 10.0, 4.2, "TEST"),
        (datetime(2026, 1, 1), 0.0, 50.5, None, None, "TEST"),
        (datetime(2026, 1, 2), 0.0, 51.0, 5.0, 3.1, "OTHER"),
    ]
    (p,) = zones.zone_profiles(rows, zones=(z,))
    assert p["name"] == "TEST"
    assert p["region"] == "Middle East"
    assert p["source"] is None
    assert p["n"] == 2
    assert p["largest"] == 4.2
    assert p["d_max"] == 10.0
    assert p["t_min"] == "2026-01-01T00:00:00Z"
    assert p["t_max"] == "2026-01-03T00:00:00Z"
    # Oldest first, projected onto the trace.
    assert [e["t"] for e in p["events"]] == ["2026-01-01T00:00:00Z", "2026-01-03T00:00:00Z"]
    assert abs(p["events"][0]["x"] - 55.6) < 1.0  # half a degree along the trace
    assert p["events"][0]["d"] is None
    assert abs(p["events"][1]["x"] - 111.19) < 1.0
    assert len(p["seg_km"]) == len(p["trace"]) == 2
    assert p["length_km"] == p["seg_km"][-1]
