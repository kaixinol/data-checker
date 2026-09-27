import shutil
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
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import Button, CheckboxList, Dialog, Label

T = TypeVar('T')

#: 每次横向平移的字符数
STEP = 8
#: 复选框标记、边框、滚动条占掉的宽度
GUTTER = 8

HINT = (
    '鼠标点击 / 空格勾选 · ↑↓ PgUp PgDn 移动 · ←→ Home End 横向看长行 · '
    'Ctrl+A 全选或全不选 · Ctrl+R 反选 · Ctrl+D 确定 · Esc 放弃'
)

# 默认样式的 dialog.body 是纯白底 + 亮蓝框，太刺眼
STYLE = Style.from_dict(
    {
        'dialog': 'bg:#323232',
        'dialog frame.label': '#d7dae0 bold',
        'dialog.body': 'bg:#242424 #e6e6e6',
        'dialog shadow': 'bg:#1c1c1c',
        'dialog.body shadow': 'bg:#1c1c1c',
        'dialog.body scrollbar.background': 'bg:#2e2e2e',
        'dialog.body scrollbar.button': 'bg:#5a5a5a',
        'dialog.body scrollbar.arrow': '#e6e6e6',
        'label': '#c9ced6',
        'checkbox': '#e6e6e6',
        'checkbox-selected': 'bg:#3d3d3d',
        'checkbox-checked': '#8fdf9b bold',
        'button': 'bg:#3d3d3d #e6e6e6',
        'button.focused': 'bg:#2f6fed #ffffff',
    }
)


def shift(text: str, offset: int, width: int) -> str:
    """横向取景：右侧还有内容就补 …，offset 非 0 时左侧也补一个"""
    # 短于窗口的行不必跟着滑走，各自夹到自己还剩内容的最后一段
    at = min(offset, max(len(text) - width + 1, 0))
    if len(text) - at <= width:
        return text[at:]
    head = '…' if at else ''
    return f'{head}{text[at : at + width - len(head) - 1]}…'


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

    width = max(shutil.get_terminal_size().columns - GUTTER, 20)
    limit = max(max(len(text) for _, text in values) - width + 1, 0)
    offset = 0

    def view(at: int) -> list[tuple[T, str]]:
        # 行不能折行（会把鼠标行号砸错位），超宽部分靠横向平移看
        return [(v, shift(text, at, width)) for v, text in values]

    cb = CheckboxList(values=view(offset), default_values=default)
    kb = KeyBindings()

    def pan(at: int) -> None:
        cb.values = view(at)
        get_app().invalidate()

    @kb.add('c-a')
    def _all(event: KeyPressEvent) -> None:
        every = [v for v, _ in values]
        cb.current_values = [] if len(cb.current_values) == len(every) else every

    @kb.add('c-r')
    def _invert(event: KeyPressEvent) -> None:
        cb.current_values = [v for v, _ in values if v not in cb.current_values]

    @kb.add('left')
    def _left(event: KeyPressEvent) -> None:
        nonlocal offset
        offset = max(0, offset - STEP)
        pan(offset)

    @kb.add('right')
    def _right(event: KeyPressEvent) -> None:
        nonlocal offset
        offset = min(limit, offset + STEP)
        pan(offset)

    @kb.add('home')
    def _home(event: KeyPressEvent) -> None:
        nonlocal offset
        offset = 0
        pan(offset)

    @kb.add('end')
    def _end(event: KeyPressEvent) -> None:
        nonlocal offset
        offset = limit
        pan(offset)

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
        style=STYLE,
        mouse_support=True,
        full_screen=True,
    )
    # 列表控件自带 Keys.Any 联想跳转，且控件自带绑定优先级最高；快捷键必须挂进它自己那份
    own = cb.control.key_bindings or KeyBindings()
    cb.control.key_bindings = merge_key_bindings([own, kb])
    return app.run()
