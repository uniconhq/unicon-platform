import { describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import { renderWithProviders } from '@/test/render';
import { uniconTokens } from '@/theme/theme';
import { StatusBadge } from './StatusBadge';
import type { Status } from './statuses';

const EVERY: [Status, string][] = [
  ['skipped', 'NOT GIVEN'],
  ['system_error', 'SYSTEM ERROR'],
  ['queued', 'QUEUED'],
  ['dispatched', 'STARTING'],
  ['running', 'RUNNING'],
  ['done', 'GRADED'],
  ['cancelled', 'CANCELLED'],
  ['over_limit', 'OVER THE LIMIT'],
];

describe('StatusBadge', () => {
  it.each(EVERY)('always ships the label with the colour: %s', (status, label) => {
    renderWithProviders(<StatusBadge status={status} />);

    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it('shows an outcome by its word in its colour', () => {
    renderWithProviders(
      <>
        <StatusBadge outcome={{ word: 'accepted', colour: 'green' }} />
        <StatusBadge outcome={{ word: 'crashed', colour: 'red' }} />
      </>,
    );

    expect(screen.getByText('accepted').closest('.mantine-Badge-root')).toHaveStyle({
      backgroundColor: uniconTokens.status.green.dark[0],
    });
    expect(screen.getByText('crashed').closest('.mantine-Badge-root')).toHaveStyle({
      backgroundColor: uniconTokens.status.red.dark[0],
    });
  });
});
