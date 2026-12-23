import type { Written } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Notes } from '../../shared/SaveAnswer';
import { shortVersion } from './short-version';

export function SavedVersion({ version, notes }: Written) {
  return (
    <>
      <BodyText>
        Saved as version <code>{shortVersion(version)}</code>.
      </BodyText>
      <Notes label="About the leaderboards:" notes={notes} />
    </>
  );
}
