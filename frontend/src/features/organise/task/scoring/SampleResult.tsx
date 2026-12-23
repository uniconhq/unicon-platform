import type { QueryView } from '@/api/query';
import type { ShowPreview } from '@/api/schema';
import { listed } from '@/lib/listed';
import { BodyText } from '@/ui/BodyText';
import { StatusBadge } from '@/ui/StatusBadge';
import tableClasses from '@/ui/table.module.css';
import { FACTS } from './formula-scope';
import type { Scoring } from './use-scoring';
import classes from '../task.module.css';

/** What each run would give, made up by the server, and what else a value can read. */
export function SampleResult({
  scoring: { rows, outputs, repeated },
  titles,
  preview,
}: {
  scoring: Scoring;
  titles: ReadonlyMap<string, string>;
  preview: QueryView<ShowPreview>;
}) {
  // Each run's made-up outputs, by name, in the runs' order.
  const sample = preview.state === 'ready' ? preview.data.sample : [];
  // What the table does not show: every column, while it has no run.
  const also = rows.length === 0 ? [...outputs, ...repeated] : repeated;
  return (
    <>
      {rows.length === 0 ? (
        <BodyText>
          No runs yet, so a submission gives nothing until the runs have a row.
        </BodyText>
      ) : (
        <div className={tableClasses.scroll}>
          <table className={classes.runs} aria-label="A sample result">
            <thead>
              <tr>
                <th>Run</th>
                {outputs.map((column) => (
                  <th key={column.name}>
                    {column.title ?? column.name}
                    <div className={classes.columnKind}>
                      {column.kind}
                      {column.unit === null ? '' : ` · ${column.unit}`}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={row.id}>
                  <th>{row.title}</th>
                  {outputs.map((column) => {
                    const given = sample[index]?.[column.name];
                    return (
                      <td key={column.name}>
                        {typeof given === 'object' ? (
                          <StatusBadge outcome={given} />
                        ) : (
                          given
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {also.length > 0 && (
        <BodyText size="sm">
          {`Every run also gives ${listed(also.map((column) => column.title ?? titles.get(column.name) ?? column.name))}.`}
        </BodyText>
      )}
      <BodyText size="sm">A value can also read:</BodyText>
      <ul className={classes.facts} aria-label="What a value can also read">
        {FACTS.map((fact) => (
          <li key={fact.name}>
            <code>{fact.name}</code>: {fact.line}
          </li>
        ))}
      </ul>
    </>
  );
}
