if status is-interactive
    # Commands to run in interactive sessions can go here
    starship init fish | source
    set -g fish_greeting ""
end

# Local bin
fish_add_path "$HOME/.local/bin"
# Bun
fish_add_path "$HOME/.bun/bin"

# terminal-wakatime setup
set -gx PATH "$HOME/.wakatime" $PATH
terminal-wakatime init fish | source

# opencode
fish_add_path /home/ark/.opencode/bin
