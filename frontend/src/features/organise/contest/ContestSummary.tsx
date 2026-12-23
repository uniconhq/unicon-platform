import { BodyText } from '@/ui/BodyText';
import { HubCard } from '@/ui/HubCard';
import { Loaded } from '@/ui/feedback/Loaded';
import { contestSectionPath } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { registrationSentence } from '../shared/ways';
import { VISIBILITY_CHOICES, teamsSentence } from './words';
import { useContestSettings } from '../shared/contest-settings';
import { Summary } from '../shared/Status';

/** The form holds this time in the organiser's own zone. */
function when(local: string): string {
  return local === '' ? 'Not set' : formatDateTime(local);
}

export function ContestSummary({ org, contest }: { org: string; contest: string }) {
  const view = useContestSettings(org, contest);
  return (
    <HubCard title="Settings" to={contestSectionPath(org, contest, 'settings')}>
      <Loaded view={view} compact>
        {(read) =>
          read === null ? (
            <BodyText>The settings cannot be read. Open them to fix them.</BodyText>
          ) : (
            <Summary
              label="The settings"
              items={[
                {
                  term: 'Schedule',
                  value: `${when(read.values.start)} to ${when(read.values.end)}`,
                },
                {
                  term: 'How people enter',
                  value: registrationSentence(read.values, read.defaults),
                },
                { term: 'Teams', value: teamsSentence(read.values) },
                {
                  term: 'Who sees it',
                  value:
                    VISIBILITY_CHOICES.find(
                      (one) => one.value === read.values.visibility,
                    )?.label ?? 'Not set',
                },
              ]}
            />
          )
        }
      </Loaded>
    </HubCard>
  );
}
