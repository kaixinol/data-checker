import logging
from collections import Counter
from typing import TypeVar

from rich import get_console
from rich.table import Table

logger = logging.getLogger('uniinfo')

T = TypeVar('T')


def limited(items: list[T], limit: int) -> list[T]:
    return items if limit == 0 else items[:limit]


def render(
    title: str,
    names: list[str],
    counts: Counter[str],
    rules: dict[str, str],
    ids: dict[str, list[str]],
    verbose: bool,
    rule_header: str = '规则',
    kinds: dict[str, str] | None = None,
) -> None:
    """逐校名一行：学校名 / 次数 / 规则 / (类型) / 样例 ID"""
    table = Table(title=title, show_header=True, box=None)
    table.add_column(
        '学校名', style='bold', max_width=40, overflow='ellipsis', no_wrap=True
    )
    table.add_column('次数', justify='right')
    table.add_column(rule_header)
    if kinds is not None:
        table.add_column('类型')
    table.add_column('样例 ID', style='dim')
    for name in names:
        sample = ids[name] if verbose else ids[name][:3]
        row = [name, str(counts[name]), rules[name]]
        if kinds is not None:
            row.append(kinds.get(name, ''))
        row.append(' '.join(sample))
        table.add_row(*row)
    get_console().print(table)


def render_groups(
    title: str,
    groups: list[tuple[str, list[str]]],
    counts: Counter[str],
    ids: dict[str, list[str]],
    verbose: bool,
) -> None:
    """逐组一行：建议写法 / 次数 / 其余异写 / 样例 ID"""
    table = Table(title=title, show_header=True, box=None)
    table.add_column(
        '建议写法', style='bold', max_width=36, overflow='ellipsis', no_wrap=True
    )
    table.add_column('次数', justify='right')
    table.add_column('异写', max_width=44, overflow='ellipsis', no_wrap=True)
    table.add_column('样例 ID', style='dim')
    for canon, members in groups:
        others = ' | '.join(f'{m}({counts[m]})' for m in members if m != canon)
        sample = ids[canon] if verbose else ids[canon][:3]
        table.add_row(canon, str(counts[canon]), others, ' '.join(sample))
    get_console().print(table)
