# Tasty Planet ESP

[Русская версия](README.ru.md)

![demo](demo.gif)


My first and usseles vibecode project, thanks to claude.     

Setting are only in russian language, if someone really will use it, all add language change  

An overlay for the single-player game **Tasty Planet** (Steam). It reads the game's memory (no code injection or hooks, nothing is written to the game) and draws on top of the game window:

- **green / red circles**: what you can eat now and what you can't;
- **a planned route** with multi-step lookahead that accounts for growth, moving targets, obstacles, predators and projectiles;
- **warnings** for creatures that would eat you on contact, including ones about to enter from off-map, plus flight lines for damaging projectiles;
- **progress to victory** and the gain of each target as a percentage of the victory size;
- an in-game **settings menu** (mouse driven) with toggles and sliders.

Works on every level type (Orbit, Cosmos, City, Sky, Ocean, Park, Outside, Picnic table, Laboratory).

## Requirements

- Windows 10/11
- Tasty Planet from **Steam** (`tastyplanet.exe`, 2,032,128 bytes). Other builds are not supported; the overlay shows a red warning.
- Game in windowed or borderless mode (true fullscreen hides the overlay).
- The game and the overlay must run with the same privileges (both normal, or both as administrator).

## Quick start (release exe)

1. Download `TastyPlanetESP.exe` from [Releases](../../releases).
2. Start the game, then the exe (either order works). Enter a level.

## Run from source

```
pip install -r requirements.txt
python esp_mem.py
```

Build a single exe: run `build.bat` (uses PyInstaller; result in `dist/`).

## Controls

| Key | Action |
|---|---|
| Insert | Settings menu (mouse: tabs, toggles, sliders; Insert/Esc closes) |
| F8 | Quit (or the "Exit" button in the menu) |
| F10 | Debug line at the bottom of the screen |
| F9 | Switch target mode (auto / all / by colour) |
| F7 | Start/stop recording a debug trace (`esp_rec.json.gz`) |
| F3 / F4 | Overlay latency less / more |
| F5 / F6 | Fine camera scale |
| PgUp / PgDn | Camera lead |

Settings are saved to `esp_config.json` next to the program.

## Troubleshooting

Press **F10** in a level. If `manager=NO`, send the bottom debug line plus `esp_log.txt` and `esp_diag.txt` (created next to the program). The overlay finds the game's load address automatically (ASLR), so different PCs should work.

Antivirus / SmartScreen can flag programs that read another process's memory (false positive). Use "More info" -> "Run anyway" or add an exclusion.

## How it works

- The entity list (position, size, colour) is read from the game's heap, found through the level object's vtable (load address detected automatically).
- Eat/avoid rules come from the game's `entitydefs.xml` and level files: only creatures whose reaction to the player is "eat" are marked as deadly; objects the player can slide over are not obstacles.
- The route is a grid Dijkstra plus a beam search over chains of targets, with growth applied per step and hysteresis so the route does not flicker.

## Disclaimer

Tasty Planet is a single-player game. This tool only reads memory and draws an overlay. It is an unofficial fan project and is not affiliated with the game's developers or publisher. Use at your own risk.

## License

MIT, see [LICENSE](LICENSE).
