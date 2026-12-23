import { describe, expect, it } from 'vitest';
import { act, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { renderWithProviders } from '@/test/render';
import { SessionProvider } from '@/session';
import { AppShell } from './AppShell';

function renderShell(page: React.ReactNode) {
  return renderWithProviders(
    <MemoryRouter>
      <SessionProvider>
        <AppShell>{page}</AppShell>
      </SessionProvider>
    </MemoryRouter>,
  );
}

describe('AppShell', () => {
  it('renders the lockup, the breadcrumb and the page, with no sidebar', async () => {
    renderShell(<p>page content</p>);

    expect(await screen.findByText('unicon')).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Sections' })).toBeNull();
    expect(screen.getAllByRole('navigation')).toHaveLength(1);
    expect(screen.getByText('page content')).toBeInTheDocument();
  });

  it('says the browser is offline for as long as it is', async () => {
    renderShell(<p>page content</p>);
    await screen.findByText('unicon');
    expect(screen.queryByText(/You are offline/)).toBeNull();

    act(() => void window.dispatchEvent(new Event('offline')));
    expect(screen.getByText(/You are offline/)).toHaveTextContent(
      'What you send goes when the connection is back; the deadline still counts.',
    );
    act(() => void window.dispatchEvent(new Event('online')));
    expect(screen.queryByText(/You are offline/)).toBeNull();
  });

  it('starts the tab order with a way past the navigation', async () => {
    renderShell(<p>page content</p>);

    const skip = await screen.findByRole('link', { name: 'Skip to content' });
    expect(skip).toHaveAttribute('href', '#main');
    expect(document.getElementById('main')).toContainElement(
      screen.getByText('page content'),
    );
  });
});
