from datetime import datetime, time, timedelta
from typing import Optional

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session, aliased, joinedload

from expenses.core.clock import local_today
from expenses.core.periods import Period
from expenses.db.models import (
    BalanceAnchor,
    Category,
    ReimbursementAllocation,
    Tag,
    Transaction,
    TransactionType,
)
from expenses.schemas.reports import ReportOptions
from expenses.services.balance_anchors import BalanceAnchorService
from expenses.services.common import _apply_transaction_tag_scope, get_current_user_id
from expenses.services.metrics import MetricsService
from expenses.services.recurring_rules import RecurringRuleService
from expenses.services.transactions import TransactionService


class ReportService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()
        self.metrics_service = MetricsService(session, self.user_id)
        self.txn_service = TransactionService(session, self.user_id)
        self.rule_service = RecurringRuleService(session, self.user_id)

    def gather_data(self, options: ReportOptions) -> dict[str, object]:  # noqa: C901
        period = Period("report", options.start, options.end)
        data: dict[str, object] = {
            "period": period,
            "options": options,
        }

        kpis = None
        wants_overview = "summary" in options.sections or "kpis" in options.sections
        if wants_overview:
            if options.transaction_type is None and options.category_ids is None:
                kpis = self.metrics_service.kpis(
                    period,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
            else:
                income = 0
                expenses = 0

                if options.transaction_type in (None, TransactionType.income):
                    income_stmt = select(
                        func.coalesce(
                            func.sum(Transaction.amount_cents),
                            0,
                        ).label("income")
                    ).where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.income,
                        Transaction.is_reimbursement.is_(False),
                        Transaction.date.between(options.start, options.end),
                    )
                    if options.category_ids:
                        income_stmt = income_stmt.where(
                            Transaction.category_id.in_(options.category_ids)
                        )
                    income_stmt = _apply_transaction_tag_scope(
                        income_stmt,
                        Transaction,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )
                    income = int(self.session.execute(income_stmt).scalar_one() or 0)

                if options.transaction_type in (None, TransactionType.expense):
                    expense_stmt = select(
                        func.coalesce(
                            func.sum(Transaction.amount_cents),
                            0,
                        ).label("expenses")
                    ).where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.expense,
                        Transaction.date.between(options.start, options.end),
                    )
                    if options.category_ids:
                        expense_stmt = expense_stmt.where(
                            Transaction.category_id.in_(options.category_ids)
                        )
                    expense_stmt = _apply_transaction_tag_scope(
                        expense_stmt,
                        Transaction,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )
                    expense_gross = int(
                        self.session.execute(expense_stmt).scalar_one() or 0
                    )

                    ExpenseTxn = aliased(Transaction)
                    ReimbursementTxn = aliased(Transaction)
                    reimb_stmt = (
                        select(
                            func.coalesce(
                                func.sum(ReimbursementAllocation.amount_cents), 0
                            )
                        )
                        .join(
                            ExpenseTxn,
                            ReimbursementAllocation.expense_transaction_id
                            == ExpenseTxn.id,
                        )
                        .join(
                            ReimbursementTxn,
                            ReimbursementAllocation.reimbursement_transaction_id
                            == ReimbursementTxn.id,
                        )
                        .where(
                            ReimbursementAllocation.user_id == self.user_id,
                            ExpenseTxn.user_id == self.user_id,
                            ReimbursementTxn.user_id == self.user_id,
                            ExpenseTxn.deleted_at.is_(None),
                            ExpenseTxn.type == TransactionType.expense,
                            ExpenseTxn.date.between(options.start, options.end),
                            ReimbursementTxn.deleted_at.is_(None),
                            ReimbursementTxn.type == TransactionType.income,
                            ReimbursementTxn.is_reimbursement.is_(True),
                        )
                    )
                    if options.category_ids:
                        reimb_stmt = reimb_stmt.where(
                            ExpenseTxn.category_id.in_(options.category_ids)
                        )
                    reimb_stmt = _apply_transaction_tag_scope(
                        reimb_stmt,
                        ExpenseTxn,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )
                    reimbursed = int(self.session.execute(reimb_stmt).scalar_one() or 0)
                    expenses = max(0, expense_gross - reimbursed)

                kpis = {
                    "income": income,
                    "expenses": expenses,
                    "balance": income - expenses,
                }

        if wants_overview:
            assert kpis is not None
            net_change = int(kpis["income"]) - int(kpis["expenses"])
            has_account_scope = (
                options.transaction_type is None
                and options.category_ids is None
                and not options.tag_ids
                and not options.excluded_tag_ids
            )
            data["summary"] = {
                "period": period,
                "total_income": kpis["income"],
                "total_expenses": kpis["expenses"],
                "net_change": net_change,
                "closing_balance": (
                    int(kpis["balance"]) if has_account_scope else None
                ),
            }

        if "category_breakdown" in options.sections:
            breakdown_type = (
                options.transaction_type
                if options.transaction_type is not None
                else TransactionType.expense
            )
            # Every category, so the rows add up to the total and to 100 %.
            breakdown = self.metrics_service.category_breakdown(
                period,
                breakdown_type,
                category_ids=options.category_ids,
                tag_ids=options.tag_ids,
                excluded_tag_ids=options.excluded_tag_ids,
                limit=None,
            )
            data["category_breakdown"] = breakdown

        if "top_categories" in options.sections:
            breakdown_type = (
                options.transaction_type
                if options.transaction_type is not None
                else TransactionType.expense
            )
            breakdown = self.metrics_service.category_breakdown(
                period,
                breakdown_type,
                category_ids=options.category_ids,
                tag_ids=options.tag_ids,
                excluded_tag_ids=options.excluded_tag_ids,
            )
            if not ("category_breakdown" in options.sections and len(breakdown) <= 5):
                data["top_categories"] = breakdown[:5]

        if "trend" in options.sections:
            trend_type = (
                options.transaction_type
                if options.transaction_type is not None
                else TransactionType.expense
            )
            if trend_type == TransactionType.income:
                stmt = (
                    select(Transaction.date, func.sum(Transaction.amount_cents))
                    .where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.income,
                        Transaction.is_reimbursement.is_(False),
                        Transaction.date.between(options.start, options.end),
                    )
                    .group_by(Transaction.date)
                    .order_by(Transaction.date)
                )
                if options.category_ids:
                    stmt = stmt.where(Transaction.category_id.in_(options.category_ids))
                stmt = _apply_transaction_tag_scope(
                    stmt,
                    Transaction,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
                rows = self.session.execute(stmt).all()
                data["trend"] = [
                    {"date": row[0], "amount_cents": int(row[1] or 0)} for row in rows
                ]
            else:
                gross_stmt = (
                    select(
                        Transaction.date,
                        func.sum(Transaction.amount_cents).label("gross"),
                    )
                    .where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.expense,
                        Transaction.date.between(options.start, options.end),
                    )
                    .group_by(Transaction.date)
                    .order_by(Transaction.date)
                )
                if options.category_ids:
                    gross_stmt = gross_stmt.where(
                        Transaction.category_id.in_(options.category_ids)
                    )
                gross_stmt = _apply_transaction_tag_scope(
                    gross_stmt,
                    Transaction,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
                gross_rows = self.session.execute(gross_stmt).all()
                gross_map = {row[0]: int(row.gross or 0) for row in gross_rows}

                ExpenseTxn = aliased(Transaction)
                ReimbursementTxn = aliased(Transaction)
                reimb_stmt = (
                    select(
                        ExpenseTxn.date,
                        func.coalesce(
                            func.sum(ReimbursementAllocation.amount_cents), 0
                        ).label("reimbursed"),
                    )
                    .join(
                        ExpenseTxn,
                        ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
                    )
                    .join(
                        ReimbursementTxn,
                        ReimbursementAllocation.reimbursement_transaction_id
                        == ReimbursementTxn.id,
                    )
                    .where(
                        ReimbursementAllocation.user_id == self.user_id,
                        ExpenseTxn.user_id == self.user_id,
                        ReimbursementTxn.user_id == self.user_id,
                        ExpenseTxn.deleted_at.is_(None),
                        ExpenseTxn.type == TransactionType.expense,
                        ExpenseTxn.date.between(options.start, options.end),
                        ReimbursementTxn.deleted_at.is_(None),
                        ReimbursementTxn.type == TransactionType.income,
                        ReimbursementTxn.is_reimbursement.is_(True),
                    )
                    .group_by(ExpenseTxn.date)
                )
                if options.category_ids:
                    reimb_stmt = reimb_stmt.where(
                        ExpenseTxn.category_id.in_(options.category_ids)
                    )
                reimb_stmt = _apply_transaction_tag_scope(
                    reimb_stmt,
                    ExpenseTxn,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
                reimb_rows = self.session.execute(reimb_stmt).all()
                reimb_map = {row[0]: int(row.reimbursed or 0) for row in reimb_rows}

                dates = sorted(set(gross_map.keys()) | set(reimb_map.keys()))
                data["trend"] = [
                    {
                        "date": d,
                        "amount_cents": max(
                            0, gross_map.get(d, 0) - reimb_map.get(d, 0)
                        ),
                    }
                    for d in dates
                ]

        if "recent_transactions" in options.sections:
            sort_order = options.transactions_sort
            if options.show_running_balance:
                sort_order = "oldest"

            stmt = (
                select(Transaction)
                .options(joinedload(Transaction.category))
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.date.between(options.start, options.end),
                )
            )
            if options.transaction_type is not None:
                stmt = stmt.where(Transaction.type == options.transaction_type)
            if options.category_ids:
                stmt = stmt.where(Transaction.category_id.in_(options.category_ids))
            stmt = _apply_transaction_tag_scope(
                stmt,
                Transaction,
                tag_ids=options.tag_ids,
                excluded_tag_ids=options.excluded_tag_ids,
            )
            if sort_order == "newest":
                stmt = stmt.order_by(
                    Transaction.occurred_at.desc(), Transaction.id.desc()
                )
            else:
                stmt = stmt.order_by(
                    Transaction.occurred_at.asc(), Transaction.id.asc()
                )

            transactions = self.session.scalars(stmt).all()
            use_account_ledger = (
                options.transaction_type is None
                and not options.category_ids
                and not options.tag_ids
                and not options.excluded_tag_ids
            )
            self.txn_service.hydrate_reimbursement_totals(transactions)
            if not use_account_ledger:
                transactions = [
                    txn
                    for txn in transactions
                    if not (txn.type == TransactionType.income and txn.is_reimbursement)
                ]
                for txn in transactions:
                    amount = (
                        txn.net_amount_cents
                        if txn.type == TransactionType.expense
                        else txn.amount_cents
                    )
                    setattr(txn, "report_amount_cents", int(amount))
            else:
                for txn in transactions:
                    setattr(txn, "report_amount_cents", int(txn.amount_cents))

            if options.show_running_balance:
                use_account_balance = use_account_ledger
                if use_account_balance:
                    balance_service = BalanceAnchorService(self.session, self.user_id)
                    start_dt = datetime.combine(options.start, time.min)
                    opening_balance = balance_service.balance_as_of(
                        start_dt - timedelta(seconds=1)
                    )
                    anchors = self.session.scalars(
                        select(BalanceAnchor)
                        .where(
                            BalanceAnchor.user_id == self.user_id,
                            BalanceAnchor.as_of_at.between(
                                datetime.combine(options.start, time.min),
                                datetime.combine(options.end, time.max),
                            ),
                        )
                        .order_by(BalanceAnchor.as_of_at.asc(), BalanceAnchor.id.asc())
                    ).all()
                    next_anchor_idx = 0
                else:
                    # Reimbursement income is left out, as in the rows below:
                    # it is already netted from the expenses it covers.
                    opening_stmt = select(
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        and_(
                                            Transaction.type == TransactionType.income,
                                            Transaction.is_reimbursement.is_(False),
                                        ),
                                        Transaction.amount_cents,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ).label("income"),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        Transaction.type == TransactionType.expense,
                                        Transaction.amount_cents,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ).label("expenses"),
                    ).where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.date < options.start,
                    )
                    if options.transaction_type is not None:
                        opening_stmt = opening_stmt.where(
                            Transaction.type == options.transaction_type
                        )
                    if options.category_ids:
                        opening_stmt = opening_stmt.where(
                            Transaction.category_id.in_(options.category_ids)
                        )
                    opening_stmt = _apply_transaction_tag_scope(
                        opening_stmt,
                        Transaction,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )

                    opening_row = self.session.execute(opening_stmt).one()
                    opening_income = int(opening_row.income)
                    opening_expenses = int(opening_row.expenses)
                    if options.transaction_type != TransactionType.income:
                        ExpenseTxn = aliased(Transaction)
                        ReimbursementTxn = aliased(Transaction)
                        opening_reimbursed_stmt = (
                            select(
                                func.coalesce(
                                    func.sum(ReimbursementAllocation.amount_cents), 0
                                )
                            )
                            .join(
                                ExpenseTxn,
                                ReimbursementAllocation.expense_transaction_id
                                == ExpenseTxn.id,
                            )
                            .join(
                                ReimbursementTxn,
                                ReimbursementAllocation.reimbursement_transaction_id
                                == ReimbursementTxn.id,
                            )
                            .where(
                                ReimbursementAllocation.user_id == self.user_id,
                                ExpenseTxn.user_id == self.user_id,
                                ExpenseTxn.deleted_at.is_(None),
                                ExpenseTxn.type == TransactionType.expense,
                                ExpenseTxn.date < options.start,
                                ReimbursementTxn.user_id == self.user_id,
                                ReimbursementTxn.deleted_at.is_(None),
                                ReimbursementTxn.type == TransactionType.income,
                                ReimbursementTxn.is_reimbursement.is_(True),
                            )
                        )
                        if options.category_ids:
                            opening_reimbursed_stmt = opening_reimbursed_stmt.where(
                                ExpenseTxn.category_id.in_(options.category_ids)
                            )
                        opening_reimbursed_stmt = _apply_transaction_tag_scope(
                            opening_reimbursed_stmt,
                            ExpenseTxn,
                            tag_ids=options.tag_ids,
                            excluded_tag_ids=options.excluded_tag_ids,
                        )
                        opening_reimbursed = int(
                            self.session.execute(opening_reimbursed_stmt).scalar_one()
                            or 0
                        )
                        opening_expenses = max(0, opening_expenses - opening_reimbursed)
                    opening_balance = opening_income - opening_expenses
                data["opening_balance_cents"] = opening_balance

                running = opening_balance
                anchor_at: datetime | None = None
                for txn in transactions:
                    if use_account_balance:
                        while (
                            next_anchor_idx < len(anchors)
                            and anchors[next_anchor_idx].as_of_at <= txn.occurred_at
                        ):
                            running = int(anchors[next_anchor_idx].balance_cents)
                            anchor_at = anchors[next_anchor_idx].as_of_at
                            next_anchor_idx += 1
                    # A snapshot already includes transactions at its own time.
                    if txn.occurred_at != anchor_at:
                        if txn.type == TransactionType.income:
                            running += txn.report_amount_cents
                        else:
                            running -= txn.report_amount_cents
                    setattr(txn, "running_balance_cents", running)
            data["recent_transactions"] = transactions
            if options.include_category_subtotals and transactions:
                totals: dict[tuple[str, TransactionType], int] = {}
                for txn in transactions:
                    name = txn.category.name if txn.category else "Uncategorized"
                    key = (name, txn.type)
                    totals[key] = totals.get(key, 0) + txn.report_amount_cents
                subtotals = [
                    {
                        "name": name,
                        "type": txn_type,
                        "amount_cents": amount,
                    }
                    for (name, txn_type), amount in totals.items()
                ]
                subtotals.sort(key=lambda row: row["amount_cents"], reverse=True)
                data["category_subtotals"] = subtotals

        if "recurring_upcoming" in options.sections:
            end_date = options.end + timedelta(days=30)
            upcoming_rules = []
            today = local_today()
            for rule in self.rule_service.list_all():
                if (
                    rule.auto_post
                    and rule.next_occurrence <= end_date
                    and not self.rule_service.has_ended(rule, today)
                ):
                    upcoming_rules.append(rule)
            data["recurring_upcoming"] = upcoming_rules

        # The PDF names its filters under the period.
        def names(model: type[Category] | type[Tag], ids: list[int]) -> list[str]:
            if not ids:
                return []
            return list(
                self.session.scalars(
                    select(model.name)
                    .where(model.user_id == self.user_id, model.id.in_(ids))
                    .order_by(model.name)
                )
            )

        data["category_names"] = names(Category, options.category_ids or [])
        data["tag_names"] = names(Tag, options.tag_ids)
        data["excluded_tag_names"] = names(Tag, options.excluded_tag_ids)
        return data
