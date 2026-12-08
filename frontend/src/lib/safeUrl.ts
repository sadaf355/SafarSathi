/** Only plain http(s) links may be rendered as an `href`. Anything else
 * (`javascript:`, `data:`, protocol-relative) would run or misdirect on click, and
 * link targets from public data are not trusted. Defence in depth: the backend
 * already drops such links. */

const MAX_URL_LENGTH = 500;

/** Whitespace, control, zero-width and bidirectional-override characters. */
function isUnsafeCharCode(code: number): boolean {
  return (
    code <= 0x20 ||
    (code >= 0x7f && code <= 0x9f) ||
    (code >= 0x200b && code <= 0x200f) ||
    (code >= 0x202a && code <= 0x202e) ||
    (code >= 0x2066 && code <= 0x2069) ||
    code === 0xfeff
  );
}

export function isSafeHttpUrl(value: string | null | undefined): value is string {
  if (!value || value.length > MAX_URL_LENGTH) return false;
  for (let i = 0; i < value.length; i += 1) {
    if (isUnsafeCharCode(value.charCodeAt(i))) return false;
  }
  try {
    const url = new URL(value);
    return (url.protocol === 'http:' || url.protocol === 'https:') && !url.username && !url.password && url.hostname.length > 0;
  } catch {
    return false;
  }
}
