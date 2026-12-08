"""Benchmark report for SafarSathi propagation and Ladakh recovery generation.

Measures:
  1. PropagationEngine.propagate() across synthetic DAGs of 10, 50, 200, and 1,000 nodes.
  2. RecoveryEngine.generate_plans() on the seeded Ladakh itinerary after a 180-minute
     delay on the Mumbai -> Delhi flight (bom-del).

Runs each case 20 times and prints median and p95 latencies in milliseconds along with
the host machine specifications.
"""

from __future__ import annotations

import ctypes
import math
import os
import platform
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database.base import Base  # noqa: E402
from app.database.seed import LADAKH_TRIP_ID, seed_if_empty  # noqa: E402
from app.engines.benchmark import generate_synthetic_itinerary_dag  # noqa: E402
from app.engines.propagation_engine import PropagationEngine  # noqa: E402
from app.engines.recovery_engine import RecoveryEngine  # noqa: E402
from app.engines.types import EngineEdge, EngineNode  # noqa: E402
from app.providers.mock_activity_provider import MockActivityProvider  # noqa: E402
from app.providers.mock_flight_provider import MockFlightProvider  # noqa: E402
from app.providers.mock_hotel_provider import MockHotelProvider  # noqa: E402
from app.providers.mock_transfer_provider import MockTransferProvider  # noqa: E402
from app.repositories.node_repository import NodeRepository  # noqa: E402
from app.services.converters import to_engine_edge, to_engine_node  # noqa: E402

ITERATIONS = 20
NODE_COUNTS = (10, 50, 200, 1000)

DEFAULT_PREFERENCES = {
    "costVsSpeed": 50,
    "disruptionVsComfort": 50,
    "recoveryPriorities": {
        "minimizeCost": False,
        "minimizeTime": False,
        "minimizeDisruption": True,
        "maximizeComfort": False,
    },
}


def _total_ram_gb() -> str:
    if sys.platform == "win32":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            return f"{mem.ullTotalPhys / (1024 ** 3):.2f} GiB"
    elif Path("/proc/meminfo").exists():
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                return f"{kb / (1024 ** 2):.2f} GiB"
    return "unknown"


def _windows_cpu_name() -> str:
    if sys.platform != "win32":
        return platform.processor() or "unknown"
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        )
        name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        return str(name).strip()
    except OSError:
        return platform.processor() or "unknown"


def _percentile_95(sorted_samples: list[float]) -> float:
    idx = min(len(sorted_samples) - 1, math.ceil(0.95 * len(sorted_samples)) - 1)
    return sorted_samples[idx]


def _summarize(samples_ms: list[float]) -> tuple[float, float, float, float]:
    ordered = sorted(samples_ms)
    return (
        statistics.median(ordered),
        _percentile_95(ordered),
        ordered[0],
        ordered[-1],
    )


def _build_synthetic_engine_graph(num_nodes: int) -> tuple[list[EngineNode], list[EngineEdge]]:
    node_ids, edge_pairs = generate_synthetic_itinerary_dag(num_nodes, branching_factor=2)
    base = datetime(2025, 9, 12, 6, 0)
    categories = ("flight", "transfer", "hotel", "activity")

    nodes: list[EngineNode] = []
    for idx, nid in enumerate(node_ids):
        start = base + timedelta(minutes=90 * idx)
        end = start + timedelta(minutes=60)
        cat = categories[idx % len(categories)]
        nodes.append(
            EngineNode(
                id=nid,
                category=cat,
                title=f"Booking {idx}",
                location=f"City {idx % 10}",
                scheduled_start=start,
                scheduled_end=end,
                flexible=(cat in ("transfer", "hotel")),
                cost=2500.0,
                refundable=True,
                refund_percentage=0.5,
                cancellation_deadline_hours=24,
                provider="BenchmarkProvider",
                confirmation=f"BM-{idx:04d}",
            )
        )

    edges = [
        EngineEdge(
            id=f"e_{idx:04d}",
            source=src,
            target=dst,
            dependency_type="hard" if idx % 2 == 0 else "soft",
            min_buffer_minutes=30,
        )
        for idx, (src, dst) in enumerate(edge_pairs)
    ]
    return nodes, edges


def _load_seeded_ladakh_graph() -> tuple[list[EngineNode], list[EngineEdge]]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        seed_if_empty(db)
        repo = NodeRepository(db)
        nodes = [to_engine_node(n) for n in repo.list_for_trip(LADAKH_TRIP_ID)]
        edges = [to_engine_edge(e) for e in repo.list_edges_for_trip(LADAKH_TRIP_ID)]
    engine.dispose()
    return nodes, edges


def main() -> None:
    print("SafarSathi Engine Benchmark Report")
    print("=" * 72)
    print(f"OS:           {platform.platform()}")
    print(f"Architecture: {platform.machine()}")
    print(f"CPU:          {_windows_cpu_name()} ({os.cpu_count()} logical cores)")
    print(f"RAM:          {_total_ram_gb()}")
    print(f"Python:       {sys.version.split()[0]}")
    print(f"Iterations:   {ITERATIONS} per case")
    print()

    propagation_engine = PropagationEngine()
    print(f"{'Case':<34} {'Edges':>7} {'Median (ms)':>13} {'p95 (ms)':>11} {'Min (ms)':>10} {'Max (ms)':>10}")
    print("-" * 89)

    for count in NODE_COUNTS:
        nodes, edges = _build_synthetic_engine_graph(count)
        samples: list[float] = []
        for _ in range(ITERATIONS):
            t0 = perf_counter()
            result = propagation_engine.propagate(
                nodes=nodes,
                edges=edges,
                disrupted_node_id=nodes[0].id,
                disruption_type="flight-delay",
                delay_minutes=120,
                detected_at=nodes[0].scheduled_start,
            )
            elapsed_ms = (perf_counter() - t0) * 1000.0
            assert len(result.sequence) == count
            samples.append(elapsed_ms)

        med, p95, lo, hi = _summarize(samples)
        print(f"{f'Propagation ({count} nodes)':<34} {len(edges):>7} {med:>13.3f} {p95:>11.3f} {lo:>10.3f} {hi:>10.3f}")

    ladakh_nodes, ladakh_edges = _load_seeded_ladakh_graph()
    detected_at = datetime(2025, 9, 12, 6, 30)
    prop = propagation_engine.propagate(
        nodes=ladakh_nodes,
        edges=ladakh_edges,
        disrupted_node_id="bom-del",
        disruption_type="flight-delay",
        delay_minutes=180,
        detected_at=detected_at,
    )
    recovery_engine = RecoveryEngine(
        flight_provider=MockFlightProvider(),
        hotel_provider=MockHotelProvider(),
        activity_provider=MockActivityProvider(),
        transfer_provider=MockTransferProvider(),
    )

    recovery_samples: list[float] = []
    plan_count = 0
    for _ in range(ITERATIONS):
        t0 = perf_counter()
        plans = recovery_engine.generate_plans(
            nodes=ladakh_nodes,
            edges=ladakh_edges,
            impacts=prop.impacts,
            disrupted_node_id="bom-del",
            disruption_type="flight-delay",
            delay_minutes=180,
            detected_at=detected_at,
            preferences=DEFAULT_PREFERENCES,
        )
        elapsed_ms = (perf_counter() - t0) * 1000.0
        assert len(plans) > 0
        plan_count = len(plans)
        recovery_samples.append(elapsed_ms)

    med, p95, lo, hi = _summarize(recovery_samples)
    print(
        f"{f'Ladakh recovery ({len(ladakh_nodes)}n, {plan_count} plans)':<34} "
        f"{len(ladakh_edges):>7} {med:>13.3f} {p95:>11.3f} {lo:>10.3f} {hi:>10.3f}"
    )


if __name__ == "__main__":
    main()
