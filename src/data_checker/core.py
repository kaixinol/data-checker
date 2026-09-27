import logging
import re
import shlex
from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, TypeVar

import click
from rich.console import Console
from uniinfo_editor import cli_group, register_plugin

from data_checker.pairs import merge_groups, pending_groups, typo_pairs
from data_checker.render import limited, render, render_groups
from data_checker.rules import joke_rule, level_rule
from data_checker.select import choose, clip

if TYPE_CHECKING:
    from uniinfo_editor import UniInfoTUI

logger = logging.getLogger('uniinfo')

T = TypeVar('T')

#: (宿主子命令名, 命令行参数, invoke 用的具名参数)
Cmd = tuple[str, tuple[str, ...], dict[str, object]]

#: 宿主按 shlex 拆词（comments=True），中文校名通常不用引号
SAFE_ARG = re.compile(r"^[^\s'\"\\#]+$")


def school_rows(tui: UniInfoTUI) -> list[tuple[str, str]] | None:
    """逐行取出 (答题ID, 学校名)；数据未就绪时返回 None（已自行报错）"""
    if tui.df is None:
        logger.error('❌ 内存中未发现任何数据，请先执行 `load`。')
        return None

    school_col = tui.get_school_column()
    if school_col is None:
        logger.error(f'❌ 在 {tui.mode} 模式下未定位到学校名称列。')
        return None

    row_to_id = {row: id_ for id_, row in (tui.id_to_row_index() or {}).items()}
    return [
        (row_to_id.get(i, '-'), ' '.join(str(name).split()))
        for i, name in enumerate(tui.df[school_col].to_list())
        if name is not None
    ]


def scan(
    rows: list[tuple[str, str]], rule_of: Callable[[str], str | None]
) -> tuple[Counter[str], dict[str, str], dict[str, list[str]]]:
    counts: Counter[str] = Counter()
    rules: dict[str, str] = {}
    ids: dict[str, list[str]] = {}
    for id_, name in rows:
        rule = rule_of(name)
        if rule is None:
            continue
        counts[name] += 1
        rules.setdefault(name, rule)
        ids.setdefault(name, []).append(id_)
    return counts, rules, ids


def name_stats(rows: list[tuple[str, str]]) -> tuple[Counter[str], dict[str, list[str]]]:
    counts: Counter[str] = Counter()
    ids: dict[str, list[str]] = {}
    for id_, name in rows:
        counts[name] += 1
        ids.setdefault(name, []).append(id_)
    return counts, ids


# =====================================================================
# 🎛️ 勾选 → 生成指令
# =====================================================================
def shown(items: list[T], limit: int, unit: str) -> list[T]:
    """按 --limit 截断，够不着的那些顺带提示一句"""
    names = limited(items, limit)
    if len(names) < len(items):
        logger.info(f'仅显示前 {len(names)} / {len(items)} {unit}，--limit 0 查看全部')
    return names


def top_names(counts: Counter[str], limit: int) -> list[str]:
    return shown(sorted(counts, key=lambda n: (-counts[n], n)), limit, '个')


def pick_rows(title: str, values: list[tuple[T, str]]) -> list[T]:
    try:
        return choose(title, values) or []
    except RuntimeError as e:
        logger.error(f'❌ {e}')
        return []


def normalize_cmd(old: str, new: str) -> Cmd:
    return 'normalize', (old, new), {'args': (old, new)}


def del_cmd(id_: str) -> Cmd:
    return 'del', (id_,), {'id': id_}


def quote(s: str) -> str:
    """只有空格 / 引号 / 注释符之类会影响 shlex 拆词时才加引号"""
    return s if SAFE_ARG.match(s) else shlex.quote(s)


def emit(cmds: list[Cmd], apply: bool) -> None:
    """勾选结果：默认只打印可执行行，--exec 时交给宿主命令自己跑（含写日志）"""
    if not cmds:
        logger.info('未勾选任何条目')
        return

    lines = [' '.join([name, *(quote(a) for a in argv)]) for name, argv, _ in cmds]
    if not apply:
        logger.info(f'共 {len(cmds)} 条指令（加 --exec 立即执行）：')
        # 直接输出，别让 RichHandler 把带引号的长行折开
        Console(soft_wrap=True, markup=False).print('\n'.join(lines))
        return

    ctx = click.get_current_context()
    for name, _, kwargs in cmds:
        cmd = cli_group.get_command(ctx, name)
        if cmd is None:
            logger.error(f'❌ 宿主未提供 {name} 命令')
            continue
        ctx.invoke(cmd, **kwargs)


def merge_cmds(canon: str, members: list[str]) -> list[Cmd]:
    return [normalize_cmd(m, canon) for m in members if m != canon]


def merge_label(canon: str, members: list[str], counts: Counter[str]) -> str:
    return clip(f'{canon} ← ' + ' | '.join(f'{m}({counts[m]})' for m in members))


# =====================================================================
# ⚙️ 用 Click 构建多级子命令组
# =====================================================================
@click.group(name='check')
def check_group() -> None:
    """大学数据多维度异常校验 (joke/school/merge/typo)"""
    pass


def _pick_options(f: Callable[..., None]) -> Callable[..., None]:
    f = click.option('--pick', is_flag=True, help='交互式勾选需要生成指令的条目')(f)
    return click.option('--exec', 'apply', is_flag=True, help='勾选后立即执行，默认只打印')(f)


@check_group.command(name='joke')
@_pick_options
@click.option(
    '--limit',
    type=int,
    default=20,
    metavar='N',
    help='展示条数上限 (默认 20，0 为不限)',
)
@click.option('--verbose', is_flag=True, help='列出命中的全部答题 ID')
@click.pass_obj
def check_joke(
    tui: UniInfoTUI, limit: int, verbose: bool, pick: bool, apply: bool
) -> None:
    """扫描恶作剧大学名称"""
    rows = school_rows(tui)
    if rows is None:
        return

    counts, rules, ids = scan(rows, joke_rule)
    if not counts:
        logger.info(f'🎉 未发现异常 ({tui.mode}，样本 {len(rows)} 条)')
        return

    logger.info(
        f'🔍 命中 {sum(counts.values())} 条 / {len(counts)} 个校名 ({tui.mode}，样本 {len(rows)} 条)'
    )
    names = top_names(counts, limit)
    render('🎭 疑似恶作剧 / 无效填答', names, counts, rules, ids, verbose)

    if pick:
        chosen = pick_rows(
            '勾选要处理的校名（逐条答卷生成 del）',
            [(n, clip(f'{n} ({counts[n]}) · {rules[n]}')) for n in names],
        )
        emit([cmd for n in chosen for cmd in map(del_cmd, ids[n])], apply)


@check_group.command(name='school')
@_pick_options
@click.option(
    '--limit',
    type=int,
    default=20,
    metavar='N',
    help='展示条数上限 (默认 20，0 为不限)',
)
@click.option('--verbose', is_flag=True, help='列出命中的全部答题 ID')
@click.pass_obj
def check_school(
    tui: UniInfoTUI, limit: int, verbose: bool, pick: bool, apply: bool
) -> None:
    """筛查误填的中学、小学名称"""
    rows = school_rows(tui)
    if rows is None:
        return

    counts, rules, ids = scan(rows, level_rule)
    if not counts:
        logger.info(f'🎉 未发现异常 ({tui.mode}，样本 {len(rows)} 条)')
        return

    logger.info(
        f'🔍 命中 {sum(counts.values())} 条 / {len(counts)} 个校名 ({tui.mode}，样本 {len(rows)} 条)'
    )
    names = top_names(counts, limit)
    render('🏫 疑似误填的中学 / 小学', names, counts, rules, ids, verbose)

    if pick:
        chosen = pick_rows(
            '勾选要处理的校名（逐条答卷生成 del）',
            [(n, clip(f'{n} ({counts[n]}) · {rules[n]}')) for n in names],
        )
        emit([cmd for n in chosen for cmd in map(del_cmd, ids[n])], apply)


@check_group.command(name='merge')
@_pick_options
@click.option(
    '--limit',
    type=int,
    default=20,
    metavar='N',
    help='展示组数上限 (默认 20，0 为不限)',
)
@click.option('--verbose', is_flag=True, help='列出命中的全部答题 ID')
@click.option('--pending', is_flag=True, help='额外列出需人工确认的疑似同校写法')
@click.pass_obj
def check_merge(
    tui: UniInfoTUI,
    limit: int,
    verbose: bool,
    pending: bool,
    pick: bool,
    apply: bool,
) -> None:
    """归并同一学校的不同写法（校区、括号、繁简、空白）"""
    rows = school_rows(tui)
    if rows is None:
        return

    counts, ids = name_stats(rows)
    groups = merge_groups(counts)
    if not groups:
        logger.info(f'🎉 未发现可归并的写法 ({tui.mode}，样本 {len(rows)} 条)')
        return

    total = sum(len(m) for _, m in groups)
    logger.info(
        f'🔍 命中 {len(groups)} 组 / {total} 个校名 ({tui.mode}，样本 {len(rows)} 条)'
    )
    shown_groups = shown(groups, limit, '组')
    render_groups('🔀 可归并的写法（括号内为出现次数）', shown_groups, counts, ids, verbose)

    if pending:
        rest = pending_groups(counts)
        if rest:
            logger.info(f'⚠️ 另有 {len(rest)} 组疑似同校，需人工确认：')
            render_groups('❓ 疑似同校（仅提示，不自动合并）', rest, counts, ids, verbose)

    if pick:
        chosen = pick_rows(
            '勾选要归并的组（组内异写逐条生成 normalize）',
            [(i, merge_label(*g, counts)) for i, g in enumerate(shown_groups)],
        )
        emit([cmd for i in chosen for cmd in merge_cmds(*shown_groups[i])], apply)


@check_group.command(name='typo')
@_pick_options
@click.option(
    '--max-diff', type=int, default=2, metavar='N', help='尾部差异字数上限 (默认 2)'
)
@click.option(
    '--min-hi', type=int, default=8, metavar='N', help='正确写法的最低出现次数 (默认 8)'
)
@click.option(
    '--rare-df',
    type=int,
    default=1,
    metavar='N',
    help='形近判定：出现在不超过 N 个校名里的字算罕见字 (默认 1)',
)
@click.option(
    '--limit',
    type=int,
    default=20,
    metavar='N',
    help='展示条数上限 (默认 20，0 为不限)',
)
@click.option('--verbose', is_flag=True, help='列出命中的全部答题 ID')
@click.pass_obj
def check_typo(
    tui: UniInfoTUI,
    max_diff: int,
    min_hi: int,
    rare_df: int,
    limit: int,
    verbose: bool,
    pick: bool,
    apply: bool,
) -> None:
    """筛查错别字写法（同音替换、形近罕见字、尾部小差异）"""
    rows = school_rows(tui)
    if rows is None:
        return

    counts, ids = name_stats(rows)
    pairs = typo_pairs(counts, max_diff, min_hi, rare_df)
    if not pairs:
        logger.info(f'🎉 未发现疑似错别字 ({tui.mode}，样本 {len(rows)} 条)')
        return

    wrong: Counter[str] = Counter()
    suggest: dict[str, str] = {}
    kinds: dict[str, str] = {}
    for lo, hi, kind in pairs:
        wrong[lo] = counts[lo]
        suggest.setdefault(lo, hi)
        kinds.setdefault(lo, kind)

    logger.info(
        f'🔍 命中 {len(pairs)} 对 / {len(wrong)} 个校名 ({tui.mode}，样本 {len(rows)} 条)'
    )
    names = top_names(wrong, limit)
    render(
        '✏️ 疑似错别字',
        names,
        wrong,
        suggest,
        ids,
        verbose,
        rule_header='建议写法',
        kinds=kinds,
    )

    if pick:
        chosen = pick_rows(
            '勾选要纠正的写法（逐条生成 normalize）',
            [(n, clip(f'{n} ({wrong[n]}) → {suggest[n]} · {kinds[n]}')) for n in names],
        )
        emit([normalize_cmd(n, suggest[n]) for n in chosen], apply)


# 注册该 Click 顶层命令组到主框架路由中
register_plugin(check_group)

run_check = check_group
