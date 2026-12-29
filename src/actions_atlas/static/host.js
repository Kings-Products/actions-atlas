/* Inside an existing site: keeps the script of the reference within its container, and takes the
   fonts and colours of the page around it. The script of the reference follows, wrapped in a
   function that receives the document it may see. */
const atlasRoot = document.querySelector('[data-atlas]');

/** A `document` that holds only the container: queries and listeners never reach the host. */
const atlasDocument = ((page, root) => ({
  body: root,
  documentElement: root,
  fonts: page.fonts,
  get activeElement() { return page.activeElement; },
  querySelector: (selector) => root.querySelector(selector),
  querySelectorAll: (selector) => root.querySelectorAll(selector),
  getElementById: (id) => root.querySelector(`#${CSS.escape(id)}`),
  createElement: (tag) => page.createElement(tag),
  createElementNS: (space, tag) => page.createElementNS(space, tag),
  execCommand: (command) => page.execCommand(command),
  addEventListener: (type, listener) => {
    root.addEventListener(type, listener);
    // A click elsewhere still closes a popover, without showing the host's element to the script.
    if (type === 'click') {
      page.addEventListener(type, (e) => {
        if (!root.contains(e.target)) listener({ target: page.createElement('div') });
      });
    }
  },
}))(document, atlasRoot);

/** Copies the host's fonts and colours into the custom properties the sheet falls back from. */
((root) => {
  const canvas = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgba = (color) => {
    canvas.clearRect(0, 0, 1, 1);
    canvas.fillStyle = color;
    canvas.fillRect(0, 0, 1, 1);
    return canvas.getImageData(0, 0, 1, 1).data;
  };
  const luminance = (color) => {
    const [r, g, b] = Array.from(rgba(color)).slice(0, 3).map((v) => {
      const c = v / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a, b) => {
    const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (high + 0.05) / (low + 0.05);
  };
  const background = () => {
    for (let node = root.parentElement; node; node = node.parentElement) {
      const color = getComputedStyle(node).backgroundColor;
      if (rgba(color)[3] === 255) return color;
    }
    return 'rgb(255, 255, 255)';
  };
  const probe = (tag, property) => {
    const node = document.createElement(tag);
    if (tag === 'a') node.href = '#actions-atlas-probe';
    // Beside the container, where only the host's rules reach it.
    root.parentElement.appendChild(node);
    const value = getComputedStyle(node)[property];
    node.remove();
    return value;
  };

  const adopt = () => {
    const around = getComputedStyle(root.parentElement);
    const text = around.color;
    const page = background();
    const accent = probe('a', 'color');
    const mix = (color, share) => `color-mix(in srgb, ${color} ${share}%, ${page})`;
    // A host that looks dark without saying so keeps the light theme on its own surface.
    const agrees = (luminance(page) < 0.2) === (getComputedStyle(root).colorScheme === 'dark');
    const values = {
      'font-ui': around.fontFamily,
      'font-mono': probe('code', 'fontFamily'),
      ...(agrees && {
        text,
        bg: page,
        'bg-subtle': mix(text, 3),
        'bg-muted': mix(text, 8),
        'code-bg': mix(text, 3),
      }),
      ...(agrees && contrast(accent, page) >= 3 && {
        accent,
        'accent-hover': `color-mix(in srgb, ${accent} 80%, ${text})`,
        'accent-subtle': mix(accent, 12),
      }),
    };
    ['text', 'bg', 'bg-subtle', 'bg-muted', 'code-bg', 'accent', 'accent-hover', 'accent-subtle']
      .forEach((name) => root.style.removeProperty(`--aa-${name}`));
    Object.entries(values).forEach(([name, value]) => root.style.setProperty(`--aa-${name}`, value));
    if (agrees) root.style.removeProperty('--aa-surface');
    else root.style.setProperty('--aa-surface', 'var(--bg)');
  };

  adopt();
  // Hosts fade their colours when the theme changes: read them once they have settled.
  let timer;
  const later = () => { clearTimeout(timer); timer = setTimeout(adopt, 400); };
  const observer = new MutationObserver(later);
  [document.documentElement, document.body].forEach((node) => observer.observe(node, {
    attributes: true, attributeFilter: ['class', 'data-theme', 'data-md-color-scheme'],
  }));
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', later);
  window.addEventListener('load', adopt);
})(atlasRoot);
