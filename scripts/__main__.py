"""CLI entry point: python -m scripts <command> [options]"""
from __future__ import annotations

import argparse
import runpy
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def _run_script(name: str) -> None:
    """Run a legacy script by filename (e.g. 'analyze' -> analyze.py)."""
    path = SCRIPTS_DIR / f"{name}.py"
    if not path.exists():
        print(f"Script not found: {path}")
        sys.exit(1)
    runpy.run_path(str(path), run_name="__main__")


def cmd_analyze(args: argparse.Namespace) -> None:
    if args.losses:
        _run_script("analyze_losses")
    elif args.fees:
        _run_script("fee_analysis")
    else:
        _run_script("analyze")


def cmd_stats(_args: argparse.Namespace) -> None:
    _run_script("stats")


def cmd_trades(_args: argparse.Namespace) -> None:
    _run_script("check_btc_trades")


def cmd_check(args: argparse.Namespace) -> None:
    mapping = {
        "positions": "check_positions",
        "pairs": "check_pairs",
        "exchange": "check_exchange_pnl",
        "instruments": "check_new_pairs",
    }
    script = mapping.get(args.target)
    if script is None:
        print(f"Unknown check target: {args.target}")
        print(f"Available: {', '.join(mapping)}")
        sys.exit(1)
    _run_script(script)


def cmd_report(args: argparse.Namespace) -> None:
    from scripts.report import run_report

    run_report(output_dir=args.output_dir)


def cmd_period(args: argparse.Namespace) -> None:
    from scripts.analyze_period import run_analysis
    from pathlib import Path

    class PeriodArgs:
        pass

    pa = PeriodArgs()
    pa.date_from = args.date_from
    pa.date_to = args.date_to
    pa.tz = args.tz
    pa.db = Path(__file__).resolve().parent.parent / "logs" / "trades.db"
    pa.output = Path(args.output) if args.output else None

    report = run_analysis(pa)
    if report.startswith("БД") or report.startswith("Нет сделок"):
        print(report)
        sys.exit(1)
    try:
        print(report)
    except UnicodeEncodeError:
        pass
    out = pa.output or (Path(__file__).resolve().parent.parent / "docs" / "PERIOD_ANALYSIS.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"Отчёт сохранён: {out}")


def cmd_loss_streak(_args: argparse.Namespace) -> None:
    _run_script("loss_streak_analysis")


def cmd_backtest(args: argparse.Namespace) -> None:
    if getattr(args, "historical", False):
        from scripts.backtest_historical import run
        run(days=getattr(args, "days", 30), output_path=getattr(args, "output", None))
    else:
        _run_script("backtest_current_rules")


def cmd_download_klines(args: argparse.Namespace) -> None:
    from scripts.download_klines import run
    run(days=args.days, symbols=args.symbols if args.symbols else None)


def cmd_filter_optimize(args: argparse.Namespace) -> None:
    from scripts.filter_optimization import run
    run(
        days=args.days,
        min_trades=args.min_trades,
        output_path=args.output,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m scripts",
        description="AI PROX — trade analysis & utility CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # analyze
    p_analyze = sub.add_parser("analyze", help="Full trade analytics")
    p_analyze.add_argument("--losses", action="store_true", help="Deep loss analysis only")
    p_analyze.add_argument("--fees", action="store_true", help="Fee impact analysis")
    p_analyze.set_defaults(func=cmd_analyze)

    # stats
    p_stats = sub.add_parser("stats", help="Quick summary stats by closed_by")
    p_stats.set_defaults(func=cmd_stats)

    # trades
    p_trades = sub.add_parser("trades", help="Dump all trades from DB")
    p_trades.set_defaults(func=cmd_trades)

    # check <target>
    p_check = sub.add_parser("check", help="Live exchange checks")
    p_check.add_argument(
        "target",
        choices=["positions", "pairs", "exchange", "instruments"],
        help="What to check",
    )
    p_check.set_defaults(func=cmd_check)

    # loss_streak
    p_loss = sub.add_parser("loss_streak", help="First 5 consecutive losses + multi-TF trend at entry")
    p_loss.set_defaults(func=cmd_loss_streak)

    # backtest
    p_backtest = sub.add_parser("backtest", help="Backtest past trades vs current entry rules")
    p_backtest.add_argument("--score-only", action="store_true", help="Score filter only, no API (fast)")
    p_backtest.add_argument("--all-filters", action="store_true", help="Full simulation: chop, surge, strong candle, ATR, whale, gate, impulse, session, score, RSI")
    p_backtest.add_argument("--historical", action="store_true", help="Historical forward backtest on downloaded klines")
    p_backtest.add_argument("--days", type=int, default=30, help="Days for historical backtest")
    p_backtest.add_argument("--output", "-o", type=str, help="Output JSON for historical backtest")
    p_backtest.set_defaults(func=cmd_backtest)

    # download-klines
    p_dl = sub.add_parser("download-klines", help="Download Bybit klines for backtesting")
    p_dl.add_argument("--days", type=int, default=30, help="Days of history")
    p_dl.add_argument("--symbols", nargs="*", help="Symbols (default: aggr_pairs)")
    p_dl.set_defaults(func=cmd_download_klines)

    # filter-optimize
    p_opt = sub.add_parser("filter-optimize", help="Find best filter combo for WR/PnL on past trades")
    p_opt.add_argument("--days", type=int, default=7, help="Days of trades to analyze")
    p_opt.add_argument("--min-trades", type=int, default=10, help="Min trades per combo")
    p_opt.add_argument("-o", "--output", type=str, help="Output JSON path")
    p_opt.set_defaults(func=cmd_filter_optimize)

    # report
    p_report = sub.add_parser("report", help="Full analysis with markdown + JSON summary")
    p_report.add_argument(
        "--output-dir", default="docs", help="Directory for output files (default: docs)",
    )
    p_report.set_defaults(func=cmd_report)

    # period — анализ за период (убытки/прибыли/часы)
    p_period = sub.add_parser("period", help="Period analysis: wins/losses, by hour, patterns")
    p_period.add_argument("--from", dest="date_from", default="2026-03-04T21:00", help="Start (ISO)")
    p_period.add_argument("--to", dest="date_to", default="2026-03-05T18:40", help="End (ISO)")
    p_period.add_argument("--tz", type=int, default=3, help="Timezone (MSK=3)")
    p_period.add_argument("-o", "--output", type=str, help="Output MD path")
    p_period.set_defaults(func=cmd_period)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
