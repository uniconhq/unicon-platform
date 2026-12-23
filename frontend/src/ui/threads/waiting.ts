import type { Question } from '@/api/schema';
import { counted } from '@/lib/counted';

/**
 * From the asker's first message after the organisers last wrote; null once
 * the organisers wrote last.
 */
export function waitingSince(question: Question): string | null {
  const { messages } = question;
  const lastReply = messages.findLastIndex((message) => !message.from_asker);
  if (lastReply < 0) return question.asked_at;
  return (
    messages.slice(lastReply + 1).find((message) => message.from_asker)?.at ?? null
  );
}

export function waitedWords(ms: number): string {
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return 'under a minute';
  if (minutes < 60) return counted(minutes, 'minute');
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return counted(hours, 'hour');
  return counted(Math.floor(hours / 24), 'day');
}
