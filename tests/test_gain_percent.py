"""Gain as a percentage of cost in the holding reports."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from click.testing import CliRunner
from sqlalchemy.orm import sessionmaker

from kohle.app.cli.cli import cli
from kohle.domain.models import AccountType, Price, UnitKind
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.services.account_services import add_account_service
from kohle.services.journal_services import LineSpec, add_journal_entry_service
from kohle.services.unit_services import add_unit_service
from kohle.use_cases.accounts import PEOPLE_ROOT, AddAccount
from kohle.use_cases.reporting import gain_percent


@pytest.mark.parametrize(
    ("gain", "cost", "expected"),
    [
        (Decimal(200), Decimal(1000), Decimal(20)),
        (Decimal(-250), Decimal(1000), Decimal(-25)),
        (Decimal(0), Decimal(1000), Decimal(0)),
        (Decimal(5), Decimal(0), None),
    ],
)
def test_gain_percent_is_the_gain_over_the_cost(gain: Decimal, cost: Decimal, expected: Decimal | None) -> None:
    assert gain_percent(gain, cost) == expected


@pytest.fixture
def traded(session_factory: sessionmaker) -> None:
    """Ten FUND at 100 and ten GIFT at 0; four FUND sold at 130; FUND closes at 120, GIFT at 5."""
    with session_factory() as session:
        AddAccount(session).execute(PEOPLE_ROOT, AccountType.asset).unwrap()
        ctx = DbTransactionContext(session)
        broker = add_account_service(ctx, "Broker", AccountType.asset, None).unwrap()
        cash = add_account_service(ctx, "Cash", AccountType.asset, None).unwrap()
        eur = add_unit_service(ctx, "EUR", "Euro", UnitKind.currency).unwrap()
        fund = add_unit_service(ctx, "FUND", "A fund", UnitKind.security).unwrap()
        gift = add_unit_service(ctx, "GIFT", "A gift", UnitKind.security).unwrap()
        for day, ref, unit, quantity, price, is_debit in (
            (date(2026, 3, 2), "buy", fund, 10, 100, True),
            (date(2026, 3, 3), "gift", gift, 10, 0, True),
            (date(2026, 4, 1), "sell", fund, 4, 130, False),
        ):
            add_journal_entry_service(
                ctx, day, ref, ref,
                [
                    LineSpec(broker.id, unit.id, Decimal(quantity), Decimal(price), is_debit=is_debit),
                    LineSpec(cash.id, eur.id, Decimal(quantity * price), Decimal(1), is_debit=not is_debit),
                ],
            ).unwrap()
        yesterday = date.today() - timedelta(days=1)  # noqa: DTZ011 - matches the CLI's own clock
        session.add(Price(unit_id=fund.id, price_date=yesterday, price=Decimal(120), source="file"))
        session.add(Price(unit_id=gift.id, price_date=yesterday, price=Decimal(5), source="file"))
        session.commit()


def _report(session_factory: sessionmaker, name: str) -> list[str]:
    result = CliRunner().invoke(cli, ["report", name], obj=session_factory)
    assert result.exit_code == 0, result.output
    return result.output.splitlines()


def test_open_positions_show_a_gain_percentage_per_unit_and_overall(
    session_factory: sessionmaker, traded: None
) -> None:
    lines = _report(session_factory, "open-positions")

    assert "gain %" in lines[0]
    fund = next(line for line in lines if line.startswith("FUND"))
    gift = next(line for line in lines if line.startswith("GIFT"))
    assert fund.rstrip().endswith("20.00")  # 6 held: cost 600, market 720, gain 120
    assert gift.rstrip().endswith("-")  # a zero cost has no percentage
    assert "Unrealised gain: 170.00 (28.33%)" in lines  # 170 over a cost of 600


def test_realised_gains_show_a_gain_percentage_per_sale_and_overall(
    session_factory: sessionmaker, traded: None
) -> None:
    lines = _report(session_factory, "realised-gains")

    assert "gain %" in lines[0]
    sale = next(line for line in lines if "FUND" in line)
    assert sale.rstrip().endswith("30.00")  # 4 sold: cost 400, proceeds 520, gain 120
    assert "Realised gain: 120.00 (30.00%)" in lines
