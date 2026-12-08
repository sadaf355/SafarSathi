"""Live airport delay signal: the provider, its place in the risk engine, and the
risk endpoint. The signal is observed or absent - these tests pin down that it is
never invented, never fatal, never able to push a score across its band, and
costs a provider call at most once per cache window."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.engines.risk_engine import OPERATIONAL_PRESSURE_MAX_POINTS, RiskEngine
from app.providers import airport_delay_provider as adp
from app.providers.airport_delay_provider import AirportDelayProvider, AirportDelaySignal
from app.services import risk_service

NOW = datetime(2026, 6, 17, 4, 0)


def flight(delay=None, scheduled=None, actual=None, estimated=None):
    return SimpleNamespace(delay_minutes=delay, scheduled_departure=scheduled, actual_departure=actual, estimated_departure=estimated)


class FakeFlights:
    def __init__(self, flights=(), configured=True, error=None):
        self.flights, self.configured, self.error, self.calls = list(flights), configured, error, []

    def search(self, flight_number=None, dep_iata=None, arr_iata=None, limit=20):
        self.calls.append((dep_iata, limit))
        if self.error:
            raise self.error
        return self.flights


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    clock = {"now": NOW}
    monkeypatch.setattr(adp, "utcnow_naive", lambda: clock["now"])
    return clock


def delayed(n, minutes):
    return [flight(delay=minutes) for _ in range(n)]


# --- provider ---------------------------------------------------------------


def test_signal_averages_real_delays_and_counts_how_widespread_they_are():
    src = FakeFlights(delayed(6, 60) + delayed(4, 0))
    sig = AirportDelayProvider(src).get_signal("del")
    assert sig.airport == "DEL" and sig.sample_size == 10
    assert sig.average_delay_minutes == 36.0
    assert sig.delayed_share == 0.6
    assert sig.source == "live"
    assert src.calls == [("DEL", 20)]


def test_severity_is_deterministic_bounded_and_monotonic():
    def sev(avg, share):
        return AirportDelaySignal("X", 10, avg, share, NOW).severity_percent

    assert sev(0, 0) == 0
    assert sev(75, 1.0) == 100 and sev(500, 1.0) == 100
    assert sev(30, 0.5) < sev(60, 0.5) < sev(60, 0.9)
    assert sev(60, 0.5) == sev(60, 0.5)


def test_uses_actual_vs_scheduled_when_known_and_falls_back_to_provider_delay():
    s = datetime(2026, 6, 17, 6, 0, tzinfo=timezone.utc)
    flights = [flight(scheduled=s, actual=s + timedelta(minutes=50), delay=0)] * 3 + [flight(delay=10)] * 2
    sig = AirportDelayProvider(FakeFlights(flights)).get_signal("DEL")
    assert sig.average_delay_minutes == 34.0  # (3*50 + 2*10) / 5, not the stale delay=0


def test_early_departures_are_not_negative_delays():
    s = datetime(2026, 6, 17, 6, 0, tzinfo=timezone.utc)
    flights = [flight(scheduled=s, actual=s - timedelta(minutes=20))] * 5
    assert AirportDelayProvider(FakeFlights(flights)).get_signal("DEL").average_delay_minutes == 0


def test_mixed_naive_and_aware_times_do_not_crash_and_fall_back():
    aware = datetime(2026, 6, 17, 6, 0, tzinfo=timezone.utc)
    flights = [flight(scheduled=aware, actual=datetime(2026, 6, 17, 7, 0), delay=25)] * 5
    assert AirportDelayProvider(FakeFlights(flights)).get_signal("DEL").average_delay_minutes == 25


def test_too_few_samples_means_no_signal_not_a_guess():
    assert AirportDelayProvider(FakeFlights(delayed(4, 90))).get_signal("DEL") is None
    # Flights with no usable delay at all do not count as samples.
    assert AirportDelayProvider(FakeFlights([flight() for _ in range(9)])).get_signal("DEL") is None


def test_unconfigured_provider_and_blank_codes_never_call_out():
    src = FakeFlights(delayed(9, 30), configured=False)
    assert AirportDelayProvider(src).get_signal("DEL") is None
    ok = FakeFlights(delayed(9, 30))
    assert AirportDelayProvider(ok).get_signal("  ") is None
    assert ok.calls == [] and src.calls == []


def test_a_provider_failure_never_raises():
    assert AirportDelayProvider(FakeFlights(error=RuntimeError("quota exceeded"))).get_signal("DEL") is None


def test_results_are_cached_for_the_ttl_including_no_data(_clock):
    src = FakeFlights(delayed(9, 30))
    p = AirportDelayProvider(src, ttl_seconds=900)
    first = p.get_signal("DEL")
    assert p.get_signal("DEL") is first and len(src.calls) == 1
    _clock["now"] = NOW + timedelta(seconds=899)
    p.get_signal("DEL")
    assert len(src.calls) == 1
    _clock["now"] = NOW + timedelta(seconds=901)
    p.get_signal("DEL")
    assert len(src.calls) == 2

    empty = FakeFlights([])
    q = AirportDelayProvider(empty)
    q.get_signal("BOM"), q.get_signal("BOM"), q.get_signal("BOM")
    assert len(empty.calls) == 1, "no-data must be cached too, or a quiet airport burns the quota"


# --- engine ----------------------------------------------------------------


def _conn(available, **kw):
    return RiskEngine().connection_risk(
        edge_label="e", available_minutes=available, required_minutes=60, recommended_minutes=90,
        location="Delhi (DEL)", moment=datetime(2026, 6, 17, 12, 0), dependency_count=2, **kw,
    )


def test_pressure_raises_the_score_by_at_most_the_cap_and_explains_itself():
    base = _conn(75)
    hot = _conn(75, operational_pressure=100, operational_note="Live: DEL departures averaging 60 min late")
    assert base.risk_percent < hot.risk_percent <= base.risk_percent + OPERATIONAL_PRESSURE_MAX_POINTS + 1
    assert "Live: DEL departures averaging 60 min late" in hot.contributing_factors
    assert _conn(75, operational_pressure=40).risk_percent < hot.risk_percent


def test_zero_pressure_is_exactly_the_old_behaviour():
    assert _conn(75, operational_pressure=0) == _conn(75)


def test_pressure_never_pushes_a_score_across_its_band():
    assert _conn(120, operational_pressure=100).risk_percent <= 59  # meets the recommendation: never high
    assert _conn(40).risk_percent >= 60 and _conn(40, operational_pressure=100).risk_percent <= 100
    assert _conn(75).risk_level != "low"


# --- risk endpoint ----------------------------------------------------------

PLAN = {"destination": "Ladakh", "startDate": "2026-06-12", "interests": []}


def _planned_trip(client):
    return client.post("/api/planner/generate", json=PLAN).json()["trip"]["id"]


class StubProvider:
    def __init__(self, signal=None):
        self.signal, self.asked = signal, []

    def get_signal(self, code):
        self.asked.append(code)
        return self.signal


@pytest.fixture
def departing_soon(monkeypatch):
    """Pretend it is 04:00 on the return day: the Leh -> Delhi flight leaves at 07:00."""
    monkeypatch.setattr(risk_service, "utcnow_naive", lambda: datetime(2026, 6, 17, 4, 0))
    monkeypatch.setattr(get_settings(), "airport_risk_enabled", True)


def _risk(client, trip_id):
    return client.get(f"/api/trips/{trip_id}/risks").json()


def _return_card(body):
    return next((c for c in body["cards"] if "Leh → Delhi" in c["nodeLabel"] or c["nodeLabel"] == "Leh → Delhi"), None)


def test_a_live_airport_signal_raises_that_flights_connection_risk(client, monkeypatch, departing_soon):
    trip = _planned_trip(client)
    baseline = _risk(client, trip)
    sig = AirportDelaySignal("IXL", 12, 60.0, 0.8, datetime(2026, 6, 17, 4, 0))
    stub = StubProvider(sig)
    monkeypatch.setattr(risk_service, "_airport_provider", lambda: stub)

    boosted = _risk(client, trip)
    assert stub.asked == ["IXL"]
    assert boosted["score"]["connectionRisk"] > baseline["score"]["connectionRisk"]
    card = _return_card(boosted)
    assert card is not None and card["liveSignal"] == sig.description
    assert _return_card(baseline)["liveSignal"] is None


def test_without_a_signal_the_score_is_exactly_unchanged(client, monkeypatch, departing_soon):
    trip = _planned_trip(client)
    baseline = _risk(client, trip)
    monkeypatch.setattr(risk_service, "_airport_provider", lambda: StubProvider(None))
    assert _risk(client, trip) == baseline


def test_flag_off_means_the_provider_is_never_touched(client, monkeypatch, departing_soon):
    monkeypatch.setattr(get_settings(), "airport_risk_enabled", False)
    stub = StubProvider(AirportDelaySignal("IXL", 9, 90.0, 1.0, NOW))
    monkeypatch.setattr(risk_service, "_airport_provider", lambda: stub)
    trip = _planned_trip(client)
    assert all(c["liveSignal"] is None for c in _risk(client, trip)["cards"])
    assert stub.asked == []


def test_flights_that_are_not_about_to_depart_do_not_use_todays_airport_delays(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "airport_risk_enabled", True)
    monkeypatch.setattr(risk_service, "utcnow_naive", lambda: datetime(2026, 1, 1, 12, 0))  # months before the trip
    stub = StubProvider(AirportDelaySignal("IXL", 9, 90.0, 1.0, NOW))
    monkeypatch.setattr(risk_service, "_airport_provider", lambda: stub)
    trip = _planned_trip(client)
    assert all(c["liveSignal"] is None for c in _risk(client, trip)["cards"])
    assert stub.asked == []


def test_the_seeded_trip_is_unaffected_by_the_feature(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "airport_risk_enabled", True)
    stub = StubProvider(AirportDelaySignal("DEL", 9, 90.0, 1.0, NOW))
    monkeypatch.setattr(risk_service, "_airport_provider", lambda: stub)
    body = client.get("/api/trips/trip-ladakh-2025/risks").json()
    assert all(c["liveSignal"] is None for c in body["cards"])
    assert stub.asked == []  # 2025 flights are long gone


# --- the observation logger -----------------------------------------------------


def test_the_logger_records_exactly_what_the_engine_would_use(tmp_path, monkeypatch, capsys):
    import importlib.util
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "log_airport_signals.py"
    spec = importlib.util.spec_from_file_location("log_airport_signals", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    signal = AirportDelaySignal("DEL", 12, 40.0, 0.5, NOW)
    record = module.build_record(signal, NOW.replace(tzinfo=timezone.utc))
    assert record["airport"] == "DEL" and record["sampleSize"] == 12
    assert record["severityPercent"] == signal.severity_percent

    # Without a key it writes nothing and says so (never an invented observation).
    monkeypatch.setattr(module.live_providers, "registry", lambda: SimpleNamespace(flights=FakeFlights(configured=False)))
    out = tmp_path / "signals.jsonl"
    assert module.main(["DEL", "--out", str(out)]) == 1
    assert not out.exists() or out.read_text() == ""

    # With data it appends one JSON line per airport.
    monkeypatch.setattr(module.live_providers, "registry", lambda: SimpleNamespace(flights=FakeFlights(delayed(9, 30))))
    assert module.main(["DEL", "--out", str(out)]) == 0
    lines = out.read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["airport"] == "DEL"
