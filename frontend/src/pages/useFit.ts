import { useEffect } from 'react';
import type { RefObject } from 'react';

/** The dashboard fits the window on desktop screens at least this wide. */
const DESKTOP = '(min-width: 1105px)';
/** Above the design (1) only the charts grow, up to this much. */
const MOST = 1.8;
/** The process charts grow into spare room in their card up to this height. */
const CHART_MOST = 150;

function overflows(): boolean {
  return document.documentElement.scrollHeight > window.innerHeight;
}

/** The largest size from `low` to `high` that still fits, or `low` when none does. */
function largest(root: HTMLElement, low: number, high: number): number {
  const style = document.documentElement.style;
  for (let step = 0; step < 9; step++) {
    const middle = (low + high) / 2;
    style.setProperty('--fit', middle.toFixed(3));
    void root.offsetHeight;
    if (overflows()) high = middle;
    else low = middle;
  }
  style.setProperty('--fit', low.toFixed(3));
  return low;
}

/** When the right column is taller, the process charts take the room left in the left card. */
function spare(root: HTMLElement) {
  const grid = root.querySelector('.case-charts');
  const section = grid?.parentElement;
  const charts = [...root.querySelectorAll<HTMLElement>('.case-chart')];
  const chart = charts[0]?.querySelector('svg');
  if (!grid || !section || !chart) return;
  // The section stretches to the bottom of its card; the room is what is left below the charts.
  const bottom = section.getBoundingClientRect().bottom - parseFloat(getComputedStyle(section).paddingBottom);
  const room = bottom - grid.getBoundingClientRect().bottom;
  const rows = new Set(charts.map((card) => card.offsetTop)).size;
  const extra = Math.min(room / rows, CHART_MOST - chart.getBoundingClientRect().height);
  if (extra > 1) document.documentElement.style.setProperty('--spare', `${Math.floor(extra)}px`);
}

/**
 * Sizes the dashboard to fill the window without scrolling (see dashboard.css). It measures
 * again when the window, the sidebar or the content changes.
 */
export function useFit(ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const style = document.documentElement.style;
    let frame = 0;

    function fit() {
      frame = 0;
      if (!root || !window.matchMedia?.(DESKTOP).matches) {
        root?.removeAttribute('data-fit');
        style.removeProperty('--fit');
        style.removeProperty('--spare');
        return;
      }
      style.setProperty('--spare', '0px');
      root.setAttribute('data-fit', 'on');
      style.setProperty('--fit', '0');
      if (overflows()) {
        // Even the smallest spacing is too tall: drop a few repeated details as well.
        root.setAttribute('data-fit', 'compact');
        largest(root, 0, 1);
      } else {
        largest(root, 0, MOST);
      }
      spare(root);
    }
    function later() {
      if (!frame) frame = requestAnimationFrame(fit);
    }

    fit();
    window.addEventListener('resize', later);
    const changes = new MutationObserver(later);
    changes.observe(root, { childList: true, subtree: true, characterData: true });
    const width = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(later);
    width?.observe(root.parentElement ?? root);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', later);
      changes.disconnect();
      width?.disconnect();
      style.removeProperty('--fit');
      style.removeProperty('--spare');
    };
  }, [ref]);
}
