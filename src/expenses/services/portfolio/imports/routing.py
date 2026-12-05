"""Which depot an upload goes to, from the depot numbers its documents name.

Consorsbank prints the depot's 10 digits in a statement and its last nine in
the file name, so numbers are compared by their last nine digits.
"""

from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class Depot:
    id: int
    name: str
    institution: str | None
    paper: bool
    archived: bool
    depot_number: str | None


@dataclass(frozen=True)
class Target:
    """An existing depot (`account_id`), or a new one named `name`."""

    account_id: int | None
    name: str
    # The number the upload's documents must carry, if any carry one. The
    # depot stores it at commit unless it has one or is a paper depot.
    depot_number: str | None
    # What a new depot is called unless the user names it: the bank's name,
    # told apart from the user's other depots.
    new_name: str


def number_key(number: str) -> str:
    return number[-9:]


def number_ending(number: str) -> str:
    """The digits a depot number is shown by."""
    return f"…{number[-4:]}"


def choose(
    depots: list[Depot],
    numbers: list[str],
    bank: str | None,
    *,
    account_id: int | None,
    suggested_account_id: int | None,
    new_depot_name: str | None = None,
) -> Target:
    """The depot an upload goes to.

    `numbers` holds the number of each document that names one; `bank` is
    the broker whose statements carry them, to name a new depot. A depot the
    user chose (`account_id`, or a new one named `new_depot_name`) wins;
    otherwise the depot with the most common number, then the user's only
    real depot without a number, then a new depot. Without numbers the
    suggested depot (such as the one Activity is filtered to) is the default.
    """
    by_id = {depot.id: depot for depot in depots}
    numbered = {
        number_key(depot.depot_number): depot for depot in depots if depot.depot_number
    }
    # The full number when a statement shows it, else the file name's nine digits.
    full: dict[str, str] = {}
    for number in numbers:
        if len(number) > len(full.get(number_key(number), "")):
            full[number_key(number)] = number
    # The most common number no other depot holds.
    votes = Counter(number_key(number) for number in numbers)

    def free_number(depot_id: int | None) -> str | None:
        for key, _ in votes.most_common():
            owner = numbered.get(key)
            if owner is None or owner.id == depot_id:
                return full[key]
        return None

    top = full[votes.most_common(1)[0][0]] if votes else None
    new_name = _new_name(depots, bank, top)
    if new_depot_name is not None:
        return Target(None, new_depot_name, free_number(None), new_name)
    if account_id is not None:
        depot = by_id[account_id]
        return Target(
            depot.id, depot.name, depot.depot_number or free_number(depot.id), new_name
        )
    if votes:
        key = votes.most_common(1)[0][0]
        if (owner := numbered.get(key)) is not None:
            return Target(owner.id, owner.name, owner.depot_number, new_name)
        open_ = [
            depot
            for depot in depots
            if not (depot.paper or depot.archived or depot.depot_number)
        ]
        same_bank = [
            depot
            for depot in open_
            if bank
            and bank.casefold()
            in {depot.name.casefold(), (depot.institution or "").casefold()}
        ]
        if len(same_bank) == 1 or len(open_) == 1:
            depot = (same_bank or open_)[0]
            return Target(depot.id, depot.name, full[key], new_name)
        return Target(None, new_name, full[key], new_name)
    if suggested_account_id in by_id:
        depot = by_id[suggested_account_id]
        return Target(depot.id, depot.name, depot.depot_number, new_name)
    active = [depot for depot in depots if not depot.archived]
    if active:
        depot = min(active, key=lambda depot: (depot.paper, depot.id))
        return Target(depot.id, depot.name, depot.depot_number, new_name)
    return Target(None, new_name, None, new_name)


def _new_name(depots: list[Depot], bank: str | None, number: str | None) -> str:
    base = bank or "Depot"
    taken = {depot.name.casefold() for depot in depots}
    candidates = ([base, f"{base} {number[-4:]}"] if number else [base]) + [
        f"{base} {count}" for count in range(2, len(depots) + 3)
    ]
    return next(name for name in candidates if name.casefold() not in taken)
