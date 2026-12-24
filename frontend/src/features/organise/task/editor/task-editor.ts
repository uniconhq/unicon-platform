import type { DeclaredInput, TaskRequest, WorkflowForm } from '@/api/schema';
import type { FormulaAnswer } from '../../formula/check';
import type { MovedFile } from '../../shared/use-save';
import { resolvedChanges, wasWritten } from '../files/planned';
import { valueAt, withValueAt, type Spot } from '../files/spots';
import { isNamed, waitingAt, type StagedFile } from '../files/staged-files';
import { forWorkflow } from '../input-edits';
import { groupsFollowing } from '../scoring/groups';
import { withAnswer } from '../scoring/scoring-values';
import { copyOf, same, type Values } from '../../shared/values';
import { readTask, writeTask, type TaskValues } from '../task-values';
import { readableForm } from '../workflow-form';
import type { Attempt } from '../use-task-save';
import { changeLines } from './changes';

/** The task as the server says it is: its request, and what its workflow asks for, null when that did not read. */
export type OnServer = { request: TaskRequest; form: WorkflowForm | null };

/**
 * The task's cards. What is typed is never replaced by what the server says:
 * a newer task is taken at once while nothing is changed here, and waits
 * otherwise.
 */
export type TaskEditorState = {
  /** What the cards are compared with, and a save writes over: the task as read, or as a save here left it. */
  base: OnServer & { values: TaskValues };
  values: TaskValues;
  /** The workflow `values.inputs` are laid out for, behind the one chosen until its version reads. */
  workflow: string;
  /** Files chosen, waiting for the save. */
  files: StagedFile[];
  /** How many files are being read before they wait for the save. */
  reading: number;
  /**
   * Paths a save made here wrote which a file chosen since writes too: they
   * changed under it by that save, so their tokens are to be read again.
   */
  rewritten: string[];
  /** Paths written by saves made here while files were being read, whose tokens may be from before. */
  wrote: string[];
  /** Why the last file chosen could not be read, or null. */
  unread: unknown;
  /** The task read since, which would have replaced what is typed. */
  newer: OnServer | null;
};

export type TaskEditorEvent =
  | { type: 'edited'; change: Partial<TaskValues> }
  /** The version chosen has read, or, back at the saved one, cannot be. */
  | { type: 'workflowChosen'; workflow: string; declared: DeclaredInput[] | null }
  | { type: 'formulasChecked'; answers: ReadonlyMap<string, FormulaAnswer> }
  | { type: 'fileReading' }
  | { type: 'fileStaged'; spot: Spot; file: StagedFile }
  | { type: 'fileUnread'; error: unknown }
  | { type: 'fileUndone'; spot: Spot }
  /** Files that changed under those waiting, each saved over or kept as it is now. */
  | { type: 'filesMoved'; moved: MovedFile[]; overwrite: ReadonlySet<string> }
  | { type: 'discarded' }
  | { type: 'saveSucceeded'; attempt: Attempt }
  | { type: 'serverMoved'; server: OnServer };

export function opened(server: OnServer): TaskEditorState {
  const { request, form } = server;
  const values = readTask(
    request.request,
    readableForm(form)?.inputs ?? null,
    request.formulas,
  );
  return {
    base: { ...server, values },
    values,
    workflow: values.workflow.trim(),
    files: [],
    reading: 0,
    rewritten: [],
    wrote: [],
    unread: null,
    newer: null,
  };
}

/** Whether there is anything here to lose. */
function isChanged({ base, values, files, reading }: TaskEditorState): boolean {
  return reading > 0 || changeLines(base.values, values, new Map(), files).length > 0;
}

/** The newer task taken as far as what is typed allows. */
function caughtUp(state: TaskEditorState): TaskEditorState {
  const { base, newer } = state;
  if (newer === null) return state;
  if (!isChanged(state)) return opened(newer);
  // Someone else's request is met by the save, as a conflict.
  if (!same(base.request.request, newer.request.request)) return state;
  // What is typed is a change to this one too, so it is saved over it.
  const readsAlike =
    (readableForm(newer.form) === null) === (readableForm(base.form) === null);
  return {
    ...state,
    base: {
      ...base,
      request: newer.request,
      form: readsAlike ? newer.form : base.form,
    },
    newer: readsAlike ? null : newer,
  };
}

/** The cards as `after` has them, each group with the runs it has in `before`. */
function withGroupsKept(before: TaskValues, after: TaskValues): TaskValues {
  if (before.runs === after.runs) return after;
  return {
    ...after,
    scoreGroups: groupsFollowing(after.scoreGroups, before.runs, after.runs),
  };
}

/** `values` with a setting's waiting file undone. */
function withoutFile(values: TaskValues, { input, was }: StagedFile): TaskValues {
  return withValueAt(values, { kind: 'input', input }, was);
}

/** Whether a file waits for a setting that the contestant or each run gives now. */
function isGivenAway({ inputs }: TaskValues, { kind, input }: StagedFile): boolean {
  const give = inputs.find(({ id }) => id === input)?.give ?? 'setting';
  return kind === 'input' && give !== 'setting';
}

/**
 * Only the files a spot names. One for a setting given away is undone, so the
 * setting never comes back naming a file that was not sent.
 */
function withoutUnnamed(state: TaskEditorState): TaskEditorState {
  const undone = state.files.filter((file) => isGivenAway(state.values, file));
  const values = undone.reduce(withoutFile, state.values);
  const files = state.files.filter(
    (file) => !undone.includes(file) && isNamed(values, file),
  );
  return files.length === state.files.length ? state : { ...state, values, files };
}

/**
 * The inputs laid out for `workflow`; a file waiting for one it still takes as
 * the same kind stays. Back at the saved one, everything that goes by its
 * inputs is as saved: their values, the runs, and what each group picks and
 * each check submits.
 */
function laidOutFor(
  state: TaskEditorState,
  workflow: string,
  declared: DeclaredInput[] | null,
): TaskEditorState {
  const { base, files } = state;
  const stays = ({ kind, input, value }: StagedFile) => {
    const type = declared?.find(({ id }) => id === input)?.type;
    return kind !== 'input' || type === (value.endsWith('/') ? 'folder' : 'file');
  };
  const kept = files.filter(stays);
  const values = files.filter((file) => !stays(file)).reduce(withoutFile, state.values);
  const laidOut = { ...state, workflow, files: kept };
  if (declared !== null && workflow !== (base.form?.workflow ?? ''))
    return { ...laidOut, values: forWorkflow(values, base.values, declared) };
  const { inputs, runs, scoreGroups, checks } = base.values;
  return {
    ...laidOut,
    values: kept
      .filter(({ kind }) => kind === 'input')
      .reduce(
        (left, { input, value }) => withValueAt(left, { kind: 'input', input }, value),
        {
          ...values,
          inputs,
          runs,
          scoreGroups: values.scoreGroups.map((group) => {
            const saved = scoreGroups.find(({ key }) => key === group.key);
            return saved === undefined ? group : { ...saved, name: group.name };
          }),
          checks: values.checks.map((check) => {
            const saved = checks.find(({ key }) => key === check.key);
            return saved === undefined ? check : { ...check, submit: saved.submit };
          }),
        },
      ),
  };
}

/** The cards as a save leaves them: the request holds each input as they do. */
function written(cards: TaskValues): TaskValues {
  return {
    ...cards,
    inputs: cards.inputs.map((input) => ({ ...input, shape: input.kind })),
  };
}

/** The paths a file waiting writes that are among `wrote`. */
function writtenIn(file: StagedFile, wrote: readonly string[]): string[] {
  return file.planned.map(({ path }) => path).filter((path) => wrote.includes(path));
}

/** What the save sent is what the cards are compared with now; what was typed since stays a change. */
function afterSave(state: TaskEditorState, attempt: Attempt): TaskEditorState {
  const { base, files } = state;
  const { request, planned, cards } = attempt;
  const left = files.filter((file) => !wasWritten(file.planned, planned));
  const wrote = planned.map(({ path }) => path);
  return {
    ...state,
    files: left,
    rewritten: left.flatMap((file) => writtenIn(file, wrote)),
    wrote: state.reading > 0 ? [...state.wrote, ...wrote] : [],
    base: {
      ...base,
      request: request ? { ...base.request, request: request.request } : base.request,
      values: cards === undefined ? base.values : written(cards),
    },
    // Read before the save, so what it said the save has replaced.
    newer: cards === undefined ? state.newer : null,
  };
}

/** One of the files being read is done; once none is, no token read is from before a save. */
function readOne(state: TaskEditorState): TaskEditorState {
  const reading = state.reading - 1;
  return { ...state, reading, wrote: reading === 0 ? [] : state.wrote };
}

function applied(state: TaskEditorState, event: TaskEditorEvent): TaskEditorState {
  const { base, values, files } = state;
  switch (event.type) {
    case 'edited':
      return {
        ...state,
        // A change that moves the groups itself says so.
        values:
          'scoreGroups' in event.change
            ? { ...values, ...event.change }
            : withGroupsKept(values, { ...values, ...event.change }),
      };
    case 'workflowChosen':
      return laidOutFor(state, event.workflow, event.declared);
    case 'formulasChecked':
      return {
        ...state,
        values: {
          ...values,
          scoreValues: values.scoreValues.map((value) => {
            const answer = event.answers.get(value.key);
            return answer === undefined ? value : withAnswer(value, answer);
          }),
        },
      };
    case 'fileReading':
      return { ...state, reading: state.reading + 1, unread: null };
    case 'fileStaged': {
      const { spot, file } = event;
      const before = waitingAt(files, spot, valueAt(values, spot));
      const again = writtenIn(file, state.wrote);
      return {
        ...readOne(state),
        rewritten:
          again.length === 0 ? state.rewritten : [...state.rewritten, ...again],
        files: [...files.filter((each) => each !== before), file],
        values: withGroupsKept(values, withValueAt(values, spot, file.value)),
      };
    }
    case 'fileUnread':
      return { ...readOne(state), unread: event.error };
    case 'fileUndone': {
      const file = waitingAt(files, event.spot, valueAt(values, event.spot));
      if (file === undefined) return state;
      return {
        ...state,
        files: files.filter((each) => each !== file),
        values: withGroupsKept(values, withValueAt(values, event.spot, file.was)),
      };
    }
    case 'filesMoved':
      return {
        ...state,
        rewritten: [],
        files: files.flatMap((file) => {
          const planned = resolvedChanges(file.planned, event.moved, event.overwrite);
          return planned.length === 0 ? [] : [{ ...file, planned }];
        }),
      };
    case 'discarded':
      return { ...state, values: base.values, files: [], unread: null };
    case 'saveSucceeded':
      return afterSave(state, event.attempt);
    case 'serverMoved':
      return { ...state, newer: event.server };
  }
}

export function taskEditor(
  state: TaskEditorState,
  event: TaskEditorEvent,
): TaskEditorState {
  return caughtUp(withoutUnnamed(applied(state, event)));
}

/** The cards as one save: what changed in the request, over the one they were read from, and the files waiting. */
export function attemptOf(
  { base, values, files }: TaskEditorState,
  admin: boolean,
  texts: ReadonlySet<string>,
): Attempt {
  const filled = copyOf(base.request.request);
  writeTask(filled, base.values, values, { admin, texts });
  // As it is read back, where a cell left empty is no key rather than
  // `undefined`, so this save is known for its own.
  const request = JSON.parse(JSON.stringify(filled)) as Values;
  const same = JSON.stringify(request) === JSON.stringify(base.request.request);
  return {
    request: same
      ? null
      : { request, read: base.request.request, token: base.request.token },
    planned: files.flatMap((file) => file.planned),
    cards: values,
  };
}
