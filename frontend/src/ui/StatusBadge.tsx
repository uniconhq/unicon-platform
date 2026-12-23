import { Badge, useMantineTheme, useComputedColorScheme } from '@mantine/core';
import type { Outcome } from '@/api/schema';
import { lookOf, type Status } from './statuses';

/**
 * Squared so statuses stack into an even column; the label always ships with the colour.
 * A grading's or run's status, or an outcome's word in its colour.
 */
export function StatusBadge(props: { status: Status } | { outcome: Outcome }) {
  const theme = useMantineTheme();
  const scheme = useComputedColorScheme('dark');
  const look =
    'status' in props
      ? lookOf(props.status)
      : { label: props.outcome.word, colors: props.outcome.colour };
  const [bg, fg] = theme.other.status[look.colors][scheme];

  return (
    <Badge
      radius="xs"
      styles={{
        root: {
          backgroundColor: bg,
          color: fg,
          textTransform: 'none',
          // Cut short, one word reads as another: "GRAD…" is graded or grading.
          minWidth: 'max-content',
        },
        label: {
          fontFamily: theme.fontFamilyMonospace,
          fontSize: 11,
          fontWeight: 500,
          letterSpacing: 0,
        },
      }}
    >
      {look.label}
    </Badge>
  );
}
