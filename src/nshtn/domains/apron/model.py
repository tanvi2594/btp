"""Static lookups shared by the apron domain, generator and binders: unit ownership
roles, road-graph travel times and stand preference order."""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from nshtn.domains.apron.config import ApronConfig

UNIT_FLEETS = (
    "tug",
    "belt_loader",
    "high_loader",
    "baggage_tractor",
    "hydrant_dispenser",
    "bowser",
    "catering_highlift",
    "apron_bus",
    "passenger_stairs",
    "ambulift",
)
FUELLERS = ("hydrant_dispenser", "bowser")  # fleets that can fuel an aircraft
# which organisation supplies each fleet to a turnaround; "handler" means the visit's handler
FLEET_SUPPLIER = {
    "tug": "handler",
    "belt_loader": "handler",
    "high_loader": "handler",
    "baggage_tractor": "handler",
    "hydrant_dispenser": "FUEL",
    "bowser": "FUEL",
    "catering_highlift": "CAT",
    "apron_bus": "APT",
    "passenger_stairs": "handler",
    "ambulift": "APT",
}
REMOTE_ACCESS_FLEETS = ("passenger_stairs",)  # without stairs only own-airstair types can use remote stands


def shortest_paths(nodes: list[str], edges: list[tuple[str, str, float]]) -> dict[str, dict[str, float]]:
    adjacency: dict[str, list[tuple[str, float]]] = {n: [] for n in nodes}
    for a, b, w in edges:
        adjacency[a].append((b, w))
        adjacency[b].append((a, w))
    result: dict[str, dict[str, float]] = {}
    for source in nodes:
        dist = {source: 0.0}
        queue = [(0.0, source)]
        while queue:
            d, node = heapq.heappop(queue)
            if d > dist.get(node, float("inf")):
                continue
            for nxt, w in adjacency[node]:
                if d + w < dist.get(nxt, float("inf")):
                    dist[nxt] = d + w
                    heapq.heappush(queue, (d + w, nxt))
        result[source] = dist
    return result


@dataclass
class ApronModel:
    cfg: ApronConfig
    travel: dict[str, dict[str, float]] = field(init=False)
    location_node: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        infra = self.cfg.infrastructure
        self.travel = shortest_paths(infra.road_nodes, [(e.a, e.b, e.travel_s) for e in infra.road_edges])
        self.location_node = {s.id: s.road_node for s in infra.stands}
        self.location_node |= {depot_id(org): node for org, node in infra.depots.items()}

    def travel_s(self, location_a: str, location_b: str) -> float:
        return self.travel[self.location_node[location_a]].get(self.location_node[location_b], float("inf"))

    def remote_service_possible(self, type_id: str) -> bool:
        present = {f.id for f in self.cfg.fleets.fleets}
        return self.cfg.type(type_id).own_airstair or any(f in present for f in REMOTE_ACCESS_FLEETS)

    def stand_preference(self, type_id: str) -> list[str]:
        """Candidate stands in preference order: contact before remote, smallest fitting
        stand first; remote only for types that can be served there."""
        from nshtn.domains.apron.rules import stand_compatibility

        order = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5}
        candidates = []
        for s in self.cfg.infrastructure.stands:
            if stand_compatibility(self.cfg, type_id, s.id) is not None:
                continue
            if s.kind == "remote" and not self.remote_service_possible(type_id):
                continue
            candidates.append((s.kind != "contact", order[s.max_code], s.id))
        return [sid for *_, sid in sorted(candidates)]


def depot_id(org: str) -> str:
    return f"DEP_{org}"
