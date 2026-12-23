import { useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { ApiError, isApiError } from '@/api/problem';
import type { Written } from '@/api/schema';
import { settingsQuery, useReadAfterWrite, type ContestPlace } from './place';
import { useSave } from './use-save';
import { copyOf, same, type Values } from './values';

/** Every value of a contest's settings, with the token they were read at. */
type Read = { values: Values; token: string | null };

/**
 * A change to a contest's settings, made on `read`, what a form was opened
 * with, or on the settings as they are when it is sent, for a button's.
 */
export type ContestChange = { change: (values: Values) => void; read?: Read };

export function withChange(values: Values, { change }: ContestChange): Values {
  const changed = copyOf(values);
  change(changed);
  return changed;
}

/**
 * Each part of the settings, a top-level key, as whoever changed it since
 * `read` left it, or null when both changed one and not to the same. A part is
 * taken whole, as its lists are matched by position.
 */
function merged(read: Values, mine: Values, theirs: Values): Values | null {
  const next = { ...theirs };
  for (const part of new Set([...Object.keys(read), ...Object.keys(mine)])) {
    if (same(read[part], mine[part])) continue;
    if (!same(read[part], theirs[part]) && !same(mine[part], theirs[part])) return null;
    next[part] = mine[part];
  }
  return next;
}

/**
 * The one way to save a change to a contest's settings. Where someone else
 * saved other parts of them first, both changes are kept, and the result's
 * `kept` says so; where they changed the same part, it is a conflict.
 */
export function useContestSave(place: ContestPlace) {
  const queryClient = useQueryClient();
  const readAgain = useReadAfterWrite(place);

  const readNow = async (): Promise<Read> => {
    const { values, token, unreadable } = await queryClient.query({
      ...settingsQuery(place),
      staleTime: 0,
    });
    if (values === null)
      throw new ApiError({
        code: 'unreadable_settings',
        status: 0,
        title: 'The contest’s settings cannot be read',
        detail: unreadable ?? undefined,
      });
    return { values, token };
  };

  return useSave({
    write: async (body: ContestChange, { answer }) => {
      const read = body.read ?? (await readNow());
      const mine = withChange(read.values, body);
      const send = async (
        on: Read,
        values: Values,
      ): Promise<Written & { kept: boolean }> => {
        try {
          const { data } = await apiClient.PUT(
            '/api/v1/orgs/{org}/contests/{contest}/settings',
            {
              params: { path: { org: place.org, contest: place.contest } },
              body: { values, token: on.token, confirm: false, ...answer },
            },
          );
          if (data === undefined) throw new Error('The save got no answer. Try again.');
          return { ...data, kept: !same(read.values, on.values) };
        } catch (error) {
          if (!isApiError(error) || error.code !== 'conflict') throw error;
          const theirs = await readNow();
          const next =
            theirs.token === on.token ? null : merged(read.values, mine, theirs.values);
          if (next === null) throw error;
          return send(theirs, next);
        }
      };
      return send(read, mine);
    },
    after: () => readAgain(),
  });
}
