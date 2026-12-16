export const FOCUSABLE_ELEMENT_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

/**
 * Returns keyboard-focusable elements inside a container in DOM order.
 *
 * @param {HTMLElement | null | undefined} container
 * @returns {HTMLElement[]}
 */
export function getFocusableElements(container) {
  if (!container || typeof container.querySelectorAll !== 'function') {
    return [];
  }
  const nodes = Array.from(container.querySelectorAll(FOCUSABLE_ELEMENT_SELECTOR));
  return nodes.filter((el) => {
    if (!el || el.disabled) return false;
    if (typeof el.getAttribute === 'function' && el.getAttribute('aria-hidden') === 'true') {
      return false;
    }
    return true;
  });
}

/**
 * Computes the next target element when handling Tab / Shift+Tab inside a modal dialog.
 *
 * @param {{
 *   container: HTMLElement | null | undefined,
 *   activeElement: Element | null | undefined,
 *   shiftKey: boolean
 * }} params
 * @returns {HTMLElement | null}
 */
export function getNextModalFocusTarget({ container, activeElement, shiftKey }) {
  const focusable = getFocusableElements(container);
  if (focusable.length === 0) {
    return container || null;
  }

  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const currentIndex = focusable.indexOf(activeElement);

  if (shiftKey) {
    if (currentIndex <= 0) {
      return last;
    }
    return focusable[currentIndex - 1];
  }

  if (currentIndex === -1 || currentIndex >= focusable.length - 1) {
    return first;
  }
  return focusable[currentIndex + 1];
}
