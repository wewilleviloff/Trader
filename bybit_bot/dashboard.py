from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from bybit_bot.config import cfg

if TYPE_CHECKING:
    from bybit_bot.position_manager import TrackedPosition
    from bybit_bot.scanner import PairScore
    from bybit_bot.trade_journal import TradeStats

console = Console()


def _pnl_color(val: float) -> str:
    if val > 0:
        return "green"
    if val < 0:
        return "red"
    return "white"


def build_positions_table(
    positions: list[TrackedPosition],
    mark_prices: dict[str, float],
) -> Table:
    table = Table(title="Open Positions", expand=True)
    table.add_column("Symbol", style="cyan")
    table.add_column("Side")
    table.add_column("Qty", justify="right")
    table.add_column("Entry", justify="right")
    table.add_column("Mark", justify="right")
    table.add_column("PnL %", justify="right")
    table.add_column("SL", justify="right")
    table.add_column("TP", justify="right")
    table.add_column("BE", justify="center")
    table.add_column("P.TP", justify="center")

    for pos in positions:
        mark = mark_prices.get(pos.symbol, pos.entry_price)
        if pos.side == "Buy":
            pnl_pct = ((mark - pos.entry_price) / pos.entry_price) * 100 * cfg.leverage
        else:
            pnl_pct = ((pos.entry_price - mark) / pos.entry_price) * 100 * cfg.leverage

        side_style = "green" if pos.side == "Buy" else "red"
        pnl_style = _pnl_color(pnl_pct)
        be_text = "Y" if pos.breakeven_moved else "-"
        ptp_text = "Y" if pos.partial_closed else "-"

        table.add_row(
            pos.symbol,
            Text(pos.side, style=side_style),
            f"{pos.qty:.6f}",
            f"{pos.entry_price:.4f}",
            f"{mark:.4f}",
            Text(f"{pnl_pct:+.2f}%", style=pnl_style),
            f"{pos.sl_price:.4f}",
            f"{pos.tp_price:.4f}",
            be_text,
            ptp_text,
        )

    if not positions:
        table.add_row("-", "-", "-", "-", "-", "-", "-", "-", "-", "-")

    return table


def build_scanner_table(scores: list[PairScore]) -> Table:
    table = Table(title="Momentum Scanner", expand=True)
    table.add_column("Symbol", style="cyan")
    table.add_column("Score", justify="right")
    table.add_column("Vol Ratio", justify="right")
    table.add_column("Momentum %", justify="right")
    table.add_column("Volatility %", justify="right")
    table.add_column("Funding", justify="right")

    for s in scores:
        mom_style = _pnl_color(s.momentum)
        table.add_row(
            s.symbol,
            f"{s.score:.2f}",
            f"{s.volume_ratio:.2f}x",
            Text(f"{s.momentum:+.3f}%", style=mom_style),
            f"{s.volatility:.3f}%",
            f"{s.funding:.5f}",
        )
    return table


def build_stats_table(stats: TradeStats) -> Table:
    table = Table(title="Trade Statistics", expand=True)
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right")

    wr_style = "green" if stats.win_rate >= 0.5 else "red"
    pf_style = "green" if stats.profit_factor >= 1.0 else "red"
    pnl_style = _pnl_color(stats.total_pnl_usd)

    avg_hold_min = stats.avg_hold_seconds / 60 if stats.avg_hold_seconds > 0 else 0

    table.add_row("Total trades", str(stats.total))
    table.add_row("Wins / Losses", f"{stats.wins} / {stats.losses}")
    table.add_row("Win rate", Text(f"{stats.win_rate:.1%}", style=wr_style))
    table.add_row("Profit factor", Text(f"{stats.profit_factor:.2f}", style=pf_style))
    table.add_row("Total PnL", Text(f"${stats.total_pnl_usd:+.2f}", style=pnl_style))
    table.add_row("Avg PnL %", Text(f"{stats.avg_pnl_pct:+.1f}%", style=_pnl_color(stats.avg_pnl_pct)))
    table.add_row("Avg hold", f"{avg_hold_min:.0f} min")

    return table


def render_dashboard(
    balance: float,
    positions: list[TrackedPosition],
    mark_prices: dict[str, float],
    scanner_results: list[PairScore],
    last_cycle: datetime | None,
    cycle_count: int,
    stats: TradeStats | None = None,
) -> None:
    console.clear()

    total_pnl = 0.0
    for pos in positions:
        mark = mark_prices.get(pos.symbol, pos.entry_price)
        if pos.side == "Buy":
            total_pnl += (mark - pos.entry_price) * pos.qty
        else:
            total_pnl += (pos.entry_price - mark) * pos.qty

    pnl_style = _pnl_color(total_pnl)
    mode = cfg.mode.upper()
    mode_style = {"testnet": "yellow", "demo": "cyan", "live": "bold red"}.get(cfg.mode, "white")

    header = Text.assemble(
        ("BYBIT TRADING BOT", "bold white"),
        (" | ", "dim"),
        (mode, mode_style),
        (" | ", "dim"),
        (f"Balance: ${balance:.2f}", "white"),
        (" | ", "dim"),
        ("Unrealized PnL: ", "white"),
        (f"${total_pnl:+.2f}", pnl_style),
        (" | ", "dim"),
        (f"Positions: {len(positions)}/{cfg.max_positions}", "white"),
        (" | ", "dim"),
        (f"Cycle #{cycle_count}", "dim"),
    )

    console.print(Panel(header, title="Dashboard", border_style="blue"))
    console.print()

    console.print(build_positions_table(positions, mark_prices))
    console.print()

    if stats is not None and stats.total > 0:
        console.print(build_stats_table(stats))
        console.print()

    if scanner_results:
        console.print(build_scanner_table(scanner_results))
        console.print()

    if last_cycle:
        ts = last_cycle.strftime("%Y-%m-%d %H:%M:%S")
        console.print(f"[dim]Last cycle: {ts} | Next in {cfg.cycle_interval_seconds}s[/dim]")
