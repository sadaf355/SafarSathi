/** Says why an answer came from the built-in reasoning when it would normally be
 * AI-written (the daily AI limit is spent), so a downgrade is never silent.
 * Renders nothing for an ordinary answer. */
export function AiNotice({ notice }: { notice?: string | null }) {
  if (!notice) return null;
  return (
    <p role="status" className="text-xs font-medium text-ink-muted sm:pl-14">
      <span aria-hidden="true">ⓘ </span>
      {notice}
    </p>
  );
}
