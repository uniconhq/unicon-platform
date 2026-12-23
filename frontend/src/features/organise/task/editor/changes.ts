import type { StagedFile } from '../files/staged-files';
import type { InputValues, TaskValues } from '../task-values';

/** What a save of the task's cards would change, a line each, for the save bar. */

/** What an input holds, without how it was read. */
function held(input: InputValues): string {
  return JSON.stringify({
    ...input,
    shape: undefined,
    type: undefined,
  });
}

/** A value as a save writes it, whatever place its tree was checked at. */
function scored({ scoreGroups, scoreValues, show }: TaskValues) {
  return [
    scoreGroups.map(({ name, picks }) => [name, picks]),
    scoreValues.map(({ name, text, tree }) => [name, text, tree]),
    show,
  ];
}

/** The other cards, by what a save writes of each; a file waiting on one changes it too. */
const CARDS: {
  line: string;
  of: (values: TaskValues) => unknown;
  file?: StagedFile['kind'];
}[] = [
  { line: 'Runs', of: ({ runs }) => runs, file: 'run' },
  { line: 'Scoring', of: scored },
  { line: 'Checks', of: ({ checks }) => checks, file: 'check' },
  { line: 'Toolchains', of: ({ toolchains }) => toolchains },
  {
    line: 'Submissions',
    of: ({ max, rateCount, ratePer }) => [max, rateCount, ratePer],
  },
  { line: 'Machines', of: ({ cores, disk }) => [cores, disk] },
];

type Waiting = readonly Pick<StagedFile, 'kind' | 'input'>[];

function workflowLine(before: string, after: string): string[] {
  if (before === after) return [];
  return [`Workflow: ${before === '' ? '' : `${before} to `}${after}`];
}

function inputLine(
  was: InputValues | undefined,
  now: InputValues | undefined,
  name: string,
  newFile: boolean,
): string[] {
  if (now === undefined) return [`Inputs: ${name} removed`];
  if (newFile) return [`Inputs: ${name}, a new file`];
  return was === undefined || held(was) !== held(now) || was.shape !== now.kind
    ? [`Inputs: ${name}`]
    : [];
}

/** A file waiting for the save is a change even where it takes the old one's name. */
export function changeLines(
  before: TaskValues,
  after: TaskValues,
  titles: ReadonlyMap<string, string>,
  files: Waiting = [],
): string[] {
  const ids = new Set([...before.inputs, ...after.inputs].map((input) => input.id));
  const at = (values: TaskValues, id: string) =>
    values.inputs.find((input) => input.id === id);
  return [
    ...(before.name === after.name ? [] : ['Title']),
    ...workflowLine(before.workflow.trim(), after.workflow.trim()),
    ...[...ids].flatMap((id) =>
      inputLine(
        at(before, id),
        at(after, id),
        titles.get(id) ?? id,
        files.some(({ kind, input }) => kind === 'input' && input === id),
      ),
    ),
    ...CARDS.filter(
      ({ of, file }) =>
        JSON.stringify(of(before)) !== JSON.stringify(of(after)) ||
        files.some(({ kind }) => kind === file),
    ).map(({ line }) => line),
  ];
}
