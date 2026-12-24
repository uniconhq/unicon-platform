"""Every error a route or a command may answer with. Each carries a stable `code`
a client can switch on and a `detail` written for a person; `extra` holds any
structured members of the refusal.
"""

from typing import Any


class UniconError(Exception):
    code = "error"

    def __init__(self, detail: str, **extra: Any) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extra: dict[str, Any] = extra


def refuse(refused: UniconError | None) -> None:
    if refused is not None:
        raise refused


def reason_of(refused: UniconError | None) -> str | None:
    return refused.detail if refused is not None else None


class PortError(UniconError):
    """A failure of the host behind the port."""


class NotFound(PortError):
    code = "not_found"


class Forbidden(PortError):
    code = "forbidden"


class Conflict(PortError):
    """The thing already exists, or a write started from a version that has
    since moved.
    """

    code = "conflict"


class Rejected(PortError):
    """The host refused with a reason of its own, passed through in `detail`."""

    code = "rejected"


class Misconfigured(Rejected):
    """The host refused the platform itself rather than the user: a wrong
    client registration or redirect.
    """

    code = "forgejo_misconfigured"


class Unavailable(PortError):
    code = "forgejo_unavailable"


class NotReady(UniconError):
    """The database did not answer in time. The cause goes to the log and not
    into the error, so nothing that asks learns what failed underneath.
    """

    code = "not_ready"


class ServiceError(UniconError):
    """A refusal by the platform's own rules."""


class InvalidName(ServiceError):
    code = "invalid_name"


class Unauthenticated(ServiceError):
    """No session was presented, or the one presented names no row."""

    code = "unauthenticated"


class SessionExpired(ServiceError):
    """The session has passed one of its two lifetimes, was revoked, or can no
    longer act at the host.
    """

    code = "session_expired"


class FreshSignInRequired(ServiceError):
    """The action needs a session created within the fresh sign-in window."""

    code = "fresh_sign_in_required"


class SignInInvalid(ServiceError):
    """The sign-in attempt did not start here, has expired, or its state or
    nonce does not match.
    """

    code = "sign_in_invalid"


class SignInDenied(ServiceError):
    code = "sign_in_denied"


class SoleAdmin(ServiceError):
    """The user is the only admin of the scopes in `scopes`, so the account
    cannot be removed until someone else holds each of them.
    """

    code = "sole_admin"


class ContestantConflict(ServiceError):
    """Nobody is an organiser and a contestant of one contest."""

    code = "contestant_conflict"


class WorkflowOwner(ServiceError):
    """The user owns the workflows in `workflows`, which other people's tasks
    may be using, since every workflow is public.
    """

    code = "workflow_owner"


class InvalidPath(ServiceError):
    """A file path that is not a plain relative path inside a contest or a
    task, with a character a URL or git reads as something else, or with a
    name longer than Linux takes.
    """

    code = "invalid_path"


class ReservedPath(ServiceError):
    code = "reserved_path"


class AdminOnly(ServiceError):
    """A manager's save changes settings that belong to the scope's admin."""

    code = "admin_only"


class ConfirmationRequired(ServiceError):
    """An action that asks first was sent without its confirmation, and
    nothing changed; the detail is the words to show. For a save, `asked` is
    a digest of the question; the same save sent again with the confirmation
    and `asked` publishes it while the question is still the same.
    """

    code = "confirmation_required"

    def __init__(self, detail: str, *, hiding: tuple[str, ...] = (), **extra: Any) -> None:
        self.hiding = hiding
        super().__init__(detail, **({"hiding": hiding} if hiding else {}), **extra)


class RegistrationRefused(ServiceError):
    """A registration the contest's rules turn away."""


class RegistrationClosed(RegistrationRefused):
    code = "registration_closed"


class IsOrganiser(RegistrationRefused):
    """Nobody is an organiser and a contestant of one contest."""

    code = "is_organiser"


class AlreadyRegistered(RegistrationRefused):
    code = "already_registered"


class InviteRequired(RegistrationRefused):
    code = "invite_required"


class WrongInviteCode(RegistrationRefused):
    code = "wrong_invite_code"


class DomainNotAllowed(RegistrationRefused):
    """No confirmed email address of the user's, or none at all, is one the
    contest's sign-ups take.
    """

    code = "domain_not_allowed"


class ContestFull(RegistrationRefused):
    """As many contestants as the contest holds are pending or approved."""

    code = "contest_full"


class InvalidMessage(ServiceError):
    code = "invalid_message"


class WrongStatus(ServiceError):
    code = "wrong_status"


class InvalidReason(ServiceError):
    code = "invalid_reason"


class InvalidExtension(ServiceError):
    code = "invalid_extension"


class InvalidMark(ServiceError):
    """A mark entered for a value that takes none in the task's live
    publication, or that is not a number within the bounds its `entered`
    block gives.
    """

    code = "invalid_mark"


class MarkChanged(ServiceError):
    """Someone else entered or cleared this mark since the caller read it.
    `mark` is what it is now, none when cleared."""

    code = "mark_changed"


class AnnouncementChanged(ServiceError):
    """Someone else changed the announcement since the caller read it. `now`
    is the title and text it has now."""

    code = "announcement_changed"


class OrgChanged(ServiceError):
    """Someone else changed the org's display name or description since the
    caller read them. `now` is what they are now."""

    code = "org_changed"


class SubmitRefused(ServiceError):
    """An upload or a submit the task's rules turn away before anything is
    written.
    """


class TaskClosed(SubmitRefused):
    """The task's close plus the contestant's extension on it, `closed_at`, has
    passed. Without `closed_at`, the one submission taken after it was made."""

    code = "task_closed"


class TaskWithdrawn(SubmitRefused):
    code = "task_withdrawn"


class TakeOutChanged(ServiceError):
    """Taking a task out of its contest would now do the other thing than the
    one confirmed: someone submitted to it since, so it can no longer be
    removed, only withdrawn, or the other way. `submissions` is how many it
    has now, and `take_out` what taking it out would now do.
    """

    code = "take_out_changed"


class TakeOutRefused(ServiceError):
    """A task cannot be taken out of its contest by the platform as things
    stand, for the reason in `detail`: a leaderboard reads it, the contest's
    settings do not list it, or it holds a submission the platform has no
    record of.
    """

    code = "take_out_refused"


class Archived(SubmitRefused):
    code = "archived"


class NotApproved(SubmitRefused):
    code = "not_approved"


class SubmissionLimit(SubmitRefused):
    code = "submission_limit"


class SubmissionUnanswered(Unavailable):
    """Whether the submission was made is not known. The same submit sent
    again finds it, or makes it."""

    code = "submission_unanswered"


class RateLimited(SubmitRefused):
    """`rate` is the rate, such as `1 per 30s`, and `retry_at` the first
    instant another submission is taken, in ISO 8601.
    """

    code = "rate_limited"


class TooLarge(SubmitRefused):
    """`input` is the input whose limit it is, or none for the task's limit on
    a whole submission.
    """

    code = "too_large"


class UploadNotYours(SubmitRefused):
    """An upload named is not one this person made for this task. One that
    does not exist is answered the same way, so the answer says nothing
    about anyone else's.
    """

    code = "upload_not_yours"


class UploadNotReady(SubmitRefused):
    """An upload named is not a complete, checked file that no submission has
    used yet.
    """

    code = "upload_not_ready"


class UploadLimit(SubmitRefused):
    """An upload stops counting once a submit uses it, and goes two days
    after it was asked for.
    """

    code = "upload_limit"


class InvalidInputs(SubmitRefused):
    """`errors` lists each problem as `{"input", "message"}`."""

    code = "invalid_inputs"


class PublicFileTooLarge(ServiceError):
    code = "public_file_too_large"


class InvalidIdempotencyKey(ServiceError):
    code = "invalid_idempotency_key"


class InvalidInvite(ServiceError):
    code = "invalid_invite"


class AlreadyInvited(ServiceError):
    """The same person already holds a pending invite for the same grant at the
    same scope, which can be sent again instead.
    """

    code = "already_invited"


class InviteLimit(ServiceError):
    """An invite made or mailed again too often: an org past its invites for
    the day, or an invite mailed again within minutes.
    """

    code = "invite_limit"


class InviteExpired(ServiceError):
    code = "invite_expired"


class ContestantsAlone(ServiceError):
    """The contest's contestants are one person each (`contestants.most` is 1),
    so a contestant has no name and nobody invites anyone into one.
    """

    code = "contestants_alone"


class InvalidContestantName(ServiceError):
    code = "invalid_contestant_name"


class ContestantNameRequired(ServiceError):
    code = "contestant_name_required"


class ContestantNameTaken(ServiceError):
    """Another contestant of the contest has that name, ignoring case."""

    code = "contestant_name_taken"


class ContestantFull(ServiceError):
    """The contestant's members and the people invited into it already reach
    what the contest's settings allow.
    """

    code = "contestant_full"


class InContestant(ServiceError):
    """The person is in a contestant of the contest already and cannot leave it
    for another: its roster has locked, it has submitted, or it was turned
    away; or they are a member of the contestant named already.
    """

    code = "in_contestant"


class RosterLocked(ServiceError):
    """From then on only organisers change who is in it."""

    code = "roster_locked"


class ContestantIncomplete(ServiceError):
    """The contestant has fewer members than the contest's `contestants.fewest`,
    so it is neither approved nor takes submissions.
    """

    code = "contestant_incomplete"


class NoInviteWay(ServiceError):
    """An organiser's invite to a contest whose `registration.ways` has no
    `invite` way, which nobody could come in by.
    """

    code = "no_invite_way"


class ContestantHasSubmissions(ServiceError):
    """A contestant that has submitted is kept with its results, so it is not
    deleted, and the last member of one does not move out of it.
    """

    code = "contestant_has_submissions"


class ContestantChanged(ServiceError):
    code = "contestant_changed"


class MarksOff(ServiceError):
    """No leaderboard reads which of the task's submissions a contestant marks, so it
    takes no marks."""

    code = "marks_off"


class MarksFrozen(ServiceError):
    code = "marks_frozen"


class MarkLimit(ServiceError):
    code = "mark_limit"


REFUSED = "This was refused. Try again, or tell whoever runs Unicon."
ADAPTER_SAID = {
    "not_found": "This could not be found. It may have been removed: reload the page to see "
    "what is there now.",
    "forbidden": REFUSED,
    "conflict": "This changed while it was being saved. Reload the page and try again.",
    "rejected": REFUSED,
}


def said(error: UniconError) -> str:
    """What a person is told of `error`: its detail, or its code's fixed
    sentence for a port error an adapter raised, whose detail is for the log.
    """
    sentence = ADAPTER_SAID.get(error.code)
    return error.detail if sentence is None or not _from_adapter(error) else sentence


def _from_adapter(error: BaseException) -> bool:
    trace = error.__traceback__
    if trace is None:
        return False
    while trace.tb_next is not None:
        trace = trace.tb_next
    return str(trace.tb_frame.f_globals.get("__name__", "")).startswith("unicon.adapters.")
