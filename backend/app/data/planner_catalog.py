"""Trip-planner catalogue: the template itineraries the planner can personalize.

Templates live as data in `planner_templates/*.json` (one file per destination), so
adding a destination is adding a file, not editing code. Each slot is one itinerary
node. Activity slots may carry `alternatives` - other experiences that fit the same
time window: the planner swaps one in to match a traveler's interests, and the
budget optimizer reuses the same alternatives as real cost-saving options.

What a template declares:
  * `origins`   cities the traveler can start from, with the flight cost each way;
  * `removable_days`   days that can be dropped to shorten the trip without breaking
                the route (listed in the order they are dropped), down to `min_days`;
  * `cost_note` where the numbers come from. Every cost is a template estimate in
                INR, not a live price, and coordinates are approximate (town or
                landmark level). Nothing here is a booking.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path


class PlanOptionError(ValueError):
    """The traveler asked for an origin or a trip length the template cannot do."""


@dataclass(frozen=True)
class Alternative:
    title: str
    location: str
    cost: float
    description: str
    tags: tuple[str, ...] = ()
    lat: float | None = None
    lng: float | None = None


@dataclass(frozen=True)
class Slot:
    category: str  # flight | transfer | hotel | activity | return
    title: str
    location: str
    day: int  # 1-based offset from the trip's start date
    start: str  # "HH:MM"
    end: str  # "HH:MM"
    cost: float
    description: str = ""
    tags: tuple[str, ...] = ()
    alternatives: tuple[Alternative, ...] = ()
    lat: float | None = None
    lng: float | None = None
    origin_code: str | None = None
    destination_code: str | None = None
    role: str | None = None  # "outbound" | "return": flight slots filled in from the chosen origin


@dataclass(frozen=True)
class Origin:
    city: str
    code: str
    outbound_cost: float
    return_cost: float
    default: bool = False


@dataclass(frozen=True)
class Airport:
    city: str
    airport: str
    code: str
    lat: float
    lng: float


@dataclass(frozen=True)
class Template:
    key: str
    display_name: str
    destination: str
    aliases: tuple[str, ...]
    arrival: Airport
    return_from: Airport
    origins: tuple[Origin, ...]
    removable_days: tuple[int, ...]
    min_days: int
    cost_note: str
    slots: tuple[Slot, ...]

    @property
    def length_days(self) -> int:
        return max(s.day for s in self.slots)

    @property
    def default_origin(self) -> Origin:
        return next((o for o in self.origins if o.default), self.origins[0])

    def find_origin(self, origin: str | None) -> Origin:
        if not origin or not origin.strip():
            return self.default_origin
        needle = origin.strip().lower()
        for candidate in self.origins:
            if needle in (candidate.city.lower(), candidate.code.lower()):
                return candidate
        supported = ", ".join(o.city for o in self.origins)
        raise PlanOptionError(f"{self.display_name} trips can start from: {supported}.")

    def resolve(self, origin: str | None = None, days: int | None = None) -> tuple[Origin, tuple[Slot, ...]]:
        """The slots for a chosen origin and trip length: flights filled in for that
        origin, and (to shorten) the template's removable days dropped, with later
        days renumbered so the route stays contiguous."""
        chosen = self.find_origin(origin)
        length = self.length_days
        target = length if days is None else days
        shortest = max(self.min_days, length - len(self.removable_days))
        if not shortest <= target <= length:
            raise PlanOptionError(
                f"{self.display_name} is planned as {shortest} to {length} days; {target} is not available."
            )
        dropped = set(self.removable_days[: length - target])

        slots: list[Slot] = []
        for slot in self.slots:
            if slot.day in dropped:
                continue
            new_day = slot.day - sum(1 for d in dropped if d < slot.day)
            if slot.role == "outbound":
                slot = replace(
                    slot,
                    title=f"{chosen.city} → {self.arrival.city}",
                    cost=chosen.outbound_cost,
                    origin_code=chosen.code,
                    destination_code=self.arrival.code,
                )
            elif slot.role == "return":
                slot = replace(
                    slot,
                    title=f"{self.return_from.city} → {chosen.city}",
                    cost=chosen.return_cost,
                    origin_code=self.return_from.code,
                    destination_code=chosen.code,
                )
            slots.append(replace(slot, day=new_day))
        return chosen, tuple(slots)


INTERESTS: tuple[str, ...] = ("Adventure", "Culture", "Food", "Nature", "Photography", "Relaxed")
TEMPLATE_DIR = Path(__file__).resolve().parent / "planner_templates"


def _alternative(data: dict) -> Alternative:
    return Alternative(
        title=data["title"], location=data["location"], cost=float(data["cost"]), description=data["description"],
        tags=tuple(data.get("tags", ())), lat=data.get("lat"), lng=data.get("lng"),
    )


def _slot(data: dict) -> Slot:
    return Slot(
        category=data["category"], title=data["title"], location=data["location"], day=int(data["day"]),
        start=data["start"], end=data["end"], cost=float(data["cost"]), description=data.get("description", ""),
        tags=tuple(data.get("tags", ())), alternatives=tuple(_alternative(a) for a in data.get("alternatives", ())),
        lat=data.get("lat"), lng=data.get("lng"), origin_code=data.get("origin_code"),
        destination_code=data.get("destination_code"), role=data.get("role"),
    )


def load_template(path: Path) -> Template:
    data = json.loads(path.read_text(encoding="utf-8"))
    template = Template(
        key=data["key"], display_name=data["display_name"], destination=data["destination"],
        aliases=tuple(data.get("aliases", ())), arrival=Airport(**data["arrival"]), return_from=Airport(**data["return_from"]),
        origins=tuple(Origin(city=o["city"], code=o["code"], outbound_cost=float(o["outbound_cost"]),
                             return_cost=float(o["return_cost"]), default=bool(o.get("default", False))) for o in data["origins"]),
        removable_days=tuple(data.get("removable_days", ())), min_days=int(data["min_days"]), cost_note=data["cost_note"],
        slots=tuple(_slot(s) for s in data["slots"]),
    )
    _validate(template, path.name)
    return template


def _validate(template: Template, filename: str) -> None:
    """Fail loudly at load time on a malformed template rather than producing a
    broken trip later."""
    problems = []
    if not template.origins:
        problems.append("no origins")
    roles = [s.role for s in template.slots if s.role]
    if roles != ["outbound", "return"]:
        problems.append(f"needs exactly one outbound then one return flight slot, found {roles}")
    days = sorted({s.day for s in template.slots})
    if days != list(range(1, len(days) + 1)):
        problems.append(f"days must be contiguous from 1, found {days}")
    if any(d not in days or d in (1, len(days)) for d in template.removable_days):
        problems.append("removable_days must be middle days of the template")
    if template.min_days > len(days):
        problems.append("min_days exceeds the template length")
    for slot in template.slots:
        if slot.category not in ("flight", "transfer", "hotel", "activity", "return"):
            problems.append(f"unknown category {slot.category!r}")
        if slot.start >= slot.end:
            problems.append(f"{slot.title or slot.role}: starts at or after it ends")
    if problems:
        raise ValueError(f"Invalid planner template {filename}: " + "; ".join(problems))


def _load_all() -> tuple[Template, ...]:
    return tuple(load_template(p) for p in sorted(TEMPLATE_DIR.glob("*.json")))


TEMPLATES: tuple[Template, ...] = _load_all()


def find_template(destination: str) -> Template | None:
    needle = destination.strip().lower()
    for template in TEMPLATES:
        if needle == template.key or needle in template.aliases:
            return template
    return None


def _all_options():
    """(slot, [(title, option)]) where option is the default or an alternative."""
    for template in TEMPLATES:
        for slot in template.slots:
            if slot.category != "activity":
                continue
            defaults = Alternative(slot.title, slot.location, slot.cost, slot.description, slot.tags, slot.lat, slot.lng)
            yield slot, [defaults, *slot.alternatives]


def option_details(title: str) -> Alternative | None:
    """Everything needed to switch a booking to the activity called `title`."""
    for _slot_, options in _all_options():
        for option in options:
            if option.title == title:
                return option
    return None


def options_for_title(title: str) -> tuple[Slot, list[tuple[str, float]]] | None:
    """If `title` is the default or an alternative of some catalogue activity, return
    that slot and every OTHER way to fill it as (title, cost) pairs. Used by the
    budget optimizer to find real swaps for a node by name."""
    for slot, options in _all_options():
        if any(o.title == title for o in options):
            return slot, [(o.title, o.cost) for o in options if o.title != title]
    return None


# Kept for callers that imported the original single template.
LADAKH = next(t for t in TEMPLATES if t.key == "ladakh")
