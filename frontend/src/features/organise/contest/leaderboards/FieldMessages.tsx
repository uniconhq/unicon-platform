import { BodyText } from '@/ui/BodyText';

export function FieldMessages({ messages }: { messages: readonly string[] }) {
  if (messages.length === 0) return null;
  return (
    <div role="alert">
      {messages.map((message) => (
        <BodyText key={message}>{message}</BodyText>
      ))}
    </div>
  );
}
