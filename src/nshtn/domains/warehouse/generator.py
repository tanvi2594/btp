"""Seeded instance generator for the warehouse stub."""

from __future__ import annotations

from pathlib import Path

from nshtn.config import Loaded, load_config
from nshtn.core.planner import TaskNetwork
from nshtn.core.tasks import TaskInstance
from nshtn.domains.warehouse.domain import Instance, WarehouseConfig
from nshtn.paths import domain_config_dir
from nshtn.seeding import Streams


def load(path: Path | None = None, *, strict_calibration: bool = False) -> Loaded[WarehouseConfig]:
    path = path or domain_config_dir("warehouse") / "warehouse.yaml"
    return load_config(path, WarehouseConfig, strict_calibration=strict_calibration)


def generate(cfg: WarehouseConfig, seed: int) -> Instance:
    rng = Streams(seed).get("generator")
    robots = [f"R{i + 1}" for i in range(cfg.robots)]
    shelves = [f"L{i + 1}" for i in range(cfg.shelves)]
    stations = [f"P{i + 1}" for i in range(cfg.stations)]
    n_orders = int(rng.integers(cfg.orders.min, cfg.orders.max + 1))
    orders = [f"O{i + 1}" for i in range(n_orders)]

    objects = {r: "robot" for r in robots} | {s: "shelf" for s in shelves} | {p: "station" for p in stations}
    objects |= {o: "order" for o in orders}
    facts: list[tuple[str, ...]] = []
    fluents: list[tuple[tuple[str, ...], float | int]] = []
    for r in robots:
        facts += [("robot_ok", r), ("robot_at", r, stations[0])]
        fluents += [(("load", r), 0), (("capacity", r), cfg.robot_capacity)]
    facts += [("station_up", p) for p in stations]
    n_item = 0
    for o in orders:
        for _ in range(int(rng.integers(cfg.lines_per_order.min, cfg.lines_per_order.max + 1))):
            n_item += 1
            item = f"I{n_item}"
            objects[item] = "item"
            facts += [("for_order", item, o), ("item_at", item, shelves[int(rng.integers(len(shelves)))])]
    return Instance(seed=seed, state_facts=facts, objects=objects, fluents=fluents, orders=orders)


def top_network(instance: Instance) -> TaskNetwork:
    """All orders in parallel, as W0 requires."""
    return TaskNetwork.parallel(*(TaskInstance.of("fulfil_order", o) for o in instance.orders))
