"""CLI entry point for launching, syncing, scanning, and configuring DailyDash TUI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from daily_dash import __version__
from daily_dash.app import DailyDashApp
from daily_dash.config import (
    get_default_config_path,
    load_config,
    merge_discovered_devices,
    save_config,
    write_sample_config,
)
from daily_dash.discovery import (
    fetch_all_nest_sdm_thermostats,
    format_smart_device_state,
    scan_network,
)
from daily_dash.google_sync import (
    fetch_eddies_list_events,
    fetch_live_calendar_events,
    sync_config_with_google,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dailydash",
        description="Launch your customized multi-pane terminal TUI dashboard for daily life.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"dailydash {__version__}",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=str,
        default=None,
        help="Path to custom config.yaml (default: ~/.config/daily-dash/config.yaml)",
    )
    parser.add_argument(
        "--init-config",
        action="store_true",
        help="Generate your personalized config.yaml (preserves saved auth/.ics URLs and auto-syncs) and exit",
    )
    parser.add_argument(
        "--sync-google",
        action="store_true",
        help="Pull today's live Calendar events, Google Docs tasks, & Apps Script statuses into config.yaml and exit",
    )
    parser.add_argument(
        "--setup-calendar",
        action="store_true",
        help="Interactive setup to connect live Google Calendar (.ics secret URLs) or test macOS Calendar.app",
    )
    parser.add_argument(
        "--setup-nest",
        action="store_true",
        help="Interactive setup to connect live Google Nest SDM / Home Assistant or update thermostat readings",
    )
    parser.add_argument(
        "--scan-network",
        action="store_true",
        help="Scan local LAN (mDNS/Bonjour, ARP, Google Cast :8009, Nest MAC OUI, SSH :22) and update config.yaml",
    )
    parser.add_argument(
        "--subnet",
        type=str,
        default=None,
        help="Optional IPv4 CIDR subnet to scan with --scan-network (e.g., 192.168.86.0/24)",
    )
    parser.add_argument(
        "--configure",
        action="store_true",
        help="Run the interactive CLI setup wizard to customize your hosts, devices, and Calendar sync",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run with cached/local providers without making network calls",
    )
    parser.add_argument(
        "--export-svg",
        type=str,
        default=None,
        metavar="PATH",
        help="Render the dashboard headlessly and export an SVG snapshot to PATH",
    )
    return parser


def _print_scan_results(console: Console, result: dict[str, Any]) -> None:
    console.print(
        f"[bold cyan]🔍 Scanned Subnet:[/bold cyan] {result['subnet']} "
        f"(Local IP: [bold]{result['local_ip']}[/bold])"
    )

    gh_devs = result.get("google_home_devices", [])
    hosts = result.get("managed_hosts", [])

    table = Table(title="Discovered LAN Hosts & Smart Home Devices", show_lines=False)
    table.add_column("Category", style="bold cyan")
    table.add_column("Name / Hostname", style="bold white")
    table.add_column("IP / Location", style="green")
    table.add_column("Details", style="grey78")

    for h in hosts:
        table.add_row("💻 Managed Host", str(h.get("hostname")), str(h.get("ip", "")), str(h.get("role", "")))

    for d in gh_devs:
        table.add_row("🏠 Smart Device", str(d.get("name")), str(d.get("room", "")), str(d.get("state", "")))

    console.print(table)


def _run_setup_calendar(console: Console, config: dict[str, Any], target_path: Path) -> Path:
    console.print(
        Panel.fit(
            "[bold magenta]DailyDash — Live Calendar Setup (Zero-OAuth .ics or macOS Calendar)[/bold magenta]\n"
            "In Google Calendar (web) → Settings → select your calendar (e.g. mjalexja@gmail.com)\n"
            "→ Integrate calendar → copy [bold]Secret address in iCal format[/bold] (ends in .ics).\n"
            "DailyDash also automatically checks macOS Calendar.app on MacBooks!",
            border_style="magenta",
        )
    )

    ics_list: list[dict[str, str]] = list(config.get("calendar_ics_urls") or [])
    if ics_list:
        console.print(f"[cyan]Currently configured .ics calendars ({len(ics_list)}):[/cyan]")
        for item in ics_list:
            name = item.get("name", "Calendar") if isinstance(item, dict) else "Calendar"
            url = item.get("url", "") if isinstance(item, dict) else str(item)
            console.print(f"  • [bold]{name}[/bold]: {url[:60]}...")
        if Confirm.ask("Clear existing .ics URLs and re-enter?", default=False):
            ics_list = []

    while True:
        url = Prompt.ask("Paste Google Calendar .ics URL (or press Enter to finish)", default="").strip()
        if not url:
            break
        label = Prompt.ask("Calendar label (e.g. Family, Personal, Work)", default="Family").strip()
        ics_list.append({"name": label, "url": url})

    config["calendar_ics_urls"] = ics_list

    eddie_url = Prompt.ask(
        "Paste Eddie's List Google Calendar .ics URL (optional, press Enter to keep current)",
        default=str(config.get("eddies_list_ics_url", "")),
    ).strip()
    if eddie_url:
        config["eddies_list_ics_url"] = eddie_url

    import datetime

    events, source = fetch_live_calendar_events(config)
    if source:
        config["calendar_events"] = events
        config["calendar_synced_date"] = datetime.date.today().isoformat()
        config["calendar_source"] = source
        console.print(
            f"[bold green]✓ Connected ({source}) — fetched {len(events)} event(s) for today![/bold green]"
        )
    else:
        console.print("[yellow]No live personal calendar source responded yet; saved config.[/yellow]")

    eddie_events, eddie_src = fetch_eddies_list_events(config)
    if eddie_src:
        config["eddies_list_events"] = eddie_events
        config["eddies_list_synced_date"] = datetime.date.today().isoformat()
        config["eddies_list_source"] = eddie_src
        console.print(
            f"[bold cyan]✓ Connected ({eddie_src}) — sorted {len(eddie_events)} nearby events by distance![/bold cyan]"
        )

    saved = save_config(config, target_path)
    console.print(f"[bold green]✓ Saved calendar config to:[/bold green] {saved}")
    return saved


def _run_setup_nest(console: Console, config: dict[str, Any], target_path: Path) -> Path:
    console.print(
        Panel.fit(
            "[bold yellow]DailyDash — Nest Thermostat Setup[/bold yellow]\n"
            "Google Nest Thermostats do not expose local Wi-Fi HTTP APIs.\n"
            "You can connect [bold]Google Nest SDM API[/bold], [bold]Home Assistant[/bold], "
            "or update manual baseline readings right now.",
            border_style="yellow",
        )
    )

    mode = Prompt.ask(
        "Choose Nest integration mode",
        choices=["sdm", "ha", "manual"],
        default="sdm",
    )

    auth = config.setdefault("smart_home_auth", {})
    if mode == "sdm":
        auth["google_sdm_project_id"] = Prompt.ask(
            "Google Device Access Project ID",
            default=str(auth.get("google_sdm_project_id", "")),
        ).strip()
        auth["google_sdm_client_id"] = Prompt.ask(
            "OAuth Client ID",
            default=str(auth.get("google_sdm_client_id", "")),
        ).strip()
        auth["google_sdm_client_secret"] = Prompt.ask(
            "OAuth Client Secret",
            default=str(auth.get("google_sdm_client_secret", "")),
        ).strip()
        auth["google_sdm_refresh_token"] = Prompt.ask(
            "OAuth Refresh Token (leave blank if using temporary access token)",
            default=str(auth.get("google_sdm_refresh_token", "")),
        ).strip()
        if not auth["google_sdm_refresh_token"]:
            auth["google_sdm_access_token"] = Prompt.ask(
                "Temporary SDM Access Token",
                default=str(auth.get("google_sdm_access_token", "")),
            ).strip()

        live_tstats = fetch_all_nest_sdm_thermostats(auth_cfg=auth, timeout=4.0)
        if live_tstats:
            config["google_home_devices"] = merge_discovered_devices(
                config.get("google_home_devices", []),
                live_tstats,
            )
            console.print(
                f"[bold green]✓ Connected to Google Nest SDM — pulled {len(live_tstats)} live thermostat(s)![/bold green]"
            )
            for t in live_tstats:
                console.print(f"  • [bold]{t['name']}[/bold]: {t['state']}")
        else:
            console.print("[yellow]Could not pull live thermostats with those SDM credentials yet (saved anyway).[/yellow]")

    elif mode == "ha":
        auth["ha_url"] = Prompt.ask(
            "Home Assistant URL (e.g. http://homeassistant.local:8123)",
            default=str(auth.get("ha_url", "")),
        ).strip()
        auth["ha_token"] = Prompt.ask(
            "Home Assistant Long-Lived Access Token",
            default=str(auth.get("ha_token", "")),
        ).strip()
        live_tstats = fetch_all_nest_sdm_thermostats(auth_cfg=auth, timeout=4.0)
        if live_tstats:
            config["google_home_devices"] = merge_discovered_devices(
                config.get("google_home_devices", []),
                live_tstats,
            )
            console.print(
                f"[bold green]✓ Connected to Home Assistant — pulled {len(live_tstats)} live thermostat(s)![/bold green]"
            )
    else:
        for dev in config.get("google_home_devices", []):
            if dev.get("type") != "thermostat":
                continue
            console.print(f"\n[bold cyan]{dev.get('name')}[/bold cyan]")
            amb = float(Prompt.ask("  Current indoor temp (°F)", default=str(dev.get("temp_f", 66))))
            tgt = float(Prompt.ask("  Target setpoint (°F)", default=str(dev.get("target_f", 67))))
            dev["temp_f"] = round(amb, 1) if amb % 1 else int(amb)
            dev["target_f"] = round(tgt, 1) if tgt % 1 else int(tgt)
            dev["hvac_mode"] = "Heating" if amb < tgt else "Idle"
            dev["source"] = "Manual"
            dev["state"] = format_smart_device_state(dev)

    saved = save_config(config, target_path)
    console.print(f"[bold green]✓ Saved Nest configuration to:[/bold green] {saved}")
    return saved


def _run_interactive_wizard(console: Console, config: dict[str, Any], target_path: Path) -> Path:
    console.print(
        Panel.fit(
            "[bold cyan]DailyDash TUI — Interactive Configuration Wizard[/bold cyan]\n"
            "Customize your profile, scan your LAN for Google Home & MacBook hosts, and sync your Calendar.",
            border_style="cyan",
        )
    )

    prof = config.setdefault("profile", {})
    prof["name"] = Prompt.ask("Your Name", default=str(prof.get("name", "Alex")))
    prof["primary_host"] = Prompt.ask(
        "Primary MacBook / Workstation Hostname",
        default=str(prof.get("primary_host", "Alex-MacBook-Pro.local")),
    )
    prof["location"] = Prompt.ask(
        "Weather Location Label",
        default=str(prof.get("location", "San Francisco, CA")),
    )
    prof["temperature_unit"] = Prompt.ask(
        "Temperature Unit",
        choices=["fahrenheit", "celsius"],
        default=str(prof.get("temperature_unit", "fahrenheit")),
    )

    if Confirm.ask("Scan your local network (LAN / mDNS / Google Cast) for devices now?", default=True):
        res = scan_network(
            auth_cfg=config.get("smart_home_auth"),
            existing_devices=config.get("google_home_devices"),
        )
        _print_scan_results(console, res)
        config["google_home_devices"] = merge_discovered_devices(
            config.get("google_home_devices", []),
            res.get("google_home_devices", []),
        )
        if res.get("managed_hosts"):
            config["managed_hosts"] = list(res["managed_hosts"])[:6]

    if Confirm.ask("Configure Google Calendar .ics live URLs now?", default=False):
        _run_setup_calendar(console, config, target_path)

    if Confirm.ask("Sync live events & tasks from connected Calendar / Google Docs now?", default=True):
        sync_config_with_google(config)
        console.print(
            f"[green]✓ Synced {len(config.get('calendar_events', []))} today calendar events "
            f"and {len(config.get('tasks', []))} tasks.[/green]"
        )

    saved = save_config(config, target_path)
    console.print(f"[bold green]✓ Saved personalized configuration to:[/bold green] {saved}")
    return saved


def _export_svg_snapshot(config: dict, output_path: str, offline: bool = False) -> None:
    import asyncio

    async def _capture() -> None:
        app = DailyDashApp(config=config, offline=offline)
        async with app.run_test(size=(150, 44)) as pilot:
            await pilot.pause(0.4)
            app.save_screenshot(filename=Path(output_path).name, path=str(Path(output_path).parent))

    asyncio.run(_capture())


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    console = Console()
    target_path = Path(args.config) if args.config else get_default_config_path()

    if args.init_config:
        written = write_sample_config(
            target_path,
            sync_google=not args.offline,
            scan_lan=args.scan_network,
            subnet=args.subnet,
        )
        console.print(f"[bold green]✓ Generated personalized config at:[/bold green] {written}")
        return 0

    config = load_config(target_path)

    if args.setup_calendar:
        _run_setup_calendar(console, config, target_path)
        return 0

    if args.setup_nest:
        _run_setup_nest(console, config, target_path)
        return 0

    if args.configure:
        _run_interactive_wizard(console, config, target_path)
        return 0

    if args.scan_network:
        res = scan_network(
            subnet=args.subnet,
            auth_cfg=config.get("smart_home_auth"),
            existing_devices=config.get("google_home_devices"),
        )
        _print_scan_results(console, res)
        config["google_home_devices"] = merge_discovered_devices(
            config.get("google_home_devices", []),
            res.get("google_home_devices", []),
        )
        if res.get("managed_hosts"):
            config["managed_hosts"] = list(res["managed_hosts"])[:6]
        saved = save_config(config, target_path)
        console.print(f"[bold green]✓ Updated config with discovered LAN devices at:[/bold green] {saved}")
        if not args.sync_google and not args.export_svg:
            return 0

    if args.sync_google:
        sync_config_with_google(config)
        saved = save_config(config, target_path)
        src = config.get("calendar_source") or "local"
        console.print(
            f"[bold green]✓ Synced Calendar ({len(config.get('calendar_events', []))} today events via {src}) "
            f"& Google Docs ({len(config.get('tasks', []))} tasks) to:[/bold green] {saved}"
        )
        if not args.export_svg:
            return 0

    if args.export_svg:
        out = Path(args.export_svg).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        _export_svg_snapshot(config, str(out), offline=args.offline)
        console.print(f"[bold cyan]✓ Exported dashboard SVG snapshot to:[/bold cyan] {out}")
        return 0

    app = DailyDashApp(config=config, offline=args.offline)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
