import { MantineProvider, Modal } from '@mantine/core';
import { QueryClientProvider } from '@tanstack/react-query';
import { render, type RenderResult } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import type { ReactElement, ReactNode } from 'react';
import { theme } from '@/theme/theme';
import { cssVariablesResolver } from '@/theme/css-variables';
import { routes } from '@/router';
import { createQueryClient } from '@/api/query-client';

export function renderWithProviders(ui: ReactElement): RenderResult {
  const queryClient = createQueryClient();

  function Providers({ children }: { children: ReactNode }) {
    return (
      <MantineProvider
        theme={theme}
        env="test"
        defaultColorScheme="dark"
        cssVariablesResolver={cssVariablesResolver}
      >
        <QueryClientProvider client={queryClient}>
          <Modal.Stack>{children}</Modal.Stack>
        </QueryClientProvider>
      </MantineProvider>
    );
  }

  return render(ui, { wrapper: Providers });
}

/** The whole app at one address: real routes, shell and session boot. */
export function renderApp(path: string): RenderResult & {
  router: ReturnType<typeof createMemoryRouter>;
} {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return { ...renderWithProviders(<RouterProvider router={router} />), router };
}
