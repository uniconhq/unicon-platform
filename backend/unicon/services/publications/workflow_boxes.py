"""A workflow read at Forgejo with the workflows its steps use, expanded into
one flat list of steps and checked as making the version did.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

from unicon.domain.ci_files.main_file import (
    MAIN_FILE,
    MainFacts,
    PrimitiveUse,
    Use,
    WorkflowUse,
    called,
    read_request,
    workflow_repo,
)
from unicon.domain.environment import Environment, not_offered
from unicon.domain.errors import Forbidden, InvalidName, NotFound, Rejected
from unicon.domain.identity import Identity
from unicon.domain.ids import VersionId, WorkflowId
from unicon.domain.primitives import PrimitiveDeclaration, exec_declaration
from unicon.domain.program_manifest import MAX_MANIFEST
from unicon.domain.run_plan.records import EXEC_USE
from unicon.domain.run_workflow import (
    ResolvedOutput,
    RunWorkflowCheck,
    WorkflowFiles,
    check_run_workflow,
    manifest_paths,
)
from unicon.domain.types import Type, declared
from unicon.domain.uploads import may_be_pointer, upload_info
from unicon.domain.workflow_boxes import FlatWorkflow, flatten, over_cap, placed
from unicon.domain.workflow_definition import (
    EXEC,
    VALUES_FILE,
    RunStep,
    RunWorkflow,
    WorkflowRef,
    parse_workflow_ref,
    run_workflow_of,
    steps_of,
)
from unicon.domain.workflows import MAX_DEPTH
from unicon.domain.yaml_models import InvalidDefinition, Path, Problem, load_mapping
from unicon.runtime.context import Context
from unicon.services import names

CANNOT_OPEN = "Unicon cannot open {use}: there is no such primitive or workflow at that version."
KEPT = timedelta(hours=1)
"""A commit never changes, so the time only bounds what is held."""


@dataclass(frozen=True, slots=True)
class PinnedUse:
    """One inner workflow version, in pin order from 1; `key` is Forgejo's own
    key for it."""

    use: str
    workflow: WorkflowId
    at: VersionId
    key: str
    environment: Environment | None = None


@dataclass(frozen=True, slots=True)
class Expanded:
    """`flat` is none when the workflow would hold itself, nests workflows
    too deep, uses more than 32 versions, or the flat list itself is refused.
    `inner_files` is each pin's files, from pin 1.
    """

    flat: FlatWorkflow | None
    primitives: dict[str, PrimitiveDeclaration]
    inner_files: dict[int, WorkflowFiles]
    problems: list[Problem]
    pins: tuple[PinnedUse, ...] = ()


@dataclass(frozen=True, slots=True)
class OpenedWorkflow:
    """A workflow at the commit its version stands at. `checked` is none when
    it does not expand."""

    ref: WorkflowRef
    id: WorkflowId
    at: VersionId
    key: str
    request: dict[str, Any]
    definition: RunWorkflow
    expanded: Expanded
    files: WorkflowFiles
    checked: RunWorkflowCheck | None

    def outputs(self) -> Mapping[str, ResolvedOutput]:
        """None of them when it does not expand."""
        flat = self.expanded.flat
        if flat is None or self.checked is None:
            return {}
        return (placed(self.checked, flat) if flat.rewritten else self.checked).outputs


@dataclass(frozen=True, slots=True)
class _Use:
    """What one `use:` turned out to be: exec, a workflow by its `key`, or
    neither, by the `problem` saying so."""

    key: str | None = None
    problem: str | None = None


def checked(
    expanded: Expanded, flat: FlatWorkflow, files: WorkflowFiles | None
) -> RunWorkflowCheck:
    """The flat list's check, on its own paths; `placed` puts what it found at
    the workflow's own steps. The flat list holds the outer workflow's packages
    alone, so what each inner one asks for is looked at here."""
    found = check_run_workflow(
        flat.workflow,
        expanded.primitives,
        files,
        inner_files=expanded.inner_files,
        boxes=flat.boxes,
        flat=flat.rewritten,
    )
    first = {box.use: box.first for box in reversed(flat.boxes)}
    dropped = [
        Problem(path=("steps", first[pin.use]), message=f"{pin.use}: {said}")
        for pin in expanded.pins
        for _, said in not_offered(pin.environment)
    ]
    return replace(found, refused=[*found.refused, *dropped])


@dataclass
class WorkflowReader:
    """Reads workflows as `as_`, each version resolved once. What stands at a
    commit is kept for this process.
    """

    ctx: Context
    as_: Identity
    _at: dict[str, tuple[WorkflowId, VersionId]] = field(default_factory=dict)
    _keys: dict[WorkflowId, str] = field(default_factory=dict)

    async def resolve(self, ref: WorkflowRef) -> tuple[WorkflowId, VersionId]:
        """`NotFound` or `Forbidden` for a version `as_` cannot read."""
        use = str(ref)
        if use not in self._at:
            workflow = await names.workflow_id(self.ctx, ref)
            at = await self.ctx.adapters.workflows.workflow_version(self.as_, workflow, ref.version)
            self._at[use] = workflow, at
        return self._at[use]

    async def key(self, workflow: WorkflowId) -> str:
        if workflow not in self._keys:
            self._keys[workflow] = await self.ctx.adapters.workflows.workflow_key(workflow)
        return self._keys[workflow]

    async def open(self, ref: WorkflowRef) -> OpenedWorkflow:
        """`NotFound` or `Forbidden` when it cannot be read."""
        workflow, at = await self.resolve(ref)
        key = await self.key(workflow)
        request = await self.request_at(workflow, at)
        definition = run_workflow_of(request)
        expanded = await self.expand(definition, own=workflow)
        flat = expanded.flat
        if flat is None:
            files, found = WorkflowFiles(frozenset()), None
        else:
            files = await self.files_at(workflow, at, definition)
            found = checked(expanded, flat, files)
        return OpenedWorkflow(ref, workflow, at, key, request, definition, expanded, files, found)

    async def request_at(self, workflow: WorkflowId, at: VersionId) -> dict[str, Any]:
        """`ValueError` for files not of Unicon's shape."""

        async def read() -> dict[str, Any]:
            main = await self.ctx.adapters.workflows.read_workflow_at(
                self.as_, workflow, at, MAIN_FILE
            )
            return await self.request_of(main.content, await self._values_at(workflow, at))

        return await self.ctx.memo.remembered(f"workflow.request.{workflow}.{at}", KEPT, read)

    async def _values_at(self, workflow: WorkflowId, at: VersionId) -> bytes:
        async def read() -> bytes:
            found = await self.ctx.adapters.workflows.read_workflow_at(
                self.as_, workflow, at, VALUES_FILE
            )
            return found.content

        return await self.ctx.memo.remembered(f"workflow.values.{workflow}.{at}", KEPT, read)

    async def request_of(self, main: bytes, values: bytes) -> dict[str, Any]:
        """Each value typed into a nested workflow is read as the type that
        workflow declares; one that does not open is read as text."""
        types: dict[str, dict[str, Any]] = {}
        for use in called(main):
            if use in types:
                continue
            try:
                inner = await self._values_at(*await self.resolve(parse_workflow_ref(use)))
                inputs = load_mapping("the workflow", inner).get("inputs") or {}
            except InvalidName, NotFound, Forbidden, InvalidDefinition:
                continue
            types[use] = {
                name: found.get("type") if isinstance(found := declared(each), dict) else None
                for name, each in inputs.items()
            }
        return read_request(main, values, types)

    async def files_at(
        self, workflow: WorkflowId, at: VersionId, definition: RunWorkflow
    ) -> WorkflowFiles:
        """The workflow's files at `at`, as making a version checks them, an
        upload's size its own. One listed that does not read as a file is left
        out, so the check refuses it as missing at the manifest port; one over
        `MAX_MANIFEST` is never read.
        """

        async def read() -> WorkflowFiles:
            listed = await self.ctx.adapters.workflows.workflow_files(self.as_, workflow, at)
            tokens = dict(listed.tokens)
            sizes = dict(listed.sizes)
            manifests: dict[str, bytes] = {}
            oversized: set[str] = set()
            named = manifest_paths(definition)
            for path in sorted(listed.tokens):
                if path in named and sizes.get(path, 0) > MAX_MANIFEST:
                    oversized.add(path)
                    continue
                if path not in named and path in sizes and not may_be_pointer(sizes[path]):
                    continue
                try:
                    found = await self.ctx.adapters.workflows.read_workflow_at(
                        self.as_, workflow, at, path
                    )
                except NotFound:
                    del tokens[path]
                    sizes.pop(path, None)
                    continue
                content: bytes | None = found.content
                info = upload_info(found.content)
                sizes[path] = info.size if info is not None else len(found.content)
                if path in named:
                    if info is not None:
                        content = await self._manifest(workflow, at, path, info.size)
                    if content is None:
                        oversized.add(path)
                    else:
                        manifests[path] = content
            return WorkflowFiles(frozenset(tokens), manifests, frozenset(oversized), sizes, tokens)

        return await self.ctx.memo.remembered(f"workflow.files.{workflow}.{at}", KEPT, read)

    async def _manifest(
        self, workflow: WorkflowId, at: VersionId, path: str, size: int
    ) -> bytes | None:
        """An uploaded manifest's own bytes; none for one too large."""
        if size > MAX_MANIFEST:
            return None
        try:
            return await self.ctx.adapters.workflows.read_workflow_media(
                self.as_, workflow, at, path, max_size=MAX_MANIFEST
            )
        except Rejected:
            return None

    async def expand(self, workflow: RunWorkflow, *, own: WorkflowId | None) -> Expanded:
        """`own`, when a version is being made or a text is checked as a named
        workflow, is the first workflow on the path, so a box that uses it at
        any version is refused.
        """
        on_path = (await self.key(own),) if own is not None else ()
        return await _Expansion(self).run(workflow, on_path)

    async def main_facts(self, workflow: WorkflowId, request: Mapping[str, Any]) -> MainFacts:
        """Each `use:` resolved as far as it resolves; one that does not is left out."""
        uses: dict[str, Use] = {}
        for _, use, _ in steps_of(request):
            if use in uses:
                continue
            try:
                ref = parse_workflow_ref(use)
                if ref == EXEC:
                    uses[use] = primitive_use(exec_declaration())
                else:
                    called, at = await self.resolve(ref)
                    uses[use] = WorkflowUse(workflow_repo(called), str(at))
            except InvalidName, NotFound, Forbidden:
                continue
        return MainFacts(workflow_repo(workflow), uses)


@dataclass
class _Expansion:
    """One workflow being expanded: what each distinct `use:` it reached turned
    out to be, and the problems found on the way. `blocked` when it cannot be
    made into one flat list.
    """

    reader: WorkflowReader
    uses: dict[str, _Use] = field(default_factory=dict)
    inners: dict[str, RunWorkflow] = field(default_factory=dict)
    inner_files: dict[int, WorkflowFiles] = field(default_factory=dict)
    held: list[PinnedUse] = field(default_factory=list)
    heights: dict[str, int] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)
    blocked: bool = False

    async def run(self, workflow: RunWorkflow, on_path: tuple[str, ...]) -> Expanded:
        for index, step in enumerate(workflow.steps):
            await self._descend(step, ("steps", index, "use"), "", on_path, 0)
        if problem := over_cap(len(self.uses)):
            self.problems.append(problem)
            self.blocked = True
        primitives = {EXEC_USE: exec_declaration()} if EXEC_USE in self.uses else {}
        pins = {pin.use: number for number, pin in enumerate(self.held, start=1)}
        flat = None if self.blocked else flatten(workflow, self.inners, pins)
        if isinstance(flat, list):
            self.problems += flat
            flat = None
        return Expanded(flat, primitives, self.inner_files, self.problems, tuple(self.held))

    async def _descend(
        self, step: RunStep, at: Path, prefix: str, on_path: tuple[str, ...], depth: int
    ) -> int:
        """How many calls deep the step goes, `at` the outer workflow's step it
        is inside."""
        use = str(step.use)
        named = f"{prefix}/{step.id}" if prefix else step.id
        if use not in self.uses:
            self.uses[use] = await self._open(step.use)
        opened = self.uses[use]
        if opened.problem is not None:
            message = f"`{named}`: {opened.problem}" if prefix else opened.problem
            self.problems.append(Problem(path=at, message=message))
            return 0
        if opened.key is None:
            return 0
        if opened.key in on_path:
            self._block(
                at,
                named,
                f"`{named}` uses {step.use}, and {step.use.owner}/{step.use.name} "
                "is already on that path, so the workflow would hold itself.",
            )
            return 0
        deep = depth + 1 + self.heights.get(use, 0)
        if deep > MAX_DEPTH:
            self._block(
                at,
                named,
                f"`{named}` uses {step.use}, which nests workflows {deep} deep, "
                f"and a workflow may nest them at most {MAX_DEPTH} deep.",
            )
            return 0
        if use not in self.heights:
            path = (*on_path, opened.key)
            below = [
                await self._descend(each, at, named, path, depth + 1)
                for each in self.inners[use].steps
            ]
            self.heights[use] = max(below, default=0)
        return 1 + self.heights[use]

    def _block(self, at: Path, step: str, message: str) -> None:
        self.problems.append(Problem(path=at, message=message, step=step))
        self.blocked = True

    async def _open(self, ref: WorkflowRef) -> _Use:
        if ref == EXEC:
            return _Use()
        use = str(ref)
        try:
            workflow, at = await self.reader.resolve(ref)
            request = await self.reader.request_at(workflow, at)
            key = await self.reader.key(workflow)
        except NotFound, Forbidden, ValueError:
            return _Use(problem=CANNOT_OPEN.format(use=use))
        definition = run_workflow_of(request)
        self.inners[use] = definition
        self.held.append(PinnedUse(use, workflow, at, key, definition.environment))
        self.inner_files[len(self.held)] = await self.reader.files_at(workflow, at, definition)
        return _Use(key=key)


def primitive_use(declaration: PrimitiveDeclaration) -> PrimitiveUse:
    """Its forms' ports are one set: a port has the same type in every form
    that has it."""
    ports: dict[str, Any] = {}
    for form in declaration.forms.values():
        for name, port in form.inputs.items():
            ports[name] = (
                {inner: each.type.value for inner, each in (port.inputs or {}).items()}
                if port.type is Type.PROGRAMS
                else port.type.value
            )
    return PrimitiveUse(declaration.command, declaration.cache, ports)
