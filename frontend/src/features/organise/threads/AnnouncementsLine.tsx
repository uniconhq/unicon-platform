import type { QueryView } from '@/api/query';
import { Line } from '../shared/Line';

export function AnnouncementsLine({ view }: { view: QueryView<{ title: string }[]> }) {
  return (
    <Line
      view={view}
      say={(posted) => {
        const latest = posted.at(-1);
        return latest === undefined
          ? 'Nothing posted yet.'
          : `${String(posted.length)} posted; the latest is “${latest.title}”.`;
      }}
    />
  );
}
