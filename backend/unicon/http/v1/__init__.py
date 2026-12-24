"""Version 1 of the API. Its fields take the services' names, so a renamed
field renames the answer's field too: the frontend generates its client from
`openapi.json` and moves with it in the same change.
"""

from fastapi import APIRouter

from unicon.domain.roles import ScopeKind
from unicon.http.v1 import (
    announcements,
    auth,
    blocks,
    contest_home,
    contestants,
    contests,
    files,
    formulas,
    freeze,
    gradings,
    invites,
    landing,
    leaderboards,
    live,
    machines,
    marks,
    me,
    orgs,
    questions,
    roles,
    server_time,
    submissions,
    tasks,
    uploads,
    workflows,
)

router = APIRouter(prefix="/api/v1")
router.include_router(server_time.router)
router.include_router(auth.router)
router.include_router(me.router)
router.include_router(roles.abilities)
router.include_router(invites.mine)
router.include_router(orgs.router)
router.include_router(machines.router)
router.include_router(contests.router)
router.include_router(tasks.router)
router.include_router(contestants.router)
router.include_router(contest_home.router)
router.include_router(landing.router)
router.include_router(uploads.router)
router.include_router(submissions.router)
router.include_router(gradings.router)
router.include_router(gradings.feed)
router.include_router(leaderboards.router)
router.include_router(freeze.router)
router.include_router(marks.router)
router.include_router(blocks.router)
router.include_router(workflows.router)
router.include_router(formulas.router)
router.include_router(announcements.reading)
router.include_router(questions.router)
router.include_router(live.router)
for kind in ScopeKind:
    router.include_router(roles.router_at(kind))
    router.include_router(invites.router_at(kind))
for kind in (ScopeKind.CONTEST, ScopeKind.TASK):
    router.include_router(files.router_at(kind))
    router.include_router(announcements.router_at(kind))
