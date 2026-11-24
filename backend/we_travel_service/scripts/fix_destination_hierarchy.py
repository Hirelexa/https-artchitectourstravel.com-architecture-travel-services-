"""
Destination hierarchy + Tours/Trips separation (client feedback 23/11 §8.2, §8.3).

The Tours website must follow Country → City → Tour, and Tours and Trips
destinations must be managed independently. Audit of production data
(2026-11-23) found:

  * "both" destinations (e.g. Seville) — one record shared by both sites, so
    content and the Featured flag could not differ per site, and the Tours
    Destinations page (which lists only `tours` records) did not show it
    ("Seville → 0 cities found").
  * Destinations whose `country` is the city name (Seville → "Seville").
  * 19 tours with no destination (city) link and 22 tours linked to a *Trips*
    destination (Hong Kong, Dubai, Venice, New York, Marseille…), which the
    Tours site does not list — those tours could not be reached through the
    destination navigation.

What it does (SAFE BY DEFAULT — dry run unless --apply):
  1. Splits every `both` destination into two records: the original becomes
     `tours` (keeps its slug, so Tours URLs do not change) and a copy becomes
     `trips` (slug `<slug>-trip`); trips (tripType != tour) are re-linked to
     the copy. Each site's content/featured flag is then independent.
  2. Corrects `country` on records where it holds the city name.
  3. Links every tour (trip_metadata.tripType == "tour") to the Tours
     destination of its city (name match with aliases such as
     Copenhague → Copenhagen, newdelhi → New Delhi, Tacubaya → Mexico City).
     Cities with no Tours destination are reported; with --create-missing a
     Tours destination is created for them (name, country, continent; the
     description must then be written in the Admin Portal).
  4. Writes a CSV report and, with --apply, a JSON backup before committing.

Usage (repository root, service .env / DATABASE_URL):
  python -m backend.we_travel_service.scripts.fix_destination_hierarchy
  python -m backend.we_travel_service.scripts.fix_destination_hierarchy --apply
  python -m backend.we_travel_service.scripts.fix_destination_hierarchy --apply --create-missing
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent


def norm(value: Optional[str]) -> str:
    s = unicodedata.normalize("NFD", value or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


# Tour `destination` strings → canonical Tours city name.
CITY_ALIASES: Dict[str, str] = {
    "copenhague": "Copenhagen",
    "copenhague dinamarca": "Copenhagen",
    "newdelhi": "New Delhi",
    "new delhi": "New Delhi",
    "sidney": "Sydney",
    "sydney": "Sydney",
    "brasilia": "Brasilia",
    "tacubaya": "Mexico City",
    "tlatelolco": "Mexico City",
    "ciudad de mexico": "Mexico City",
    "cdmx": "Mexico City",
    "sevilla": "Seville",
    "londres": "London",
    "lisboa": "Lisbon",
    "nueva york": "New York",
    "new york city": "New York",
    "nyc": "New York",
    "venecia": "Venice",
    "venezia": "Venice",
    "marsella": "Marseille",
    "malaga": "Malaga",
    "cancun": "Cancun",
}

# City → (country, continent as used by the Tours site).
CITY_COUNTRY: Dict[str, tuple] = {
    "Seville": ("Spain", "Europe"),
    "Granada": ("Spain", "Europe"),
    "Benidorm": ("Spain", "Europe"),
    "Barcelona": ("Spain", "Europe"),
    "Madrid": ("Spain", "Europe"),
    "Milan": ("Italy", "Europe"),
    "Venice": ("Italy", "Europe"),
    "Marseille": ("France", "Europe"),
    "Budapest": ("Hungary", "Europe"),
    "Utrecht": ("Netherlands", "Europe"),
    "Copenhagen": ("Denmark", "Europe"),
    "Hong Kong": ("China", "Asia"),
    "Tokyo": ("Japan", "Asia"),
    "Dubai": ("United Arab Emirates", "Middle East"),
    "Buenos Aires": ("Argentina", "South America"),
    "Recife": ("Brazil", "South America"),
    "Brasilia": ("Brazil", "South America"),
    "New York": ("United States", "North & Central America"),
    "Mexico City": ("Mexico", "North & Central America"),
    "Guanajuato": ("Mexico", "North & Central America"),
    "Zacatecas": ("Mexico", "North & Central America"),
    "Cancun": ("Mexico", "North & Central America"),
    "Sydney": ("Australia", "Oceania"),
    "New Delhi": ("India", "Asia"),
    "Cape Town": ("South Africa", "Africa"),
}


def slugify(value: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", norm(value))).strip("-")


def trip_meta(trip) -> dict:
    raw = trip.trip_metadata
    if not raw:
        return {}
    try:
        return json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--create-missing", action="store_true", help="create Tours destinations for unmatched cities")
    ap.add_argument("--report", default=str(HERE / "fix-destination-hierarchy-report.csv"))
    args = ap.parse_args(argv)

    sys.path.insert(0, str(HERE.parents[2]))
    from backend.we_travel_service.app.db_config import SessionLocal  # noqa: E402
    from backend.we_travel_service.app import models  # noqa: E402

    db = SessionLocal()
    report: List[dict] = []
    backup: List[dict] = []

    def snap(obj, kind):
        backup.append({"kind": kind, "id": obj.id, **{c.name: getattr(obj, c.name) for c in obj.__table__.columns}})

    destinations = db.query(models.Destination).all()
    slugs = {d.slug for d in destinations if d.slug}

    # 1. split "both"
    for dest in [d for d in destinations if (d.destination_type or "") == "both"]:
        snap(dest, "destination")
        new_slug = f"{dest.slug}-trip" if dest.slug else None
        while new_slug and new_slug in slugs:
            new_slug += "-x"
        clone = models.Destination(
            id=str(uuid.uuid4()),
            slug=new_slug,
            name=dest.name,
            country=dest.country,
            region=dest.region,
            description=dest.description,
            cover_image=dest.cover_image,
            is_featured=dest.is_featured,
            destination_type="trips",
            latitude=dest.latitude,
            longitude=dest.longitude,
        )
        dest.destination_type = "tours"
        db.add(clone)
        slugs.add(new_slug)
        moved = 0
        for trip in db.query(models.Trip).filter(models.Trip.destination_id == dest.id).all():
            if (trip_meta(trip).get("tripType") or "trip") != "tour":
                snap(trip, "trip")
                trip.destination_id = clone.id
                moved += 1
        report.append({"action": "split_both", "target": dest.slug, "detail": f"tours keeps {dest.slug}; trips copy {new_slug}; {moved} trips relinked"})
        destinations.append(clone)

    # 2. country == city name
    for dest in destinations:
        if (dest.destination_type or "tours") == "trips":
            continue
        fix = CITY_COUNTRY.get(dest.name or "")
        if fix and norm(dest.country) == norm(dest.name):
            if not any(b.get("id") == dest.id for b in backup):
                snap(dest, "destination")
            report.append({"action": "fix_country", "target": dest.slug, "detail": f"{dest.country!r} → {fix[0]!r}"})
            dest.country = fix[0]
            if not dest.region:
                dest.region = fix[1]
        elif norm(dest.country) == norm(dest.name):
            report.append({"action": "review_country_level_record", "target": dest.slug, "detail": f"name and country are both {dest.name!r} (country-level page, not a city) — review"})

    # 3. link tours to their Tours city
    tours_by_name: Dict[str, models.Destination] = {}
    for dest in destinations:
        if (dest.destination_type or "tours") == "tours" and dest.name:
            tours_by_name.setdefault(norm(dest.name), dest)
    by_id = {d.id: d for d in destinations}

    for trip in db.query(models.Trip).all():
        if (trip_meta(trip).get("tripType") or "") != "tour":
            continue
        current = by_id.get(trip.destination_id) if trip.destination_id else None
        if current and (current.destination_type or "tours") == "tours":
            continue
        raw_city = trip.destination or (current.name if current else "") or ""
        city = CITY_ALIASES.get(norm(raw_city), raw_city.strip().title() if raw_city.islower() else raw_city.strip())
        target = tours_by_name.get(norm(city))
        if not target and args.create_missing and city:
            country, continent = CITY_COUNTRY.get(city, (current.country if current else "", None))
            slug = slugify(city)
            while slug in slugs:
                slug += "-tours"
            # Seed from the Trips record of the same city when there is one (a
            # starting point only — the two records are independent afterwards).
            seed = current if (current and norm(current.name) == norm(city)) else None
            target = models.Destination(
                id=str(uuid.uuid4()), slug=slug, name=city, country=country or "",
                region=continent or (seed.region if seed else None),
                description=(seed.description if seed else "") or "",
                cover_image=seed.cover_image if seed else None,
                latitude=seed.latitude if seed else None,
                longitude=seed.longitude if seed else None,
                is_featured=False, destination_type="tours",
            )
            db.add(target)
            slugs.add(slug)
            tours_by_name[norm(city)] = target
            by_id[target.id] = target
            report.append({
                "action": "create_tours_destination",
                "target": slug,
                "detail": f"{city}, {country} — "
                + ("content copied from the Trips record, review it" if seed else "write its description")
                + " in the Admin Portal",
            })
        if target:
            snap(trip, "trip")
            report.append({
                "action": "link_tour",
                "target": trip.slug,
                "detail": f"{(current.name + ' [' + (current.destination_type or '') + ']') if current else 'no city'} → {target.name} [tours], country {target.country}",
            })
            trip.destination_id = target.id
            trip.destination = target.name
        else:
            report.append({"action": "UNRESOLVED_tour", "target": trip.slug, "detail": f"city {raw_city!r}: no Tours destination (re-run with --create-missing)"})

    with open(args.report, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["action", "target", "detail"])
        w.writeheader()
        w.writerows(report)
    for row in report:
        print(f"{row['action']:<28} {row['target']:<60} {row['detail']}")
    print(f"\nReport: {args.report}")

    if args.apply:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (HERE / "backups").mkdir(exist_ok=True)
        (HERE / "backups" / f"destination-hierarchy-{stamp}.json").write_text(json.dumps(backup, default=str), "utf-8")
        db.commit()
        print(f"Applied. Backup: backups/destination-hierarchy-{stamp}.json")
    else:
        db.rollback()
        print("Dry run — nothing written. Re-run with --apply.")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
