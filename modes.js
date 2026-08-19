/**
 * Left-rail navigation shared by page.html and every mode page.
 *
 * Kept in one file so adding a mode means adding a line here plus the html
 * file it points at — not editing five copies of the same markup.
 */

const MODES = [
  { name: 'Auto', href: 'auto.html' },
  { name: 'Strategy', href: 'strategy.html' },
  { name: 'Dials', href: 'dials.html' },
  { name: 'News', href: 'news.html' },
  { name: 'Memory', href: 'memory.html' },
  { name: 'Resources', href: 'resources.html' },
];

/** Last path segment, e.g. "auto.html" — "" at the root. */
const current = location.pathname.split('/').pop();

const nav = document.querySelector('.modes');

nav.insertAdjacentHTML(
  'beforeend',
  MODES.map(
    (m) =>
      `<a class="mode" href="${m.href}"${m.href === current ? ' aria-current="page"' : ''}>${m.name}</a>`,
  ).join(''),
);
