import { Button as MantineButton, VisuallyHidden } from '@mantine/core';
import {
  useId,
  type CSSProperties,
  type HTMLAttributes,
  type ReactNode,
  type Ref,
} from 'react';

const COLOR = {
  primary: 'var(--unicon-text-on-accent)',
  secondary: 'var(--unicon-text-body)',
  danger: 'var(--unicon-text-danger)',
};

/** Mantine's button variables, so its hover rule still fires. */
const OUTLINE = {
  '--button-bg': 'transparent',
  '--button-bd': '1px solid var(--unicon-border-strong)',
  '--button-hover': 'var(--unicon-hover)',
} as CSSProperties;

/**
 * Primary has dark ink because white text fails contrast on the pink. Danger is
 * an outline: the destructive step is inside the dialog, and red before it
 * teaches people to click through.
 *
 * A button does something; a link (PageLink, OutLink) goes somewhere. A card
 * or form has at most one primary, and no destructive button sits on a hub.
 * Actions are `sm`; `xs` is only for an action on one row of a list or table.
 *
 * A button the server says may not be used now (`refused`) is greyed but
 * not disabled, so the keyboard still reaches it, and it gives the server's
 * reason as its description and on hover; a click does nothing.
 */
export function Button({
  children,
  onClick,
  href,
  target,
  variant = 'primary',
  size = 'sm',
  disabled = false,
  loading = false,
  type = 'button',
  label,
  refused = null,
  ref,
  ...passed
}: {
  children: ReactNode;
  onClick?: () => void;
  href?: string;
  /** `_blank` opens a link in a new tab. */
  target?: '_blank';
  variant?: keyof typeof COLOR;
  size?: 'xs' | 'sm';
  disabled?: boolean;
  loading?: boolean;
  type?: 'button' | 'submit';
  /** A fuller name for a screen reader, when the text alone is one of many alike. */
  label?: string;
  /** Why it may not be used now, as the server words it; null when it may. */
  refused?: string | null;
  ref?: Ref<HTMLButtonElement>;
} & Omit<
  HTMLAttributes<HTMLButtonElement>,
  'children' | 'onClick' | 'color' | 'style' | 'className'
>) {
  const reason = useId();
  const off = refused !== null;
  const look = {
    'aria-label': label,
    disabled,
    loading,
    size,
    fw: 600,
    fz: 13,
    variant: variant === 'primary' ? 'filled' : 'default',
    style: variant === 'primary' ? undefined : OUTLINE,
    c: (disabled || off) && !loading ? undefined : COLOR[variant],
  } as const;

  if (href !== undefined)
    return (
      <MantineButton component="a" href={href} target={target} {...look}>
        {children}
      </MantineButton>
    );
  if (off)
    return (
      <>
        <MantineButton
          {...passed}
          ref={ref}
          type={type}
          onClick={(event) => event.preventDefault()}
          {...look}
          data-disabled
          aria-disabled
          aria-describedby={reason}
          title={refused}
        >
          {children}
        </MantineButton>
        <VisuallyHidden id={reason}>{refused}</VisuallyHidden>
      </>
    );
  return (
    <MantineButton {...passed} ref={ref} type={type} onClick={onClick} {...look}>
      {children}
    </MantineButton>
  );
}
