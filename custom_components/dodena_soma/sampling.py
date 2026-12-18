"""Sparse timeseries policy, independent of HA and SQL."""
from datetime import timezone

# A separate unit marker represents a missing state in the existing NOT NULL
# schema. Its numeric payload is never returned as a health measurement.
GAP = '__soma_missing__'
DAILY = {
    'sensor.total_steps', 'sensor.total_distance_mtr', 'sensor.active_time',
    'sensor.total_kilocalories', 'sensor.active_kilocalories',
    'sensor.remaining_kilocalories', 'sensor.sedentary_time',
    'sensor.vigorous_intensity', 'sensor.body_battery_charged',
    'sensor.body_battery_drained', 'sensor.body_battery_lowest',
    'sensor.body_battery_highest', 'sensor.fitness_bb_tagesminimum',
    'sensor.fitness_bb_tagesmaximum',
}


def daily(metric):
    return metric in DAILY or metric.startswith('sensor.yazio_')


def local_date(stamp, tz):
    return stamp.replace(tzinfo=timezone.utc).astimezone(tz).date()


def changes(now, previous, values):
    """previous: metric -> (UTC naive stamp, value, unit).
    values: metric -> (value, unit), including (None, '') for missing states.
    Daily counters get an observed daily first point and late-day final point.
    """
    out = []
    stamp = now.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    for metric, (value, unit) in values.items():
        old = previous.get(metric)
        if old and old[0] > stamp:
            continue  # clock rollback; do not corrupt the historical ordering
        if value is None:
            if old and old[2] != GAP:
                out.append((metric, stamp, 0, GAP))
            continue
        changed = not old or old[1:] != (value, unit)
        boundary = daily(metric) and (
            not old or local_date(old[0], now.tzinfo) != now.date()
            or (now.hour == 23 and now.minute >= 55
                and old[0].replace(tzinfo=timezone.utc).astimezone(now.tzinfo).hour * 60
                    + old[0].replace(tzinfo=timezone.utc).astimezone(now.tzinfo).minute < 1435)
        )
        if changed or boundary:
            out.append((metric, stamp, value, unit))
    return out


def legacy_interior(stamp, earlier, later, tz):
    """Keep the first and last observation of every same-day legacy run."""
    return local_date(earlier, tz) == local_date(stamp, tz) == local_date(later, tz)
