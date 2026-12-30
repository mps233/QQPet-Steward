(() => {
  const styleId = 'qpet-popover-chrome-style';
  const outlineId = 'qpet-popover-outline';
  const ARROW_H = 10;
  const ARROW_HALF_W = 11;
  const RADIUS = 16;

  function buildBubblePath(w, h, arrowX, edge) {
    const r = RADIUS;
    const ah = ARROW_H;
    const aw = ARROW_HALF_W;
    const top = edge === 'top' ? ah : 0;
    const bottom = edge === 'top' ? h : h - ah;
    const ax = Math.max(r + aw + 6, Math.min(w - r - aw - 6, arrowX));
    const parts = [`M ${r} ${top}`];
    if (edge === 'top') {
      parts.push(
        `L ${ax - aw} ${top}`,
        `L ${ax - 1.5} 1.2`,
        `Q ${ax} 0 ${ax + 1.5} 1.2`,
        `L ${ax + aw} ${top}`,
      );
    }
    parts.push(
      `L ${w - r} ${top}`,
      `A ${r} ${r} 0 0 1 ${w} ${top + r}`,
      `L ${w} ${bottom - r}`,
      `A ${r} ${r} 0 0 1 ${w - r} ${bottom}`,
    );
    if (edge === 'bottom') {
      parts.push(
        `L ${ax + aw} ${bottom}`,
        `L ${ax + 1.5} ${h - 1.2}`,
        `Q ${ax} ${h} ${ax - 1.5} ${h - 1.2}`,
        `L ${ax - aw} ${bottom}`,
      );
    }
    parts.push(
      `L ${r} ${bottom}`,
      `A ${r} ${r} 0 0 1 0 ${bottom - r}`,
      `L 0 ${top + r}`,
      `A ${r} ${r} 0 0 1 ${r} ${top}`,
      'Z',
    );
    return parts.join(' ');
  }

  function applyPopoverLayout() {
    const root = document.documentElement;
    if (!root) return;
    const isMac = /mac/i.test(navigator.platform || navigator.userAgent || '');
    const layout = window.__qpetPopoverLayout || {
      edge: isMac ? 'top' : 'bottom',
      arrowX: (window.innerWidth || 430) - 48,
      width: window.innerWidth || 430,
      height: window.innerHeight || 770,
    };
    const edge = layout.edge === 'bottom' ? 'bottom' : 'top';
    const w = layout.width || window.innerWidth || 430;
    const h = layout.height || window.innerHeight || 770;
    const d = buildBubblePath(w, h, layout.arrowX ?? w / 2, edge);

    root.dataset.qpetDesktop = 'popover';
    root.dataset.popoverArrow = edge;
    root.style.setProperty('--desktop-top-inset', edge === 'top' ? `${ARROW_H}px` : '0px');
    root.style.setProperty('--popover-bottom-inset', edge === 'bottom' ? `${ARROW_H}px` : '0px');

    if (!isMac) {
      root.style.clipPath = `path("${d}")`;
    }

    if (document.body) {
      let svg = document.getElementById(outlineId);
      if (!svg) {
        svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.id = outlineId;
        svg.setAttribute('aria-hidden', 'true');
        const pathEl = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        pathEl.setAttribute('fill', 'none');
        pathEl.setAttribute('stroke-width', '1.5');
        svg.appendChild(pathEl);
        document.body.appendChild(svg);
      }
      svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
      const pathEl = svg.firstElementChild;
      if (pathEl) pathEl.setAttribute('d', d);
    }
  }

  window.__qpetApplyPopoverLayout = applyPopoverLayout;

  function installPopoverChrome() {
    const root = document.documentElement;
    if (!root) return false;
    root.dataset.qpetDesktop = 'popover';

    if (document.head && !document.getElementById(styleId)) {
      const style = document.createElement('style');
      style.id = styleId;
      style.textContent = `
        :root[data-qpet-desktop="popover"],
        :root[data-qpet-desktop="popover"] * {
          scrollbar-width: none;
        }
        :root[data-qpet-desktop="popover"]::-webkit-scrollbar,
        :root[data-qpet-desktop="popover"] *::-webkit-scrollbar {
          display: none;
          width: 0;
          height: 0;
        }
        :root[data-qpet-desktop="popover"][data-popover-arrow="top"]:not([data-page="school"]):not([data-page="work"]):not([data-page="plan"]):not([data-page="adv"]) body {
          padding-top: var(--desktop-top-inset, 10px) !important;
        }
        :root[data-qpet-desktop="popover"][data-popover-arrow="bottom"] body {
          padding-bottom: var(--popover-bottom-inset, 10px) !important;
        }
        #${outlineId} {
          position: fixed;
          inset: 0;
          width: 100%;
          height: 100%;
          pointer-events: none;
          z-index: 2147483646;
        }
        #${outlineId} path {
          stroke: rgba(120, 82, 40, 0.24);
        }
        :root[data-qpet-desktop="popover"][data-theme="dark"] #${outlineId} path {
          stroke: rgba(255, 232, 200, 0.18);
        }
      `;
      document.head.appendChild(style);
    }

    applyPopoverLayout();
    return Boolean(document.head && document.body);
  }

  if (!installPopoverChrome()) {
    const observer = new MutationObserver(() => {
      if (installPopoverChrome()) observer.disconnect();
    });
    observer.observe(document, { childList: true, subtree: true });
  }

  window.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    const tag = (document.activeElement?.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    const invoke = window.__TAURI_INTERNALS__?.invoke;
    if (typeof invoke === 'function') {
      void invoke('panel_hide').catch(() => {});
    }
  });
})();
