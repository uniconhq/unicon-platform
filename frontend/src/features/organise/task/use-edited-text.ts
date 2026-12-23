import { useState } from 'react';

/**
 * A text being changed over the one the server holds, `read` with the `token`
 * a save of it presents. A newer read replaces what is typed only when nothing
 * was typed since the last one or since `written`, the text the last save here
 * wrote. A read that says the same as either gives its token alone, and
 * anyone else's text waits for the save, to be met there as a conflict.
 */
export function useEditedText<Read extends { token: string | null }>(
  read: Read,
  textOf: (read: Read) => string,
  written: string | null,
) {
  const [base, setBase] = useState(read);
  const [text, setText] = useState(() => textOf(read));
  if (read.token !== base.token) {
    const now = textOf(read);
    const untouched = text === textOf(base) || text === written;
    if (untouched || now === textOf(base) || now === written) setBase(read);
    if (untouched) setText(now);
  }
  return {
    base,
    text,
    setText,
    changed: text !== textOf(base) && text !== written,
  };
}
