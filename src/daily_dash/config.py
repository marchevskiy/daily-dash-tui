"""Configuration loader and personalized settings for DailyDash TUI."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG: dict[str, Any] = {
    "profile": {
        "name": "Alex",
        "primary_host": "Alex-MacBook-Pro.local",
        "location": "San Francisco, CA",
        "latitude": 37.7249,
        "longitude": -122.4450,
        "temperature_unit": "fahrenheit",
        "tide_station_id": "9414290",
        "tide_station_name": "San Francisco (Golden Gate / Ocean Beach)",
        "google_calendars": [
            "mjalexja@gmail.com",
            "amarchev91@gmail.com",
            "marchevskiy@google.com",
            "bsluuk01fgq0b4pnilh7cokh02i1s7o0@import.calendar.google.com",
            "avv0m5q0qdejhoq2f3fpqq6epqoei0k8@import.calendar.google.com",
        ],
        "eddies_list_calendar_id": "7f164564ec48502c01792e06368ac9da34d58437f13c7d8a5f617a9e007bfe7c@group.calendar.google.com",
        "tasks_google_doc_id": "1Eq83UhagQoYmPsa1FgzG-nOhEATU6Hld-0CTZIH3BaY",
        "automations_google_doc_id": "1K35_qv3yVfncwUodoX-FFTxcB01fscgHzE_cm6MFMFs",
        "home_maint_sheet_id": "1ZmdplUP0z-RmeyIEXsHgqml59pNDNEMz6LgHFWcVpnA",
    },
    "refresh_intervals": {
        "system_metrics_sec": 2.0,
        "weather_sec": 900.0,
        "calendar_sec": 300.0,
        "smart_home_sec": 15.0,
    },
    "calendar_ics_urls": [],
    "calendar_synced_date": "2026-12-12",
    "calendar_source": "Google Calendar CLI",
    "eddies_list_ics_url": "",
    "eddies_list_synced_date": "2026-12-12",
    "eddies_list_source": "Eddie's List (Google Cal)",
    "automations": [
        {
            "name": "Weekly Family & Schedule Planner",
            "script_id": "1muxR2N_g2W1Zj…",
            "status": "HEALTHY",
            "runtime": "V8",
            "timezone": "America/Los_Angeles",
            "last_checked": "2026-12-08 09:44 PST",
            "last_updated": "2026-12-07",
            "details": "Verified: Weekly Family Plan Draft (Dec 7 - Dec 11, 2026)",
        },
        {
            "name": "Eddie's List Monthly Calendar Sync",
            "script_id": "1tZofJdyt24HY_…",
            "status": "HEALTHY",
            "runtime": "V8",
            "timezone": "America/Los_Angeles",
            "last_checked": "2026-12-08 09:44 PST",
            "last_updated": "2026-11-21",
            "details": "Synced monthly SF events to Eddie's List calendar",
        },
        {
            "name": "Reddit Digest",
            "script_id": "1Kf1xhVXqjSdJ8…",
            "status": "HEALTHY",
            "runtime": "V8",
            "timezone": "America/Los_Angeles",
            "last_checked": "2026-12-08 09:44 PST",
            "last_updated": "2026-11-20",
            "details": "Daily digest email active (1 deployment)",
        },
        {
            "name": "Archive Labeled Emails",
            "script_id": "1nwtJEvVM4o_CG…",
            "status": "HEALTHY",
            "runtime": "V8",
            "timezone": "America/Mexico_City",
            "last_checked": "2026-12-08 09:44 PST",
            "last_updated": "2021-09-17",
            "details": "Auto-archive filter deployment active",
        },
    ],
    "smart_home_auth": {
        "google_sdm_project_id": "",
        "google_sdm_client_id": "",
        "google_sdm_client_secret": "",
        "google_sdm_refresh_token": "",
        "google_sdm_access_token": "",
        "ha_url": "",
        "ha_token": "",
    },
    "google_home_devices": [
        {
            "id": "nest-thermostat-upstairs",
            "name": "Nest Thermostat (Upstairs)",
            "room": "Upstairs / Main",
            "type": "thermostat",
            "hvac_mode": "Heating",
            "temp_f": 66,
            "target_f": 67,
            "humidity": 46,
            "source": "Manual",
            "state": "Heating • Now: 66°F | Set: 67°F • 46% RH • [Manual]",
            "online": True,
            "active": True,
        },
        {
            "id": "nest-thermostat-downstairs",
            "name": "Nest Thermostat (Downstairs)",
            "room": "Downstairs / Ground",
            "type": "thermostat",
            "hvac_mode": "Idle",
            "temp_f": 63,
            "target_f": 60,
            "humidity": 48,
            "source": "Manual",
            "state": "Idle • Now: 63°F | Set: 60°F • 48% RH • [Manual]",
            "online": True,
            "active": True,
        },
    ],
    "managed_hosts": [
        {
            "hostname": "MacBook-Pro.local",
            "role": "Primary Workstation (Local)",
            "ip": "127.0.0.1",
            "cpu_model": "Apple Silicon / Intel",
            "battery_pct": 100,
            "power_plugged": True,
        },
    ],
    "tasks": [
        {
            "id": "t-1",
            "title": "Clear leaves from flat roof scuppers & patio drains (Nov–Mar)",
            "priority": "P0",
            "project": "SF Home",
            "due": "This Week",
            "done": False,
        },
        {
            "id": "t-2",
            "title": "Check/replace forced-air furnace filter (MERV 8-11 / MERV 13)",
            "priority": "P1",
            "project": "SF Home",
            "due": "Seasonal",
            "done": False,
        },
        {
            "id": "t-3",
            "title": "Lubricate garage door torsion springs & rollers (white lithium)",
            "priority": "P1",
            "project": "SF Home",
            "due": "This Week",
            "done": False,
        },
        {
            "id": "t-4",
            "title": "Groceries: Milk, eggs, butter, bananas, berries, frozen backup",
            "priority": "P2",
            "project": "Shopping",
            "due": "Weekly",
            "done": False,
        },
        {
            "id": "t-5",
            "title": "Supplies: Leo (formula/diapers/wipes) & Pets (Kosmo Carprofen/Greenies, June litter)",
            "priority": "P2",
            "project": "Family",
            "due": "Weekly",
            "done": False,
        },
        {
            "id": "t-6",
            "title": "Seal stucco cracks around parapet walls & inspect skylight curb flashing",
            "priority": "P2",
            "project": "Q4 CapEx",
            "due": "Dec",
            "done": False,
        },
        {
            "id": "t-7",
            "title": "Camera-scope cast-iron/clay sewer lateral to street trap",
            "priority": "P3",
            "project": "Q4 CapEx",
            "due": "Dec-Jan",
            "done": False,
        },
    ],
    "emails": [
        {
            "sender": "Apps Script Monitor",
            "subject": "[HEALTHY] All 4 scripts (Family Planner, Eddie's List, Reddit, Archive) V8 OK",
            "time": "Dec 8",
            "unread": True,
            "tag": "Automation",
        },
        {
            "sender": "SF Treasurer / Tax",
            "subject": "Reminder: Property Taxes Due (1st Installment Deadline)",
            "time": "Today",
            "unread": True,
            "tag": "Finance",
        },
        {
            "sender": "Holiday Potluck",
            "subject": "Today 3:00 PM – 6:30 PM @ 1225 Harrison Ave, Redwood City",
            "time": "Today",
            "unread": True,
            "tag": "Events",
        },
        {
            "sender": "Reddit Digest Script",
            "subject": "Daily Automated Digest delivered from Apps Script",
            "time": "07:00 PST",
            "unread": False,
            "tag": "Digest",
        },
    ],
    "calendar_events": [
        {
            "date": "2026-12-12",
            "time": "All Day",
            "title": "Property Taxes Due",
            "location": "SF / Home",
            "status": "upcoming",
            "calendar": "Family",
        },
        {
            "date": "2026-12-12",
            "time": "07:00 - 14:00",
            "title": "Alemany Farmers Market",
            "location": "100 Alemany Blvd",
            "status": "upcoming",
            "calendar": "Family",
        },
        {
            "date": "2026-12-12",
            "time": "08:00 - 13:00",
            "title": "Noe Valley Farmers Market",
            "location": "Noe Valley Town Square",
            "status": "upcoming",
            "calendar": "Family",
        },
        {
            "date": "2026-12-12",
            "time": "09:00 - 13:00",
            "title": "Daly City Farmers Market at Serramonte",
            "location": "Serramonte Center",
            "status": "upcoming",
            "calendar": "Family",
        },
        {
            "date": "2026-12-12",
            "time": "10:00 - 12:00",
            "title": "Original Joe's Westlake",
            "location": "11 Glenwood Avenue",
            "status": "completed",
            "calendar": "Family",
        },
        {
            "date": "2026-12-12",
            "time": "15:00 - 18:30",
            "title": "Holiday Potluck!",
            "location": "1225 Harrison Ave",
            "status": "up_next",
            "calendar": "Family",
        },
    ],
    "eddies_list_events": [
        {
            "date": "2026-12-13",
            "when": "Tmrw",
            "day_offset": 1,
            "title": "The Haunted Toys of Christmas, The Gregangelo Museum",
            "area": "St. Francis Wood",
            "distance_mi": 1.4,
        },
        {
            "date": "2026-12-12",
            "when": "Today",
            "day_offset": 0,
            "title": "Swedish Gingerbread House Party, Civic Kitchen SF",
            "area": "Mission SF",
            "distance_mi": 2.6,
        },
        {
            "date": "2026-12-13",
            "when": "Tmrw",
            "day_offset": 1,
            "title": "Haight-Nopa Repair Cafe (clothes, toys, electronics & more)",
            "area": "Haight-Nopa",
            "distance_mi": 3.1,
        },
        {
            "date": "2026-12-13",
            "when": "Tmrw",
            "day_offset": 1,
            "title": "Harvey Milk Photo Center Holiday Craft Fair",
            "area": "Duboce Park",
            "distance_mi": 3.1,
        },
        {
            "date": "2026-12-12",
            "when": "Today",
            "day_offset": 0,
            "title": "SF Neo-Futurists & Z Space: Infinite Wrench Best of 2026",
            "area": "Mission SF",
            "distance_mi": 3.4,
        },
        {
            "date": "2026-12-12",
            "when": "Today",
            "day_offset": 0,
            "title": "2026 Dogpatch Holiday Market",
            "area": "Dogpatch SF",
            "distance_mi": 3.9,
        },
        {
            "date": "2026-12-12",
            "when": "Today",
            "day_offset": 0,
            "title": "Root Division Artists’ Fair: Arts, Prints, Jewelry & More, SOMA",
            "area": "SOMA SF",
            "distance_mi": 3.9,
        },
        {
            "date": "2026-12-12",
            "when": "Today",
            "day_offset": 0,
            "title": "Another Hole In The Head Film Festival, Balboa Theatre",
            "area": "Outer Richmond",
            "distance_mi": 4.5,
        },
        {
            "date": "2026-12-12",
            "when": "Today",
            "day_offset": 0,
            "title": "Christmas at Grace Cathedral",
            "area": "Nob Hill SF",
            "distance_mi": 4.9,
        },
    ],
    "habits": [
        {"name": "Walk Kosmo before SF Sunset (~4:52 PM)", "streak": 18, "done_today": True},
        {"name": "Leo Daycare Pick-up under 8hr window", "streak": 14, "done_today": True},
        {"name": "Ground Floor Humidity 40-55% & Scupper Check", "streak": 9, "done_today": False},
        {"name": "Leave Front-Load Washer Door Ajar", "streak": 27, "done_today": True},
    ],
    "world_clocks": [
        {"label": "SF / Sunnyvale", "tz": "America/Los_Angeles"},
        {"label": "Chicago (Bulls/Hawks)", "tz": "America/Chicago"},
        {"label": "New York / EST", "tz": "America/New_York"},
        {"label": "London (Arsenal FC)", "tz": "Europe/London"},
    ],
}


def get_default_config_path() -> Path:
    """Return standard XDG / home config file path."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "daily-dash" / "config.yaml"


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load user YAML configuration merged over DEFAULT_CONFIG."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    path = Path(config_path) if config_path else get_default_config_path()
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as fh:
                user_cfg = yaml.safe_load(fh) or {}
            for key, value in user_cfg.items():
                if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                    cfg[key].update(value)
                else:
                    cfg[key] = value
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, Any], target_path: str | Path | None = None) -> Path:
    """Save a configuration dictionary to YAML on disk."""
    path = Path(target_path) if target_path else get_default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg, fh, sort_keys=False, allow_unicode=True)
    return path


def merge_discovered_devices(
    existing_devices: list[dict[str, Any]],
    discovered_devices: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep ONLY real discovered LAN/SDM devices (your actual speakers and both Nest Thermostats).
    - If 2+ thermostats are discovered via SDM / LAN ARP, use them directly.
    - If only 1 thermostat was discovered on LAN (e.g. second thermostat was asleep during ARP scan),
      pair it with the second configured Nest Thermostat so both thermostats remain visible.
    - If 0 thermostats were discovered on LAN (no SDM token yet), preserve all configured Nest Thermostats (both of them!).
    """
    disc_thermostats = [d for d in discovered_devices if d.get("type") == "thermostat"]
    disc_speakers = [d for d in discovered_devices if d.get("type") == "speaker"]
    disc_other = [d for d in discovered_devices if d.get("type") not in ("thermostat", "speaker")]

    existing_thermostats = [d for d in existing_devices if d.get("type") == "thermostat"]

    if len(disc_thermostats) >= 2:
        final_thermostats = disc_thermostats
    elif len(disc_thermostats) == 1 and len(existing_thermostats) >= 2:
        final_thermostats = [disc_thermostats[0], existing_thermostats[1]]
    elif disc_thermostats:
        final_thermostats = disc_thermostats
    else:
        final_thermostats = existing_thermostats

    return (final_thermostats + disc_speakers + disc_other)[:10]


def write_sample_config(
    target_path: str | Path,
    sync_google: bool = True,
    scan_lan: bool = False,
    subnet: str | None = None,
) -> Path:
    """Write a personalized config.yaml to disk, preserving any existing `smart_home_auth`
    credentials, `calendar_ics_urls`, and `eddies_list_ics_url`, optionally pulling live
    Calendar/Google Docs data and scanning the local network for Google Home / LAN hosts.
    """
    path = Path(target_path)
    cfg = copy.deepcopy(DEFAULT_CONFIG)

    # Preserve existing user credentials & custom .ics URLs if updating an existing config
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as fh:
                prev = yaml.safe_load(fh) or {}
            if isinstance(prev.get("smart_home_auth"), dict):
                cfg["smart_home_auth"].update(prev["smart_home_auth"])
            if isinstance(prev.get("calendar_ics_urls"), list) and prev["calendar_ics_urls"]:
                cfg["calendar_ics_urls"] = prev["calendar_ics_urls"]
            if prev.get("eddies_list_ics_url"):
                cfg["eddies_list_ics_url"] = prev["eddies_list_ics_url"]
        except Exception:
            pass

    if sync_google:
        from daily_dash.google_sync import sync_config_with_google

        sync_config_with_google(cfg)

    if scan_lan:
        from daily_dash.discovery import scan_network

        discovered = scan_network(
            subnet=subnet,
            auth_cfg=cfg.get("smart_home_auth"),
            existing_devices=cfg.get("google_home_devices"),
        )
        cfg["google_home_devices"] = merge_discovered_devices(
            cfg.get("google_home_devices", []),
            discovered.get("google_home_devices", []),
        )
        if discovered.get("managed_hosts"):
            cfg["managed_hosts"] = list(discovered["managed_hosts"])[:8]

    return save_config(cfg, path)
