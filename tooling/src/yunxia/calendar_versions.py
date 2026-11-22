"""YunXia calendar identifiers, expressed in the Asia/Shanghai civil calendar."""
from datetime import date, datetime, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .common import CatalogError


_FORMAT = re.compile(r'([0-9]{4})\.([0-9]{2})\.([0-9]{2})(?:-(draft|rc)\.([1-9][0-9]*))?')


def now():
    return datetime.now(timezone.utc)


def delivery_times_in_order(frozen, delivered, verified, method):
    """Allow GitHub's whole-second precision only for the channel observation."""
    earliest = frozen
    if method == 'github-release' and delivered.microsecond == 0:
        earliest = frozen.replace(microsecond=0)
    return frozen <= verified and earliest <= delivered <= verified


def instant(value, *, code='CALENDAR_TIME_INVALID', paths=None):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is None:
            raise ValueError
        return stamp.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        raise CatalogError(code, paths) from None


def day(instant=None):
    instant = now() if instant is None else instant
    if not isinstance(instant, datetime) or instant.tzinfo is None or instant.utcoffset() is None:
        raise CatalogError('CALENDAR_TIME_INVALID')
    try:
        local = instant.astimezone(ZoneInfo('Asia/Shanghai'))
    except ZoneInfoNotFoundError:
        raise CatalogError('CALENDAR_TIMEZONE_UNAVAILABLE', ['Asia/Shanghai']) from None
    except (ValueError, OverflowError):
        raise CatalogError('CALENDAR_TIME_INVALID') from None
    return local.date().isoformat().replace('-', '.')


def parse(version, stage):
    """Return the day and optional integer sequence; reject noncanonical spelling."""
    match = _FORMAT.fullmatch(version) if isinstance(version, str) else None
    if match and (match[4] or 'release') == stage:
        try:
            return date(int(match[1]), int(match[2]), int(match[3])), int(match[5]) if match[5] else None
        except (ValueError, OverflowError):
            pass
    raise CatalogError('INVALID_CALENDAR_VERSION', [str(version)])


def next_snapshot(versions, stage, instant):
    prefix = f'{day(instant)}-{stage}.'
    highest = 0
    for version in versions:
        if version.startswith(prefix) and re.fullmatch(r'[1-9][0-9]*', version[len(prefix):]):
            highest = max(highest, parse(version, stage)[1])
    return prefix + str(highest + 1)
