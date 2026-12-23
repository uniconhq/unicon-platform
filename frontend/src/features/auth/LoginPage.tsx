import { Navigate, useSearchParams } from 'react-router';
import { UniconLockup } from '@/ui/brand/UniconLockup';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group } from '@/ui/layout';
import { ApiError } from '@/api/problem';
import {
  CreateAccountLink,
  loginHref,
  safeNext,
  useForgejoUrl,
  useSession,
} from '@/session';
import { loginError } from './login-errors';
import classes from './LoginPage.module.css';

/**
 * One button, no form. Unicon has no password to check: the button is a
 * full-page navigation to the backend, which sends the browser to Forgejo. The
 * page also exists for deep links to land on, which is why it handles `?error=`
 * from the callback.
 */
export function LoginPage() {
  const [params] = useSearchParams();
  const session = useSession();
  const next = safeNext(params.get('next'));
  const refused = loginError(params.get('error'));
  const forgejoUrl = useForgejoUrl();

  if (session.status === 'signed-in') return <Navigate to={next} replace />;

  return (
    <div className={classes.page}>
      <UniconLockup size={40} />

      {refused !== null && (
        <ErrorBlock
          heading={refused.title}
          error={
            new ApiError({
              code: refused.code,
              status: 400,
              title: refused.title,
              detail: refused.message,
            })
          }
        />
      )}

      <Group gap={14} wrap="nowrap">
        <Button href={loginHref(next)}>
          {refused === null ? 'Sign in with Forgejo' : 'Try again'}
        </Button>
        <CreateAccountLink />
      </Group>

      <BodyText tone="secondary">
        You will sign in through{' '}
        {forgejoUrl === null ? 'Forgejo' : new URL(forgejoUrl).host}, where your account
        and the work you submit are kept.
      </BodyText>

      <BodyText tone="secondary">Unicon never sees your password.</BodyText>
    </div>
  );
}
