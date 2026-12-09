import classes from './LogText.module.css';

/** A text a step wrote, such as a log, shown as it wrote it. */
export function LogText({ title, text }: { title: string; text: string }) {
  return (
    <pre className={classes.pre} aria-label={title} tabIndex={0}>
      {text}
    </pre>
  );
}
