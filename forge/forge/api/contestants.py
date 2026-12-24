"""Contestants: a contestant registering one, inviting people in, leaving and
renaming it; and organisers listing, deciding, extending and mending them.
"""

from forge.domain.definitions import Locks
from forge.domain.registration import Status, WayKind
from forge.services.contestants import (
    Contestant,
    Entered,
    EntryMay,
    Mine,
    approve,
    delete,
    extend,
    invite,
    leave,
    list_contestants,
    mine,
    move_member,
    organise_rename,
    register,
    reject,
    remove,
    remove_member,
    rename,
    reopen,
    withdraw_invite,
)
