/* Actions Atlas reference site: theme, copy buttons, catalog search, sidebar, job graph, input filters. */
(() => {
  'use strict';

  const THEME_KEY = 'actions-atlas-theme';
  const SIDEBAR_KEY = 'actions-atlas-sidebar-scroll';
  const SVG_NS = 'http://www.w3.org/2000/svg';

  const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const escapeHtml = (text) => String(text).replace(/[&<>"']/g, (c) => ESCAPES[c]);

  /** Said in a popover about a handoff that rests on a guess. */
  const GUESS_NOTE = 'Only a possibility: the name or the run depends on a value known only when the workflow runs.';

  /** Returns markup for an icon defined in the page sprite. */
  const icon = (name) => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;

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

  /* ---------- Job graph ---------- */

  const graphState = new WeakMap(); // graph element -> { scale, data }
  const pinnedJob = new WeakMap(); // graph element -> pinned job id
  const shownJob = new WeakMap(); // graph element -> job whose edges are highlighted

  /** Reads the handoff data embedded next to a graph. */
  const readGraphData = (section) => {
    const empty = { edges: [], exits: [], entries: [] };
    const node = section.querySelector('script.gjson');
    try { return node ? JSON.parse(node.textContent) : empty; } catch (_) { return empty; }
  };

  /** Measures every card, keyed by job id, in graph (unzoomed) coordinates. */
  const measureCards = (graph, box, scale) => {
    const rectOf = (el) => {
      const r = el.getBoundingClientRect();
      return { l: (r.left - box.left) / scale, r: (r.right - box.left) / scale, t: (r.top - box.top) / scale, b: (r.bottom - box.top) / scale };
    };
    const cards = {};
    graph.querySelectorAll('.jobc[data-job]').forEach((card) => {
      const r = rectOf(card);
      cards[card.dataset.job] = { ...r, y: r.t + 20, y2: r.t + 44, col: Number(card.dataset.col) };
    });
    return { cards, rectOf };
  };

  /** Hands out vertical slots per gap so that parallel lines never share an x. */
  const makeSlots = () => {
    const counts = {};
    return (key) => { counts[key] = (counts[key] || 0) + 1; return counts[key]; };
  };

  const CORNER = 6;
  const MARKER_GAP = 2;
  const MARKER_POSITIONS = [0.5, 0.35, 0.65, 0.2, 0.8, 0.12, 0.88];

  /** Lane and marker sizes come from the page (custom properties set by the generator). */
  const readGeometry = (graph) => {
    const style = getComputedStyle(graph);
    const size = (name) => parseFloat(style.getPropertyValue(name)) || 0;
    return { lane: size('--lane-h'), laneFirst: size('--lane-first'), termLane: size('--term-lane-h'), file: size('--marker'), value: size('--marker-value') };
  };

  /** Path of an edge between adjacent columns: a smooth curve. */
  const curve = (x1, y1, x2, y2) => {
    const mid = (x2 - x1) / 2;
    return `M${x1} ${y1} C${x1 + mid} ${y1} ${x2 - mid} ${y2} ${x2} ${y2}`;
  };

  /** Path that leaves a card to the right, runs along `laneY`, and enters the target from the left. */
  const detour = (from, to, gapStart, gapEnd, laneY) => {
    const r = CORNER;
    const upward = laneY < from.y;
    const turnStart = upward ? -r : r;
    const turnEnd = upward ? r : -r;
    const downFrom = upward ? laneY + r : laneY - r;
    const rejoin = upward ? to.y - r : to.y + r;
    return `M${from.x} ${from.y} H${gapStart - r} Q${gapStart} ${from.y} ${gapStart} ${from.y + turnStart} V${downFrom} `
      + `Q${gapStart} ${laneY} ${gapStart + r} ${laneY} H${gapEnd - r} Q${gapEnd} ${laneY} ${gapEnd} ${laneY + turnEnd} `
      + `V${rejoin} Q${gapEnd} ${to.y} ${gapEnd + r} ${to.y} H${to.x}`;
  };

  /** Picks the point of `path` nearest its middle where a marker of `size` overlaps no placed one. */
  const markerSpot = (path, size, placed) => {
    const length = path.getTotalLength();
    const spots = MARKER_POSITIONS.map((fraction) => {
      const point = path.getPointAtLength(length * fraction);
      const room = Math.min(Infinity, ...placed.map((other) => Math.hypot(point.x - other.x, point.y - other.y) - (size + other.size) / 2));
      return { x: point.x, y: point.y, room };
    });
    return spots.find((spot) => spot.room >= MARKER_GAP) || spots.reduce((best, spot) => (spot.room > best.room ? spot : best));
  };

  /** Creates a handoff marker button on an edge, away from the markers already placed. */
  const addHandoffMarker = (graph, path, edge, geometry, placed) => {
    const files = edge.files || [];
    const values = edge.values || [];
    if (!files.length && !values.length) return;
    const size = files.length ? geometry.file : geometry.value;
    const spot = markerSpot(path, size, placed);
    placed.push({ x: spot.x, y: spot.y, size });
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `hmark ${files.length ? 'file' : 'value'}${edge.uncertain ? ' possible' : ''}`;
    button.innerHTML = icon(files.length ? 'file' : 'value');
    button.style.left = `${spot.x}px`;
    button.style.top = `${spot.y}px`;
    button.dataset.from = edge.from;
    button.dataset.to = edge.to;
    button.setAttribute('aria-haspopup', 'dialog');
    button.setAttribute('aria-expanded', 'false');
    const what = [...files.map((f) => `file ${f}`), ...values.map((v) => `value ${v}`)].join(', ');
    button.setAttribute('aria-label', `${edge.from} ${edge.uncertain ? 'may pass' : 'passes'} to ${edge.to}: ${what}`);
    graph.appendChild(button);
  };

  /** Draws the dependency edges between job cards and their handoff markers. */
  const drawNeeds = (graph, add, layout) => {
    const { cards, slotIn, padTop, geometry, data, placed } = layout;
    const needs = [];
    graph.querySelectorAll('.jobc[data-job]').forEach((card) => {
      [['needs', false], ['passes', true]].forEach(([attribute, indirect]) => {
        (card.dataset[attribute] || '').split(' ').filter(Boolean).forEach((n) => {
          if (cards[n]) needs.push(Object.assign([n, card.dataset.job], { indirect }));
        });
      });
    });
    const span = ([from, to]) => cards[to].col - cards[from].col;
    needs.filter((e) => span(e) > 1).sort((a, b) => span(a) - span(b)).forEach((e, lane) => { e.lane = lane; });
    needs.forEach((edge) => {
      const from = cards[edge[0]];
      const to = cards[edge[1]];
      const handoff = (data.edges || []).find((e) => e.from === edge[0] && e.to === edge[1]);
      let d;
      if (span(edge) <= 1) {
        d = curve(from.r, from.y, to.l, to.y);
      } else {
        const laneY = padTop - geometry.laneFirst - edge.lane * geometry.lane;
        const gapStart = from.r + 6 + slotIn(`out${from.r}`) * 8;
        const gapEnd = to.l - 6 - slotIn(`in${to.l}`) * 8;
        d = detour({ x: from.r, y: from.y }, { x: to.l, y: to.y }, gapStart, gapEnd, laneY);
      }
      const path = add('path', { d, 'data-from': edge[0], 'data-to': edge[1], ...(edge.indirect ? { class: 'passes' } : {}) });
      add('circle', { cx: from.r, cy: from.y, r: 3 });
      add('circle', { cx: to.l, cy: to.y, r: 3 });
      if (handoff) addHandoffMarker(graph, path, handoff, geometry, placed);
    });
  };

  /** Draws the dashed lines between the entry and exit terminals and their jobs. */
  const drawTerminals = (graph, add, layout, rectOf, bottomBase) => {
    const { cards, slotIn, geometry } = layout;
    let lane = 0;
    const lastCol = Math.max(...Object.values(cards).map((c) => c.col));
    graph.querySelectorAll('.term').forEach((term) => {
      const job = cards[term.dataset.job];
      if (!job) return;
      const box = rectOf(term);
      const ty = box.t + 22;
      const out = term.dataset.side === 'out';
      let d;
      if (out && job.col === lastCol) {
        d = curve(job.r, job.y2, box.l, ty);
      } else if (!out && job.col === 0) {
        d = curve(box.r, ty, job.l, job.y2);
      } else {
        const laneY = bottomBase + lane * geometry.termLane;
        lane += 1;
        const start = out ? { x: job.r, y: job.y2 } : { x: box.r, y: ty };
        const end = out ? { x: box.l, y: ty } : { x: job.l, y: job.y2 };
        const gapStart = out ? job.r + 6 + slotIn(`out${job.r}`) * 8 : box.r + 10 + lane * 6;
        const gapEnd = out ? box.l - 10 - lane * 6 : job.l - 6 - slotIn(`in${job.l}`) * 8;
        d = detour(start, end, gapStart, gapEnd, laneY);
      }
      add('path', { d, class: 'flow', 'data-from': out ? term.dataset.job : 'term', 'data-to': out ? 'term' : term.dataset.job });
    });
    return lane;
  };

  /** Redraws all edges, terminals and markers of one graph from the measured card boxes. */
  const drawEdges = (graph) => {
    const svg = graph.querySelector('svg.graph-edges');
    if (!svg) return;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    graph.querySelectorAll('.hmark').forEach((mark) => mark.remove());
    if (getComputedStyle(svg).display === 'none' || getComputedStyle(graph).display === 'block') return;

    const state = graphState.get(graph) || { scale: 1 };
    state.data = state.data || readGraphData(graph.closest('[data-graph]'));
    graphState.set(graph, state);
    const { cards, rectOf } = measureCards(graph, graph.getBoundingClientRect(), state.scale || 1);
    if (!Object.keys(cards).length) return;

    const style = getComputedStyle(graph);
    const padTop = parseFloat(style.paddingTop) || 0;
    const padBottom = parseFloat(style.paddingBottom) || 0;
    const height = graph.scrollHeight;
    const geometry = readGeometry(graph);
    const lowest = (list) => Math.max(0, ...list.map((el) => rectOf(el).b));
    const bottomBase = Math.max(lowest(Array.from(graph.querySelectorAll('.jobc'))), lowest(Array.from(graph.querySelectorAll('.term')))) + geometry.termLane;

    const add = (tag, attrs) => {
      const el = document.createElementNS(SVG_NS, tag);
      Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
      svg.appendChild(el);
      return el;
    };
    const layout = { cards, slotIn: makeSlots(), padTop, geometry, data: state.data, placed: [] };
    drawNeeds(graph, add, layout);
    const lanes = drawTerminals(graph, add, layout, rectOf, bottomBase);

    const needed = bottomBase + lanes * geometry.termLane + 8;
    svg.setAttribute('width', graph.scrollWidth);
    svg.setAttribute('height', Math.max(height, needed));
    if (needed > height) graph.style.paddingBottom = `${padBottom + needed - height}px`;
    applyZoom(graph);
    highlightJob(graph, shownJob.get(graph) || null);
  };

  /** Shows the "scroll sideways" hint and edge shadows when the graph overflows its viewport. */
  const updateScrollHint = (figure) => {
    const view = figure.querySelector('.gview');
    if (!view) return;
    const overflows = view.scrollWidth > view.clientWidth + 2;
    figure.classList.toggle('can-right', overflows && view.scrollLeft + view.clientWidth < view.scrollWidth - 2);
    figure.classList.toggle('can-left', overflows && view.scrollLeft > 2);
    const hint = figure.querySelector('.gmore');
    if (hint) hint.hidden = !overflows;
  };

  /** Applies the current zoom to the graph and resizes its wrapper to match. */
  const applyZoom = (graph) => {
    const { scale } = graphState.get(graph) || { scale: 1 };
    const wrapper = graph.parentElement;
    const figure = graph.closest('.graph-figure');
    if (!wrapper || !figure) return;
    const stacked = getComputedStyle(graph).display === 'block';
    graph.style.transform = stacked ? '' : `scale(${scale})`;
    wrapper.style.width = stacked ? '' : `${graph.offsetWidth * scale}px`;
    wrapper.style.height = stacked ? '' : `${graph.offsetHeight * scale}px`;
    const percent = figure.querySelector('.gpct');
    if (percent) percent.textContent = `${Math.round(scale * 100)}%`;
    updateScrollHint(figure);
  };

  const setScale = (graph, scale) => {
    const state = graphState.get(graph) || { scale: 1 };
    state.scale = Math.max(0.4, Math.min(1.6, Math.round(scale * 100) / 100));
    graphState.set(graph, state);
    applyZoom(graph);
  };

  /** Zooms in, out, or fits the graph to the width of its viewport. */
  const zoomGraph = (control) => {
    const figure = control.closest('.graph-figure');
    const graph = figure.querySelector('.jgraph');
    const { scale } = graphState.get(graph) || { scale: 1 };
    if (control.dataset.zoom === 'in') return setScale(graph, scale + 0.1);
    if (control.dataset.zoom === 'out') return setScale(graph, scale - 0.1);
    const view = figure.querySelector('.gview');
    const style = getComputedStyle(view);
    const available = view.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    return setScale(graph, Math.min(1, available / graph.offsetWidth));
  };

  /** Highlights a job's edges, markers and terminals (or clears the highlight with null). */
  const highlightJob = (graph, job) => {
    const matches = (el) => Boolean(job) && (el.dataset.from === job || el.dataset.to === job);
    shownJob.set(graph, job);
    graph.classList.toggle('has-hl', Boolean(job));
    graph.querySelectorAll('.graph-edges path').forEach((p) => p.classList.toggle('hl', matches(p)));
    graph.querySelectorAll('.hmark').forEach((m) => m.classList.toggle('hl', matches(m)));
    graph.querySelectorAll('.term').forEach((t) => t.classList.toggle('hl', Boolean(job) && t.dataset.job === job));
    graph.querySelectorAll('.jobc').forEach((c) => c.classList.toggle('is-hl', Boolean(job) && c.dataset.job === job));
  };

  /** Sets up drawing, resizing and hover highlighting for every graph on the page. */
  const initGraphs = () => {
    const graphs = Array.from(document.querySelectorAll('.jgraph'));
    graphs.forEach((graph) => graphState.set(graph, { scale: 1, data: readGraphData(graph.closest('[data-graph]')) }));
    const redraw = () => graphs.forEach(drawEdges);
    redraw();
    if ('ResizeObserver' in window) {
      const observer = new ResizeObserver((entries) => entries.forEach((entry) => {
        const graph = entry.target.classList.contains('jgraph') ? entry.target : entry.target.querySelector('.jgraph');
        if (graph) drawEdges(graph);
      }));
      graphs.forEach((graph) => { observer.observe(graph); observer.observe(graph.closest('.gview')); });
    } else {
      window.addEventListener('resize', redraw);
    }
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(redraw);
    document.querySelectorAll('.gview').forEach((view) => {
      view.addEventListener('scroll', () => updateScrollHint(view.closest('.graph-figure')), { passive: true });
    });
    graphs.forEach((graph) => {
      graph.addEventListener('mouseover', (e) => { const card = e.target.closest('.jobc'); if (card) highlightJob(graph, card.dataset.job); });
      graph.addEventListener('mouseleave', () => highlightJob(graph, pinnedJob.get(graph) || null));
      graph.addEventListener('focusin', (e) => { const card = e.target.closest('.jobc'); if (card) highlightJob(graph, card.dataset.job); });
    });
  };

  /** Pins or unpins the highlight of the job whose header was clicked. */
  const pinJob = (head) => {
    const graph = head.closest('.jgraph');
    const job = head.closest('.jobc').dataset.job;
    pinnedJob.set(graph, pinnedJob.get(graph) === job ? null : job);
    highlightJob(graph, pinnedJob.get(graph) || null);
  };

  /* ---------- Popovers on handoff markers and terminals ---------- */

  let popoverTrigger = null;

  const closePopover = (returnFocus) => {
    document.querySelectorAll('.gpop').forEach((pop) => { pop.hidden = true; pop.innerHTML = ''; });
    if (popoverTrigger) {
      popoverTrigger.setAttribute('aria-expanded', 'false');
      if (returnFocus) popoverTrigger.focus();
    }
    popoverTrigger = null;
  };

  /** Opens the figure's popover next to `trigger`, keeping it inside the figure. */
  const openPopover = (trigger, html) => {
    const figure = trigger.closest('.graph-figure');
    const pop = figure.querySelector('.gpop');
    closePopover(false);
    pop.innerHTML = `<button type="button" class="btn pop-close" data-pop-close aria-label="Close">${icon('close')}</button>${html}`;
    pop.hidden = false;
    const heading = pop.querySelector('h3');
    if (heading) {
      heading.id = `${pop.id}-title`;
      pop.setAttribute('aria-labelledby', heading.id);
    }
    const figureBox = figure.getBoundingClientRect();
    const triggerBox = trigger.getBoundingClientRect();
    const left = triggerBox.left - figureBox.left + triggerBox.width / 2 - 180;
    let top = triggerBox.bottom - figureBox.top + 8;
    if (top + pop.offsetHeight > figureBox.height + 200) top = triggerBox.top - figureBox.top - pop.offsetHeight - 8;
    pop.style.left = `${Math.max(8, Math.min(left, figureBox.width - pop.offsetWidth - 8))}px`;
    pop.style.top = `${top}px`;
    popoverTrigger = trigger;
    trigger.setAttribute('aria-expanded', 'true');
    pop.querySelector('[data-pop-close]').focus();
  };

  const handoffPopover = (mark) => {
    const graph = mark.closest('.jgraph');
    const { edges } = graphState.get(graph).data;
    const edge = edges.find((e) => e.from === mark.dataset.from && e.to === mark.dataset.to) || { files: [], values: [] };
    const row = (kind, text) => `<li>${icon(kind)}<span>${escapeHtml(text)}</span><span class="kind">${kind}</span></li>`;
    const items = [...edge.files.map((f) => row('file', f)), ...edge.values.map((v) => row('value', v))].join('');
    const note = edge.files.length
      ? 'Files travel as artifacts inside this run.'
      : 'Values are job outputs read through <code>needs</code>.';
    const guess = edge.uncertain ? `<p class="note">${GUESS_NOTE}</p>` : '';
    openPopover(mark, `<h3><code>${escapeHtml(edge.from)}</code> ${edge.uncertain ? 'may pass' : 'passes'} to <code>${escapeHtml(edge.to)}</code></h3><ul>${items}</ul><p class="note">${note}</p>${guess}`);
    highlightJob(graph, null);
  };

  const terminalPopover = (term) => {
    const outgoing = term.dataset.side === 'out';
    const data = graphState.get(term.closest('.jgraph')).data;
    const info = (outgoing ? data.exits : data.entries)[Number(term.dataset.i)];
    if (!info) return;
    const kept = info.uncertain
      ? 'May be kept in the run. No job in this workflow is sure to download it.'
      : 'Kept in the run. No job in this workflow downloads it.';
    const note = (info.kind === 'run-artifact' && outgoing ? `<p class="note">${kept}</p>` : '')
      + (info.uncertain ? `<p class="note">${GUESS_NOTE}</p>` : '');
    const only = info.if ? `<div><dt>Only when</dt><dd class="mono">if: ${escapeHtml(info.if)}</dd></div>` : '';
    openPopover(term, `<h3>${escapeHtml(info.label)}</h3><dl>`
      + `<div><dt>Name</dt><dd class="mono">${escapeHtml(info.name)}</dd></div>`
      + `<div><dt>${outgoing ? 'Leaves from job' : 'Used by job'}</dt><dd class="mono">${escapeHtml(info.job)}</dd></div>`
      + `<div><dt>Via</dt><dd>${info.viaHtml}</dd></div>${only}</dl>${note}`);
  };

  /** Toggles a popover trigger: closes it when already open, otherwise opens it. */
  const togglePopover = (trigger, open) => {
    if (popoverTrigger === trigger) closePopover(true);
    else open(trigger);
  };

  /* ---------- Job cards and filters ---------- */

  const setJobOpen = (head, open) => {
    setExpanded(head, open);
    const card = head.closest('.jobc');
    if (card) card.classList.toggle('is-open', open);
  };

  const jobHeads = (section) => Array.from(section.querySelectorAll('button.jobc-head[aria-controls]'));

  /** Keeps the "Expand all" button label in step with the cards. */
  const syncExpandAll = (section) => {
    const button = section && section.querySelector('[data-expand-all]');
    if (!button) return;
    const heads = jobHeads(section);
    const allOpen = heads.length > 0 && heads.every((h) => h.getAttribute('aria-expanded') === 'true');
    button.textContent = allOpen ? 'Collapse all' : 'Expand all';
  };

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

  /** Handles clicks inside job graphs; returns true when the click was consumed. */
  const handleGraphClick = (target) => {
    const zoom = target.closest('[data-zoom]');
    if (zoom) { zoomGraph(zoom); return true; }
    const mark = target.closest('.hmark:not(.demo)');
    if (mark) { togglePopover(mark, handoffPopover); return true; }
    const term = target.closest('.term');
    if (term) { togglePopover(term, terminalPopover); return true; }
    if (target.closest('[data-pop-close]')) { closePopover(true); return true; }
    const head = target.closest('button.jobc-head');
    if (head) pinJob(head);
    return false;
  };

  /** Handles clicks on expandable controls (cards, conditions, optional inputs, menus). */
  const handleToggleClick = (target) => {
    const head = target.closest('button.jobc-head[aria-controls]');
    if (head) {
      setJobOpen(head, head.getAttribute('aria-expanded') !== 'true');
      syncExpandAll(head.closest('[data-graph]'));
      return;
    }
    const all = target.closest('[data-expand-all]');
    if (all) {
      const section = all.closest('[data-graph]');
      const heads = jobHeads(section);
      const open = !heads.every((h) => h.getAttribute('aria-expanded') === 'true');
      heads.forEach((h) => setJobOpen(h, open));
      syncExpandAll(section);
      return;
    }
    const condition = target.closest('.js-if[aria-controls]');
    if (condition) { setExpanded(condition, condition.getAttribute('aria-expanded') !== 'true'); return; }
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
    if (handleGraphClick(e.target)) return;
    if (popoverTrigger && !e.target.closest('.gpop')) closePopover(false);
    handleToggleClick(e.target);
  });

  document.addEventListener('keydown', (e) => {
    focusSearchOnSlash(e);
    if (e.key !== 'Escape') return;
    if (popoverTrigger) closePopover(true);
    const column = e.target.closest && e.target.closest('.sb-col.is-open');
    if (column) setMenu(column, false).focus();
  });

  syncThemeButtons();
  document.querySelectorAll('[data-catalog]').forEach(initCatalog);
  document.querySelectorAll('.sb-filter input').forEach(initSidebarFilter);
  document.querySelectorAll('[data-ifilter]').forEach(initInputsFilter);
  document.querySelectorAll('[data-graph]').forEach(syncExpandAll);
  initGraphs();
  keepSidebarScroll();
})();
