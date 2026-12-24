import { contestPath } from '@/lib/organiser-paths';
import { contestSectionPath } from '@/lib/sections';
import { letterOf } from './contest-values';
import { entriesAt, textOf, type Values } from './values';
import type { ProblemPath } from './problem-path';

/**
 * Where on the contest's pages each of its settings is changed, so a save
 * refused for a setting names it in words and opens it: `["tasks", 1, "due"]`
 * becomes "Tasks, B: Due".
 */

type ContestPart = 'status' | 'settings' | 'entry' | 'tasks' | 'leaderboards';

export type ContestPlace = {
  part: ContestPart;
  /** The setting in words, with where it is: "Settings, Schedule: Start". */
  label: string;
  /** As the page marks it (`data-field`); none for the part as a whole. */
  field: string | null;
  /** Which task, leaderboard or way the field belongs to, by its place in its list. */
  item: number | null;
};

type Labels = Readonly<Record<string, string>>;

const BASICS: Labels = { name: 'Name', description: 'Description' };

const SCHEDULE: Labels = { start: 'Start', end: 'End' };

const TEAMS: Labels = {
  most: 'Most people in a team',
  fewest: 'Fewest people in a team',
  locks: 'Teams are fixed',
};

const STATUS: Labels = {
  state: 'Open, draft or archived',
  visibility: 'Who sees it',
};

const REGISTRATION: Labels = {
  opens: 'Registration opens',
  closes: 'Registration closes',
  capacity: 'Most contestants',
  ways: 'Ways in',
};

const WAY: Labels = {
  approval: 'Approval',
  name: 'Name of this sign-up',
  code: 'Code',
  domains: 'Email domains',
  email_pattern: 'Email pattern',
};

const TASK_FIELDS: Labels = {
  id: 'Task',
  release_at: 'Opens',
  due: 'Due',
  closes: 'Closes',
  marks: 'Submissions each contestant may mark',
};

const FREEZE: Labels = { from: 'Freeze from', until: 'Until' };

export type LeaderboardNames = Labels;

/** One with no name is left out, to be named by its key. */
export function leaderboardNames(values: Values): LeaderboardNames {
  const names: Record<string, string> = {};
  for (const leaderboard of entriesAt(values, ['leaderboards']) ?? []) {
    const title = textOf(leaderboard['title']).trim();
    if (title !== '') names[textOf(leaderboard['key'])] = title;
  }
  return names;
}

const LEADERBOARD_FIELDS: Labels = {
  title: 'Name',
  columns: 'Columns',
  sort: 'Ranking',
  display: 'Shown on the leaderboard',
  audience: 'Who can see this leaderboard?',
};

const AUDIENCE: Labels = {
  who: 'Who can see this leaderboard?',
  rows: 'How many rows do they see?',
};

type Step = ProblemPath[number] | undefined;

function wholePart(
  part: ContestPart,
  label: string,
  field: string | null = null,
  item: number | null = null,
): ContestPlace {
  return { part, label, field, item };
}

/** The setting `key` names in `labels`, or `whole` when it names none. */
function settingIn(whole: ContestPlace, labels: Labels, key: Step): ContestPlace {
  if (typeof key !== 'string' || labels[key] === undefined) return whole;
  return { ...whole, label: `${whole.label}: ${labels[key]}`, field: key };
}

/** The file as a whole, or a setting no page has, is the settings page as a whole. */
export function contestPlace(
  path: ProblemPath,
  names: LeaderboardNames = {},
): ContestPlace {
  const [top, second, third] = path;
  switch (top) {
    case 'name':
    case 'description':
      return settingIn(wholePart('settings', 'Settings, Basics'), BASICS, top);
    case 'start':
    case 'end':
      return settingIn(wholePart('settings', 'Settings, Schedule'), SCHEDULE, top);
    case 'state':
    case 'visibility':
      return settingIn(wholePart('status', 'Status'), STATUS, top);
    case 'contestants':
      return settingIn(wholePart('settings', 'Settings, Teams', 'most'), TEAMS, second);
    case 'registration':
      return registrationPlace(path);
    case 'tasks':
      return taskPlace(second, third);
    case 'freeze': {
      const freeze = wholePart('leaderboards', 'Leaderboards, Freeze', 'from');
      const place = settingIn(freeze, FREEZE, second);
      return { ...place, field: `freeze.${place.field}` };
    }
    case 'leaderboards':
      return leaderboardPlace(path, names);
    case undefined:
    default:
      return wholePart('settings', 'Settings');
  }
}

/** A way is `{invite: {...}}` or `{signup: {...}}`: its setting is under its kind. */
function registrationPlace([, second, way, , setting]: ProblemPath): ContestPlace {
  if (second !== 'ways' || typeof way !== 'number')
    return settingIn(wholePart('entry', 'How people enter'), REGISTRATION, second);
  return settingIn(
    wholePart('entry', `How people enter, way ${String(way + 1)}`, 'way', way),
    WAY,
    setting,
  );
}

function taskPlace(index: Step, setting: Step): ContestPlace {
  if (typeof index !== 'number') return wholePart('tasks', 'Tasks');
  const task = wholePart('tasks', `Tasks, ${letterOf(index)}`, null, index);
  return settingIn(task, TASK_FIELDS, setting);
}

/** `item` stays empty: the key is in the field. */
function leaderboardPlace(
  [, key, third, fourth]: ProblemPath,
  names: LeaderboardNames,
): ContestPlace {
  if (typeof key !== 'string') return wholePart('leaderboards', 'Leaderboards');
  const name = names[key] ?? key;
  const whole = wholePart('leaderboards', `Leaderboards, ${name}`, `${key}.key`);
  if (typeof third !== 'string') return whole;
  if (third === 'columns' && typeof fourth === 'string') {
    return {
      ...whole,
      label: `${whole.label}: ${fourth === '' ? 'A column with no name' : fourth}`,
      field: `${key}.columns.${fourth}`,
    };
  }
  if (third === 'audience' && typeof fourth === 'string') {
    const label = AUDIENCE[fourth] ?? LEADERBOARD_FIELDS['audience'];
    return {
      ...whole,
      label: `${whole.label}: ${label}`,
      field: `${key}.audience.${fourth}`,
    };
  }
  const place = settingIn(whole, LEADERBOARD_FIELDS, third);
  return { ...place, field: `${key}.${third}` };
}

export const FIELD_PARAM = 'field';
export const ITEM_PARAM = 'item';

export function placeHref(org: string, contest: string, place: ContestPlace): string {
  const base =
    place.part === 'status' || place.part === 'tasks'
      ? contestPath(org, contest)
      : contestSectionPath(org, contest, place.part);
  const search = new URLSearchParams();
  if (place.part === 'tasks') search.set('part', 'tasks');
  if (place.field !== null) search.set(FIELD_PARAM, place.field);
  if (place.item !== null) search.set(ITEM_PARAM, String(place.item));
  const query = search.toString();
  return query === '' ? base : `${base}?${query}`;
}

export const STORED = 'file';

export function viewFilePath(org: string, contest: string): string {
  return `${contestSectionPath(org, contest, 'settings')}#${STORED}`;
}
