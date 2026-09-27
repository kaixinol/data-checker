import sys
from collections.abc import Callable, Sequence
from typing import TypeVar

from prompt_toolkit.application import Application
from prompt_toolkit.application.current import get_app
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.key_binding.bindings.focus import focus_next, focus_previous
from prompt_toolkit.key_binding.key_bindings import merge_key_bindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import HSplit
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.widgets import Button, CheckboxList, Dialog, Label

T = TypeVar('T')

#: 每次横向平移的列数
STEP = 8
#: 「[x] 」标记占的列数：算行文本可用宽度时要先扣掉
MARK = 4
#: 还没渲染出列表宽度时的兜底扣减（边框、边距、滚动条）
GUTTER = 8
#: 底部整行预览最多占几行
PREVIEW_ROWS = 2

HINT = (
    '鼠标点击 / 空格勾选 · ↑↓ PgUp PgDn 移动 · '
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
        'preview': '#8fb7df',
        'button': 'bg:#3d3d3d #e6e6e6',
        'button.focused': 'bg:#2f6fed #ffffff',
    }
)


def span(text: str, start: int, width: int) -> str:
    """按显示列取整段文字（CJK 一个字算 2 列）"""
    out: list[str] = []
    col = used = 0
    for ch in text:
        cw = get_cwidth(ch)
        if col >= start and used + cw <= width:
            out.append(ch)
            used += cw
        col += cw
    return ''.join(out)


def shift(text: str, offset: int, width: int) -> str:
    """横向取景：右边还有内容补 …，已经平移过时左边也补一个"""
    total = get_cwidth(text)
    at = min(offset, max(total - width + 1, 0))
    head = '…' if at else ''
    more = total - at > width
    room = width - get_cwidth(head) - (1 if more else 0)
    return f'{head}{span(text, at, room)}{"…" if more else ""}'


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

    entries = list(values)
    offset = 0

    def visible() -> int:
        # 渲染过一次就能拿到列表真实宽度，扣掉勾选标记才是行文本的可用宽度
        info = cb.window.render_info
        room = info.window_width if info else 0
        return (room or max(get_app().output.get_size().columns - GUTTER, 20)) - MARK

    def limit() -> int:
        return max(max(get_cwidth(t) for _, t in entries) - visible() + 1, 0)

    def label(text: str) -> Callable[[], str]:
        return lambda: shift(text, offset, visible())

    def focus() -> int:
        # 高亮行 = 光标所在行，直接从渲染结果读，不用碰控件私有下标
        info = cb.window.render_info
        row = info.ui_content.cursor_position.y if info else 0
        return min(row, len(entries) - 1)

    def preview() -> str:
        return shift(entries[focus()][1], 0, visible() * PREVIEW_ROWS)

    def status() -> str:
        text = entries[focus()][1]
        total = get_cwidth(text)
        at = min(offset, max(total - visible() + 1, 0))
        end = min(total, at + visible())
        tip = ' · ←→ Home End 横向查看' if total > visible() else ''
        picked = len(cb.current_values)
        return f'已勾选 {picked}/{len(entries)} · 本行 {at + 1}–{end}/{total} 列{tip}'

    cb = CheckboxList(values=[(v, label(t)) for v, t in entries], default_values=default)
    kb = KeyBindings()

    def pan(at: int) -> None:
        nonlocal offset
        offset = max(0, min(at, limit()))
        get_app().invalidate()

    @kb.add('c-a')
    def _all(event: KeyPressEvent) -> None:
        every = [v for v, _ in entries]
        cb.current_values = [] if len(cb.current_values) == len(every) else every

    @kb.add('c-r')
    def _invert(event: KeyPressEvent) -> None:
        cb.current_values = [v for v, _ in entries if v not in cb.current_values]

    @kb.add('left')
    def _left(event: KeyPressEvent) -> None:
        pan(offset - STEP)

    @kb.add('right')
    def _right(event: KeyPressEvent) -> None:
        pan(offset + STEP)

    @kb.add('home')
    def _home(event: KeyPressEvent) -> None:
        pan(0)

    @kb.add('end')
    def _end(event: KeyPressEvent) -> None:
        pan(limit())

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
        body=HSplit(
            [
                Label(text=HINT, dont_extend_height=True),
                cb,
                Label(text=preview, style='class:preview'),
                Label(text=status),
            ],
            padding=1,
        ),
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
