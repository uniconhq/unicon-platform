import { act, screen, within } from '@testing-library/react';
import { expect } from 'vitest';
import type { renderApp } from './render';
import userEvent from './user-event';

type Router = ReturnType<typeof renderApp>['router'];

const ASKED = { name: 'Leave without saving?' };

/** Leaves for another page, which asks first, naming `what` would be lost, and stays. */
export async function expectAskedToLeave(router: Router, what: string) {
  const { pathname } = router.state.location;
  await act(() => router.navigate('/'));
  const asking = await screen.findByRole('dialog', ASKED);
  expect(asking).toHaveTextContent(`${what} are not saved. Leaving loses them.`);
  await userEvent.click(within(asking).getByRole('button', { name: 'Stay' }));
  expect(router.state.location.pathname).toBe(pathname);
}

/** Leaves for another page at once, with nothing to lose. */
export async function expectLeavesAtOnce(router: Router) {
  await act(() => router.navigate('/'));
  expect(router.state.location.pathname).toBe('/');
  expect(screen.queryByRole('dialog', ASKED)).toBeNull();
}
