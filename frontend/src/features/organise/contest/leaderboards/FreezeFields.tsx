import type { DefinitionError } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Card } from '@/ui/Card';
import { Button } from '@/ui/Button';
import { RadioGroup } from '@/ui/RadioGroup';
import { Checkbox } from '@/ui/Checkbox';
import { FieldBox } from '../../shared/FieldBox';
import { TimeField } from '../../shared/fields';
import { SectionTitle } from '@/ui/SectionTitle';
import shared from '../../shared/organise.module.css';
import { hourBefore, type FreezeDraft } from './model';
import { messagesFor } from './field-refusals';
import { FieldMessages } from './FieldMessages';

export function FreezeFields({
  freeze,
  end,
  refused,
  disabled,
  locked,
  onChange,
}: {
  freeze: FreezeDraft;
  end: unknown;
  refused: readonly DefinitionError[];
  disabled: boolean;
  locked: boolean;
  onChange: (freeze: FreezeDraft) => void;
}) {
  const hour = hourBefore(end);
  const from = messagesFor('freeze.from', refused);
  const until = messagesFor('freeze.until', refused);
  return (
    <section aria-label="Freeze">
      <Card>
        <div className={shared.stack}>
          <SectionTitle>Freeze</SectionTitle>
          <BodyText tone="secondary">
            From the time you pick, leaderboards stop changing for contestants. They
            still see their own results. Everyone’s new results show when the freeze
            ends.
          </BodyText>
          {locked && (
            <BodyText>The freeze cannot be read. Set it again to replace it.</BodyText>
          )}
          <Checkbox
            label="Freeze the leaderboards near the end"
            checked={freeze.on}
            disabled={disabled}
            onChange={(on) => onChange({ ...freeze, on })}
          />
          {freeze.on && (
            <>
              <FieldBox name="freeze.from">
                <TimeField
                  label="Freeze from"
                  value={freeze.from}
                  width="lg"
                  disabled={disabled}
                  onChange={(next) => onChange({ ...freeze, from: next })}
                />
                <FieldMessages messages={from} />
                {!disabled && (
                  <Button
                    variant="secondary"
                    disabled={hour === ''}
                    onClick={() => onChange({ ...freeze, from: hour })}
                  >
                    An hour before the end
                  </Button>
                )}
              </FieldBox>
              <FieldBox name="freeze.until">
                <RadioGroup
                  label="Until"
                  value={freeze.untilManager ? 'organisers' : 'time'}
                  disabled={disabled}
                  error={until[0]}
                  options={[
                    { value: 'organisers', label: 'A manager ends it' },
                    { value: 'time', label: 'A time' },
                  ]}
                  onChange={(value) =>
                    onChange({ ...freeze, untilManager: value === 'organisers' })
                  }
                />
                {!freeze.untilManager && (
                  <TimeField
                    label="End the freeze at"
                    value={freeze.until}
                    width="lg"
                    disabled={disabled}
                    onChange={(next) => onChange({ ...freeze, until: next })}
                  />
                )}
              </FieldBox>
            </>
          )}
        </div>
      </Card>
    </section>
  );
}
