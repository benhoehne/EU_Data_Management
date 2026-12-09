"""Browser-side helper script for discovery mode (guide §8).

Describes clicked and available controls without capturing page data:
text, labels and titles of anything inside a table row/grid cell are redacted,
URL queries are dropped, ``data-*`` values are kept only for well-known test-id
attributes, and no form values are read.
"""

RECORDER_JS = r"""
(() => {
  if (window.__psInstalled) return;
  window.__psInstalled = true;
  const clip = (s, n) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const TEST_ATTRS = ['data-testid', 'data-test', 'data-cy', 'data-qa', 'data-automation-id'];
  const ROW = 'tr, [role=row], [role=gridcell], mat-row, mat-cell, .mat-row, .mat-cell';
  const CONTROLS = 'button, a[href], [role=button], [role=menuitem], [role=tab], ' +
    '[role=link], [role=option], input[type=button], input[type=submit], summary';
  const redactedText = '<redacted: inside table row>';

  const safeHref = (el) => {
    const raw = el.getAttribute && el.getAttribute('href');
    if (!raw) return null;
    try {
      const u = new URL(raw, location.href);
      return u.origin + u.pathname + (u.hash ? u.hash.split('?')[0] : '');
    } catch (e) { return '<unparseable>'; }
  };

  const describe = (el) => {
    const inRow = !!el.closest(ROW);
    const d = {
      tag: el.tagName.toLowerCase(),
      id: el.id || null,
      role: el.getAttribute('role'),
      type: el.getAttribute('type'),
      name: el.getAttribute('name'),
      classes: Array.from(el.classList || []).slice(0, 8).map((c) => clip(c, 40)),
      testIds: {},
      dataAttrNames: Array.from(el.attributes || [])
        .map((a) => a.name).filter((n) => n.startsWith('data-') && !TEST_ATTRS.includes(n)),
      href: safeHref(el),
      inTableRow: inRow,
      ariaLabel: inRow ? redactedText : clip(el.getAttribute('aria-label'), 80) || null,
      title: inRow ? redactedText : clip(el.getAttribute('title'), 80) || null,
      text: inRow ? redactedText : clip(el.innerText || el.value, 80),
    };
    TEST_ATTRS.forEach((a) => { if (el.hasAttribute(a)) d.testIds[a] = clip(el.getAttribute(a), 60); });
    return d;
  };

  const brief = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + clip(el.id, 40);
    const cls = Array.from(el.classList || []).slice(0, 3).map((c) => clip(c, 30));
    if (cls.length) s += '.' + cls.join('.');
    const role = el.getAttribute('role');
    if (role) s += '[role=' + role + ']';
    return s;
  };

  const route = () => location.pathname + (location.hash ? location.hash.split('?')[0] : '');

  document.addEventListener('click', (e) => {
    try {
      const t = e.target instanceof Element ? e.target : null;
      if (!t || typeof window.__psRecord !== 'function') return;
      const actionable = t.closest(CONTROLS + ', label, [onclick]') || t;
      const chain = [];
      let node = actionable.parentElement;
      for (let i = 0; i < 5 && node && node !== document.body; i += 1) {
        chain.push(brief(node));
        node = node.parentElement;
      }
      window.__psRecord(JSON.stringify({
        target: describe(actionable),
        clickedTag: t.tagName.toLowerCase(),
        ancestors: chain,
        route: route(),
        topFrame: window === window.top,
      }));
    } catch (err) { /* never break the page */ }
  }, true);

  window.__psControls = () => {
    const seen = new Set();
    const out = [];
    document.querySelectorAll(CONTROLS).forEach((el) => {
      if (el.closest(ROW) || el.getClientRects().length === 0) return;
      if (getComputedStyle(el).visibility === 'hidden') return;
      const d = describe(el);
      const key = JSON.stringify(d);
      if (seen.has(key) || out.length >= 200) return;
      seen.add(key);
      out.push(d);
    });
    return { route: route(), controls: out };
  };
})();
"""
