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
    # Where its bookings were imported from, such as "ing_pdf".
    import_sources: frozenset[str] = frozenset()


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
    # Chosen by the user, or by the documents' number with nothing to weigh: the
    # depot holding it, or a new one where no depot could take it. A guess
    # (a depot adopting the number, or one without numbers) is not.
    certain: bool = False


# The banks whose statements the import reads: their import source, and the
# names a depot's institution may give them.
_BANKS = {
    "Consorsbank": ("consorsbank_pdf", {"consorsbank", "consors"}),
    "ING": ("ing_pdf", {"ing", "ing-diba", "ing diba"}),
}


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
    real depot without a number that holds no imports from another source
    and names no other bank, then a new depot. Without numbers the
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
        return Target(None, new_depot_name, free_number(None), new_name, True)
    if account_id is not None:
        depot = by_id[account_id]
        return Target(
            depot.id,
            depot.name,
            depot.depot_number or free_number(depot.id),
            new_name,
            True,
        )
    if votes:
        key = votes.most_common(1)[0][0]
        if (owner := numbered.get(key)) is not None:
            return Target(owner.id, owner.name, owner.depot_number, new_name, True)
        open_ = [
            depot
            for depot in depots
            if not (depot.paper or depot.archived or depot.depot_number)
            and not _of_another_bank(depot, bank)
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
        return Target(None, new_name, full[key], new_name, not open_)
    # Statements don't belong in a paper depot or one of another bank; only
    # Consorsbank's depots have numbers.
    fits = [
        depot
        for depot in depots
        if bank is None
        or not (
            depot.paper
            or _of_another_bank(depot, bank)
            or (depot.depot_number and bank != "Consorsbank")
        )
    ]
    if suggested_account_id in {depot.id for depot in fits}:
        depot = by_id[suggested_account_id]
        return Target(depot.id, depot.name, depot.depot_number, new_name)
    active = [depot for depot in fits if not depot.archived]
    if active:
        depot = min(active, key=lambda depot: (depot.paper, depot.id))
        return Target(depot.id, depot.name, depot.depot_number, new_name)
    return Target(None, new_name, None, new_name)


def _of_another_bank(depot: Depot, bank: str | None) -> bool:
    """Whether a depot holds another source's imports, its institution is
    another than the bank, or its name names another bank; a depot marked
    as the bank's, by institution or imports, is the bank's whatever else
    it holds."""
    source, names = _BANKS.get(bank or "", (None, set()))
    institution = (depot.institution or "").strip().casefold()
    if source in depot.import_sources or (institution and institution in names):
        return False
    other_names = {
        alias
        for other, (_, aliases) in _BANKS.items()
        if other != bank
        for alias in aliases
    }
    return (
        bool(depot.import_sources - {source})
        or bool(institution and institution not in names)
        or depot.name.strip().casefold() in other_names
    )


def _new_name(depots: list[Depot], bank: str | None, number: str | None) -> str:
    base = bank or "Depot"
    taken = {depot.name.casefold() for depot in depots}
    candidates = ([base, f"{base} {number[-4:]}"] if number else [base]) + [
        f"{base} {count}" for count in range(2, len(depots) + 3)
    ]
    return next(name for name in candidates if name.casefold() not in taken)
