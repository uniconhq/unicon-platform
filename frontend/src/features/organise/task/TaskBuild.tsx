import { useEffect, useMemo, useState } from 'react';
import { TaskResumeUploads } from '../files/TaskUpload';
import { useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import { toApiError } from '@/api/problem';
import type { WorkflowForm } from '@/api/types';
import { formatSize } from '@/lib/size';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { FilesMerge, type MovedFile } from '../files/FilesMerge';
import { staleAfterWrite, taskRequestQuery, type TaskPlace } from '../files/place';
import { useOwnRead } from '../forms/settings-hooks';
import { definitionErrorsOf } from '../files/refusals';
import { SaveOutcome } from '../files/SaveOutcome';
import {
  checksWithoutPart,
  groupsWithoutPart,
  heldTheOtherWay,
  readTask,
  withColumn,
  withoutColumn,
  withoutPart,
  writeTask,
  type Give,
  type InputValues,
  type PartValues,
  type TaskValues,
} from '../forms/task-values';
import { toolchainProblems } from '../forms/toolchain-values';
import { copyOf, numberProblem, type Values } from '../forms/values';
import {
  inputTitle,
  formOf,
  refParts,
  useWorkflowForm,
  useWorkflowVersion,
  type Declared,
} from './build-data';
import type { TaskSave } from './build-save';
import { changeLines } from './changes';
import {
  stageInputFiles,
  stageRunFile,
  stageStoredUpload,
  type StagedInput,
} from './input-files';
import { InputsCard, type InputFiles } from './InputsCard';
import { taskPlace, taskPlaceOf } from './places';
import { SaveBar } from './SaveBar';
import { RunsCard } from './RunsCard';
import { inParts } from './scoring-model';
import { ChecksCard, type CheckFiles } from './ChecksCard';
import { ScoringCard, type WorkflowRead } from './ScoringCard';
import { SubmissionsCard } from './SubmissionsCard';
import { MachinesCard } from './MachinesCard';
import { ToolchainsCard } from './ToolchainsCard';
import { WorkflowCard } from './WorkflowCard';
import { Stack } from '@/ui/layout';

/** The workflow's inputs as the cards type them, for the workflow chosen. */
function inputsFor(
  request: Values,
  declared: Declared,
  keepUndeclared: boolean,
): InputValues[] {
  const inputs = readTask(request, declared.inputs).inputs;
  return keepUndeclared
    ? inputs
    : inputs.filter((input) => declared.inputs.some((found) => found.id === input.id));
}

/** A file this save writes or takes out, in the words the conflict names it by. */
function movedLabel(path: string, titles: ReadonlyMap<string, string>): string {
  const place = taskPlace([path], '', titles);
  const parts = path.split('/');
  const entry =
    place.card !== 'inputs' && parts.length > 3 ? `: ${parts.slice(3).join('/')}` : '';
  return `${place.label}${entry}`;
}

/**
 * The cards that build the task, from its request and its workflow, with
 * the one save bar they share. Built afresh from the request each time it
 * is saved, so a save never runs on what was read before.
 */
function BuildForm({
  place,
  stored,
  token,
  form,
  saving,
  admin,
  manager,
  onDirty,
}: {
  place: TaskPlace;
  /** The request as read, at `token`. */
  stored: Values;
  token: string;
  form: WorkflowForm | null;
  saving: TaskSave;
  admin: boolean;
  manager: boolean;
  onDirty: (dirty: boolean) => void;
}) {
  const saved = form?.workflow ?? null;
  const savedReadable = form !== null && form.problem === null && saved !== null;
  const [read] = useState(() => readTask(stored, savedReadable ? form.inputs : null));
  const [values, setValues] = useState<TaskValues>(read);
  const queryClient = useQueryClient();
  const [inputFiles, setInputFiles] = useState<StagedInput[]>([]);
  // While a save asks before it publishes, its answer sends the cards as they
  // were asked about, so they stay so until it is answered or discarded.
  const asking =
    saving.outcome?.kind === 'refused' &&
    saving.outcome.error.code === 'confirmation_required';
  const disabled = !manager || saving.state.stage !== 'idle' || asking;

  const picked = values.workflow.trim();
  const version = queryView(
    useWorkflowVersion(refParts(picked) === null ? null : picked),
  );
  const workflowRequest = version.state === 'ready' ? version.data.request : undefined;
  const versionInputs = version.state === 'ready' ? version.data.inputs : undefined;
  // The saved workflow is as the backend reads it, which says when it cannot
  // be used; another one chosen is read from its version.
  const fromVersion = useMemo(
    () => (versionInputs === undefined ? null : { inputs: versionInputs }),
    [versionInputs],
  );
  const declared = useMemo((): Declared | null => {
    if (picked !== saved) return fromVersion;
    return savedReadable ? { inputs: form.inputs } : null;
  }, [fromVersion, picked, saved, savedReadable, form]);
  const titles = useMemo(
    () =>
      new Map(
        (declared?.inputs ?? []).map((input) => [input.id, inputTitle(input)] as const),
      ),
    [declared],
  );

  // Another workflow chosen, its inputs come in its own types, and those it
  // does not have go; back to the saved one, the request's own come back.
  const [typedFor, setTypedFor] = useState(picked);
  // A file chosen for a setting stays while the new one still takes that
  // input as the same kind, a file or a folder, the setting naming it; else
  // it goes with the input.
  // Back to a saved workflow that cannot be read, the request comes back as read.
  if (declared === null && picked === saved && typedFor !== picked) {
    setTypedFor(picked);
    if (inputFiles.length > 0) setInputFiles([]);
    setValues((before) => ({
      ...before,
      inputs: read.inputs,
      runs: read.runs,
    }));
  }
  if (declared !== null && typedFor !== picked) {
    setTypedFor(picked);
    const kept = inputFiles.filter((change) => {
      const input = declared.inputs.find((found) => found.id === change.id);
      const kind = change.value.endsWith('/') ? 'folder' : 'file';
      return input !== undefined && input.type === kind;
    });
    if (kept.length !== inputFiles.length) setInputFiles(kept);
    setValues((before) => {
      const inputs = inputsFor(stored, declared, picked === saved).map((input) => {
        const change = kept.find((each) => each.id === input.id);
        const was = before.inputs.find((each) => each.id === input.id);
        // Unsaved parts stay with an input still the entrant's, as its column does.
        const parted =
          picked !== saved && was !== undefined && input.give === 'entrant'
            ? { ...input, parts: was.parts }
            : input;
        return change === undefined ? parted : { ...parted, value: change.value };
      });
      const parted = new Set(inParts(inputs).map((input) => input.id));
      const unparted = inParts(before.inputs).filter((input) => !parted.has(input.id));
      // The runs' columns too: those the workflow chosen has no input for, or
      // no longer in parts, go, with their group picks and check lists, and
      // back to the saved one, the request's own come back.
      const gone =
        picked === saved
          ? []
          : before.runs.inputs.filter(
              (id) =>
                !declared.inputs.some((found) => found.id === id) ||
                unparted.some((input) => input.id === id),
            );
      return {
        ...before,
        inputs,
        runs: picked === saved ? read.runs : gone.reduce(withoutColumn, before.runs),
        scoreGroups: gone.reduce(
          (groups, id) => groupsWithoutPart(groups, id),
          before.scoreGroups,
        ),
        checks: gone.reduce(
          (checks, id) => checksWithoutPart(checks, id),
          before.checks,
        ),
      };
    });
  }

  const set = (change: Partial<TaskValues>) =>
    setValues((before) => ({ ...before, ...change }));
  const setInput = (id: string, change: Partial<InputValues>) =>
    setValues((before) => ({
      ...before,
      inputs: before.inputs.map((input) =>
        input.id === id ? { ...input, ...change } : input,
      ),
    }));
  const giveInput = (id: string, give: Give) =>
    setValues((before) => {
      const inputs = before.inputs.map((input) =>
        input.id === id
          ? {
              ...input,
              give,
              kind: give === 'entrant' ? ('details' as const) : ('value' as const),
              parts: [],
            }
          : input,
      );
      const cleared = withoutColumn(before.runs, id);
      return {
        ...before,
        inputs,
        runs: give === 'per-run' ? withColumn(cleared, id) : cleared,
        scoreGroups: groupsWithoutPart(before.scoreGroups, id),
        checks: checksWithoutPart(before.checks, id),
      };
    });
  /**
   * An entrant's parts, `removed` the number of one taken out. Given in parts,
   * the input is a column of the runs, every row first naming part 1.
   */
  const setParts = (id: string, parts: PartValues[], removed?: number) =>
    setValues((before) => ({
      ...before,
      inputs: before.inputs.map((input) =>
        input.id === id ? { ...input, parts } : input,
      ),
      runs:
        parts.length === 0
          ? withoutColumn(before.runs, id)
          : !before.runs.inputs.includes(id)
            ? withColumn(before.runs, id, '1')
            : removed === undefined
              ? before.runs
              : withoutPart(before.runs, id, removed),
      // Groups and checks name parts by number too, so they move with them.
      scoreGroups:
        parts.length === 0
          ? groupsWithoutPart(before.scoreGroups, id)
          : removed === undefined
            ? before.scoreGroups
            : groupsWithoutPart(before.scoreGroups, id, removed),
      checks:
        parts.length === 0
          ? checksWithoutPart(before.checks, id)
          : removed === undefined
            ? before.checks
            : checksWithoutPart(before.checks, id, removed),
    }));
  const [reading, setReading] = useState<unknown>(null);
  // A chosen file is read before it is part of the save. Until that read
  // finishes, Save stays disabled, so a click in that gap cannot publish
  // the task without the file.
  const [pendingFiles, setPendingFiles] = useState(0);
  const stageFile = (work: Promise<unknown>) => {
    setPendingFiles((count) => count + 1);
    void work.finally(() => setPendingFiles((count) => count - 1));
  };
  /** A file's change, once read, waits for the save, and `apply` names it. */
  const stage = (
    work: Promise<StagedInput>,
    was: string,
    apply: (change: StagedInput) => void,
  ) => {
    setReading(null);
    stageFile(
      work
        .then((change) => {
          setInputFiles((before) => [
            ...before.filter((each) => each.id !== change.id),
            {
              ...change,
              was: before.find((each) => each.id === change.id)?.was ?? was,
            },
          ]);
          apply(change);
        })
        .catch((error: unknown) => setReading(error)),
    );
  };
  const stageSetting = (work: Promise<StagedInput>, was: string) =>
    stage(work, was, (change) => setInput(change.id, { value: change.value }));
  /** A check's file is staged by its path, as a run's is. */
  const checkFiles: CheckFiles = {
    staged: inputFiles,
    stage: (work, was, apply) =>
      stage(
        work.then((change) => ({ ...change, id: change.value })),
        was,
        (change) => apply(change.value),
      ),
    unstage: (id) => setInputFiles((before) => before.filter((each) => each.id !== id)),
  };
  /** Files chosen for a setting wait for the save, which writes them and points the setting at them. */
  const files: InputFiles = {
    place,
    staged: inputFiles,
    onChoose: (input, chosen, was) =>
      stageSetting(stageInputFiles(place, input, chosen, was), was),
    onUseUpload: (input, upload, was) =>
      stageSetting(stageStoredUpload(place, input, upload, was), was),
    onUndo: (id) => {
      const undone = inputFiles.find((each) => each.id === id);
      setInputFiles((before) => before.filter((each) => each.id !== id));
      if (undone !== undefined) setInput(id, { value: undone.was });
    },
  };

  // A setting given a new file is one change, said once.
  const lines = changeLines(
    read,
    values,
    titles,
    inputFiles.map((change) => change.id),
  );
  const changed = lines.length > 0 || values.inputs.some(heldTheOtherWay);
  // A save's answer is about that save: once something is changed again, it
  // goes, rather than standing in the bar beside changes it does not cover.
  // The cards read the task afresh once a save is through, so an answer that
  // was there when they did is one the organiser has seen beside no change.
  const [answered] = useState(() => saving.outcome);
  const stale =
    changed &&
    saving.state.stage === 'idle' &&
    saving.outcome !== null &&
    saving.outcome === answered &&
    saving.outcome.kind === 'saved';
  const { forget } = saving;
  useEffect(() => {
    if (stale) forget();
  }, [stale, forget]);
  // Once a save from these cards went through, what it sent is saved: nothing
  // is left to save while the task is read again, unless changed since (M66).
  const [sent, setSent] = useState<{
    values: TaskValues;
    inputFiles: StagedInput[];
  } | null>(null);
  const through =
    saving.outcome?.kind === 'saved' &&
    saving.outcome !== answered &&
    sent?.values === values &&
    sent.inputFiles === inputFiles;
  const toSave = changed && !through;
  // What the bar offers to save is what leaving the page would lose.
  const dirty = toSave && lines.length > 0;
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);
  const [scoreProblems, setScoreProblems] = useState<string[]>([]);
  const problems = [
    ...[values.max, values.rateCount, values.ratePer, values.cores, values.disk].map(
      (text) => numberProblem(text),
    ),
    ...values.inputs.flatMap((input) => [
      numberProblem(input.min),
      numberProblem(input.max),
      input.type === 'number'
        ? numberProblem(input.kind === 'value' ? input.value : input.default)
        : undefined,
    ]),
    ...(savedReadable ? scoreProblems : []),
    ...toolchainProblems(values.toolchains),
    pendingFiles > 0 ? 'A chosen file is still being read.' : undefined,
  ].filter((problem): problem is string => problem !== undefined);
  const workflowRead: WorkflowRead =
    refParts(picked) === null || version.state === 'error'
      ? 'failed'
      : workflowRequest === undefined
        ? 'loading'
        : 'ready';
  // What the forge said of the last save, a draft's problems or a refusal's,
  // shown on the fields they are about.
  const fieldErrors =
    saving.outcome?.kind === 'saved' && 'errors' in saving.outcome.result
      ? saving.outcome.result.errors
      : saving.outcome?.kind === 'refused' &&
          saving.outcome.error.code === 'invalid_definition'
        ? definitionErrorsOf(saving.outcome.error)
        : [];

  // The blocks tell a value that gives text, so a check expects it as text.
  const blocks = $api.useQuery('get', '/api/v1/blocks');
  const save = () => {
    const fresh = copyOf(stored);
    writeTask(fresh, read, values, { admin, catalogue: blocks.data ?? null });
    setSent({ values, inputFiles });
    void saving.save({
      request:
        JSON.stringify(fresh) === JSON.stringify(stored)
          ? null
          : { request: fresh, token },
      planned: inputFiles.flatMap((change) => change.planned),
    });
  };

  const placeOf = taskPlaceOf(place.org, place.contest, place.task, titles);

  return (
    <Stack gap="lg">
      <WorkflowCard
        saved={saved}
        newer={form?.newer ?? null}
        problem={form?.problem ?? null}
        yanked={form?.yanked ?? null}
        value={values.workflow}
        onChange={(workflow) => set({ workflow })}
        disabled={disabled}
      />
      <InputsCard
        declared={declared?.inputs ?? null}
        workflowProblem={
          declared !== null
            ? null
            : picked === (saved ?? '')
              ? (form?.problem ?? 'The workflow cannot be read.')
              : version.state === 'loading' && refParts(picked) !== null
                ? 'Loading the chosen workflow.'
                : 'The workflow chosen cannot be read.'
        }
        inputs={values.inputs}
        onChange={setInput}
        onGive={giveInput}
        onParts={setParts}
        onRemove={(id) =>
          set({ inputs: values.inputs.filter((input) => input.id !== id) })
        }
        files={files}
        disabled={disabled || pendingFiles > 0}
      />
      <RunsCard
        active={declared !== null}
        place={place}
        staged={inputFiles}
        declared={declared?.inputs ?? []}
        inputs={values.inputs}
        runs={values.runs}
        disabled={disabled || pendingFiles > 0}
        onChange={(runs) => set({ runs })}
        onDiscard={(path) =>
          setInputFiles((before) => before.filter((file) => file.value !== path))
        }
        onFile={({ row, input: id }, file) => {
          setReading(null);
          const path = file.name;
          const was = path;
          stageFile(
            stageRunFile(place, file, values.runs.rows[row]?.cells[id] ?? '')
              .then((change) => {
                setInputFiles((before) => [
                  ...before.filter((each) => each.id !== change.id),
                  {
                    ...change,
                    was: before.find((each) => each.id === change.id)?.was ?? was,
                  },
                ]);
                setValues((before) => ({
                  ...before,
                  runs: {
                    ...before.runs,
                    rows: before.runs.rows.map((entry, at) =>
                      at === row ? { cells: { ...entry.cells, [id]: path } } : entry,
                    ),
                  },
                }));
              })
              .catch((error: unknown) => setReading(error)),
          );
        }}
      />
      {savedReadable && (
        <>
          <ScoringCard
            place={place}
            values={values}
            titles={titles}
            workflowRequest={workflowRequest ?? null}
            workflowRead={workflowRead}
            disabled={disabled}
            errors={fieldErrors}
            sentShow={sent?.values.show ?? values.show}
            onChange={set}
            onProblems={setScoreProblems}
          />
          <ChecksCard
            place={place}
            values={values}
            declared={declared?.inputs ?? []}
            words={form?.value_words ?? {}}
            files={checkFiles}
            disabled={disabled || pendingFiles > 0}
            onChange={(checks) => set({ checks })}
            onSubmit={(key, input, next) =>
              setValues((before) => ({
                ...before,
                checks: before.checks.map((check) =>
                  check.key === key
                    ? {
                        ...check,
                        submit: { ...check.submit, [input]: next(check.submit[input]) },
                      }
                    : check,
                ),
              }))
            }
          />
        </>
      )}
      <ToolchainsCard
        toolchains={values.toolchains}
        errors={fieldErrors}
        disabled={disabled}
        onChange={(toolchains) => set({ toolchains })}
      />
      <SubmissionsCard
        values={values}
        limits={form?.limits ?? null}
        admin={admin}
        disabled={disabled}
        onChange={set}
      />
      <MachinesCard values={values} disabled={disabled} onChange={set} />
      {reading !== null && <ErrorBlock error={toApiError(reading)} compact />}
      {manager && <TaskResumeUploads place={place} disabled={disabled} />}
      <SaveBar
        lines={toSave ? lines : []}
        notices={[]}
        problems={problems}
        state={saving.state}
        asking={asking}
        onSave={save}
        onDiscard={() => {
          setValues(read);
          setInputFiles([]);
          saving.forget();
        }}
        pinned={saving.conflicts !== null || asking}
        onClose={saving.drop}
      >
        {(saving.outcome !== null || saving.conflicts !== null) && (
          <SaveAnswer
            place={place}
            saving={saving}
            placeOf={placeOf}
            titles={titles}
            onDiscard={() => {
              // My changes go, and the cards read the task as it is now.
              setValues(read);
              setInputFiles([]);
              saving.drop();
              for (const queryKey of staleAfterWrite(place)) {
                void queryClient.invalidateQueries({ queryKey });
              }
            }}
          />
        )}
      </SaveBar>
    </Stack>
  );
}

/** What the last save came back with: its answer, or the files that moved. */
function SaveAnswer({
  place,
  saving,
  placeOf,
  titles,
  onDiscard,
}: {
  place: TaskPlace;
  saving: TaskSave;
  placeOf: ReturnType<typeof taskPlaceOf>;
  titles: ReadonlyMap<string, string>;
  /** Discard my changes: the cards read the task again. */
  onDiscard: () => void;
}) {
  const busy = saving.state.stage !== 'idle';
  if (saving.conflicts !== null) {
    const files: MovedFile[] = saving.conflicts.files.map(({ change }) => ({
      path: change.path,
      label: movedLabel(change.path, titles),
      mine:
        'remove' in change
          ? 'Taken out'
          : 'text' in change
            ? 'Its values as you set them'
            : `${change.path.split('/').pop() ?? ''}, ${formatSize('source' in change ? change.source.size : change.size)}`,
    }));
    return (
      <FilesMerge
        place={place}
        files={files}
        busy={busy}
        onSave={saving.saveResolved}
        onDrop={onDiscard}
      />
    );
  }
  if (saving.outcome === null) return null;
  return (
    <SaveOutcome
      outcome={saving.outcome}
      onConfirm={(body, asked) => saving.again(body, { confirm: true, asked })}
      onKeepAsDraft={(body) => saving.again(body, { keep_as_draft: true })}
      onReload={onDiscard}
      placeOf={placeOf}
    />
  );
}

/**
 * The task's build cards, once its request and its workflow's form are
 * read: Workflow, Inputs, Runs, Scoring, Checks, Toolchains and
 * Submissions, and their one save bar; Scoring and Checks only once a saved
 * workflow reads.
 */
export function TaskBuild({
  place,
  saving,
  admin,
  manager,
  onDirty,
}: {
  place: TaskPlace;
  saving: TaskSave;
  admin: boolean;
  manager: boolean;
  /** Whether the cards hold changes not saved, as they change. */
  onDirty: (dirty: boolean) => void;
}) {
  const request = useOwnRead(taskRequestQuery(place));
  const workflowForm = useWorkflowForm(place, true);
  if (request.isPending || workflowForm.isPending) {
    return <PageSkeleton rows={8} />;
  }
  if (request.data === undefined) {
    return (
      <ErrorBlock
        error={toApiError(request.error)}
        onRetry={() => void request.refetch()}
      />
    );
  }
  const form = formOf(workflowForm);
  return (
    <BuildForm
      key={`${request.data.token} ${JSON.stringify(form)}`}
      place={place}
      stored={request.data.request}
      token={request.data.token}
      form={form}
      saving={saving}
      admin={admin}
      manager={manager}
      onDirty={onDirty}
    />
  );
}
