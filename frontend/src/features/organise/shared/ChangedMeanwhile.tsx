import type { ApiError } from '@/api/problem';
import { BodyText } from '@/ui/BodyText';
import { Textarea } from '@/ui/Textarea';
import { AnswerPanel } from './SaveAnswer';

/** What the form's Save says while this is shown, as it then replaces their change. */
export const SAVE_OVER = 'Save yours over theirs';

/**
 * Someone else changed what a form edits after it was opened: what it says
 * `now`, to read or copy from before saving over it.
 */
export function ChangedMeanwhile({
  error,
  now,
}: {
  error: ApiError;
  now: { label: string; value: string; rows?: number }[];
}) {
  return (
    <AnswerPanel role="alert">
      <BodyText>{error.detail}</BodyText>
      {now.map(({ label, value, rows = 1 }) => (
        <Textarea
          key={label}
          label={label}
          value={value}
          rows={rows}
          readOnly
          onChange={() => {}}
        />
      ))}
      <BodyText tone="secondary">
        Nothing was saved, and your changes are still here. Cancel keeps theirs instead.
      </BodyText>
    </AnswerPanel>
  );
}
