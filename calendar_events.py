"""Occurrences réglementaires calculées depuis la date d’origine."""

from calendar import monthrange
from datetime import date, timedelta


def next_event(event, today):
    start = date.fromisoformat(event["date"])
    recurrence = event.get("recurrence")
    if start >= today:
        return event
    if not recurrence:
        return None
    interval = recurrence["interval"]
    unit = recurrence["unit"]
    if unit == "semaine":
        days = 7 * interval
        cycles = ((today - start).days + days - 1) // days
        due = start + timedelta(days=cycles * days)
    else:
        step = interval * (12 if unit == "année" else 1)
        origin = start.year * 12 + start.month - 1
        cycles = (today.year * 12 + today.month - 1 - origin) // step

        def occurrence(cycle):
            year, month = divmod(origin + cycle * step, 12)
            return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))

        due = occurrence(cycles)
        if due < today:
            due = occurrence(cycles + 1)
    return {**event, "date": due.isoformat()}


def offer_end_events(records):
    from domain import offer_status

    events = []
    for record in records:
        offer = record["data"]
        _, end = offer_status(
            {
                **offer,
                "grids": [
                    grid for grid in offer["grids"] if grid["status"] != "Brouillon"
                ],
            }
        )
        if end:
            events.append(
                {
                    "date": end,
                    "name": offer["name"],
                    "scope": offer["code"],
                    "source": "",
                    "type": "Fin d’offre",
                }
            )
    return events


def annual_events(events, year):
    first = date(year, 1, 1)
    last = date(year, 12, 31)
    for event in events:
        item = next_event(event, first)
        while item and date.fromisoformat(item["date"]) <= last:
            yield {**item, "type": item.get("type", "Événement réglementaire")}
            if not event.get("recurrence"):
                break
            day = date.fromisoformat(item["date"])
            if day == last:
                break
            item = next_event(event, day + timedelta(days=1))
