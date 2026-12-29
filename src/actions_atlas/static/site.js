/* Actions Atlas reference site: theme, copy buttons, catalog search, sidebar, input filters. */
(() => {
  'use strict';

  const THEME_KEY = 'actions-atlas-theme';
  const SIDEBAR_KEY = 'actions-atlas-sidebar-scroll';

  const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const escapeHtml = (text) => String(text).replace(/[&<>"']/g, (c) => ESCAPES[c]);

  /** Lower-cases text and turns `-`, `_`, `/`, `.` and whitespace into single spaces, keeping every position. */
  const fold = (text) => String(text).toLowerCase().replace(/[-_/.\s]/g, ' ');

  /** The words of a typed query, folded; a match needs every one of them, in any order. */
  const queryWords = (query) => fold(query).split(' ').filter(Boolean);

  /** Whether the folded `text` holds every word. */
  const matchesAll = (text, words) => words.every((word) => fold(text).includes(word));

  /** Wraps the first occurrence of each query word in <mark>, escaping everything. */
  const highlight = (text, words) => {
    const folded = fold(text);
    const ranges = words
      .map((word) => [folded.indexOf(word), word.length])
      .filter(([at]) => at >= 0)
      .map(([at, length]) => [at, at + length])
      .sort((a, b) => a[0] - b[0]);
    const merged = [];
    ranges.forEach(([start, end]) => {
      const last = merged[merged.length - 1];
      if (last && start <= last[1]) last[1] = Math.max(last[1], end);
      else merged.push([start, end]);
    });
    let html = '';
    let from = 0;
    merged.forEach(([start, end]) => {
      html += `${escapeHtml(text.slice(from, start))}<mark>${escapeHtml(text.slice(start, end))}</mark>`;
      from = end;
    });
    return html + escapeHtml(text.slice(from));
  };

  /** Toggles an expandable control and the element it controls through aria attributes. */
  const setExpanded = (control, open) => {
    control.setAttribute('aria-expanded', String(open));
    const target = document.getElementById(control.getAttribute('aria-controls'));
    if (target) target.hidden = !open;
  };

  /* ---------- Theme ---------- */

  /** Keeps every theme button pressed while the dark theme is on; its name never changes. */
  const syncThemeButtons = () => {
    document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
      button.setAttribute('aria-pressed', String(document.documentElement.getAttribute('data-theme') === 'dark'));
    });
  };

  /** Flips light and dark, remembering the choice where storage is allowed. */
  const toggleTheme = () => {
    const root = document.documentElement;
    const next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    try { localStorage.setItem(THEME_KEY, next); } catch (_) { /* storage may be blocked */ }
    syncThemeButtons();
  };

  /* ---------- Copy buttons ---------- */

  /** Copies text with the clipboard API, falling back to a hidden textarea. */
  const copyText = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.cssText = 'position:fixed;opacity:0';
      document.body.appendChild(area);
      area.select();
      let done = false;
      try { done = document.execCommand('copy'); } catch (_) { done = false; }
      area.remove();
      return done;
    }
  };

  /** Copies the visible text of a code block (collapsed optional lines are left out). */
  const copyCode = async (button) => {
    const source = document.getElementById(button.dataset.copy);
    if (!source) return;
    const clone = source.cloneNode(true);
    clone.querySelectorAll('[hidden]').forEach((node) => node.remove());
    const text = clone.textContent;
    // A snippet that ends in a block scalar loses its last line break when the text has none.
    const ok = await copyText(text.endsWith('\n') ? text : `${text}\n`);
    const label = button.querySelector('.label');
    button.dataset.state = ok ? 'copied' : 'failed';
    if (label) label.textContent = ok ? 'Copied' : 'Copy failed';
    clearTimeout(button.resetTimer);
    button.resetTimer = setTimeout(() => {
      button.dataset.state = '';
      if (label) label.textContent = 'Copy';
    }, 1600);
  };

  /** Shows or hides the commented optional inputs of a usage snippet. */
  const toggleOptionalInputs = (button) => {
    const open = button.getAttribute('aria-expanded') !== 'true';
    button.setAttribute('aria-expanded', String(open));
    document.querySelectorAll(`#${button.getAttribute('aria-controls')} .opt`).forEach((node) => { node.hidden = !open; });
    const label = button.querySelector('.label');
    if (label) label.textContent = `${open ? 'Hide' : 'Show'} optional inputs (${button.dataset.count})`;
  };

  /* ---------- Catalog search ---------- */

  /** Wires the catalog search box: filtering, highlighting, counts and the empty state. */
  const initCatalog = (root) => {
    const input = root.querySelector('.search-box input');
    if (!input) return;
    const clearButton = root.querySelector('.search-box [data-clear]');
    const status = root.querySelector('.cat-status');
    const empty = root.querySelector('.empty');
    const emptyTerm = root.querySelector('[data-empty-term]');
    const rows = Array.from(root.querySelectorAll('.cat-row'));
    const groups = Array.from(root.querySelectorAll('[data-cat-group]'));
    const sections = Array.from(root.querySelectorAll('.cat-section'));

    const visibleIn = (container) => container.querySelectorAll('.cat-row:not([hidden])').length;

    const filterRows = (words) => {
      rows.forEach((row) => {
        const haystack = `${row.dataset.name} ${row.dataset.desc || ''} ${row.dataset.inputs || ''}`;
        row.hidden = words.length > 0 && !matchesAll(haystack, words);
        const name = row.querySelector('[data-hl-name]');
        const prefix = row.dataset.prefix ? `<span class="pre">${escapeHtml(row.dataset.prefix)}</span>` : '';
        if (name) name.innerHTML = prefix + highlight(row.dataset.short, words);
        const desc = row.querySelector('[data-hl-desc]');
        if (desc && row.dataset.desc) desc.innerHTML = highlight(row.dataset.desc, words);
      });
    };

    const updateCounts = (query) => {
      groups.forEach((group) => { group.hidden = query !== '' && visibleIn(group) === 0; });
      sections.forEach((section) => {
        const shown = visibleIn(section);
        section.hidden = query !== '' && shown === 0;
        const count = section.querySelector('[data-section-count]');
        if (count) count.textContent = query ? `${shown} match${shown === 1 ? '' : 'es'}` : count.dataset.total;
      });
    };

    const updateStatus = (query, term, shown) => {
      if (clearButton) clearButton.hidden = query === '';
      if (empty) empty.hidden = !(query && shown === 0);
      if (emptyTerm) emptyTerm.textContent = term;
      if (!status) return;
      if (!query) status.textContent = `${rows.length} items listed · names, descriptions and input names are searchable`;
      else if (shown === 0) status.textContent = `No results for “${term}”`;
      else status.textContent = `${shown} of ${rows.length} listed items match “${term}”`;
    };

    const apply = () => {
      const term = input.value.trim();
      const words = queryWords(term);
      const query = words.join(' ');
      filterRows(words);
      updateCounts(query);
      updateStatus(query, term, visibleIn(root));
    };

    input.addEventListener('input', apply);
    input.addEventListener('keydown', (e) => { if (e.key === 'Escape' && input.value) { input.value = ''; apply(); } });
    root.addEventListener('click', (e) => {
      if (!e.target.closest('[data-clear]')) return;
      input.value = '';
      apply();
      input.focus();
    });
    try {
      const initial = new URLSearchParams(window.location.search).get('q');
      if (initial) input.value = initial;
    } catch (_) { /* URL access may be blocked in a sandbox */ }
    apply();
  };

  /** Focuses the search field on "/" unless the reader is already typing. */
  const focusSearchOnSlash = (e) => {
    if (e.key !== '/' || e.metaKey || e.ctrlKey) return;
    const tag = (document.activeElement && document.activeElement.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA') return;
    const field = document.querySelector('[data-catalog] .search-box input, .sb-filter input');
    if (field) { e.preventDefault(); field.focus(); }
  };

  /* ---------- Sidebar ---------- */

  /** Filters the sidebar tree by name, opening the folders and hiding the titles left without a match. */
  const initSidebarFilter = (input) => {
    const nav = input.closest('.sidebar');
    const items = Array.from(nav.querySelectorAll('li[data-name]'));
    const emptyMessage = nav.querySelector('.sb-empty');
    input.addEventListener('input', () => {
      const words = queryWords(input.value);
      const query = words.join(' ');
      let shown = 0;
      items.forEach((item) => {
        const hit = !query || matchesAll(item.dataset.name, words);
        item.hidden = !hit;
        if (hit) shown += 1;
      });
      nav.querySelectorAll('li.sb-folder-item').forEach((folder) => {
        const list = folder.querySelector('.sb-sub');
        const anyVisible = list && list.querySelector('li[data-name]:not([hidden])');
        folder.hidden = query !== '' && !anyVisible;
        if (query && anyVisible) setExpanded(folder.querySelector('.sb-folder'), true);
      });
      nav.querySelectorAll('.sb-title').forEach((title) => {
        const list = title.nextElementSibling;
        title.hidden = query !== '' && !list.querySelector('li[data-name]:not([hidden])');
      });
      if (emptyMessage) emptyMessage.hidden = !(query && shown === 0);
    });
  };

  /** Opens or closes the sidebar menu of the narrow layout. */
  const setMenu = (column, open) => {
    column.classList.toggle('is-open', open);
    const button = column.querySelector('[data-menu]');
    button.setAttribute('aria-expanded', String(open));
    const label = button.querySelector('.label');
    if (label) label.textContent = open ? 'Close' : 'Menu';
    return button;
  };

  /** Keeps the sidebar scroll position across page loads and shows the current page's entry. */
  const keepSidebarScroll = () => {
    const nav = document.querySelector('.sidebar');
    if (!nav) return;
    const home = nav.querySelector('.sb-repo');
    // Sites on one origin (GitHub Pages project sites) share sessionStorage, so the key holds the site path.
    const key = `${SIDEBAR_KEY}:${home ? new URL(home.href, window.location.href).pathname : ''}`;
    let saved = null;
    try { saved = sessionStorage.getItem(key); } catch (_) { /* storage may be blocked */ }
    if (saved !== null) nav.scrollTop = Number(saved);
    revealCurrent(nav);
    const save = () => {
      try { sessionStorage.setItem(key, String(Math.round(nav.scrollTop))); } catch (_) { /* storage may be blocked */ }
    };
    nav.addEventListener('scroll', save, { passive: true });
    window.addEventListener('pagehide', save);
  };

  /** Whether `item` lies fully inside the visible part of the scrollable `box`. */
  const isShownIn = (box, item) => {
    const outer = box.getBoundingClientRect();
    const inner = item.getBoundingClientRect();
    return inner.top >= outer.top && inner.bottom <= outer.bottom;
  };

  /** Brings the entry of the current page into view, leaving the scroll alone when it already is. */
  const revealCurrent = (nav) => {
    const current = nav.querySelector('[aria-current]');
    if (current && !isShownIn(nav, current)) centerIn(nav, current);
  };

  /** Scrolls only `box` (never the page) so that `item` sits in its middle. */
  const centerIn = (box, item) => {
    const offset = item.getBoundingClientRect().top - box.getBoundingClientRect().top;
    box.scrollTop += offset - (box.clientHeight - item.offsetHeight) / 2;
  };

  /* ---------- Input filters ---------- */

  /** Wires the filter, type radios and groups of a long inputs table. */
  const initInputsFilter = (root) => {
    const text = root.querySelector('.ifilter input[type="search"]');
    const radios = Array.from(root.querySelectorAll('.ifilter input[type="radio"]'));
    const rows = Array.from(root.querySelectorAll('.prow[data-name]'));
    const groups = Array.from(root.querySelectorAll('[data-igroup]'));
    const status = root.querySelector('.istatus');
    const empty = root.querySelector('.iempty');

    const apply = () => {
      const words = queryWords(text.value);
      const query = words.join(' ');
      const checked = radios.find((r) => r.checked);
      const type = checked ? checked.value : 'all';
      const filtering = query !== '' || type !== 'all';
      rows.forEach((row) => {
        row.hidden = !((!query || matchesAll(row.dataset.name, words)) && (type === 'all' || row.dataset.type === type));
      });
      groups.forEach((group) => {
        const shown = Array.from(group.querySelectorAll('.prow[data-name]')).filter((r) => !r.hidden).length;
        group.hidden = filtering && shown === 0;
        const count = group.querySelector('[data-gcount]');
        if (count) count.textContent = filtering ? `${shown} of ${count.dataset.total}` : count.dataset.total;
        if (filtering && shown > 0) setExpanded(group.querySelector('.igroup-head'), true);
      });
      const shownTotal = rows.filter((r) => !r.hidden).length;
      if (status) status.textContent = `Showing ${shownTotal} of ${root.dataset.total} inputs`;
      if (empty) empty.hidden = shownTotal !== 0;
    };

    text.addEventListener('input', apply);
    radios.forEach((radio) => radio.addEventListener('change', apply));
    root.addEventListener('click', (e) => {
      const head = e.target.closest('.igroup-head');
      if (head) { setExpanded(head, head.getAttribute('aria-expanded') !== 'true'); return; }
      if (e.target.closest('[data-ireset]')) {
        text.value = '';
        if (radios[0]) radios[0].checked = true;
        apply();
        text.focus();
      }
    });
    apply();
  };

  /* ---------- Event routing ---------- */

  /** Handles clicks on expandable controls (optional inputs, menus). */
  const handleToggleClick = (target) => {
    const optional = target.closest('[data-opt-toggle]');
    if (optional) { toggleOptionalInputs(optional); return; }
    const menu = target.closest('[data-menu]');
    if (menu) {
      const column = menu.closest('.sb-col');
      const open = !column.classList.contains('is-open');
      setMenu(column, open);
      if (open) {
        revealCurrent(column.querySelector('.sidebar'));
        const first = column.querySelector('.sb-filter input, .sb-link');
        if (first) first.focus({ preventScroll: true });
      }
      return;
    }
    const tocLink = target.closest('.mtoc a');
    if (tocLink) tocLink.closest('details').open = false;
  };

  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-theme-toggle]')) { toggleTheme(); return; }
    const copy = e.target.closest('[data-copy]');
    if (copy) { copyCode(copy); return; }
    const folder = e.target.closest('.sb-folder');
    if (folder) { setExpanded(folder, folder.getAttribute('aria-expanded') !== 'true'); return; }
    handleToggleClick(e.target);
  });

  document.addEventListener('keydown', (e) => {
    focusSearchOnSlash(e);
    if (e.key !== 'Escape') return;
    const column = e.target.closest && e.target.closest('.sb-col.is-open');
    if (column) setMenu(column, false).focus();
  });

  syncThemeButtons();
  document.querySelectorAll('[data-catalog]').forEach(initCatalog);
  document.querySelectorAll('.sb-filter input').forEach(initSidebarFilter);
  document.querySelectorAll('[data-ifilter]').forEach(initInputsFilter);
  keepSidebarScroll();
})();
