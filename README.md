# dotfiles: the pixel rice

My Arch + [niri](https://github.com/YaLTeR/niri) setup: a pixel-art look themed from a single accent colour.

![desktop: bar, clock, weather, cpu/memory/network graphs, music widget](screenshots/desktop.png)

![kitty with fastfetch and btop](screenshots/terminals.png)

![rofi launcher](screenshots/launcher.png)

Accent shown: `sakura`.

| part | program |
| --- | --- |
| compositor | niri (dithered open/close shaders) |
| bar + desktop widgets | waybar |
| launcher, clipboard, wallpaper picker | rofi + cliphist |
| notifications | swaync |
| lock / idle | swaylock / swayidle |
| wallpaper | awww |
| terminal | kitty + fish + starship + fastfetch |
| editor | neovim (LazyVim) |
| fonts | Tiny5, DotGothic16, Terminess Nerd Font (OFL, bundled) |
| theming | `pixel-theme` + `pixel-settings` (GTK4 control panel and bar popups) |

## Install (fresh Arch)

```sh
git clone https://github.com/TTyChud/dotfiles ~/dotfiles
cd ~/dotfiles
./install.sh
```

`install.sh`:

1. installs `packages.txt` with pacman (plus `peaclock` from the AUR if `paru`/`yay` exists),
2. copies `home/` into `$HOME`; any file it overwrites is moved to `~/.dotfiles-backup/<timestamp>/`,
3. creates the pixel-settings venv and refreshes the font cache,
4. runs `pixel-theme`, which regenerates the cursor theme, wallpaper, bar, and colours for this machine.

Then log into a **niri** session. `./install.sh --no-pkgs` skips pacman.

## Theming

Everything comes from `~/.config/pixel/settings.json`. Don't edit the generated files by hand.

```sh
pixel-theme sakura        # presets: blood ash sakura amber venom ice dusk
pixel-theme '#7fc8ff'     # any accent colour
pixel-settings            # GUI (Mod+S, or the gear in the bar)
```

## Keys

| key | action |
| --- | --- |
| Mod+Return | kitty |
| Mod+D | app launcher |
| Mod+E | dolphin |
| Mod+B | firefox |
| Mod+S | pixel-settings |
| Mod+V / Mod+Shift+V | clipboard / image clipboard history |
| Mod+W | pick wallpaper |
| Mod+Shift+S | region screenshot → satty |
| Super+Alt+L | lock |
| Mod+Shift+/ | all keybinds |

## Updating this repo

```sh
cd ~/dotfiles
./sync.sh                 # copies the paths in paths.txt from $HOME into home/
git add -A && git commit -m "update rice" && git push
```

Machine-specific bits: monitor layout lives in `~/.config/niri/outputs.kdl`, and the weather widget location is set in pixel-settings.
