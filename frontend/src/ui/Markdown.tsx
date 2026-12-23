import { useMemo } from 'react';
import { Typography } from '@mantine/core';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { publicPathOf, taskFileHref, type TaskWhere } from '@/lib/task-pictures';
import { OutLink } from './OutLink';
import classes from './Markdown.module.css';
import tableClasses from './table.module.css';

const NONE_STAGED: ReadonlyMap<string, string> = new Map();

function external(href: string | undefined): boolean {
  return href !== undefined && /^[a-z][a-z0-9+.-]*:/i.test(href);
}

/**
 * Headings go one level down, since the page keeps its own h1. Only a task's
 * own `public/` pictures are drawn; any other image is a link, so reading a
 * statement fetches nothing from a host its author picked.
 */
function componentsFor(
  task: TaskWhere | null,
  staged: ReadonlyMap<string, string>,
): Components {
  /** Where the task serves its own `public/` file; null for any other address. */
  const own = (target: string): string | null => {
    const parts = publicPathOf(target);
    const waiting = parts === null ? undefined : staged.get(parts.join('/'));
    return waiting ?? (task === null ? null : taskFileHref(task, target));
  };
  return {
    h1: 'h2',
    h2: 'h3',
    h3: 'h4',
    h4: 'h5',
    h5: 'h6',
    table: ({ children }) => (
      <div className={tableClasses.scroll}>
        <table>{children}</table>
      </div>
    ),
    a: ({ href, children }) => {
      if (href === undefined) return <span>{children}</span>;
      const file = own(href);
      return (
        <OutLink href={file ?? href} newTab={file !== null || external(href)}>
          {children}
        </OutLink>
      );
    },
    img: ({ src, alt }) => {
      const target = typeof src === 'string' ? src : undefined;

      const picture = target === undefined ? null : own(target);
      if (picture !== null) {
        return (
          <img
            src={picture}
            alt={alt ?? ''}
            loading="lazy"
            className={classes.picture}
          />
        );
      }
      const text = alt !== undefined && alt !== '' ? alt : target;
      return target === undefined ? (
        <span>{text}</span>
      ) : (
        <OutLink href={target} newTab>
          {text}
        </OutLink>
      );
    },
  };
}

/**
 * Raw HTML is left out, never run, since the author is not the reader.
 * `staged` draws pictures not saved yet, as the statement editor previews them.
 */
export function Markdown({
  children,
  task,
  staged = NONE_STAGED,
}: {
  children: string;
  task?: TaskWhere;
  staged?: ReadonlyMap<string, string>;
}) {
  const org = task?.org;
  const contest = task?.contest;
  const name = task?.task;
  const components = useMemo(
    () =>
      componentsFor(
        org === undefined || contest === undefined || name === undefined
          ? null
          : { org, contest, task: name },
        staged,
      ),
    [org, contest, name, staged],
  );
  return (
    <Typography>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components} skipHtml>
        {children}
      </ReactMarkdown>
    </Typography>
  );
}
