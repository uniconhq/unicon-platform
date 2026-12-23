import { useQuery } from '@tanstack/react-query';
import { queryView, type QueryView } from '@/api/query';
import type { Blocker, EntryDefaults } from '@/api/schema';
import { settingsQuery } from './place';
import { readContest, type ContestValues } from './contest-values';
import type { Values } from './values';
import { defaultWays, type WayValues } from './ways';

export type ContestRead = {
  stored: Values;
  values: ContestValues;
  opening: Blocker[];
  defaults: EntryDefaults;
};

/**
 * Not for editing: the form reads them afresh. They are read again each time
 * the page opens, since the settings page may have just saved them. Null
 * when they do not read as settings.
 */
export function useContestSettings(
  org: string,
  contest: string,
): QueryView<ContestRead | null> {
  const view = queryView(
    useQuery({
      ...settingsQuery({ kind: 'contest', org, contest }),
      staleTime: 0,
    }),
  );
  if (view.state !== 'ready') return view;
  const { values, opening, defaults } = view.data;
  return {
    state: 'ready',
    data:
      values === null
        ? null
        : { stored: values, values: readContest(values).values, opening, defaults },
  };
}

export function waysOf({ values, defaults }: ContestRead): WayValues[] {
  return values.ways ?? defaultWays(defaults);
}
