"""Live Calendar (Google Calendar CLI, iCal .ics feeds, macOS Calendar.app, REST API),
Google Docs Tasks, and Apps Script Status Log synchronization for DailyDash TUI.
"""

from __future__ import annotations

import datetime
import html
import json
import math
import os
import platform
import re
import shutil
import subprocess
from typing import Any
from zoneinfo import ZoneInfo

import httpx

SHARED_SHOPPING_TASKS_DOC_ID = "1Eq83UhagQoYmPsa1FgzG-nOhEATU6Hld-0CTZIH3BaY"
APPS_SCRIPT_STATUS_DOC_ID = "1K35_qv3yVfncwUodoX-FFTxcB01fscgHzE_cm6MFMFs"
EDDIES_LIST_CALENDAR_ID = "7f164564ec48502c01792e06368ac9da34d58437f13c7d8a5f617a9e007bfe7c@group.calendar.google.com"

DEFAULT_CALENDARS: list[tuple[str, str]] = [
    ("mjalexja@gmail.com", "Family"),
    ("amarchev91@gmail.com", "Personal"),
    ("marchevskiy@google.com", "Work"),
    ("bsluuk01fgq0b4pnilh7cokh02i1s7o0@import.calendar.google.com", "Hockey"),
    ("avv0m5q0qdejhoq2f3fpqq6epqoei0k8@import.calendar.google.com", "Hockey"),
]

NOISE_EVENT_SUBSTRINGS: tuple[str, ...] = (
    "your benchapp calendar link changed",
)

ICS_WEEKDAY_MAP: dict[str, int] = {
    "MO": 0,
    "TU": 1,
    "WE": 2,
    "TH": 3,
    "FR": 4,
    "SA": 5,
    "SU": 6,
}


def _get_local_tz(tz_name: str = "America/Los_Angeles") -> datetime.tzinfo:
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return datetime.datetime.now().astimezone().tzinfo or datetime.timezone.utc


def _format_event_window(
    start_raw: str,
    end_raw: str,
    tz_name: str = "America/Los_Angeles",
) -> tuple[str, datetime.datetime | None, datetime.datetime | None]:
    """Parse RFC3339 or YYYY-MM-DD timestamps into `HH:MM - HH:MM` display format."""
    if not start_raw or "T" not in start_raw:
        return ("All Day", None, None)
    try:
        local_tz = _get_local_tz(tz_name)
        s_dt = datetime.datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
        if s_dt.tzinfo is not None:
            s_dt = s_dt.astimezone(local_tz)
        e_dt = (
            datetime.datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
            if end_raw and "T" in end_raw
            else s_dt
        )
        if e_dt.tzinfo is not None:
            e_dt = e_dt.astimezone(local_tz)
        return (f"{s_dt.strftime('%H:%M')} - {e_dt.strftime('%H:%M')}", s_dt, e_dt)
    except Exception:
        return (start_raw[:16], None, None)


def _finalize_events(
    raw_items: list[tuple[datetime.datetime | None, dict[str, Any]]],
    target_date: datetime.date,
    tz_name: str = "America/Los_Angeles",
) -> list[dict[str, Any]]:
    """Sort, deduplicate, filter noise, and compute completed/up_next/upcoming status."""
    local_tz = _get_local_tz(tz_name)
    now = datetime.datetime.now(local_tz)
    date_iso = target_date.isoformat()

    epoch_min = datetime.datetime.min.replace(tzinfo=local_tz)
    raw_items.sort(key=lambda pair: (pair[0] is not None, pair[0] or epoch_min, pair[1].get("title", "")))

    seen: set[tuple[str, str]] = set()
    results: list[dict[str, Any]] = []
    up_next_assigned = False

    for s_dt, item in raw_items:
        title = str(item.get("title", "")).strip()
        if not title or any(noise in title.lower() for noise in NOISE_EVENT_SUBSTRINGS):
            continue
        dedup_key = (str(item.get("time", "")), title.lower())
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        item["date"] = date_iso
        status = item.get("status", "upcoming")
        if item.get("time") == "All Day":
            status = "upcoming"
        elif status != "completed":
            if s_dt is not None and s_dt.tzinfo is None:
                s_dt = s_dt.replace(tzinfo=local_tz)
            # Re-evaluate completion if end_dt was not already marked completed
            if not up_next_assigned and (s_dt is None or s_dt >= now - datetime.timedelta(minutes=15)):
                status = "up_next"
                up_next_assigned = True
            else:
                status = "upcoming"

        item["status"] = status
        results.append(item)

    return results


def _parse_ics_datetime(
    val: str,
    params: str,
    local_tz: datetime.tzinfo,
) -> tuple[datetime.date | None, datetime.datetime | None, bool]:
    """Parse an ICS DTSTART/DTEND value into (date, aware_datetime_or_None, is_all_day)."""
    clean = val.strip()
    is_date_only = "VALUE=DATE" in params.upper() or (len(clean) == 8 and clean.isdigit())
    if is_date_only and len(clean) >= 8:
        try:
            d = datetime.date(int(clean[0:4]), int(clean[4:6]), int(clean[6:8]))
            return d, None, True
        except Exception:
            return None, None, True

    tz: datetime.tzinfo = local_tz
    tz_match = re.search(r"TZID=([^;:]+)", params)
    if clean.endswith("Z"):
        tz = datetime.timezone.utc
        clean = clean[:-1]
    elif tz_match:
        try:
            tz = ZoneInfo(tz_match.group(1).strip('"'))
        except Exception:
            tz = local_tz

    if "T" in clean and len(clean) >= 15:
        try:
            dt = datetime.datetime(
                int(clean[0:4]),
                int(clean[4:6]),
                int(clean[6:8]),
                int(clean[9:11]),
                int(clean[11:13]),
                int(clean[13:15]),
                tzinfo=tz,
            ).astimezone(local_tz)
            return dt.date(), dt, False
        except Exception:
            return None, None, False
    return None, None, False


def _rrule_matches_date(
    rrule_str: str,
    start_date: datetime.date,
    target_date: datetime.date,
    exdates: set[datetime.date],
) -> bool:
    """Evaluate common RFC 5545 RRULE frequencies (DAILY, WEEKLY, MONTHLY, YEARLY) for target_date."""
    if target_date < start_date or target_date in exdates:
        return False

    parts: dict[str, str] = {}
    for token in rrule_str.split(";"):
        if "=" in token:
            k, v = token.split("=", 1)
            parts[k.strip().upper()] = v.strip().upper()

    freq = parts.get("FREQ", "")
    interval = max(1, int(parts.get("INTERVAL", "1") or "1"))

    until_raw = parts.get("UNTIL", "")
    if until_raw and len(until_raw) >= 8 and until_raw[:8].isdigit():
        until_date = datetime.date(int(until_raw[0:4]), int(until_raw[4:6]), int(until_raw[6:8]))
        if target_date > until_date:
            return False

    if freq == "DAILY":
        delta_days = (target_date - start_date).days
        return delta_days >= 0 and (delta_days % interval == 0)

    if freq == "WEEKLY":
        byday_raw = parts.get("BYDAY", "")
        if byday_raw:
            allowed_days = {
                ICS_WEEKDAY_MAP[d[-2:]]
                for d in byday_raw.split(",")
                if len(d) >= 2 and d[-2:] in ICS_WEEKDAY_MAP
            }
            if target_date.weekday() not in allowed_days:
                return False
        elif target_date.weekday() != start_date.weekday():
            return False
        start_week = start_date - datetime.timedelta(days=start_date.weekday())
        target_week = target_date - datetime.timedelta(days=target_date.weekday())
        weeks_diff = (target_week - start_week).days // 7
        return weeks_diff >= 0 and (weeks_diff % interval == 0)

    if freq == "MONTHLY":
        months_diff = (target_date.year - start_date.year) * 12 + (target_date.month - start_date.month)
        if months_diff < 0 or months_diff % interval != 0:
            return False
        return target_date.day == start_date.day

    if freq == "YEARLY":
        years_diff = target_date.year - start_date.year
        if years_diff < 0 or years_diff % interval != 0:
            return False
        return target_date.month == start_date.month and target_date.day == start_date.day

    return False


def parse_ics_events_for_date(
    ics_text: str,
    target_date: datetime.date,
    cal_label: str = "Calendar",
    tz_name: str = "America/Los_Angeles",
) -> list[tuple[datetime.datetime | None, dict[str, Any]]]:
    """Parse an iCalendar (.ics) string and return events occurring on target_date."""
    local_tz = _get_local_tz(tz_name)
    now = datetime.datetime.now(local_tz)

    # RFC 5545 line unfolding
    unfolded = re.sub(r"\r?\n[ \t]", "", ics_text)
    lines = unfolded.splitlines()

    items: list[tuple[datetime.datetime | None, dict[str, Any]]] = []
    in_event = False
    ev_props: dict[str, tuple[str, str]] = {}
    exdates: set[datetime.date] = set()

    for line in lines:
        stripped = line.strip()
        if stripped == "BEGIN:VEVENT":
            in_event = True
            ev_props = {}
            exdates = set()
            continue
        if stripped == "END:VEVENT":
            in_event = False
            if ev_props.get("STATUS", ("", ""))[1].upper() == "CANCELLED":
                continue

            dtstart_params, dtstart_val = ev_props.get("DTSTART", ("", ""))
            dtend_params, dtend_val = ev_props.get("DTEND", ("", ""))
            if not dtstart_val:
                continue

            s_date, s_dt, is_all_day = _parse_ics_datetime(dtstart_val, dtstart_params, local_tz)
            e_date, e_dt, _ = _parse_ics_datetime(dtend_val, dtend_params, local_tz) if dtend_val else (s_date, s_dt, is_all_day)
            if s_date is None:
                continue

            rrule_val = ev_props.get("RRULE", ("", ""))[1]
            matches = False
            if is_all_day:
                end_exclusive = e_date if (e_date and e_date > s_date) else (s_date + datetime.timedelta(days=1))
                if s_date <= target_date < end_exclusive:
                    matches = True
                elif rrule_val and _rrule_matches_date(rrule_val, s_date, target_date, exdates):
                    matches = True
            else:
                if s_date == target_date:
                    matches = True
                elif rrule_val and _rrule_matches_date(rrule_val, s_date, target_date, exdates):
                    matches = True
                    if s_dt is not None:
                        duration = (e_dt - s_dt) if (e_dt and e_dt >= s_dt) else datetime.timedelta(hours=1)
                        s_dt = s_dt.replace(year=target_date.year, month=target_date.month, day=target_date.day)
                        e_dt = s_dt + duration

            if not matches:
                continue

            summary = ev_props.get("SUMMARY", ("", "(Busy)"))[1].replace("\\,", ",").replace("\\n", " ").strip()
            location = ev_props.get("LOCATION", ("", ""))[1].replace("\\,", ",").replace("\\n", " ").strip()
            if "," in location:
                location = location.split(",")[0].strip()
            if not location:
                location = "SF / Home"

            if is_all_day or s_dt is None:
                time_str = "All Day"
                status = "upcoming"
            else:
                end_disp = e_dt or s_dt
                time_str = f"{s_dt.strftime('%H:%M')} - {end_disp.strftime('%H:%M')}"
                status = "completed" if end_disp < now else "upcoming"

            items.append(
                (
                    s_dt,
                    {
                        "time": time_str,
                        "title": summary,
                        "location": location,
                        "status": status,
                        "calendar": cal_label,
                    },
                )
            )
            continue

        if not in_event or ":" not in line:
            continue

        key_part, val_part = line.split(":", 1)
        if ";" in key_part:
            prop_name, params = key_part.split(";", 1)
        else:
            prop_name, params = key_part, ""
        prop_upper = prop_name.upper()

        if prop_upper == "EXDATE":
            for raw_ex in val_part.split(","):
                ex_d, _, _ = _parse_ics_datetime(raw_ex, params, local_tz)
                if ex_d:
                    exdates.add(ex_d)
        else:
            ev_props[prop_upper] = (params, val_part)

    return items


def fetch_ics_calendar_events(
    ics_sources: list[Any],
    target_date: datetime.date | None = None,
    tz_name: str = "America/Los_Angeles",
) -> list[dict[str, Any]]:
    """Fetch live events from one or more Google Calendar / iCal `.ics` URLs."""
    if not ics_sources:
        return []

    day = target_date or datetime.date.today()
    raw_items: list[tuple[datetime.datetime | None, dict[str, Any]]] = []
    any_succeeded = False

    for entry in ics_sources:
        if isinstance(entry, str):
            url = entry.strip()
            label = "Calendar"
        elif isinstance(entry, dict):
            url = str(entry.get("url", "")).strip()
            label = str(entry.get("name", "Calendar"))
        else:
            continue
        if not url or not url.startswith(("http://", "https://")):
            continue
        try:
            resp = httpx.get(url, timeout=5.0, follow_redirects=True)
            if resp.status_code == 200 and "BEGIN:VCALENDAR" in resp.text:
                any_succeeded = True
                raw_items.extend(parse_ics_events_for_date(resp.text, day, cal_label=label, tz_name=tz_name))
        except Exception:
            continue

    if not any_succeeded:
        return []
    return _finalize_events(raw_items, day, tz_name=tz_name)


def fetch_macos_calendar_events(
    target_date: datetime.date | None = None,
    tz_name: str = "America/Los_Angeles",
) -> tuple[list[dict[str, Any]], bool]:
    """Read today's events directly from macOS Calendar.app (via `icalBuddy` or `osascript` JXA).
    Returns `(events, succeeded)` where `succeeded=True` means macOS Calendar responded.
    """
    if platform.system() != "Darwin":
        return [], False

    day = target_date or datetime.date.today()
    local_tz = _get_local_tz(tz_name)
    now = datetime.datetime.now(local_tz)
    raw_items: list[tuple[datetime.datetime | None, dict[str, Any]]] = []

    # 1. Prefer icalBuddy if installed (fast & clean)
    if shutil.which("icalBuddy"):
        try:
            proc = subprocess.run(
                [
                    "icalBuddy",
                    "-f",
                    "-nc",
                    "-nrd",
                    "-b",
                    "|||",
                    "-iep",
                    "title,datetime,location",
                    "-po",
                    "datetime,title,location",
                    "-tf",
                    "%H:%M",
                    "-df",
                    "%Y-%m-%d",
                    f"eventsFrom:{day.isoformat()} to:{day.isoformat()}",
                ],
                capture_output=True,
                text=True,
                timeout=4.0,
            )
            if proc.returncode == 0:
                for block in proc.stdout.split("|||"):
                    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
                    if not lines:
                        continue
                    title = lines[0]
                    time_str = "All Day"
                    loc = "SF / Home"
                    s_dt: datetime.datetime | None = None
                    status = "upcoming"
                    for ln in lines[1:]:
                        m = re.search(r"(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})", ln)
                        if m:
                            time_str = f"{m.group(1)} - {m.group(2)}"
                            sh, sm = map(int, m.group(1).split(":"))
                            eh, em = map(int, m.group(2).split(":"))
                            s_dt = datetime.datetime(day.year, day.month, day.day, sh, sm, tzinfo=local_tz)
                            e_dt = datetime.datetime(day.year, day.month, day.day, eh, em, tzinfo=local_tz)
                            if e_dt < now:
                                status = "completed"
                        elif ln.lower().startswith("location:"):
                            loc = ln.split(":", 1)[1].strip().split(",")[0]
                    raw_items.append(
                        (
                            s_dt,
                            {
                                "time": time_str,
                                "title": title,
                                "location": loc,
                                "status": status,
                                "calendar": "macOS",
                            },
                        )
                    )
                return _finalize_events(raw_items, day, tz_name=tz_name), True
        except Exception:
            pass

    # 2. Fallback: macOS osascript (JXA) querying Calendar.app for today's events
    if shutil.which("osascript"):
        jxa = """
        const app = Application("Calendar");
        const now = new Date();
        const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
        const end = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 59);
        const out = [];
        for (const cal of app.calendars()) {
            const calName = cal.name();
            try {
                const evs = cal.events.whose({
                    _and: [
                        { startDate: { _greaterThanEquals: start } },
                        { startDate: { _lessThanEquals: end } }
                    ]
                })();
                for (const ev of evs) {
                    out.push({
                        title: ev.summary() || "(Busy)",
                        start: ev.startDate().toISOString(),
                        end: ev.endDate().toISOString(),
                        allDay: ev.alldayEvent(),
                        location: ev.location() || "",
                        calendar: calName
                    });
                }
            } catch (e) {}
        }
        JSON.stringify(out);
        """
        try:
            proc = subprocess.run(
                ["osascript", "-l", "JavaScript", "-e", jxa],
                capture_output=True,
                text=True,
                timeout=4.5,
            )
            if proc.returncode == 0 and proc.stdout.strip().startswith("["):
                parsed = json.loads(proc.stdout.strip())
                for ev in parsed:
                    is_all_day = bool(ev.get("allDay", False))
                    if is_all_day:
                        time_str, s_dt, e_dt = "All Day", None, None
                        status = "upcoming"
                    else:
                        time_str, s_dt, e_dt = _format_event_window(
                            str(ev.get("start", "")),
                            str(ev.get("end", "")),
                            tz_name=tz_name,
                        )
                        status = "completed" if (e_dt and e_dt < now) else "upcoming"
                    loc = str(ev.get("location") or "SF / Home").split(",")[0].strip()
                    raw_items.append(
                        (
                            s_dt,
                            {
                                "time": time_str,
                                "title": str(ev.get("title", "(Busy)")),
                                "location": loc,
                                "status": status,
                                "calendar": str(ev.get("calendar", "Calendar"))[:10],
                            },
                        )
                    )
                return _finalize_events(raw_items, day, tz_name=tz_name), True
        except Exception:
            pass

    return [], False


def fetch_google_calendar_events(
    target_date: datetime.date | None = None,
    calendars: list[tuple[str, str]] | None = None,
    tz_name: str = "America/Los_Angeles",
) -> tuple[list[dict[str, Any]], bool]:
    """Fetch real events from connected `gcalendar` CLI across configured calendars.
    Returns `(events, cli_available)`.
    """
    if not shutil.which("gcalendar"):
        return [], False

    day = target_date or datetime.date.today()
    local_tz = _get_local_tz(tz_name)
    now = datetime.datetime.now(local_tz)
    start_dt = datetime.datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=local_tz)
    end_dt = datetime.datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=local_tz)
    start_iso = start_dt.isoformat()
    end_iso = end_dt.isoformat()

    cal_list = calendars or DEFAULT_CALENDARS
    raw_items: list[tuple[datetime.datetime | None, dict[str, Any]]] = []
    any_ok = False

    for cal_id, cal_label in cal_list:
        try:
            proc = subprocess.run(
                [
                    "gcalendar",
                    "readonly",
                    "events",
                    "--cal",
                    cal_id,
                    "--start",
                    start_iso,
                    "--end",
                    end_iso,
                    "--max",
                    "25",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=6.0,
            )
            if proc.returncode != 0:
                continue
            any_ok = True
            if not proc.stdout.strip():
                continue
            events = json.loads(proc.stdout) or []
            if not isinstance(events, list):
                continue

            for ev in events:
                summary = ev.get("summary") or "(Busy)"
                s_raw = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
                e_raw = (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date") or ""
                time_str, s_dt, e_dt = _format_event_window(s_raw, e_raw, tz_name=tz_name)
                loc = ev.get("location") or ("Villa de Kapuso" if "Daycare" in summary else "SF / Home")
                if "," in loc:
                    loc = loc.split(",")[0].strip()

                status = "upcoming"
                if e_dt and e_dt < now:
                    status = "completed"

                raw_items.append(
                    (
                        s_dt,
                        {
                            "time": time_str,
                            "title": summary,
                            "location": loc,
                            "status": status,
                            "calendar": cal_label,
                        },
                    )
                )
        except Exception:
            continue

    return _finalize_events(raw_items, day, tz_name=tz_name), any_ok


def fetch_live_calendar_events(
    cfg: dict[str, Any],
    target_date: datetime.date | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    """Try all available live calendar providers in priority order:
    1. Connected `gcalendar` CLI (Antigravity VM / installed CLI)
    2. Configured Google Calendar `.ics` private/public URLs (`calendar_ics_urls` in config.yaml,
       excluding Eddie's List feeds which are routed to the Eddie's List Nearby sub-section)
    3. Local macOS Calendar.app (`icalBuddy` or `osascript` JXA)
    Returns `(events, source_name)` or `([], None)` if no live source succeeded.
    """
    day = target_date or datetime.date.today()

    # 1. gcalendar CLI
    gcal_events, gcal_ok = fetch_google_calendar_events(target_date=day)
    if gcal_ok:
        return gcal_events, "Google Calendar CLI"

    # 2. Google Calendar iCal .ics URLs (excluding Eddie's List)
    ics_urls = [
        u
        for u in (cfg.get("calendar_ics_urls") or [])
        if not (isinstance(u, dict) and "eddie" in str(u.get("name", "")).lower())
    ]
    env_ics = os.environ.get("GOOGLE_CALENDAR_ICS_URL")
    if env_ics:
        ics_urls = list(ics_urls) + [{"name": "Google Cal", "url": env_ics}]
    if ics_urls:
        ics_events = fetch_ics_calendar_events(ics_urls, target_date=day)
        if ics_events or any(bool(u) for u in ics_urls):
            return ics_events, "Google Calendar (.ics)"

    # 3. Native macOS Calendar.app (filter out Eddie's List events from personal schedule)
    mac_events, mac_ok = fetch_macos_calendar_events(target_date=day)
    if mac_ok:
        filtered = [e for e in mac_events if "eddie" not in str(e.get("calendar", "")).lower()]
        return filtered, "macOS Calendar.app"

    return [], None


# Bay Area & San Francisco neighborhood/venue coordinate directory for Eddie's List proximity sorting
# Maps lowercase keyword -> (latitude, longitude, clean display area)
BAY_AREA_LOCATIONS: dict[str, tuple[float, float, str]] = {
    # South / West SF (closest to Balboa Park / Glen Park)
    "balboa park": (37.7216, -122.4475, "Balboa Park"),
    "glen park": (37.7340, -122.4335, "Glen Park"),
    "excelsior": (37.7248, -122.4264, "Excelsior"),
    "ingleside": (37.7245, -122.4565, "Ingleside"),
    "gregangelo museum": (37.7358, -122.4673, "St. Francis Wood"),
    "st. francis wood": (37.7358, -122.4673, "St. Francis Wood"),
    "west portal": (37.7405, -122.4660, "West Portal"),
    "noe valley": (37.7502, -122.4337, "Noe Valley"),
    "bernal heights": (37.7390, -122.4153, "Bernal Heights"),
    "box shop": (37.7315, -122.3822, "Hunters Point"),
    "bayview": (37.7294, -122.3895, "Bayview"),
    "daly city": (37.6879, -122.4702, "Daly City"),
    "serramonte": (37.6716, -122.4714, "Daly City"),
    # Central SF
    "civic kitchen": (37.7568, -122.4214, "Mission SF"),
    "z space": (37.7652, -122.4106, "Mission SF"),
    "mission": (37.7599, -122.4148, "Mission SF"),
    "castro": (37.7609, -122.4350, "Castro SF"),
    "harvey milk photo": (37.7695, -122.4358, "Duboce Park"),
    "duboce": (37.7695, -122.4338, "Duboce Park"),
    "dogpatch": (37.7585, -122.3879, "Dogpatch SF"),
    "potrero": (37.7605, -122.4009, "Potrero Hill"),
    "haight": (37.7692, -122.4481, "Haight-Nopa"),
    "nopa": (37.7745, -122.4384, "Haight-Nopa"),
    "golden gate park": (37.7694, -122.4862, "GG Park"),
    "sunset": (37.7534, -122.4945, "Sunset SF"),
    "hayes valley": (37.7764, -122.4242, "Hayes Valley"),
    "root division": (37.7755, -122.4126, "SOMA SF"),
    "soma": (37.7785, -122.4056, "SOMA SF"),
    "balboa theatre": (37.7759, -122.4976, "Outer Richmond"),
    "richmond": (37.7799, -122.4836, "Richmond SF"),
    "russian center": (37.7848, -122.4398, "Fillmore SF"),
    "fillmore": (37.7842, -122.4332, "Fillmore SF"),
    "japantown": (37.7854, -122.4294, "Japantown SF"),
    # Downtown / North SF
    "biscuit & blues": (37.7873, -122.4101, "Downtown SF"),
    "biscuits & blues": (37.7873, -122.4101, "Downtown SF"),
    "union square": (37.7879, -122.4075, "Union Square"),
    "downtown": (37.7897, -122.4014, "Downtown SF"),
    "grace cathedral": (37.7919, -122.4132, "Nob Hill SF"),
    "nob hill": (37.7930, -122.4161, "Nob Hill SF"),
    "ferry plaza": (37.7955, -122.3937, "Ferry Plaza"),
    "foodwise": (37.7955, -122.3937, "Ferry Plaza"),
    "embarcadero": (37.7955, -122.3937, "Embarcadero"),
    "princess diaries": (37.7914, -122.4392, "Pacific Heights"),
    "pacific heights": (37.7925, -122.4382, "Pacific Heights"),
    "presidio": (37.7989, -122.4662, "Presidio SF"),
    "marina": (37.8015, -122.4368, "Marina SF"),
    "north beach": (37.8005, -122.4091, "North Beach"),
    "chinatown": (37.7941, -122.4078, "Chinatown SF"),
    "fort mason": (37.8067, -122.4317, "Fort Mason"),
    "san francisco": (37.7749, -122.4194, "San Francisco"),
    # Peninsula / South Bay
    "south san francisco": (37.6547, -122.4077, "South SF"),
    "pacifica": (37.6138, -122.4869, "Pacifica"),
    "burlingame": (37.5841, -122.3661, "Burlingame"),
    "san mateo": (37.5630, -122.3255, "San Mateo"),
    "redwood city": (37.4852, -122.2364, "Redwood City"),
    "menlo park": (37.4530, -122.1817, "Menlo Park"),
    "palo alto": (37.4419, -122.1430, "Palo Alto"),
    "mountain view": (37.3861, -122.0839, "Mountain View"),
    "sunnyvale": (37.3688, -122.0363, "Sunnyvale"),
    "santana row": (37.3209, -121.9479, "San Jose"),
    "the ritz": (37.3302, -121.8856, "San Jose"),
    "san jose": (37.3382, -121.8863, "San Jose"),
    "san josé": (37.3382, -121.8863, "San Jose"),
    # East Bay
    "uss hornet": (37.7726, -122.3027, "Alameda"),
    "alameda": (37.7652, -122.2416, "Alameda"),
    "oakland": (37.8044, -122.2712, "Oakland"),
    "emeryville": (37.8313, -122.2852, "Emeryville"),
    "berkeley": (37.8715, -122.2730, "Berkeley"),
    "east bay": (37.8300, -122.2700, "East Bay"),
    "lafayette": (37.8858, -122.1180, "Lafayette"),
    "walnut creek": (37.9101, -122.0652, "Walnut Creek"),
    # North Bay
    "sausalito": (37.8591, -122.4853, "Sausalito"),
    "mill valley": (37.9060, -122.5450, "Mill Valley"),
    "ross": (37.9624, -122.5550, "Ross / Marin"),
    "san rafael": (37.9735, -122.5311, "San Rafael"),
    "bolinas": (37.9094, -122.6864, "Bolinas"),
    "marin": (37.9500, -122.5500, "Marin"),
    "napa": (38.2975, -122.2869, "Napa"),
    "sebastopol": (38.4021, -122.8239, "Sebastopol"),
    "santa rosa": (38.4405, -122.7141, "Santa Rosa"),
    "windsor": (38.5471, -122.8164, "Windsor"),
}

_SORTED_BAY_AREA_KEYS: list[str] = sorted(BAY_AREA_LOCATIONS.keys(), key=len, reverse=True)


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in miles between two lat/lon pairs."""
    r_mi = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r_mi * math.asin(math.sqrt(a)), 1)


def score_eddies_list_event(
    title: str,
    location: str,
    home_lat: float = 37.7249,
    home_lon: float = -122.4450,
) -> tuple[float, str]:
    """Estimate distance in miles from home_lat/home_lon and extract a clean area name
    for an Eddie's List event by matching SF neighborhoods, venues, and Bay Area cities.
    """
    haystack = f"{location} {title}".lower()
    # Skip generic "san francisco bay area" so specific venues/cities match first
    clean_haystack = haystack.replace("san francisco bay area", "")

    for key in _SORTED_BAY_AREA_KEYS:
        if key in clean_haystack:
            lat, lon, label = BAY_AREA_LOCATIONS[key]
            return _haversine_miles(home_lat, home_lon, lat, lon), label

    # Fallback if only generic "San Francisco Bay Area, CA" was provided
    return 9.5, "SF Bay"


def fetch_eddies_list_events(
    cfg: dict[str, Any],
    target_date: datetime.date | None = None,
    days_ahead: int = 2,
    tz_name: str = "America/Los_Angeles",
) -> tuple[list[dict[str, Any]], str | None]:
    """Fetch upcoming live Eddie's List events (today through `days_ahead` days),
    compute proximity in miles from `profile.latitude`/`profile.longitude`, and sort
    with closest nearby events first.
    """
    day = target_date or datetime.date.today()
    prof = cfg.get("profile", {})
    home_lat = float(prof.get("latitude", 37.7249))
    home_lon = float(prof.get("longitude", -122.4450))
    local_tz = _get_local_tz(tz_name)
    cal_id = str(prof.get("eddies_list_calendar_id") or EDDIES_LIST_CALENDAR_ID)

    raw_events: list[dict[str, Any]] = []
    source_used: str | None = None

    # 1. Try connected gcalendar CLI
    if shutil.which("gcalendar"):
        start_dt = datetime.datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=local_tz)
        end_day = day + datetime.timedelta(days=days_ahead)
        end_dt = datetime.datetime(end_day.year, end_day.month, end_day.day, 23, 59, 59, tzinfo=local_tz)
        try:
            proc = subprocess.run(
                [
                    "gcalendar",
                    "readonly",
                    "events",
                    "--cal",
                    cal_id,
                    "--start",
                    start_dt.isoformat(),
                    "--end",
                    end_dt.isoformat(),
                    "--max",
                    "60",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=6.0,
            )
            if proc.returncode == 0:
                source_used = "Eddie's List (Google Cal)"
                parsed = json.loads(proc.stdout or "[]") or []
                for ev in parsed:
                    title = str(ev.get("summary") or "").strip()
                    if not title:
                        continue
                    s_raw = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
                    e_raw = (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date") or ""
                    ev_date = s_raw[:10] if len(s_raw) >= 10 else day.isoformat()
                    # Multi-day events that started earlier and are still running today count as Today!
                    if ev_date < day.isoformat():
                        if e_raw[:10] > day.isoformat():
                            ev_date = day.isoformat()
                        else:
                            continue
                    loc = str(ev.get("location") or "San Francisco Bay Area, CA")
                    raw_events.append({"date": ev_date, "title": title, "location": loc})
        except Exception:
            pass

    # 2. Try configured Eddie's List .ics URL (either `eddies_list_ics_url` or entry named Eddie's List)
    if source_used is None:
        eddie_urls: list[Any] = []
        if cfg.get("eddies_list_ics_url"):
            eddie_urls.append({"name": "Eddie's List", "url": cfg["eddies_list_ics_url"]})
        for u in cfg.get("calendar_ics_urls") or []:
            if isinstance(u, dict) and "eddie" in str(u.get("name", "")).lower():
                eddie_urls.append(u)
        if eddie_urls:
            for offset in range(days_ahead + 1):
                d_check = day + datetime.timedelta(days=offset)
                evs = fetch_ics_calendar_events(eddie_urls, target_date=d_check, tz_name=tz_name)
                for ev in evs:
                    raw_events.append(
                        {
                            "date": d_check.isoformat(),
                            "title": ev.get("title", ""),
                            "location": ev.get("location", ""),
                        }
                    )
            source_used = "Eddie's List (.ics)"

    # 3. Try macOS Calendar.app if an Eddie's List calendar is synced locally
    if source_used is None and platform.system() == "Darwin":
        mac_evs, mac_ok = fetch_macos_calendar_events(target_date=day, tz_name=tz_name)
        if mac_ok:
            eddie_mac = [e for e in mac_evs if "eddie" in str(e.get("calendar", "")).lower()]
            if eddie_mac:
                source_used = "Eddie's List (macOS)"
                for ev in eddie_mac:
                    raw_events.append(
                        {
                            "date": day.isoformat(),
                            "title": ev.get("title", ""),
                            "location": ev.get("location", ""),
                        }
                    )

    if source_used is None:
        return [], None

    # Deduplicate by normalized title prefix and score distance
    seen_titles: set[str] = set()
    scored: list[dict[str, Any]] = []
    for ev in raw_events:
        title = ev["title"].strip()
        # Normalize minor duplicates like "Pop-Ups on the Plaza: Black Holiday Market - Foodwise" vs ", Ferry Plaza"
        norm_key = re.sub(r"[^a-z0-9]+", " ", title.lower().split(" - ")[0].split(",")[0]).strip()
        if not norm_key or norm_key in seen_titles:
            continue
        seen_titles.add(norm_key)

        dist_mi, area = score_eddies_list_event(title, ev["location"], home_lat=home_lat, home_lon=home_lon)
        ev_date_str = ev["date"]
        try:
            d_obj = datetime.date.fromisoformat(ev_date_str)
            day_offset = (d_obj - day).days
            when_label = "Today" if day_offset <= 0 else ("Tmrw" if day_offset == 1 else d_obj.strftime("%a %m/%d"))
        except Exception:
            day_offset = 0
            when_label = "Today"

        scored.append(
            {
                "date": ev_date_str,
                "when": when_label,
                "day_offset": max(0, day_offset),
                "title": title,
                "area": area,
                "distance_mi": dist_mi,
            }
        )

    # Sort primarily by proximity (closest first!), breaking ties by Today before Tomorrow
    scored.sort(key=lambda item: (item["distance_mi"], item["day_offset"], item["title"]))
    return scored[:20], source_used


def fetch_google_docs_tasks(doc_id: str = SHARED_SHOPPING_TASKS_DOC_ID) -> list[dict[str, Any]]:
    """Fetch real tasks and grocery items from the Shared Shopping List & Weekly Tasks Google Doc."""
    if not shutil.which("gdocs"):
        return []

    try:
        proc = subprocess.run(
            ["gdocs", "readonly", "read", doc_id, "--comments=false"],
            capture_output=True,
            text=True,
            timeout=6.0,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []

        text = html.unescape(proc.stdout)
        tasks: list[dict[str, Any]] = []
        section = ""

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if line.startswith("## "):
                section = line.lstrip("#").strip()
                continue
            if not line.startswith("- "):
                continue

            item_text = line[2:].strip()
            if item_text.endswith(":"):
                continue
            item_text = re.sub(r"\*\*(.*?)\*\*", r"\1", item_text)

            if "Tasks" in section:
                tasks.append(
                    {
                        "id": f"gdoc-t-{len(tasks)+1}",
                        "title": item_text,
                        "priority": "P1" if len(tasks) < 2 else "P2",
                        "project": "Home",
                        "due": "This Week",
                        "done": False,
                    }
                )
            elif "Grocery" in section or "Shopping" in section:
                tasks.append(
                    {
                        "id": f"gdoc-g-{len(tasks)+1}",
                        "title": f"Grocery: {item_text}",
                        "priority": "P2",
                        "project": "Shopping",
                        "due": "Weekly",
                        "done": False,
                    }
                )

        return tasks[:12]
    except Exception:
        return []


def fetch_apps_script_automations(doc_id: str = APPS_SCRIPT_STATUS_DOC_ID) -> list[dict[str, Any]]:
    """Fetch and parse daily Google Apps Script automation statuses from the Status Log Google Doc."""
    if not shutil.which("gdocs"):
        return []

    try:
        proc = subprocess.run(
            ["gdocs", "readonly", "read", doc_id, "--comments=false"],
            capture_output=True,
            text=True,
            timeout=6.0,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []

        raw = html.unescape(proc.stdout)
        raw = raw.replace("\\n", "\n").replace("\\-", "-").replace("\\[", "[").replace("\\]", "]").replace("\\_", "_")
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]

        last_block_idx = 0
        last_check_ts = "Today"
        for idx, ln in enumerate(lines):
            if ln.startswith("[202") and "]" in ln:
                last_block_idx = idx
                last_check_ts = ln.strip("[]").split("—")[0].strip()

        automations: list[dict[str, Any]] = []
        current_item: dict[str, Any] | None = None

        for ln in lines[last_block_idx + 1 :]:
            if ln.startswith("- ") and "(" in ln and ")" in ln:
                name_part = ln[2:].split("(")[0].strip()
                script_id = ln.split("(")[-1].split(")")[0].strip()
                if "Execution Processes API" in name_part:
                    continue
                current_item = {
                    "name": name_part,
                    "script_id": script_id[:14] + "…",
                    "status": "HEALTHY",
                    "runtime": "V8",
                    "timezone": "America/Los_Angeles",
                    "last_checked": last_check_ts,
                    "details": "",
                }
                automations.append(current_item)
            elif current_item is not None and ln.startswith("Status:"):
                parts = [p.strip() for p in ln.split("|")]
                for p in parts:
                    if p.startswith("Status:"):
                        current_item["status"] = p.replace("Status:", "").strip()
                    elif p.startswith("Runtime:"):
                        current_item["runtime"] = p.replace("Runtime:", "").strip()
                    elif p.startswith("Timezone:"):
                        current_item["timezone"] = p.replace("Timezone:", "").strip()
                    elif p.startswith("Last Updated:"):
                        current_item["last_updated"] = p.replace("Last Updated:", "").strip()[:10]
            elif current_item is not None and ln.startswith("Recent Output Verified:"):
                current_item["details"] = ln.replace("Recent Output Verified:", "").strip()

        return automations
    except Exception:
        return []


def sync_config_with_google(cfg: dict[str, Any]) -> dict[str, Any]:
    """Update a config dictionary in-place with today's live Calendar events, nearby Eddie's List
    events sorted by proximity, Google Docs tasks, and daily Apps Script automation health statuses.
    """
    today_iso = datetime.date.today().isoformat()
    events, source = fetch_live_calendar_events(cfg)
    if source is not None:
        cfg["calendar_events"] = events
        cfg["calendar_synced_date"] = today_iso
        cfg["calendar_source"] = source

    eddie_events, eddie_src = fetch_eddies_list_events(cfg)
    if eddie_src is not None:
        cfg["eddies_list_events"] = eddie_events
        cfg["eddies_list_synced_date"] = today_iso
        cfg["eddies_list_source"] = eddie_src

    tasks = fetch_google_docs_tasks()
    if tasks:
        cfg["tasks"] = tasks

    automations = fetch_apps_script_automations()
    if automations:
        cfg["automations"] = automations

    return cfg
