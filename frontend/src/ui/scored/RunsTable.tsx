import type { ReactNode } from 'react';
import tableClasses from '@/ui/table.module.css';
import classes from './scored.module.css';

export type RunColumn<Run> = { title: string; cell: (run: Run) => ReactNode };

export function RunsTable<Run>({
  group,
  runs,
  columns,
  keyOf,
}: {
  group: string;
  runs: Run[];
  columns: RunColumn<Run>[];
  keyOf: (run: Run) => string;
}) {
  return (
    <section aria-label={`Group ${group}`} className={classes.group}>
      <h4 className={classes.groupTitle}>{group}</h4>
      <div className={tableClasses.scroll}>
        <table className={`${tableClasses.table} ${tableClasses.compact}`}>
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column.title}>{column.title}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={keyOf(run)}>
                {columns.map((column) => (
                  <td key={column.title}>{column.cell(run)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
