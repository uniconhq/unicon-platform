import type { ReactNode } from 'react';
import type { QueryView } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { Loaded } from '@/ui/feedback/Loaded';

/** A hub card's line, with the one loading and failure pattern cards share. */
export function Line<T>({
  view,
  say,
}: {
  view: QueryView<T>;
  say: (data: T) => ReactNode;
}) {
  return (
    <Loaded view={view} compact>
      {(data) => <BodyText>{say(data)}</BodyText>}
    </Loaded>
  );
}
