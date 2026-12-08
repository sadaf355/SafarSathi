import axe from 'axe-core';

/** Runs axe-core over an element and returns readable violation lines (empty = clean).
 *
 * Two rules are off, for reasons that make the result honest rather than weaker:
 * - `color-contrast` needs real layout and painting, which jsdom does not have, so it
 *   cannot be evaluated here. Contrast is checked by hand (check in a browser).
 * - `region` flags content outside a landmark, which is always true for a component
 *   rendered on its own; the app shell supplies the landmarks.
 * Everything else, including names/labels, roles, ARIA validity, list and heading
 * structure and focusable-element rules, runs. */
export async function a11yViolations(root: Element = document.body): Promise<string[]> {
  // jsdom has no canvas; one of axe's icon-font probes asks for a 2D context and
  // jsdom logs "not implemented" noise for it. Answering "none" is what it expects.
  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof getContext;
  let results;
  try {
    results = await axe.run(root as HTMLElement, {
      rules: { 'color-contrast': { enabled: false }, region: { enabled: false } },
    });
  } finally {
    HTMLCanvasElement.prototype.getContext = getContext;
  }
  return results.violations.map((v) => `${v.id} (${v.impact}): ${v.help} -> ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`);
}
