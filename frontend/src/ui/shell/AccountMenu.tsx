import { useState } from 'react';
import { Menu, UnstyledButton } from '@mantine/core';
import { Link, useLocation } from 'react-router';
import { unsavedForms } from '@/lib/unsaved';
import { Avatar } from '@/ui/Avatar';
import { Button } from '@/ui/Button';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { LeaveDialog } from '@/ui/LeaveGuard';
import {
  currentPath,
  forgejoPage,
  loginHref,
  useForgejoUrl,
  useLogout,
  useSession,
} from '@/session';
import classes from './AccountMenu.module.css';

/**
 * The account slot in the header. Signing in is a full-page navigation to the
 * backend, never a form: the app never sees a password or a token.
 *
 * There is no switch account item. Forgejo only accepts a logout as a POST
 * carrying its own CSRF token, so a link to /user/logout answers 404. The
 * dropdown is controlled rather than left to Mantine so that a refused sign-out
 * stays readable; Mantine closes a menu when an item is clicked, which would
 * take the reason with it.
 */
export function AccountMenu() {
  const session = useSession();
  const location = useLocation();
  const { signOut, clearError, pending, error } = useLogout();
  const [opened, setOpened] = useState(false);
  const [asking, setAsking] = useState(false);
  const forgejoUrl = useForgejoUrl();

  if (session.status === 'loading') return null;

  if (session.status === 'unavailable') {
    return <span className={classes.unknown}>Account unavailable</span>;
  }

  if (session.status === 'signed-out') {
    return (
      <Button href={loginHref(currentPath(location))} size="xs">
        Sign in
      </Button>
    );
  }

  const { user } = session.me;
  const label = user.name ?? user.username;

  const setOpen = (next: boolean) => {
    setOpened(next);
    if (!next && !pending) clearError();
  };

  return (
    <>
      <Menu
        opened={opened || error !== null}
        onChange={setOpen}
        position="bottom-end"
        width={240}
        withinPortal
      >
        <Menu.Target>
          <UnstyledButton className={classes.trigger} aria-label="Account menu">
            <Avatar src={user.avatar_url} name={label} size={24} />
            <span className={classes.username}>{user.username}</span>
          </UnstyledButton>
        </Menu.Target>
        <Menu.Dropdown>
          <Menu.Item component={Link} to="/account">
            Account
          </Menu.Item>
          <Menu.Item component="a" href={forgejoPage(forgejoUrl, '/user/settings')}>
            Forgejo
          </Menu.Item>
          <Menu.Item
            closeMenuOnClick={false}
            disabled={pending}
            onClick={() => {
              if (unsavedForms().size === 0) void signOut();
              else {
                setOpened(false);
                setAsking(true);
              }
            }}
          >
            Sign out
          </Menu.Item>
          {error !== null && (
            <div className={classes.signOutError} role="alert">
              <ErrorBlock error={error} compact heading="Couldn’t sign out" />
            </div>
          )}
        </Menu.Dropdown>
      </Menu>
      <LeaveDialog
        opened={asking}
        onStay={() => setAsking(false)}
        onLeave={() => {
          setAsking(false);
          void signOut();
        }}
      />
    </>
  );
}
