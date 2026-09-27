import sys
from collections.abc import Sequence
from typing import TypeVar

from prompt_toolkit.application import Application
from prompt_toolkit.application.current import get_app
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.key_binding.bindings.focus import focus_next, focus_previous
from prompt_toolkit.key_binding.key_bindings import merge_key_bindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import HSplit
from prompt_toolkit.widgets import Button, CheckboxList, Dialog, Label

T = TypeVar('T')

#: 勾选单是单行的，超长会折行把鼠标行号砸错位
ROW_WIDTH = 88

HINT = (
    '鼠标点击 / 空格勾选 · ↑↓ PgUp PgDn 移动 · '
    'Ctrl+A 全选或全不选 · Ctrl+R 反选 · Ctrl+D 确定 · Esc 放弃'
)


def clip(text: str, width: int = ROW_WIDTH) -> str:
    return text if len(text) <= width else f'{text[: width - 1]}…'


def choose(
    title: str,
    values: list[tuple[T, str]],
    default: Sequence[T] | None = None,
) -> list[T] | None:
    """全屏勾选单，返回勾选项的 value；放弃则返回 None"""
    if not values:
        return []
    if not sys.stdin.isatty():
        raise RuntimeError('勾选需要交互式终端')

    cb = CheckboxList(values=values, default_values=default)
    kb = KeyBindings()

    @kb.add('c-a')
    def _all(event: KeyPressEvent) -> None:
        every = [v for v, _ in values]
        cb.current_values = [] if len(cb.current_values) == len(every) else every

    @kb.add('c-r')
    def _invert(event: KeyPressEvent) -> None:
        cb.current_values = [v for v, _ in values if v not in cb.current_values]

    @kb.add('c-d')
    def _confirm(event: KeyPressEvent) -> None:
        get_app().exit(result=cb.current_values)

    @kb.add('escape')
    @kb.add('c-c')
    def _cancel(event: KeyPressEvent) -> None:
        get_app().exit(result=None)

    @kb.add('tab')
    def _next(event: KeyPressEvent) -> None:
        focus_next(event)

    @kb.add('s-tab')
    def _prev(event: KeyPressEvent) -> None:
        focus_previous(event)

    dialog = Dialog(
        title=title,
        body=HSplit([Label(text=HINT, dont_extend_height=True), cb], padding=1),
        buttons=[
            Button(text='确定', handler=lambda: get_app().exit(result=cb.current_values)),
            Button(text='放弃', handler=lambda: get_app().exit(result=None)),
        ],
        with_background=True,
    )
    app = Application(
        layout=Layout(dialog),
        key_bindings=kb,
        mouse_support=True,
        full_screen=True,
    )
    # 列表控件自带 Keys.Any 联想跳转，且控件自带绑定优先级最高；快捷键必须挂进它自己那份
    own = cb.control.key_bindings or KeyBindings()
    cb.control.key_bindings = merge_key_bindings([own, kb])
    return app.run()
