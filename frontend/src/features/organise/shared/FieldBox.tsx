import type { ReactNode } from 'react';
import shared from './organise.module.css';

/** Marked so a link naming the field can find and focus it. */
export function FieldBox({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div data-field={name} className={shared.fieldBox}>
      {children}
    </div>
  );
}
