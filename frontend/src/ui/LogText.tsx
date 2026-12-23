import classes from './LogText.module.css';

export function LogText({ title, text }: { title: string; text: string }) {
  return (
    <pre className={classes.pre} aria-label={title} tabIndex={0}>
      {text}
    </pre>
  );
}
