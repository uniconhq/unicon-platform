import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { ConfirmDialog } from './ConfirmDialog';

it('keeps its words while it fades away, though its caller has forgotten them', () => {
  // Without `env="test"`, so it fades as it does in a browser.
  const question = (asked: string | null) => (
    <MantineProvider>
      <ConfirmDialog
        opened={asked !== null}
        onClose={() => undefined}
        onConfirm={() => undefined}
        title={asked ?? ''}
        confirm={asked ?? 'Take back'}
      >
        <p>{asked === null ? null : 'Contestants see their scores.'}</p>
      </ConfirmDialog>
    </MantineProvider>
  );
  const { rerender } = render(question('Release results'));

  rerender(question(null));

  const button = screen.getByRole('button', { name: 'Release results', hidden: true });
  expect(button).toBeInTheDocument();
  expect(screen.getByText('Contestants see their scores.')).toBeInTheDocument();
  expect(screen.queryByText('Take back')).toBeNull();

  rerender(question('Take back'));
  expect(screen.queryByText('Release results')).toBeNull();
});
