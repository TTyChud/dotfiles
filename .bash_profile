#
# ~/.bash_profile
#

[[ -f ~/.bashrc ]] && . ~/.bashrc

# Added by LM Studio CLI (lms)
export PATH="$PATH:/home/ark/.lmstudio/bin"
# End of LM Studio CLI section


if [ -e /home/ark/.nix-profile/etc/profile.d/nix.sh ]; then . /home/ark/.nix-profile/etc/profile.d/nix.sh; fi # added by Nix installer
