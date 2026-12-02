# PgUp/PgDn: scroll kitty scrollback by half a page on the main screen;
# in fullscreen (alternate-screen) apps like Claude Code, pass the key through.
from kittens.tui.handler import result_handler


def main(args: list[str]) -> None:
    pass


@result_handler(no_ui=True)
def handle_result(args: list[str], answer: None, target_window_id: int, boss) -> None:
    w = boss.window_id_map.get(target_window_id)
    if w is None:
        return
    key, direction = args[1], args[2]
    if not w.screen.is_main_linebuf():
        w.send_key(key)
        return
    scroll = w.scroll_line_up if direction == 'up' else w.scroll_line_down
    for _ in range(max(1, w.screen.lines // 2)):
        scroll()
