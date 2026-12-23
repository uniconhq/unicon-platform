import { expect } from 'vitest';
import { waitFor, within } from '@testing-library/react';
import userEvent from './user-event';

/**
 * Sends what is in `box` with `send`, whose request the test never answers,
 * and types on: the answer would clear the words away, so none are taken.
 */
export async function expectNoWordsWhileSent(box: HTMLElement, send: HTMLElement) {
  const { value } = box as HTMLInputElement;
  expect(value).not.toBe('');
  await userEvent.click(send);
  await waitFor(() => expect(send).toHaveAttribute('data-loading', 'true'));
  await userEvent.type(box, ' and more');
  expect(box).toHaveValue(value);
}

/** Sends with `send`, which is never answered, and finds no way out of its dialog. */
export async function expectHeldWhileSent(dialog: HTMLElement, send: HTMLElement) {
  await userEvent.click(send);
  await waitFor(() => expect(send).toHaveAttribute('data-loading', 'true'));
  expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled();
  expect(within(dialog).queryByRole('button', { name: 'Close' })).toBeNull();
  await userEvent.keyboard('{Escape}');
  expect(dialog).toBeVisible();
}
