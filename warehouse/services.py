"""Stock operations and occupancy history. Views stay thin; the rules live here."""
from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import STORAGE_LOCATIONS, Operation, Pallet


class StockConflict(Exception):
    """The request was valid but the warehouse changed underneath it (another session)."""


def load_pallet(user, data):
    """Palletize at A1 and move to the destination in one transaction."""
    now = timezone.now()
    try:
        with transaction.atomic():
            pallet = Pallet.objects.create(**data, loaded_at=now, loaded_by=user)
            Operation.objects.create(
                kind=Operation.Kind.LOAD, pallet=pallet, location=pallet.location, user=user, created_at=now
            )
    except IntegrityError:
        # The serializer checked first; this only fires if another session won a race.
        raise StockConflict("Another session just stored a pallet that conflicts with this one. Refresh and retry.")
    return pallet


def unload_location(user, location):
    """Return the pallet at `location` to A1; it leaves stock immediately."""
    now = timezone.now()
    with transaction.atomic():
        pallet = Pallet.objects.filter(status=Pallet.Status.STORED, location=location).first()
        if pallet is None:
            raise StockConflict(f"{location} is already empty.")
        # Conditional update: if two sessions unload at once, only one row changes.
        changed = Pallet.objects.filter(pk=pallet.pk, status=Pallet.Status.STORED).update(
            status=Pallet.Status.UNLOADED, unloaded_at=now, unloaded_by=user
        )
        if not changed:
            raise StockConflict(f"{location} was unloaded by another session.")
        Operation.objects.create(
            kind=Operation.Kind.UNLOAD, pallet=pallet, location=location, user=user, created_at=now
        )
    pallet.refresh_from_db()
    return pallet


def daily_occupancy(days=7, now=None):
    """Occupied/free storage at the end of each of the last `days` calendar days (server time zone).

    Past days use 23:59:59.999999 local time; today uses `now`, so today's point equals the live map.
    Derived from pallet loaded_at/unloaded_at, so history and current state can never disagree.
    """
    now = now or timezone.now()
    today = timezone.localdate(now)
    tz = timezone.get_current_timezone()
    first_day = today - timedelta(days=days - 1)
    window_start = timezone.make_aware(datetime.combine(first_day, time.min), tz)
    # shortcut: loads the window's pallets into Python; fine for a 24-slot floor,
    # move to a SQL aggregate or a nightly snapshot table if history grows large.
    pallets = list(
        Pallet.objects.filter(loaded_at__lte=now)
        .exclude(unloaded_at__lt=window_start)
        .values_list("loaded_at", "unloaded_at")
    )
    capacity = len(STORAGE_LOCATIONS)
    points = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        cutoff = now if day == today else timezone.make_aware(datetime.combine(day, time.max), tz)
        occupied = sum(1 for loaded, unloaded in pallets if loaded <= cutoff and (unloaded is None or unloaded > cutoff))
        points.append({"date": day.isoformat(), "occupied": occupied, "free": capacity - occupied})
    return points
