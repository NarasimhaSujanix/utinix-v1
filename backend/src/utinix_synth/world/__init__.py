"""The synthetic world: build it once from ``WorldConfig``; every database writer reads it.

    world = build_world(WorldConfig())          # ~1 s; histories are computed on demand
    for consumer, months in world.histories():  # ~50,000 x 27 months
        ...

``World.rng(...)`` gives writers their own deterministic random streams, so complaints, tickets,
leave and procurement records are the same on every run.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cache

from utinix_synth.world.config import WorldConfig
from utinix_synth.world.consumers import Consumer, Route, build_consumers
from utinix_synth.world.geography import Network, build_network
from utinix_synth.world.history import ConsumerMonth, add_months, consumer_history
from utinix_synth.world.staff import Employee, build_staff

__all__ = ["World", "WorldConfig", "build_world"]


@dataclass(frozen=True, slots=True)
class World:
    config: WorldConfig
    network: Network
    staff: tuple[Employee, ...]
    consumers: tuple[Consumer, ...]
    routes: tuple[Route, ...]
    _route_days: dict[str, int] = field(compare=False, hash=False, repr=False)
    _employees: dict[str, Employee] = field(compare=False, hash=False, repr=False)

    @property
    def now(self) -> datetime:
        return self.config.now

    @property
    def month_starts(self) -> tuple[date, ...]:
        first = date(*self.config.first_month, 1)
        return tuple(add_months(first, m) for m in range(self.config.months))

    def rng(self, *parts: object) -> random.Random:
        """A random stream that depends only on the seed and ``parts``."""
        return random.Random(":".join(str(p) for p in (self.config.seed, *parts)))

    def route_delay(self, route: str, month_index: int) -> int:
        """Days a route's walk starts late. Planted: the latest cycles in D3 run behind."""
        r = self.rng("route-delay", route, month_index)
        latest = month_index >= self.config.months - 4
        chance = 0.35 if latest and route.startswith("D3") else 0.06
        return r.randint(3, 9) if r.random() < chance else 0

    def history(self, consumer: Consumer) -> list[ConsumerMonth]:
        day = self._route_days[consumer.route] if consumer.route else 1
        return consumer_history(
            self.config.seed,
            consumer,
            first_month=date(*self.config.first_month, 1),
            months=self.config.months,
            reading_day=day,
            route_delay=self.route_delay,
        )

    def histories(self) -> Iterator[tuple[Consumer, list[ConsumerMonth]]]:
        for consumer in self.consumers:
            yield consumer, self.history(consumer)

    def employee(self, code: str) -> Employee:
        return self._employees[code]


@cache
def build_world(config: WorldConfig = WorldConfig()) -> World:  # noqa: B008 - frozen, hashable
    rng = random.Random(f"{config.seed}:world")
    network = build_network(rng)
    staff = build_staff(rng, network, config.staff, config.now.date())
    consumers, routes = build_consumers(
        rng,
        network=network,
        staff=staff,
        total=config.consumers,
        first_month=date(*config.first_month, 1),
        months=config.months,
    )
    return World(
        config,
        network,
        staff,
        consumers,
        routes,
        {r.code: r.reading_day for r in routes},
        {e.code: e for e in staff},
    )
