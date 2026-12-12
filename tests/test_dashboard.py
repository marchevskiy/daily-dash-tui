"""Tests for DailyDash TUI."""

from __future__ import annotations

from pathlib import Path

import pytest

from daily_dash.app import DailyDashApp
from daily_dash.cli import main
from daily_dash.config import load_config, write_sample_config
from daily_dash.discovery import get_local_ip_and_subnet, parse_arp_neighbors, scan_network
from daily_dash.google_sync import _format_event_window
from daily_dash.providers import (
    collect_system_metrics,
    get_fallback_tides,
    get_fallback_weather,
    get_git_dev_pulse,
    get_world_clock_strings,
)
from daily_dash.widgets import (
    CalendarPane,
    CommunityExtrasPane,
    SmartHomePane,
    SystemMonitorPane,
    TasksEmailPane,
    WeatherPane,
)


def test_config_roundtrip(tmp_path: Path) -> None:
    sample_file = tmp_path / "config.yaml"
    write_sample_config(sample_file, sync_google=False, scan_lan=False)
    assert sample_file.exists()

    loaded = load_config(sample_file)
    assert loaded["profile"]["primary_host"] == "Alex-MacBook-Pro.local"
    assert loaded["profile"]["tide_station_id"] == "9414290"
    assert len(loaded["automations"]) == 4
    # Both Nest Thermostats (Upstairs & Downstairs) have accurate baseline temps
    assert len(loaded["google_home_devices"]) == 2
    assert loaded["google_home_devices"][0]["name"] == "Nest Thermostat (Upstairs)"
    assert loaded["google_home_devices"][0]["temp_f"] == 66
    assert loaded["google_home_devices"][0]["target_f"] == 67
    assert loaded["google_home_devices"][0]["hvac_mode"] == "Heating"
    assert loaded["google_home_devices"][1]["name"] == "Nest Thermostat (Downstairs)"
    assert loaded["google_home_devices"][1]["temp_f"] == 63
    assert loaded["google_home_devices"][1]["target_f"] == 60
    assert loaded["google_home_devices"][1]["hvac_mode"] == "Idle"
    assert len(loaded["tasks"]) >= 3


def test_network_discovery_helpers() -> None:
    from daily_dash.config import DEFAULT_CONFIG, merge_discovered_devices
    from daily_dash.discovery import discover_lan_nest_thermostats

    local_ip, subnet = get_local_ip_and_subnet()
    assert "." in local_ip
    assert "/24" in subnet

    neighbors = parse_arp_neighbors()
    assert isinstance(neighbors, list)

    scan_res = scan_network(max_hosts=4, timeout=0.05)
    assert "managed_hosts" in scan_res
    assert "google_home_devices" in scan_res
    assert len(scan_res["managed_hosts"]) >= 1

    # Verify LAN Nest OUI discovery preserves saved temperatures instead of overwriting with 69/70
    fake_arp = [
        {"ip": "192.168.86.41", "mac": "18:b4:30:aa:bb:01", "hostname": "nest-upstairs.lan"},
        {"ip": "192.168.86.42", "mac": "64:16:66:aa:bb:02", "hostname": "nest-downstairs.lan"},
    ]
    lan_tstats = discover_lan_nest_thermostats(
        arp_items=fake_arp,
        exclude_ips=set(),
        existing_thermostats=DEFAULT_CONFIG["google_home_devices"],
    )
    assert len(lan_tstats) == 2
    assert lan_tstats[0]["temp_f"] == 66 and lan_tstats[0]["target_f"] == 67
    assert lan_tstats[1]["temp_f"] == 63 and lan_tstats[1]["target_f"] == 60

    # Verify that discovering 2 physical LAN speakers yields BOTH Nest Thermostats + 2 real speakers (4 rows total)
    two_real_speakers = [
        {"id": "cast-1", "name": "Office Speaker", "room": "Office", "type": "speaker", "volume_pct": 50},
        {"id": "cast-2", "name": "Bedroom Speaker", "room": "Bedroom", "type": "speaker", "volume_pct": 35},
    ]
    merged = merge_discovered_devices(DEFAULT_CONFIG["google_home_devices"], two_real_speakers)
    assert len(merged) == 4
    assert merged[0]["type"] == "thermostat"
    assert merged[1]["type"] == "thermostat"
    assert merged[0]["name"] == "Nest Thermostat (Upstairs)"
    assert merged[1]["name"] == "Nest Thermostat (Downstairs)"
    speakers_in_merged = [d for d in merged if d["type"] == "speaker"]
    assert len(speakers_in_merged) == 2
    assert [s["name"] for s in speakers_in_merged] == ["Office Speaker", "Bedroom Speaker"]


def test_google_sync_time_formatter_and_ics_parser() -> None:
    import datetime
    from daily_dash.google_sync import parse_ics_events_for_date

    label, s_dt, e_dt = _format_event_window(
        "2026-12-12T15:00:00-08:00",
        "2026-12-12T18:30:00-08:00",
    )
    assert label == "15:00 - 18:30"
    assert s_dt is not None and e_dt is not None

    sample_ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261212
DTEND;VALUE=DATE:20261213
SUMMARY:Property Taxes Due
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/Los_Angeles:20261212T150000
DTEND;TZID=America/Los_Angeles:20261212T183000
SUMMARY:Holiday Potluck!
LOCATION:1225 Harrison Ave\\, Redwood City
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/Los_Angeles:20261125T090000
DTEND;TZID=America/Los_Angeles:20261125T130000
SUMMARY:Old Thanksgiving Event
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/Los_Angeles:20261107T070000
DTEND;TZID=America/Los_Angeles:20261107T140000
RRULE:FREQ=WEEKLY;BYDAY=SA
SUMMARY:Alemany Farmers Market
END:VEVENT
END:VCALENDAR
"""
    target = datetime.date(2026, 12, 12)  # Saturday
    parsed = parse_ics_events_for_date(sample_ics, target, cal_label="Family")
    titles = [item[1]["title"] for item in parsed]
    assert "Property Taxes Due" in titles
    assert "Holiday Potluck!" in titles
    assert "Alemany Farmers Market" in titles
    assert "Old Thanksgiving Event" not in titles


def test_calendar_pane_filters_out_stale_thanksgiving_events() -> None:
    import datetime

    stale_cfg = {
        "calendar_synced_date": "2026-11-25",
        "calendar_events": [
            {
                "date": "2026-11-25",
                "time": "09:00 - 13:00",
                "title": "Daly City Farmers Market (Pre-Thanksgiving)",
                "location": "Serramonte Ctr",
                "status": "upcoming",
                "calendar": "Family",
            }
        ],
    }
    pane = CalendarPane(stale_cfg)
    today_evs, is_stale = pane._today_events_with_live_status()
    assert today_evs == []
    assert is_stale is True

    today_iso = datetime.date.today().isoformat()
    fresh_cfg = {
        "calendar_synced_date": today_iso,
        "calendar_events": [
            {
                "date": today_iso,
                "time": "15:00 - 18:30",
                "title": "Holiday Potluck!",
                "location": "Redwood City",
                "status": "upcoming",
                "calendar": "Family",
            }
        ],
    }
    pane_fresh = CalendarPane(fresh_cfg)
    fresh_evs, is_stale_fresh = pane_fresh._today_events_with_live_status()
    assert len(fresh_evs) == 1
    assert fresh_evs[0]["title"] == "Holiday Potluck!"
    assert is_stale_fresh is False


def test_eddies_list_proximity_sorting_and_scope() -> None:
    import datetime
    from daily_dash.google_sync import score_eddies_list_event

    # Verify Balboa Park / SF home proximity scoring puts SF venues far closer than Napa/Santa Rosa
    d_sf, area_sf = score_eddies_list_event(
        "The Haunted Toys of Christmas, The Gregangelo Museum",
        "The Gregangelo Museum",
        home_lat=37.7249,
        home_lon=-122.4450,
    )
    d_napa, area_napa = score_eddies_list_event(
        "Santa's Helpers Holiday Market, Napa",
        "Napa",
        home_lat=37.7249,
        home_lon=-122.4450,
    )
    assert area_sf == "St. Francis Wood"
    assert d_sf < 3.0
    assert area_napa == "Napa"
    assert d_napa > 30.0

    today_iso = datetime.date.today().isoformat()
    cfg = {
        "eddies_list_synced_date": today_iso,
        "eddies_list_events": [
            {"date": today_iso, "title": "Far Napa Market", "area": "Napa", "distance_mi": 40.5},
            {"date": today_iso, "title": "Close SF Event", "area": "Mission SF", "distance_mi": 2.6},
            {"date": "2020-01-01", "title": "Past Event", "area": "Mission SF", "distance_mi": 1.0},
        ],
    }
    pane = CalendarPane(cfg)
    # Default: eddies_nearby_only=True (<= 10 mi) and past events filtered out
    nearby = pane._nearby_eddies_events()
    assert len(nearby) == 1
    assert nearby[0]["title"] == "Close SF Event"

    # Toggle to All Bay Area -> includes Napa sorted after Close SF Event
    pane.eddies_nearby_only = False
    all_bay = pane._nearby_eddies_events()
    assert [e["title"] for e in all_bay] == ["Close SF Event", "Far Napa Market"]


def test_providers_metrics_tides_and_clocks() -> None:
    metrics = collect_system_metrics("Alex-MacBook-Pro.local")
    assert metrics.hostname == "Alex-MacBook-Pro.local"
    assert 0.0 <= metrics.cpu_total_pct <= 100.0
    assert metrics.mem_total_gb > 0

    tides = get_fallback_tides()
    assert tides.station_id == "9414290"
    assert len(tides.events) == 4

    weather = get_fallback_weather("San Francisco, CA", "fahrenheit")
    assert weather.unit_symbol == "°F"
    assert len(weather.forecast) >= 3
    assert weather.tides is not None
    assert weather.tides.station_id == "9414290"

    clocks = get_world_clock_strings([{"label": "UTC", "tz": "UTC"}])
    assert len(clocks) == 1
    assert clocks[0][0] == "UTC"

    git_pulse = get_git_dev_pulse()
    assert "repo" in git_pulse
    assert "branch" in git_pulse


def test_cli_init_config(tmp_path: Path) -> None:
    cfg_path = tmp_path / "custom.yaml"
    rc = main(["--init-config", "--offline", "--config", str(cfg_path)])
    assert rc == 0
    assert cfg_path.exists()


@pytest.mark.asyncio
async def test_tui_panes_and_dynamic_zoom() -> None:
    import copy
    from daily_dash.config import DEFAULT_CONFIG

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["google_home_devices"].append(
        {
            "id": "cast-test-1",
            "name": "Living Room Speaker",
            "room": "Living Room",
            "type": "speaker",
            "volume_pct": 40,
            "muted": False,
            "media": "Idle",
            "state": "Idle • Vol 40%",
            "online": True,
            "active": True,
        }
    )
    app = DailyDashApp(config=cfg, offline=True)
    async with app.run_test(size=(150, 44)) as pilot:
        sys_pane = app.query_one("#pane-system", SystemMonitorPane)
        home_pane = app.query_one("#pane-home", SmartHomePane)
        weather_pane = app.query_one("#pane-weather", WeatherPane)
        tasks_pane = app.query_one("#pane-tasks", TasksEmailPane)
        cal_pane = app.query_one("#pane-calendar", CalendarPane)
        extras_pane = app.query_one("#pane-extras", CommunityExtrasPane)

        assert sys_pane is not None
        assert weather_pane.report.tides is not None
        assert len(extras_pane.automations) == 4
        assert cal_pane is not None

        # Focus pane 2 (Smart Home), toggle Nest Thermostat (index 0), and adjust target temperature with +
        await pilot.press("2")
        assert app.focused == home_pane
        assert home_pane.devices[0]["type"] == "thermostat"
        initial_state = home_pane.devices[0]["active"]
        await pilot.press("space")
        assert home_pane.devices[0]["active"] is not initial_state
        initial_target = float(home_pane.devices[0]["target_f"])
        await pilot.press("+")
        assert float(home_pane.devices[0]["target_f"]) == initial_target + 1.0

        # Navigate down past both Nest Thermostats (indices 0 & 1) to Living Room Speaker (index 2)
        await pilot.press("j")
        assert home_pane.devices[home_pane.selected_idx]["type"] == "thermostat"
        await pilot.press("j")
        assert home_pane.devices[home_pane.selected_idx]["type"] == "speaker"
        initial_vol = int(home_pane.devices[home_pane.selected_idx]["volume_pct"])
        await pilot.press("+")
        assert int(home_pane.devices[home_pane.selected_idx]["volume_pct"]) == min(100, initial_vol + 5)
        await pilot.press("m")
        assert home_pane.devices[home_pane.selected_idx]["muted"] is True

        # Focus pane 4 (Tasks & Email) and toggle task completion
        await pilot.press("4")
        assert app.focused == tasks_pane
        initial_done = tasks_pane.tasks[0]["done"]
        await pilot.press("space")
        assert tasks_pane.tasks[0]["done"] is not initial_done

        # Focus pane 6 (Extras / Automations) and start Pomodoro timer
        await pilot.press("6")
        assert app.focused == extras_pane
        assert extras_pane.pomo_running is False
        await pilot.press("p")
        assert extras_pane.pomo_running is True

        # Test zooming & unzooming pane — verify grid switches to 1x1 zoomed class and pane expands
        await pilot.press("z")
        await pilot.pause(0.1)
        grid = app.query_one("#dashboard-grid")
        assert grid.has_class("zoomed")
        assert extras_pane.has_class("maximized")
        assert sys_pane.has_class("hidden-pane")
        assert extras_pane.size.width > 120
        assert extras_pane.size.height > 35

        await pilot.press("z")
        await pilot.pause(0.1)
        assert not grid.has_class("zoomed")
        assert not extras_pane.has_class("maximized")
        assert not sys_pane.has_class("hidden-pane")
