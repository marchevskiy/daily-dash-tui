"""Responsive Textual pane widgets for DailyDash TUI."""

from __future__ import annotations

import datetime
from typing import Any

from rich.console import Group
from rich.rule import Rule
from rich.table import Table
from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.reactive import reactive
from textual.widgets import Static

from daily_dash.providers import (
    SystemMetrics,
    WeatherReport,
    collect_system_metrics,
    get_fallback_weather,
    get_git_dev_pulse,
    get_world_clock_strings,
)


def _render_bar(pct: float, width: int = 18) -> Text:
    """Render an htop-style color-coded progress bar that scales to width."""
    bar_w = max(8, width)
    clamped = max(0.0, min(100.0, pct))
    filled = int(round((clamped / 100.0) * bar_w))
    empty = max(0, bar_w - filled)
    if clamped < 60:
        color = "bright_green"
    elif clamped < 85:
        color = "bright_yellow"
    else:
        color = "bright_red"

    bar = Text("[", style="dim")
    bar.append("█" * filled, style=color)
    bar.append("░" * empty, style="grey35")
    bar.append(f"] {clamped:5.1f}%", style=f"bold {color}")
    return bar


def _pane_divider(style: str = "grey27") -> Rule:
    """Full-width horizontal divider that automatically stretches to pane width."""
    return Rule(style=style, characters="─")


class ResponsivePane(Static, can_focus=True):
    """Base pane that tracks its dynamic width/height and re-renders on resize or zoom."""

    def _dims(self) -> tuple[int, int, bool]:
        w = self.size.width if self.size.width > 10 else 48
        h = self.size.height if self.size.height > 6 else 18
        is_zoomed = self.has_class("maximized") or w >= 90 or h >= 28
        return w, h, is_zoomed

    def on_resize(self, event: events.Resize) -> None:
        self.refresh_view()

    def refresh_view(self) -> None:
        self.update(self._build_renderable())

    def _build_renderable(self) -> Group:
        return Group()


class SystemMonitorPane(ResponsivePane):
    """Pane 1: Simplified htop & MacBook / Managed Fleet Monitor."""

    DEFAULT_CSS = """
    SystemMonitorPane {
        border: round #38bdf8;
        padding: 0 1;
        width: 100%;
        height: 100%;
        background: #0f172a;
    }
    SystemMonitorPane:focus {
        border: double #7dd3fc;
        background: #131c31;
    }
    """

    def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.border_title = " 💻 MacBook & Fleet Monitor (htop) "
        self.config = config
        self.metrics: SystemMetrics = collect_system_metrics(
            config.get("profile", {}).get("primary_host")
        )

    def refresh_metrics(self) -> None:
        self.metrics = collect_system_metrics(
            self.config.get("profile", {}).get("primary_host"),
            max_procs=25,
        )
        self.refresh_view()

    def on_mount(self) -> None:
        self.refresh_metrics()

    def _build_renderable(self) -> Group:
        w, h, is_zoomed = self._dims()
        m = self.metrics
        bar_w = max(12, min(64, w - 26))

        header = Text()
        header.append(f"Host: {m.hostname} ", style="bold cyan")
        header.append(f"• Up {m.uptime_str} ", style="grey70")
        batt_icon = "⚡" if m.power_plugged else "🔋"
        header.append(f"• {batt_icon} {m.battery_pct:.0f}%", style="bold green")
        if is_zoomed:
            header.append(f"  •  {m.os_summary}", style="grey62")

        gauges = Table.grid(padding=(0, 1), expand=True)
        gauges.add_column(style="bold white", width=5)
        gauges.add_column(ratio=1)
        gauges.add_column(style="dim", justify="right", width=16)

        gauges.add_row(
            "CPU",
            _render_bar(m.cpu_total_pct, bar_w),
            f"Load {m.load_avg[0]:.2f} {m.load_avg[1]:.2f}",
        )
        gauges.add_row(
            "MEM",
            _render_bar(m.mem_pct, bar_w),
            f"{m.mem_used_gb}/{m.mem_total_gb}G (Swp {m.swap_pct:.0f}%)",
        )
        gauges.add_row(
            "DSK",
            _render_bar(m.disk_pct, bar_w),
            f"{m.disk_used_gb:.0f}/{m.disk_total_gb:.0f}G",
        )

        # Per-core mini spark strip
        core_line = Text("Cores: ", style="dim")
        blocks = " ▂▃▄▅▆▇█"
        max_cores = 24 if is_zoomed else 12
        for c in m.cpu_cores_pct[:max_cores]:
            idx = min(len(blocks) - 1, int((c / 100.0) * (len(blocks) - 1)))
            col = "green" if c < 60 else ("yellow" if c < 85 else "red")
            core_line.append(blocks[idx], style=f"bold {col}")
        core_line.append(f"   Net ↑{m.net_sent_mb:.1f}MB ↓{m.net_recv_mb:.1f}MB", style="grey70")

        # Dynamically calculate how many process rows fit the available height
        reserved_rows = 12 if is_zoomed else 9
        max_proc_rows = max(4, min(len(m.top_processes), h - reserved_rows))

        proc_table = Table(
            show_header=True,
            header_style="bold #38bdf8",
            box=None,
            padding=(0, 1),
            expand=True,
        )
        proc_table.add_column("PID", style="dim", width=7)
        proc_table.add_column("PROCESS", style="white", ratio=1)
        if is_zoomed:
            proc_table.add_column("STATE", style="grey70", width=8)
        proc_table.add_column("CPU%", justify="right", width=7)
        proc_table.add_column("MEM%", justify="right", width=7)

        for p in m.top_processes[:max_proc_rows]:
            c_style = "bold red" if p.cpu_pct > 50 else ("yellow" if p.cpu_pct > 15 else "green")
            if is_zoomed:
                proc_table.add_row(
                    str(p.pid),
                    p.name,
                    p.status,
                    Text(f"{p.cpu_pct:5.1f}", style=c_style),
                    f"{p.mem_pct:5.1f}",
                )
            else:
                proc_table.add_row(
                    str(p.pid),
                    p.name[:22],
                    Text(f"{p.cpu_pct:4.1f}", style=c_style),
                    f"{p.mem_pct:4.1f}",
                )

        # Managed Fleet section: full table when zoomed, compact strip in grid mode
        hosts = self.config.get("managed_hosts", [])
        if is_zoomed and hosts:
            fleet_tbl = Table(
                show_header=True,
                header_style="bold cyan",
                box=None,
                padding=(0, 1),
                expand=True,
            )
            fleet_tbl.add_column("MANAGED HOST", style="bold white", ratio=1)
            fleet_tbl.add_column("IP ADDRESS", style="cyan", width=16)
            fleet_tbl.add_column("ROLE / DETAILS", style="grey78", ratio=1)
            fleet_tbl.add_column("METRICS", justify="right", width=22)
            for host in hosts:
                h_cpu = host.get("cpu_pct")
                h_mem = host.get("mem_pct")
                metric_str = (
                    f"CPU {h_cpu:.1f}% • MEM {h_mem:.1f}%"
                    if h_cpu is not None
                    else f"⚡ Batt {host.get('battery_pct', 92)}%"
                )
                fleet_tbl.add_row(
                    f"● {host.get('hostname', '')}",
                    str(host.get("ip", "")),
                    str(host.get("role", "")),
                    Text(metric_str, style="green"),
                )
            return Group(header, gauges, core_line, _pane_divider(), proc_table, _pane_divider(), fleet_tbl)

        fleet_line = Text("Fleet: ", style="bold #38bdf8")
        for host in hosts[1:4]:
            h_name = host.get("hostname", "").split(".")[0]
            h_cpu = host.get("cpu_pct", 0.0)
            fleet_line.append(f"● {h_name} ", style="green")
            fleet_line.append(f"({h_cpu:.0f}% CPU)  ", style="grey70")

        return Group(header, gauges, core_line, _pane_divider(), proc_table, _pane_divider(), fleet_line)


class SmartHomePane(ResponsivePane):
    """Pane 2: Google Home & Matter Connected Devices with live speaker volume & thermostat temperatures."""

    BINDINGS = [
        Binding("j,down", "cursor_down", "Next Device", show=False),
        Binding("k,up", "cursor_up", "Prev Device", show=False),
        Binding("space,enter", "toggle_device", "Toggle Device", show=True),
        Binding("+,=,right,]", "level_up", "+Vol/+Temp", show=True),
        Binding("-,_,left,[", "level_down", "-Vol/-Temp", show=True),
        Binding("m", "mute_speaker", "Mute Speaker", show=False),
    ]

    DEFAULT_CSS = """
    SmartHomePane {
        border: round #34d399;
        padding: 0 1;
        width: 100%;
        height: 100%;
        background: #0f172a;
    }
    SmartHomePane:focus {
        border: double #6ee7b7;
        background: #112224;
    }
    """

    selected_idx: reactive[int] = reactive(0)

    def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.border_title = " 🏠 Google Home, Speakers & Thermostats [Space: Toggle | +/-: Vol/Temp | s: Scan] "
        self.devices: list[dict[str, Any]] = list(config.get("google_home_devices", []))

    def reload_devices(self, devices: list[dict[str, Any]]) -> None:
        self.devices = list(devices)
        self.selected_idx = 0
        self.refresh_view()

    def on_mount(self) -> None:
        self.refresh_view()

    def watch_selected_idx(self) -> None:
        self.refresh_view()

    def action_cursor_down(self) -> None:
        if self.devices:
            self.selected_idx = (self.selected_idx + 1) % len(self.devices)

    def action_cursor_up(self) -> None:
        if self.devices:
            self.selected_idx = (self.selected_idx - 1) % len(self.devices)

    def action_toggle_device(self) -> None:
        if not self.devices:
            return
        from daily_dash.discovery import format_smart_device_state

        dev = self.devices[self.selected_idx]
        dev["active"] = not dev.get("active", True)
        dtype = dev.get("type", "device")
        if dtype in ("thermostat", "speaker"):
            if dtype == "thermostat":
                dev["hvac_mode"] = "Heating" if dev["active"] else "Eco Mode"
            dev["state"] = format_smart_device_state(dev)
        elif dtype == "light":
            dev["state"] = "On • 85% Warm White (90+ CRI)" if dev["active"] else "Off • Standby"
        elif dtype == "lock":
            dev["state"] = "Locked • Battery 94%" if dev["active"] else "Unlocked • Manual"
        else:
            dev["state"] = "Active • All Clear" if dev["active"] else "Standby • Muted"
        self.refresh_view()
        self._persist_devices()

    def _persist_devices(self) -> None:
        try:
            if getattr(self.app, "offline", False):
                return
            from daily_dash.config import load_config, save_config

            cfg = load_config()
            cfg["google_home_devices"] = list(self.devices)
            save_config(cfg)
        except Exception:
            pass

    def action_level_up(self) -> None:
        self._adjust_level(+1)

    def action_level_down(self) -> None:
        self._adjust_level(-1)

    def action_mute_speaker(self) -> None:
        if not self.devices:
            return
        from daily_dash.discovery import format_smart_device_state, set_cast_volume_on_lan

        dev = self.devices[self.selected_idx]
        if dev.get("type") == "speaker":
            dev["muted"] = not dev.get("muted", False)
            dev["state"] = format_smart_device_state(dev)
            if dev.get("ip"):
                set_cast_volume_on_lan(dev["ip"], int(dev.get("volume_pct", 40)), muted=dev["muted"])
            self.refresh_view()
            self._persist_devices()

    def _adjust_level(self, direction: int) -> None:
        if not self.devices:
            return
        from daily_dash.discovery import format_smart_device_state, set_cast_volume_on_lan

        dev = self.devices[self.selected_idx]
        dtype = dev.get("type", "")
        if dtype == "speaker":
            curr = int(dev.get("volume_pct", 40))
            new_vol = max(0, min(100, curr + direction * 5))
            dev["volume_pct"] = new_vol
            dev["muted"] = False
            dev["state"] = format_smart_device_state(dev)
            if dev.get("ip"):
                set_cast_volume_on_lan(dev["ip"], new_vol, muted=False)
            self.refresh_view()
            self._persist_devices()
        elif dtype == "thermostat":
            curr_target = float(dev.get("target_f", 67))
            new_target = round(max(55.0, min(85.0, curr_target + direction * 1.0)), 1)
            dev["target_f"] = new_target
            amb = float(dev.get("temp_f", 66))
            dev["hvac_mode"] = "Heating" if amb < new_target else "Idle"
            dev["state"] = format_smart_device_state(dev)
            self.refresh_view()
            self._persist_devices()

    def _format_telemetry_badge(self, dev: dict[str, Any], is_zoomed: bool) -> Text:
        dtype = dev.get("type", "")
        if dtype == "thermostat":
            amb = dev.get("temp_f", 69)
            tgt = dev.get("target_f", 70)
            hum = dev.get("humidity")
            badge = Text("🌡️ ", style="bold bright_yellow")
            badge.append(f"Now {amb}°F", style="bold bright_white")
            badge.append(" │ ", style="grey50")
            badge.append(f"Set {tgt}°F", style="bold bright_yellow")
            if hum is not None and is_zoomed:
                badge.append(f" ({hum}% RH)", style="cyan")
            return badge
        if dtype == "speaker":
            vol = int(dev.get("volume_pct", 40))
            muted = dev.get("muted", False)
            if muted:
                return Text(f"🔇 Muted ({vol}%)", style="bold bright_red")
            bars = int(round((vol / 100.0) * (10 if is_zoomed else 5)))
            bar_str = "█" * bars + "░" * ((10 if is_zoomed else 5) - bars)
            txt = Text(f"🔊 {vol:3d}% ", style="bold bright_cyan")
            txt.append(bar_str, style="cyan")
            return txt
        if dtype == "lock":
            return Text("🔒 94% Batt", style="green")
        if dtype == "air":
            return Text("🍃 48% RH", style="bright_green")
        return Text("● Online", style="grey70")

    def _build_renderable(self) -> Group:
        _, h, is_zoomed = self._dims()
        active_count = sum(1 for d in self.devices if d.get("active"))

        # Compute quick header summary for all thermostats & speakers
        tstats = [d for d in self.devices if d.get("type") == "thermostat"]
        speakers = [d for d in self.devices if d.get("type") == "speaker"]
        summary = Text()
        summary.append("SF Smart Home: ", style="bold #34d399")
        summary.append(f"{active_count}/{len(self.devices)} active ", style="white")
        for idx, t_item in enumerate(tstats[:2]):
            lbl = "Up" if idx == 0 else "Down"
            summary.append(
                f"• 🌡️ {lbl}: Now {t_item.get('temp_f', 69)}°F (Set {t_item.get('target_f', 70)}°F) ",
                style="bold bright_yellow",
            )
        if speakers:
            s0 = speakers[0]
            summary.append(f"• 🔊 Vol {s0.get('volume_pct', 40)}%", style="bold bright_cyan")

        table = Table(
            show_header=True,
            header_style="bold #34d399",
            box=None,
            padding=(0, 1),
            expand=True,
        )
        table.add_column("", width=2)
        table.add_column("DEVICE", ratio=2)
        table.add_column("ROOM", style="grey70", ratio=1)
        table.add_column("NOW / SETPOINT / VOL", width=26 if is_zoomed else 21)
        table.add_column("STATE / DETAILS", ratio=2)

        icons = {
            "thermostat": "🌡️",
            "light": "💡",
            "speaker": "🔊",
            "lock": "🔒",
            "air": "🍃",
        }

        max_rows = len(self.devices) if is_zoomed else max(5, h - 6)
        for idx, dev in enumerate(self.devices[:max_rows]):
            is_sel = idx == self.selected_idx
            pointer = "▸" if is_sel else " "
            icon = icons.get(dev.get("type", ""), "📟")
            active = dev.get("active", False)
            dot_style = "bold bright_green" if active else "grey50"
            name_style = "bold reverse" if is_sel else ("bold white" if active else "grey62")
            state_style = "bright_green" if active else "grey58"

            table.add_row(
                Text(pointer, style="bold #34d399"),
                Text(f"{icon} {dev.get('name', 'Device')}", style=name_style),
                str(dev.get("room", "")),
                self._format_telemetry_badge(dev, is_zoomed),
                Text(f"● {dev.get('state', '')}", style=state_style if active else dot_style),
            )

        footer = Text(
            "↑/↓ + Space: Toggle  •  +/- (or ←/→): Adjust Speaker Vol% / Thermostat °F  •  m: Mute  •  s: Scan LAN",
            style="italic grey50",
        )
        return Group(summary, _pane_divider(), table, _pane_divider(), footer)


class WeatherPane(ResponsivePane):
    """Pane 3: Live Weather, 3-5 Day Forecast, and Local NOAA San Francisco Tides."""

    DEFAULT_CSS = """
    WeatherPane {
        border: round #fbbf24;
        padding: 0 1;
        width: 100%;
        height: 100%;
        background: #0f172a;
    }
    WeatherPane:focus {
        border: double #fde68a;
        background: #1e1b18;
    }
    """

    def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.border_title = " 🌦️ SF Weather & 🌊 Local NOAA Tides "
        prof = config.get("profile", {})
        self.report: WeatherReport = get_fallback_weather(
            prof.get("location", "San Francisco, CA"),
            prof.get("temperature_unit", "fahrenheit"),
            prof.get("tide_station_id", "9414290"),
            prof.get("tide_station_name", "San Francisco (Golden Gate / Ocean Beach)"),
        )

    def update_weather(self, report: WeatherReport) -> None:
        self.report = report
        self.refresh_view()

    def on_mount(self) -> None:
        self.refresh_view()

    def _build_renderable(self) -> Group:
        _, h, is_zoomed = self._dims()
        w = self.report
        badge = "LIVE" if w.is_live else "CACHED"
        badge_style = "bold bright_green" if w.is_live else "bold yellow"

        top = Text()
        top.append(f"{w.icon}  {w.temp:.1f}{w.unit_symbol} ", style="bold bright_yellow")
        top.append(f"{w.condition} ", style="bold white")
        top.append(f"[{badge}]  ", style=badge_style)
        top.append(f"📍 {w.location} (Feels {w.feels_like:.1f}{w.unit_symbol})", style="grey78")

        details = Table.grid(padding=(0, 2), expand=True)
        details.add_column(ratio=1)
        details.add_column(ratio=1)
        details.add_row(
            Text(f"💧 Humidity: {w.humidity}%  •  💨 Wind: {w.wind_mph:.1f} mph", style="cyan"),
            Text(f"🌅 Sun: {w.sunrise} → 🌇 {w.sunset} (Walk Kosmo!)", style="bold #fbbf24"),
        )
        if is_zoomed or h >= 18:
            details.add_row(
                Text(f"☀️ UV Index: {w.uv_index}", style="yellow"),
                Text(f"🍃 AQI: {w.aqi} (Good)", style="green"),
            )

        # NOAA Local Tides Section
        tides = w.tides
        tide_hdr = Text()
        tide_hdr.append("🌊 Local Tides ", style="bold bright_cyan")
        if tides:
            t_badge = "NOAA LIVE" if tides.is_live else "NOAA 9414290"
            tide_hdr.append(f"({tides.station_name} • {t_badge}): ", style="grey70")
            tide_hdr.append(tides.state_summary, style="bold cyan")

        tide_table = Table(
            show_header=is_zoomed,
            header_style="bold bright_cyan",
            box=None,
            padding=(0, 1),
            expand=True,
        )
        tide_table.add_column("TIDE", width=9)
        tide_table.add_column("TIME", width=8)
        tide_table.add_column("HEIGHT (MLLW)", justify="right", width=13)
        tide_table.add_column("VISUAL", ratio=1)

        if tides:
            max_tide_rows = 6 if is_zoomed else 4
            for ev in tides.events[:max_tide_rows]:
                is_high = ev.type == "HIGH"
                t_icon = "▲ HIGH" if is_high else "▼ LOW "
                t_col = "bold bright_cyan" if is_high else "bold #38bdf8"
                # Normalized visual bar (-2ft to +8ft)
                norm = max(0.0, min(1.0, (ev.height_ft + 2.0) / 10.0))
                bar_len = int(round(norm * (28 if is_zoomed else 12)))
                vis = "🌊" + ("█" * bar_len)
                tide_table.add_row(
                    Text(t_icon, style=t_col),
                    Text(ev.time, style="bold white"),
                    Text(f"{ev.height_ft:+.1f} ft", style=t_col),
                    Text(vis, style="cyan" if is_high else "grey62"),
                )

        # Multi-Day Forecast Section
        fc_table = Table(
            show_header=True,
            header_style="bold #fbbf24",
            box=None,
            padding=(0, 1),
            expand=True,
        )
        fc_table.add_column("DAY", style="bold white", width=6)
        fc_table.add_column("OUTLOOK", ratio=1)
        fc_table.add_column("HIGH / LOW", justify="right", width=14)
        fc_table.add_column("RAIN", justify="right", width=6)

        max_fc = 5 if is_zoomed else 3
        for day in w.forecast[:max_fc]:
            fc_table.add_row(
                day.day,
                f"{day.icon} {day.condition}",
                f"{day.high:.0f}{w.unit_symbol} / {day.low:.0f}{w.unit_symbol}",
                Text(f"{day.precip_prob}%", style="cyan" if day.precip_prob >= 30 else "grey62"),
            )

        return Group(
            top,
            details,
            _pane_divider(),
            tide_hdr,
            tide_table,
            _pane_divider(),
            fc_table,
        )


class TasksEmailPane(ResponsivePane):
    """Pane 4: High-Level Tasks & Priority Emails with interactive task completion."""

    BINDINGS = [
        Binding("j,down", "cursor_down", "Next Task", show=False),
        Binding("k,up", "cursor_up", "Prev Task", show=False),
        Binding("space,x,enter", "toggle_task", "Complete Task", show=True),
    ]

    DEFAULT_CSS = """
    TasksEmailPane {
        border: round #a78bfa;
        padding: 0 1;
        width: 100%;
        height: 100%;
        background: #0f172a;
    }
    TasksEmailPane:focus {
        border: double #c4b5fd;
        background: #1a1630;
    }
    """

    selected_idx: reactive[int] = reactive(0)

    def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.border_title = " ✅ Tasks & ✉️ Priority Inbox [Space: Check | g: Google Sync] "
        self.tasks: list[dict[str, Any]] = list(config.get("tasks", []))
        self.emails: list[dict[str, Any]] = list(config.get("emails", []))

    def reload_tasks(self, tasks: list[dict[str, Any]]) -> None:
        self.tasks = list(tasks)
        self.selected_idx = 0
        self.refresh_view()

    def on_mount(self) -> None:
        self.refresh_view()

    def watch_selected_idx(self) -> None:
        self.refresh_view()

    def action_cursor_down(self) -> None:
        if self.tasks:
            self.selected_idx = (self.selected_idx + 1) % len(self.tasks)

    def action_cursor_up(self) -> None:
        if self.tasks:
            self.selected_idx = (self.selected_idx - 1) % len(self.tasks)

    def action_toggle_task(self) -> None:
        if not self.tasks:
            return
        task = self.tasks[self.selected_idx]
        task["done"] = not task.get("done", False)
        self.refresh_view()

    def _build_renderable(self) -> Group:
        _, h, is_zoomed = self._dims()
        open_tasks = sum(1 for t in self.tasks if not t.get("done"))
        unread_emails = sum(1 for e in self.emails if e.get("unread"))

        hdr = Text()
        hdr.append(f"Tasks ({open_tasks} open / {len(self.tasks)} total) ", style="bold #a78bfa")
        hdr.append(f"• Priority Inbox ({unread_emails} unread)", style="bold #f472b6")

        t_table = Table(show_header=is_zoomed, header_style="bold #a78bfa", box=None, padding=(0, 1), expand=True)
        t_table.add_column("", width=2)
        t_table.add_column("PRI", width=4)
        t_table.add_column("TASK / ITEM", ratio=1)
        if is_zoomed:
            t_table.add_column("PROJECT", style="cyan", width=12)
        t_table.add_column("DUE", justify="right", width=11)

        pri_colors = {"P0": "bold bright_red", "P1": "bold yellow", "P2": "cyan", "P3": "grey62"}

        max_task_rows = len(self.tasks) if is_zoomed else max(4, min(len(self.tasks), h - 9))
        for idx, t in enumerate(self.tasks[:max_task_rows]):
            is_sel = idx == self.selected_idx
            done = t.get("done", False)
            box_char = "☑" if done else "☐"
            pointer = "▸" if is_sel else " "
            pri = t.get("priority", "P2")
            title_style = "strike grey50" if done else ("bold reverse" if is_sel else "white")

            if is_zoomed:
                t_table.add_row(
                    Text(pointer, style="bold #a78bfa"),
                    Text(pri, style=pri_colors.get(pri, "white")),
                    Text(f"{box_char} {t.get('title', '')}", style=title_style),
                    str(t.get("project", "Home")),
                    Text(str(t.get("due", "")), style="grey62"),
                )
            else:
                t_table.add_row(
                    Text(pointer, style="bold #a78bfa"),
                    Text(pri, style=pri_colors.get(pri, "white")),
                    Text(f"{box_char} {t.get('title', '')}", style=title_style),
                    Text(str(t.get("due", "")), style="grey62"),
                )

        e_hdr = Text("Priority Emails & Alerts:", style="bold #f472b6")
        e_table = Table(show_header=is_zoomed, header_style="bold #f472b6", box=None, padding=(0, 1), expand=True)
        e_table.add_column("", width=2)
        e_table.add_column("FROM", width=20 if is_zoomed else 16)
        e_table.add_column("SUBJECT", ratio=1)
        if is_zoomed:
            e_table.add_column("TAG", style="cyan", width=12)
        e_table.add_column("AGE", justify="right", width=10)

        max_emails = len(self.emails) if is_zoomed else 4
        for em in self.emails[:max_emails]:
            unread = em.get("unread", False)
            dot = "●" if unread else "○"
            dot_col = "bright_magenta" if unread else "grey50"
            row_style = "bold white" if unread else "grey66"
            if is_zoomed:
                e_table.add_row(
                    Text(dot, style=dot_col),
                    Text(str(em.get("sender", "")), style=row_style),
                    Text(str(em.get("subject", "")), style=row_style),
                    str(em.get("tag", "")),
                    Text(str(em.get("time", "")), style="grey58"),
                )
            else:
                e_table.add_row(
                    Text(dot, style=dot_col),
                    Text(str(em.get("sender", ""))[:15], style=row_style),
                    Text(str(em.get("subject", "")), style=row_style),
                    Text(str(em.get("time", "")), style="grey58"),
                )

        return Group(hdr, t_table, _pane_divider(), e_hdr, e_table)


class CalendarPane(ResponsivePane):
    """Pane 5: High-Level Today's Calendar + Eddie's List Nearby Events sub-section."""

    BINDINGS = [
        Binding("e", "toggle_eddies_scope", "Eddie's: Nearby/All", show=True),
    ]

    DEFAULT_CSS = """
    CalendarPane {
        border: round #f472b6;
        padding: 0 1;
        width: 100%;
        height: 100%;
        background: #0f172a;
    }
    CalendarPane:focus {
        border: double #f9a8d4;
        background: #231528;
    }
    """

    eddies_nearby_only: reactive[bool] = reactive(True)

    def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.events: list[dict[str, Any]] = list(config.get("calendar_events", []))
        self.synced_date: str = str(config.get("calendar_synced_date", ""))
        self.calendar_source: str = str(config.get("calendar_source", ""))
        self.eddies_events: list[dict[str, Any]] = list(config.get("eddies_list_events", []))
        self.eddies_synced_date: str = str(config.get("eddies_list_synced_date", ""))
        self.eddies_source: str = str(config.get("eddies_list_source", ""))
        today_label = datetime.date.today().strftime("%a, %b %d")
        self.border_title = f" 📅 Today's Calendar ({today_label}) & 🎟️ Eddie's List [g: Sync | e: Near/All] "

    def reload_events(
        self,
        events: list[dict[str, Any]],
        synced_date: str | None = None,
        source: str | None = None,
        eddies_events: list[dict[str, Any]] | None = None,
        eddies_synced_date: str | None = None,
        eddies_source: str | None = None,
    ) -> None:
        self.events = list(events)
        if synced_date is not None:
            self.synced_date = synced_date
        if source is not None:
            self.calendar_source = source
        if eddies_events is not None:
            self.eddies_events = list(eddies_events)
        if eddies_synced_date is not None:
            self.eddies_synced_date = eddies_synced_date
        if eddies_source is not None:
            self.eddies_source = eddies_source
        today_label = datetime.date.today().strftime("%a, %b %d")
        self.border_title = f" 📅 Today's Calendar ({today_label}) & 🎟️ Eddie's List [g: Sync | e: Near/All] "
        self.refresh_view()

    def watch_eddies_nearby_only(self) -> None:
        self.refresh_view()

    def action_toggle_eddies_scope(self) -> None:
        self.eddies_nearby_only = not self.eddies_nearby_only

    def on_mount(self) -> None:
        self.refresh_view()

    def _today_events_with_live_status(self) -> tuple[list[dict[str, Any]], bool]:
        """Filter to strictly today's events and recompute completed/up_next against current time.
        Returns `(today_events, is_stale)`.
        """
        now_local = datetime.datetime.now()
        today_iso = now_local.date().isoformat()

        todays_raw: list[dict[str, Any]] = []
        for ev in self.events:
            ev_date = str(ev.get("date", "")).strip()
            if ev_date:
                if ev_date == today_iso:
                    todays_raw.append(dict(ev))
            elif self.synced_date == today_iso:
                todays_raw.append(dict(ev))

        is_stale = (self.synced_date != today_iso) and len(todays_raw) == 0

        now_hm = now_local.strftime("%H:%M")
        up_next_assigned = False
        enriched: list[dict[str, Any]] = []

        for ev in todays_raw:
            t_str = str(ev.get("time", "")).strip()
            if t_str == "All Day" or "-" not in t_str:
                ev["status"] = "upcoming"
            else:
                parts = [p.strip() for p in t_str.split("-", 1)]
                start_hm = parts[0] if len(parts) > 0 else "00:00"
                end_hm = parts[1] if len(parts) > 1 else start_hm
                if end_hm < now_hm:
                    ev["status"] = "completed"
                elif not up_next_assigned and end_hm >= now_hm:
                    ev["status"] = "up_next"
                    up_next_assigned = True
                else:
                    ev["status"] = "upcoming"
            enriched.append(ev)

        return enriched, is_stale

    def _nearby_eddies_events(self) -> list[dict[str, Any]]:
        """Filter out past Eddie's List events, recompute Today/Tmrw label, and sort by proximity."""
        today = datetime.date.today()
        today_iso = today.isoformat()
        fresh: list[dict[str, Any]] = []

        for ev in self.eddies_events:
            ev_date_str = str(ev.get("date", "")).strip()
            if ev_date_str and ev_date_str < today_iso:
                continue
            item = dict(ev)
            dist = float(item.get("distance_mi", 9.5))
            if self.eddies_nearby_only and dist > 10.0:
                continue
            try:
                d_obj = datetime.date.fromisoformat(ev_date_str) if ev_date_str else today
                offset = (d_obj - today).days
                item["when"] = "Today" if offset <= 0 else ("Tmrw" if offset == 1 else d_obj.strftime("%a"))
                item["day_offset"] = max(0, offset)
            except Exception:
                item["when"] = item.get("when", "Today")
                item["day_offset"] = 0
            fresh.append(item)

        fresh.sort(key=lambda x: (float(x.get("distance_mi", 9.5)), int(x.get("day_offset", 0)), str(x.get("title", ""))))
        return fresh

    def _build_renderable(self) -> Group:
        _, h, is_zoomed = self._dims()
        today_label = datetime.date.today().strftime("%a, %b %d, %Y")
        today_events, is_stale = self._today_events_with_live_status()
        eddies_list = self._nearby_eddies_events()

        up_next = next((e for e in today_events if e.get("status") == "up_next"), None)
        banner = Text()
        if is_stale:
            banner.append(f"⚠️ Not synced for {today_label} ", style="bold yellow")
            banner.append("• Press 'g' or run: dailydash --setup-calendar", style="grey78")
        elif up_next:
            banner.append("🔔 UP NEXT: ", style="bold bright_magenta")
            banner.append(f"{up_next.get('title')} ", style="bold white")
            banner.append(f"({up_next.get('time')} @ {up_next.get('location')})", style="bright_cyan")
        elif today_events:
            banner.append(f"✨ {today_label}: ", style="bold green")
            banner.append(f"{len(today_events)} event(s) • All remaining clear", style="white")
        else:
            src_note = f" ({self.calendar_source})" if self.calendar_source else ""
            banner.append(f"✨ {today_label}: No events scheduled today{src_note}", style="bold green")

        render_parts: list[Any] = [banner, _pane_divider()]

        if is_stale:
            render_parts.append(
                Text(
                    "Stale events from older dates are hidden. Run `dailydash --setup-calendar` to add\n"
                    "your Google Calendar & Eddie's List .ics URLs (zero OAuth), then press 'g'.",
                    style="grey70",
                )
            )
        else:
            table = Table(
                show_header=True,
                header_style="bold #f472b6",
                box=None,
                padding=(0, 1),
                expand=True,
            )
            table.add_column("TIME", width=13)
            table.add_column("TODAY'S SCHEDULE", ratio=2)
            table.add_column("CAL", width=9)
            table.add_column("LOCATION", ratio=1, style="grey70")

            cal_colors = {
                "Work": "cyan",
                "Personal": "green",
                "Health": "yellow",
                "Family": "magenta",
                "Hockey": "bright_blue",
                "macOS": "bright_cyan",
            }

            max_ev = len(today_events) if is_zoomed else max(3, min(len(today_events), max(4, (h - 9) // 2 + 1)))
            for ev in today_events[:max_ev]:
                st = ev.get("status", "upcoming")
                cal = ev.get("calendar", "Family")
                if st == "completed":
                    t_style = "strike grey50"
                    prefix = "✓ "
                elif st == "up_next":
                    t_style = "bold bright_white"
                    prefix = "▶ "
                else:
                    t_style = "white"
                    prefix = "  "

                loc_str = str(ev.get("location", ""))
                if not is_zoomed:
                    loc_str = loc_str[:15]

                table.add_row(
                    Text(str(ev.get("time", "")), style="bold #f472b6" if st == "up_next" else "grey70"),
                    Text(f"{prefix}{ev.get('title', '')}", style=t_style),
                    Text(cal, style=cal_colors.get(cal, "white")),
                    loc_str,
                )
            render_parts.append(table)

        # Sub-section: Eddie's List Live Events Near Me (Sorted by Distance)
        render_parts.append(_pane_divider())
        scope_label = "Near Me (≤10 mi)" if self.eddies_nearby_only else "All Bay Area"
        eddie_hdr = Text()
        eddie_hdr.append("🎟️ Eddie's List — ", style="bold #38bdf8")
        eddie_hdr.append(f"{scope_label} ", style="bold bright_green" if self.eddies_nearby_only else "bold yellow")
        eddie_hdr.append(f"({len(eddies_list)} live) ", style="grey78")
        eddie_hdr.append("[e: Toggle]", style="dim")
        render_parts.append(eddie_hdr)

        if eddies_list:
            e_table = Table(
                show_header=is_zoomed,
                header_style="bold #38bdf8",
                box=None,
                padding=(0, 1),
                expand=True,
            )
            e_table.add_column("WHEN", width=6)
            e_table.add_column("NEARBY EVENT", ratio=3)
            e_table.add_column("AREA", style="cyan", width=16 if is_zoomed else 13)
            e_table.add_column("DIST", justify="right", width=7)

            max_eddie = 14 if is_zoomed else max(3, h - 12)
            for item in eddies_list[:max_eddie]:
                dist = float(item.get("distance_mi", 9.5))
                if dist <= 5.0:
                    d_style = "bold bright_green"
                elif dist <= 12.0:
                    d_style = "cyan"
                elif dist <= 25.0:
                    d_style = "yellow"
                else:
                    d_style = "grey62"

                when_str = str(item.get("when", "Today"))
                w_style = "bold bright_magenta" if when_str == "Today" else "grey78"
                e_table.add_row(
                    Text(when_str, style=w_style),
                    Text(str(item.get("title", "")), style="white"),
                    str(item.get("area", "SF Bay"))[: (16 if is_zoomed else 13)],
                    Text(f"{dist:4.1f}m", style=d_style),
                )
            render_parts.append(e_table)
        else:
            render_parts.append(
                Text(
                    "No nearby Eddie's List events loaded. Press 'e' for All Bay Area or run `dailydash --setup-calendar`.",
                    style="italic grey58",
                )
            )

        return Group(*render_parts)


class CommunityExtrasPane(ResponsivePane):
    """Pane 6: Daily Automation Statuses (Apps Script), Pomodoro, Git Pulse, Habits, & World Clocks."""

    BINDINGS = [
        Binding("p", "toggle_pomodoro", "Start/Pause Pomodoro", show=True),
        Binding("r", "reset_pomodoro", "Reset Timer", show=False),
        Binding("h", "cycle_habit", "Toggle Next Habit", show=True),
    ]

    DEFAULT_CSS = """
    CommunityExtrasPane {
        border: round #fb923c;
        padding: 0 1;
        width: 100%;
        height: 100%;
        background: #0f172a;
    }
    CommunityExtrasPane:focus {
        border: double #fdba74;
        background: #221915;
    }
    """

    pomo_seconds: reactive[int] = reactive(25 * 60)
    pomo_running: reactive[bool] = reactive(False)

    def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.border_title = " 🤖 Daily Automations, 🍅 Focus, Git & Clocks [p: Timer | h: Habit] "
        self.config = config
        self.automations: list[dict[str, Any]] = list(config.get("automations", []))
        self.habits: list[dict[str, Any]] = list(config.get("habits", []))
        self._habit_cursor = 0
        self.git_info = get_git_dev_pulse()

    def reload_automations(self, automations: list[dict[str, Any]]) -> None:
        self.automations = list(automations)
        self.refresh_view()

    def on_mount(self) -> None:
        self.refresh_view()

    def tick_second(self) -> None:
        if self.pomo_running and self.pomo_seconds > 0:
            self.pomo_seconds -= 1
        self.refresh_view()

    def action_toggle_pomodoro(self) -> None:
        self.pomo_running = not self.pomo_running
        self.refresh_view()

    def action_reset_pomodoro(self) -> None:
        self.pomo_running = False
        self.pomo_seconds = 25 * 60
        self.refresh_view()

    def action_cycle_habit(self) -> None:
        if not self.habits:
            return
        target = self.habits[self._habit_cursor % len(self.habits)]
        target["done_today"] = not target.get("done_today", False)
        if target["done_today"]:
            target["streak"] = int(target.get("streak", 0)) + 1
        else:
            target["streak"] = max(0, int(target.get("streak", 1)) - 1)
        self._habit_cursor = (self._habit_cursor + 1) % len(self.habits)
        self.refresh_view()

    def _build_renderable(self) -> Group:
        _, _, is_zoomed = self._dims()
        mins, secs = divmod(self.pomo_seconds, 60)
        pomo_state = "▶ FOCUS" if self.pomo_running else "⏸ PAUSED"
        pomo_col = "bold bright_green" if self.pomo_running else "bold yellow"

        g = self.git_info
        dirty_txt = "clean ✓" if g["dirty_count"] == 0 else f"{g['dirty_count']} modified"

        top_bar = Table.grid(padding=(0, 1), expand=True)
        top_bar.add_column(ratio=1)
        top_bar.add_column(justify="right")
        pomo_txt = Text()
        pomo_txt.append("🍅 ", style="bold #fb923c")
        pomo_txt.append(f"{mins:02d}:{secs:02d} ", style="bold bright_white")
        pomo_txt.append(f"[{pomo_state}]", style=pomo_col)

        git_txt = Text()
        git_txt.append("🐙 ", style="bold #38bdf8")
        git_txt.append(f"{g['repo']}@{g['branch']} ", style="bold white")
        git_txt.append(f"({dirty_txt})", style="green" if g["dirty_count"] == 0 else "yellow")
        top_bar.add_row(pomo_txt, git_txt)

        # Daily Automations (Google Apps Script Status Log)
        healthy_count = sum(1 for a in self.automations if "HEALTHY" in str(a.get("status", "")).upper())
        last_chk = self.automations[0].get("last_checked", "Today") if self.automations else "Today"
        auto_hdr = Text()
        auto_hdr.append(f"🤖 Daily Automations ({healthy_count}/{len(self.automations)} Healthy) ", style="bold bright_green")
        auto_hdr.append(f"• Last Run: {last_chk}", style="grey70")

        auto_table = Table(
            show_header=is_zoomed,
            header_style="bold #fb923c",
            box=None,
            padding=(0, 1),
            expand=True,
        )
        auto_table.add_column("AUTOMATION / APPS SCRIPT", ratio=2)
        auto_table.add_column("STATUS", width=11)
        if is_zoomed:
            auto_table.add_column("RUNTIME / TZ", style="grey70", width=24)
            auto_table.add_column("VERIFIED OUTPUT", style="cyan", ratio=2)
        else:
            auto_table.add_column("INFO", justify="right", style="grey70", width=14)

        for a in self.automations:
            st = str(a.get("status", "HEALTHY")).upper()
            is_ok = "HEALTHY" in st
            badge = Text(f"● {st}", style="bold bright_green" if is_ok else "bold bright_red")
            if is_zoomed:
                auto_table.add_row(
                    Text(str(a.get("name", "")), style="bold white"),
                    badge,
                    f"{a.get('runtime', 'V8')} • {a.get('timezone', '')}",
                    str(a.get("details") or f"Updated {a.get('last_updated', '')}"),
                )
            else:
                auto_table.add_row(
                    Text(str(a.get("name", "")), style="white"),
                    badge,
                    f"{a.get('runtime', 'V8')} • {a.get('last_updated', 'OK')}",
                )

        # Habit streaks
        h_table = Table(show_header=False, box=None, padding=(0, 1), expand=True)
        h_table.add_column("HABIT", ratio=1)
        h_table.add_column("STREAK", justify="right", width=10)
        max_habits = len(self.habits) if is_zoomed else 3
        for h_item in self.habits[:max_habits]:
            done = h_item.get("done_today", False)
            chk = "☑" if done else "☐"
            st_col = "bright_green" if done else "grey70"
            h_table.add_row(
                Text(f"{chk} {h_item.get('name', '')}", style=st_col),
                Text(f"🔥 {h_item.get('streak', 0)}d", style="bold #fb923c"),
            )

        # World Clocks (2x2 grid so all 4 fit cleanly and expand across full width)
        clocks = get_world_clock_strings(self.config.get("world_clocks", []))
        clock_grid = Table.grid(padding=(0, 2), expand=True)
        clock_grid.add_column(ratio=1)
        clock_grid.add_column(ratio=1)
        for idx in range(0, len(clocks), 2):
            left_lbl, left_t = clocks[idx]
            left_cell = Text(f"🌐 {left_lbl}: ", style="grey70") + Text(left_t, style="bold cyan")
            if idx + 1 < len(clocks):
                right_lbl, right_t = clocks[idx + 1]
                right_cell = Text(f"🌐 {right_lbl}: ", style="grey70") + Text(right_t, style="bold cyan")
            else:
                right_cell = Text("")
            clock_grid.add_row(left_cell, right_cell)

        return Group(
            top_bar,
            _pane_divider(),
            auto_hdr,
            auto_table,
            _pane_divider(),
            h_table,
            _pane_divider(),
            clock_grid,
        )
