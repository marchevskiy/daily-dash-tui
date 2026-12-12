# DailyDash TUI (`dailydash`)

A customizable, multi-pane terminal user interface (TUI) dashboard for your daily life, built with [Textual](https://textual.textualize.io/) and [Rich](https://github.com/Textualize/rich).

![DailyDash TUI Snapshot](assets/dashboard-preview.svg)

## ✨ Key Panes & Features

DailyDash organizes your daily operational & personal life into **6 distinct, keyboard-navigable panes** that dynamically scale to fill 100% of your terminal width and height (including full-screen `z` Zoom mode):

1. **`[1]` 💻 MacBook & Fleet Monitor (Simplified `htop`)**
   - Live CPU, Memory, Disk gauges (with dynamic full-width progress bars), per-core sparklines (up to 24 cores in zoom mode), battery/power status, network I/O counters, and a dynamically sized table of top resource-consuming processes (`psutil`).
   - Quick status strip (or full fleet table when zoomed) for your MacBook and discovered LAN machines (`Alex-MacBook-Pro.local`, `nest-wifi-pro-gateway.local`, `poe-nvr-cameras.local`).
2. **`[2]` 🏠 Google Home, Speakers & Thermostats (Live Volume, Temperatures & LAN Auto-Discovery)**
   - **Dual Nest Thermostats at Rows #1–2 (`NOW / SETPOINT / VOL` column)**: Displays both **Nest Thermostat (Upstairs)** and **Nest Thermostat (Downstairs)** with explicit `Now: X°F | Set: Y°F` readings and HVAC status (`Heating` vs `Idle`). Supports live cloud polling via the **Google Nest Smart Device Management (SDM) API** or **Home Assistant (`climate.*`)** (`dailydash --setup-nest`), and preserves manual readings across LAN scans.
   - **Verified Smart Speaker Discovery & Volume (`pychromecast`)**: Uses Zeroconf `CastBrowser` (`_googlecast._tcp.local.`) and verified Cast TLS (`:8009`) handshakes to find your **exact physical Google Home / Nest speakers**—filtering out virtual speaker groups, router `:8443` false positives, and replacing placeholder entries so you never get duplicate speakers. Pulls real-time **volume percentage (`0–100%`)**, visual volume bars (`🔊 45% ██░░░`), **mute status**, and active media.
   - **Interactive Controls**: Select a speaker or thermostat with `↑`/`↓` (or `j`/`k`) and press **`+` / `-`** (or `←` / `→`) to adjust **Speaker Volume (`±5%`)** or **Thermostat Target Setpoint (`±1°F`)**, or press **`m`** to mute/unmute a Cast speaker on your LAN.
3. **`[3]` 🌦️ SF Weather & 🌊 Local NOAA Tides**
   - Live San Francisco weather powered by Open-Meteo (with automatic offline fallback), feels-like temperature, humidity, wind speed, UV index, AQI, sunrise/sunset times (critical for walking Kosmo before dark!), and a multi-day forecast.
   - **Local NOAA Tides (Station `9414290` — San Francisco / Golden Gate & Ocean Beach)**: Pulls live High/Low tide predictions in MLLW feet from the NOAA CO-OPS API with rising/falling status and visual tide height bars.
4. **`[4]` ✅ Tasks & ✉️ Priority Inbox (Live Google Docs Sync)**
   - Syncs directly with your **Shared Shopping List & Weekly Tasks** Google Doc and **1950s SF Home Maintenance Strategy** checklist (`--sync-google` or press `g` inside the TUI).
   - Interactive completion toggling (`Space` / `x`), paired with an unread Priority Inbox & Apps Script Automation summary.
5. **`[5]` 📅 Today's Calendar & 🎟️ Eddie's List Nearby (Auto-Synced Live)**
   - Automatically syncs **today's** events on launch and every 5 minutes via:
     1. **Google Calendar Secret `.ics` URLs** (`dailydash --setup-calendar` — zero OAuth required!)
     2. **Native macOS `Calendar.app`** (`icalBuddy` / `osascript`, automatically reads any Google Calendar synced to Apple Calendar)
     3. **Connected `gcalendar` CLI**
   - Strictly filters to **today's date** so stale events from prior days never appear, and dynamically updates `✓ completed` / `▶ UP NEXT` every minute.
   - **🎟️ Eddie's List — Nearby Events Sub-Section**: Pulls upcoming live Bay Area events from your **Eddie's List** calendar, calculates distance in miles from your SF home (`profile.latitude`/`longitude`) across 80+ SF neighborhoods & Bay Area venues, sorts closest-first (`1.4m`, `2.6m`, `3.1m`...), and lets you press **`e`** (when Pane 5 is focused) to toggle between **`Near Me (≤10 mi)`** and **`All Bay Area`**.
6. **`[6]` 🤖 Daily Automations, 🍅 Focus, Git Pulse, Habits & World Clocks**
   - **🤖 Daily Automations Status**: Live health check parsed directly from your **Google Apps Script Status Log** Google Doc (`Weekly Family & Schedule Planner`, `Eddie's List Monthly Calendar Sync`, `Reddit Digest`, and `Archive Labeled Emails` — runtime V8, timezone, and verified output).
   - **🍅 Pomodoro Focus Timer**: Interactive 25-minute countdown (`p` to start/pause, `r` to reset).
   - **🐙 Git & GitHub Pulse**: Live local repo branch, dirty file counter, and CI status at a glance.
   - **🔥 Daily Habit Streaks**: Track daily habits (walking Kosmo before SF sunset, Leo pickup `<8h`, ground-floor humidity 40–55%) with streak counters (`h` to toggle).
   - **🌐 World Clocks**: Full-width 2×2 multi-timezone clock grid (`SF / Sunnyvale`, `Chicago (Bulls/Hawks)`, `New York / EST`, `London (Arsenal FC)`).

---

## 🚀 Copy-Paste Quick Start & Update (CLI)

### Pull Latest Updates & Launch

```bash
cd daily-dash-tui
git pull origin main
pip install -e .
dailydash --init-config --scan-network
dailydash
```

### Connect Live Calendar (.ics) & Live Nest Thermostats (SDM / Home Assistant)

```bash
# Connect your Google Calendar Secret .ics URL (or test macOS Calendar.app)
dailydash --setup-calendar

# Connect Google Nest SDM API / Home Assistant (or update manual readings)
dailydash --setup-nest
```

---

## ⌨️ Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `1` – `6` | Jump focus directly to Pane `1` through `6` |
| `Tab` / `Shift+Tab` | Cycle focus across panes |
| `z` | **Full-Screen Zoom / Maximize** focused pane (expands bars, columns, and row counts; press `z` again to restore 3×2 grid) |
| `g` | **Live Google Sync**: Pull today's Google Calendar events, Google Docs tasks, & Apps Script automation statuses |
| `s` | **Live LAN Scan**: Auto-discover Google Home / Cast / Matter devices & hosts on your Wi-Fi |
| `j` / `k` or `↑` / `↓` | Move cursor inside **Google Home** or **Tasks** panes |
| `Space` / `Enter` | Toggle selected Google Home device (Pane 2) or check/uncheck Task (Pane 4) |
| `p` | Start / Pause Pomodoro timer (when Pane 6 is focused) |
| `h` | Toggle next daily habit streak (when Pane 6 is focused) |
| `r` | Refresh all system metrics, weather, and NOAA tides immediately |
| `q` | Quit dashboard |
