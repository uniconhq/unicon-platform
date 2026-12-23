import { Code, Group, Stack } from '@mantine/core';
import { Button } from '@/ui/Button';
import { SectionTitle } from '@/ui/SectionTitle';
import { BodyText } from '@/ui/BodyText';
import { toApiError } from '@/api/problem';
import { describeError } from '@/api/describe-error';

/**
 * What a page shows when something failed. Inside the shell, never a
 * full-page replacement, so the person keeps their navigation and their
 * drafts. The code underneath is for a support message.
 */
export function ErrorBlock({
  error,
  onRetry,
  compact = false,
  alert = false,
  heading = 'Couldn’t load',
}: {
  error: unknown;
  onRetry?: () => void;
  compact?: boolean;
  alert?: boolean;
  heading?: string;
}) {
  const apiError = toApiError(error);
  const { title, message } = describeError(apiError, heading);

  const block = compact ? (
    <>
      <BodyText tone="secondary">{title}</BodyText>
      <BodyText tone="secondary">{message}</BodyText>
      {onRetry !== undefined && (
        <Group gap={8}>
          <Button size="xs" variant="secondary" onClick={onRetry}>
            Try again
          </Button>
        </Group>
      )}
    </>
  ) : (
    <Stack gap="xs" align="flex-start" py="lg">
      <SectionTitle>{title}</SectionTitle>
      <BodyText>{message}</BodyText>
      <Code c="var(--unicon-text-secondary)" bg="transparent">
        {apiError.code}
        {apiError.status > 0 ? ` · ${String(apiError.status)}` : ''}
      </Code>
      {onRetry !== undefined && (
        <Button variant="secondary" onClick={onRetry}>
          Try again
        </Button>
      )}
    </Stack>
  );
  return alert ? <div role="alert">{block}</div> : block;
}
