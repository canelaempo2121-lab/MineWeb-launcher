# MineWeb Launcher

A personal Minecraft Java launcher with a local web interface.

## Features
- Microsoft account login (device code flow) for playing on online servers
- Offline mode for singleplayer, LAN, and offline servers
- Fabric and NeoForge support
- Mod search and install via Modrinth and the CurseForge API
- Server list with live ping (MOTD, player count, version)
- Automatic Java download when the required version is missing
- "Phantom mode": wipe all downloaded files (jars, libraries, assets, Java, mods)
  and optionally back up/restore your mods with a short code first

## Requirements
- Python 3.8+
- Java is downloaded automatically if missing

## Usage
```bash
python3 launcher.py
```
This opens `http://127.0.0.1:8765` in your browser.

## Notes
- All downloaded files live under `~/.mineweb`.
- Mod downloads only use files each mod author has made available through the
  Modrinth/CurseForge APIs (respecting any "no third-party distribution" flags),
  and link back to the original mod page.
- Built for personal, non-commercial use.
