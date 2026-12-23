import type { ReactNode } from 'react';
import { useNetwork } from '@mantine/hooks';
import { BodyText } from '@/ui/BodyText';
import { Header } from './Header';
import classes from './AppShell.module.css';

/** Reads and changes made while offline wait, and go once the browser is online again. */
function Offline() {
  const { online } = useNetwork();
  if (online) return null;
  return (
    <div role="alert" className={classes.offline}>
      <BodyText>
        You are offline. What you send goes when the connection is back; the deadline
        still counts.
      </BodyText>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className={classes.shell}>
      <a href="#main" className={classes.skip}>
        Skip to content
      </a>
      <Header />
      <Offline />
      <main id="main" tabIndex={-1} className={classes.content}>
        {children}
      </main>
    </div>
  );
}
