import { useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { leaveFor } from '@/lib/leave';
import { forgetUnsaved } from '@/lib/unsaved';
import { armSessionExpiry } from './expired';
import { fetchForgejoUrl } from './forgejo';

// The proxy clears Forgejo's cookies and sends the browser to the front page.
const FORGEJO_SIGN_OUT = '/-/sign-out';

/**
 * Order matters: read the Forgejo URL before the cache goes. resetQueries, not
 * clear, so mounted reads drop the old person. Forgejo is signed out too, or
 * it would sign the next person straight back in. The page is loaded anew
 * either way, as one opened for this person is never anyone else's.
 */
export function useEndSession(): () => Promise<void> {
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  return async () => {
    armSessionExpiry(false);
    const forgejoUrl = await fetchForgejoUrl(queryClient);
    forgetUnsaved();
    await navigate('/');
    await queryClient.resetQueries();
    leaveFor(forgejoUrl === null ? '/' : `${forgejoUrl}${FORGEJO_SIGN_OUT}`);
  };
}
