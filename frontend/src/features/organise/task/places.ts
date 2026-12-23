import { taskPath } from '@/lib/organiser-paths';
import { taskSectionPath } from '@/lib/sections';
import type { ProblemPlace } from '../shared/DefinitionErrors';
import { FIELD_PARAM, ITEM_PARAM } from '../shared/contest-places';
import type { ProblemPath } from '../shared/problem-path';

/**
 * Where on the task's pages each of its settings is changed, so a save
 * refused for one names it in words and opens it: "Inputs: Time limit".
 */

/**
 * The cards of the task's page a setting is changed on, and its Settings
 * page, which holds its title.
 */
type TaskCard =
  | 'task'
  | 'workflow'
  | 'inputs'
  | 'runs'
  | 'scoring'
  | 'checks'
  | 'environment'
  | 'submissions'
  | 'statement'
  | 'settings';

export type TaskPlace = {
  card: TaskCard;
  /** The setting in words, with where it is: "Inputs: Time limit". */
  label: string;
  /** The field on its card, as the card marks it (`data-field`), or none for the card. */
  field: string | null;
  /** The item the field belongs to (`data-item`), when it is one of several. */
  item: string | null;
};

const CARD_LABELS: Record<TaskCard, string> = {
  task: 'The task',
  workflow: 'Workflow',
  inputs: 'Inputs',
  runs: 'Runs',
  scoring: 'Scoring',
  checks: 'Checks',
  environment: 'Toolchains',
  submissions: 'Submissions',
  statement: 'Statement',
  settings: 'Settings',
};

const SUBMISSION_FIELDS: Record<string, [string, string]> = {
  max: ['max', 'Most submissions'],
  rate: ['count', 'Submissions in a window'],
  count: ['count', 'Submissions in a window'],
  per: ['per', 'Length of the window'],
};

/** Whether the statement's own save writes `file`: its text or one of its pictures. */
function isStatement(file: string): boolean {
  return file === 'statement.md' || file.startsWith('public/');
}

/**
 * A file a save writes or takes out, in words, by the folder each place
 * writes its files in: a setting's `<input>/`, a run's cell's
 * `runs/<row>/<input>/`, a check's `checks/<check>/<input>/`, and the
 * statement's own; any other file by its path.
 */
export function fileLabel(path: string, titles: ReadonlyMap<string, string>): string {
  if (isStatement(path)) return 'Statement';
  const [first = '', second = '', third = ''] = path.split('/');
  if (first === 'runs' && third !== '') return `Runs, row ${second}: ${third}`;
  if (first === 'checks' && third !== '') return `Checks: check ${second}`;
  const title = titles.get(first);
  return title !== undefined && path.includes('/') ? `Inputs: ${title}` : path;
}

/** A card, or `field` on it, in words after the card's name: "Inputs: Time limit". */
function onCard(card: TaskCard, field: string | null = null, what?: string): TaskPlace {
  const name = CARD_LABELS[card];
  return {
    card,
    label: what === undefined ? name : `${name}: ${what}`,
    field,
    item: null,
  };
}

function submissionsPlace([, second, third, fourth]: ProblemPath): TaskPlace {
  const key = typeof fourth === 'string' ? fourth : (third ?? second);
  const named = typeof key === 'string' ? SUBMISSION_FIELDS[key] : undefined;
  return onCard('submissions', named?.[0] ?? 'max', named?.[1]);
}

function scoringPlace([, list, name]: ProblemPath): TaskPlace {
  const one = list === 'values' ? 'value' : list === 'groups' ? 'group' : null;
  return one === null || typeof name !== 'string'
    ? onCard('scoring')
    : onCard('scoring', `${one}-${name}`, name || `a ${one} with no name`);
}

function runsPlace([, row, name]: ProblemPath): TaskPlace {
  if (typeof row !== 'number') return onCard('runs');
  const label = `Runs, row ${String(row + 1)}`;
  return typeof name === 'string'
    ? { ...onCard('runs', `run-${String(row)}-${name}`), label: `${label}: ${name}` }
    : { ...onCard('runs'), label };
}

type Titles = ReadonlyMap<string, string>;

/** By the setting's own name, the first part of its place. */
const PLACES = new Map<unknown, (path: ProblemPath, titles: Titles) => TaskPlace>([
  ['name', () => onCard('settings', 'name', 'Title')],
  ['workflow', () => onCard('workflow', 'workflow')],
  ['steps', () => onCard('workflow', 'workflow')],
  [
    'inputs',
    ([, id], titles) =>
      typeof id === 'string'
        ? onCard('inputs', id, titles.get(id) ?? id)
        : onCard('inputs'),
  ],
  ['submissions', submissionsPlace],
  ['scoring', scoringPlace],
  [
    'environment',
    ([, language]) =>
      typeof language === 'string'
        ? onCard('environment', `toolchain-${language}`, language)
        : onCard('environment'),
  ],
  [
    'checks',
    ([, at]) => {
      const index = typeof at === 'number' ? at : 0;
      return onCard('checks', `check-${String(index)}`, `check ${String(index + 1)}`);
    },
  ],
  ['runs', runsPlace],
]);

/**
 * Where a setting or file of the task, by the place a refusal names it at,
 * is changed. `titles` names each input the workflow declares as it does
 * ("Time limit"), by its id where it gives no title.
 */
export function taskPlace(path: ProblemPath, titles: Titles = new Map()): TaskPlace {
  const [top] = path;
  if (path.length === 1 && typeof top === 'string' && isStatement(top))
    return onCard('statement');
  return PLACES.get(top)?.(path, titles) ?? onCard('task');
}

/** The address a card's place is opened by: the card on the task's page, or Settings. */
function taskPlaceHref(
  org: string,
  contest: string,
  task: string,
  place: TaskPlace,
): string {
  const base =
    place.card === 'settings'
      ? taskSectionPath(org, contest, task, 'settings')
      : taskPath(org, contest, task);
  const search = new URLSearchParams();
  if (place.card !== 'settings' && place.card !== 'task')
    search.set(CARD_PARAM, place.card);
  if (place.field !== null) search.set(FIELD_PARAM, place.field);
  if (place.item !== null) search.set(ITEM_PARAM, place.item);
  const query = search.toString();
  return query === '' ? base : `${base}?${query}`;
}

/** The parameter of the task page's address that scrolls to one of its cards. */
export const CARD_PARAM = 'card';

/** Where each problem a refused save of the task lists is fixed, as a link. */
export function taskPlaceOf(
  org: string,
  contest: string,
  task: string,
  titles?: ReadonlyMap<string, string>,
) {
  return (path: ProblemPath): ProblemPlace => {
    const place = taskPlace(path, titles);
    return { label: place.label, to: taskPlaceHref(org, contest, task, place) };
  };
}
