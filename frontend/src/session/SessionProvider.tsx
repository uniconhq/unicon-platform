import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { setOpenedFor } from '@/api/client';
import { $api } from '@/api/query';
import { isApiError, toApiError } from '@/api/problem';
import type { Me } from '@/api/schema';
import { OtherPersonModal } from './OtherPersonModal';
import { SessionContext, type Session } from './session-context';
import { armSessionExpiry, reportUnauthenticated } from './expired';

const ME = '/api/v1/me';

/** A 401 means signed out; any other failure means we don't know. */
function meansUnavailable(error: unknown): boolean {
  if (error === null || error === undefined) return false;
  return !(isApiError(error) && error.status === 401);
}

/**
 * Whom the page was opened for: the first one signed in here, for as long as it
 * is loaded. `left` once someone else is, for good, as their answers may be
 * among this page's by then.
 */
function useOpenedFor(user: Me['user'] | null, readAgain: () => void) {
  const [person, setPerson] = useState(user);
  const [left, setLeft] = useState(false);
  if (user !== null && person === null) setPerson(user);
  if (user !== null && person !== null && user.id !== person.id && !left) setLeft(true);

  const id = person?.id;
  useLayoutEffect(() => {
    if (id === undefined) return undefined;
    setOpenedFor({
      user: id,
      onUserChanged: readAgain,
      onSessionEnded: reportUnauthenticated,
    });
    return () => setOpenedFor(null);
  }, [id, readAgain]);
  return left ? person : null;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  // Read again whenever the window comes back: another tab may have signed in,
  // as someone else too, and a role may have been given or taken.
  const query = $api.useQuery('get', ME, undefined, {
    refetchOnWindowFocus: 'always',
    refetchOnReconnect: (me) => meansUnavailable(me.state.error),
  });

  const { refetch } = query;
  const retry = useCallback(() => void refetch(), [refetch]);

  const me = query.data ?? null;
  const error = query.error ?? null;

  const session = useMemo<Session>(() => {
    if (me !== null) return { status: 'signed-in', me };
    if (meansUnavailable(error)) {
      return { status: 'unavailable', error: toApiError(error), retry };
    }
    if (error !== null) return { status: 'signed-out' };
    return { status: 'loading' };
  }, [me, error, retry]);

  useEffect(() => {
    armSessionExpiry(session.status === 'signed-in');
  }, [session.status, query.dataUpdatedAt]);

  const leftBy = useOpenedFor(me?.user ?? null, retry);

  if (leftBy !== null) return <OtherPersonModal openedFor={leftBy.username} />;
  return <SessionContext value={session}>{children}</SessionContext>;
}
