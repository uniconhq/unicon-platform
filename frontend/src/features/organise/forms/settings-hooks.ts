import {
  useQuery,
  useQueryClient,
  type QueryFunction,
  type QueryKey,
} from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { toApiError } from '@/api/problem';
import { EDITED } from '@/live';
import type { Outcome } from '../files/SaveOutcome';
import { staleAfterWrite, type ContestPlace } from '../files/place';
import type { Values } from './values';

/** A save of a form's values: every value, with the token they were read at. */
export type SettingsBody = {
  values: Values;
  token: string | null;
  confirm: boolean;
  asked?: string | null;
};

/**
 * What a form edits, read under a key of its own: afresh each time the form
 * opens and after each save, never behind the organiser's back.
 */
export function useOwnRead<T>({
  queryKey,
  queryFn,
}: {
  queryKey: QueryKey;
  queryFn: QueryFunction<T>;
}) {
  return useQuery({
    queryKey: [...queryKey, 'own'],
    queryFn,
    meta: EDITED,
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
}

/** Saving a form's values. What a save moves is read again after one that went through. */
export function useSettingsWrite(place: ContestPlace) {
  const queryClient = useQueryClient();

  const write = async (body: SettingsBody): Promise<Outcome<SettingsBody>> => {
    let outcome: Outcome<SettingsBody>;
    try {
      outcome = await send(place, body);
    } catch (caught) {
      return { kind: 'refused', error: toApiError(caught), body };
    }
    await Promise.all(
      staleAfterWrite(place).map((queryKey) =>
        queryClient.invalidateQueries({ queryKey }),
      ),
    );
    return outcome;
  };

  return { write };
}

async function send(
  place: ContestPlace,
  body: SettingsBody,
): Promise<Outcome<SettingsBody>> {
  const { data } = await apiClient.PUT(
    '/api/v1/orgs/{org}/contests/{contest}/settings',
    {
      params: { path: { org: place.org, contest: place.contest } },
      body: {
        values: body.values,
        token: body.token,
        confirm: body.confirm,
        asked: body.asked ?? null,
      },
    },
  );
  if (data === undefined) throw new Error('The save got no answer. Try again.');
  return { kind: 'written', version: data.version, notes: data.notes };
}
