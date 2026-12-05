from sqlalchemy.orm import Session

from kohle.domain.models import AccountType, Rule
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.services.account_services import (
    add_account_service,
    get_account_by_name_service,
)
from kohle.use_cases.conditions import toml_string
from kohle.use_cases.rules import ApplyRuleFile, PlanRuleFile, ShowRules


def add_rule(session: Session, pattern: str, account: str) -> Rule:
    """Append a rule with a single `any_field` condition, the way a person
    would: by adding it to the rule file and applying that."""
    body = ShowRules(session).execute().unwrap()
    body += f"\n[[rule]]\naccount = {toml_string(account)}\n[rule.when]\nany_field = {toml_string(pattern)}\n"
    base = PlanRuleFile(session).execute(body).unwrap().base
    ApplyRuleFile(session).execute(body, base).unwrap()
    return session.query(Rule).order_by(Rule.id.desc()).first()


def add_child_below_the_use_case(session: Session, name: str, parent_name: str) -> None:
    """Give a rule's account a child, which `add-account` refuses: a ledger from
    before it did, for the defences that still have to cope with one."""

    def use_case(ctx: DbTransactionContext):
        ctx.label = f"add-account {name}"
        parent = get_account_by_name_service(ctx, parent_name).unwrap()
        return add_account_service(ctx, name, AccountType.expense, None, parent.id)

    DbTransaction(session).execute(use_case).unwrap()
