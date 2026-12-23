import type { Pipe } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { RadioGroup } from '@/ui/RadioGroup';
import { setLink } from '../draft/edit';
import classes from './panels.module.css';
import { PanelProblems, Part, RemoveButton } from './fields';
import type { PanelProps } from './panel';

/** One not written as a link says only that. */
export function LinkPanel({
  workflow,
  index,
  pipes,
  pins,
  change,
  select,
}: Omit<PanelProps, 'catalogue'> & {
  index: number;
  /** Every pipe the workflow's links make, from the last check. */
  pipes: readonly Pipe[];
}) {
  const link = workflow.links[index];
  if (link === undefined) return null;
  const problems = (
    <PanelProblems
      problems={pins.links.get(index) ?? []}
      label="Problems with this link"
    />
  );
  const remove = (
    <RemoveButton
      onClick={() => {
        change((values) => setLink(values, index, null));
        select(null);
      }}
    >
      Remove the link
    </RemoveButton>
  );
  if (link === null)
    return (
      <section className={classes.panel} aria-label="A link">
        <BodyText size="sm">
          This link is not written as a -&gt; b, or a &lt;-&gt; b for both ways.
        </BodyText>
        {problems}
        {remove}
      </section>
    );
  const { from, to } = link;
  const shown = pipes.filter((pipe) => pipe.link === index);
  return (
    <section
      className={classes.panel}
      aria-label={`The link between ${from} and ${to}`}
    >
      <RadioGroup
        label="Which way it runs"
        value={link.both ? 'both' : 'one'}
        options={[
          { value: 'one', label: `${from} to ${to}` },
          { value: 'back', label: `${to} to ${from}` },
          { value: 'both', label: 'Both ways' },
        ]}
        onChange={(chosen) =>
          change((values) =>
            setLink(
              values,
              index,
              chosen === 'back'
                ? { from: to, to: from, both: false }
                : { from, to, both: chosen === 'both' },
            ),
          )
        }
      />
      {problems}
      {shown.length > 0 && (
        <>
          <Part>Pipes</Part>
          <ul className={classes.detailList}>
            {shown.map((pipe) => (
              <li key={pipe.written + pipe.writer}>
                {pipe.writer} writes to <code>{pipe.written}</code>, and {pipe.reader}{' '}
                reads it from <code>{pipe.read}</code>.
              </li>
            ))}
          </ul>
        </>
      )}
      {remove}
    </section>
  );
}
