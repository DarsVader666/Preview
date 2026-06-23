(function () {
  "use strict";

  // Guard against accidental double execution.
  if (window.__LEPUS_SIDEBAR_BOOTSTRAPPED) {
    return;
  }
  window.__LEPUS_SIDEBAR_BOOTSTRAPPED = true;

  const SIDEBAR_URL =
    window.LEPUS_SHARED_SIDEBAR_URL ||
    new URL("sidebar.html", document.baseURI).toString();
  // Per-generation token. Cache is keyed by it so a regenerated report (with a
  // new sidebar) invalidates the previously cached fragment exactly once.
  const VERSION = String(window.LEPUS_SHARED_SIDEBAR_VERSION || "0");

  // URL used for the network fetch on a cache miss. The version is appended as a
  // query param so a report regenerated at the same URL bypasses the browser's
  // HTTP cache for sidebar.html; otherwise a stale fragment could be fetched and
  // re-cached under the new version key, defeating invalidation. cacheBase()
  // strips the query string, so the localStorage key is unaffected by this.
  function sidebarFetchUrl() {
    try {
      const u = new URL(SIDEBAR_URL, document.baseURI);
      u.searchParams.set("v", VERSION);
      return u.toString();
    } catch (_) {
      const sep = SIDEBAR_URL.indexOf("?") === -1 ? "?" : "&";
      return SIDEBAR_URL + sep + "v=" + encodeURIComponent(VERSION);
    }
  }

  function normalizePath(path) {
    try {
      path = new URL(path, document.baseURI).pathname;
    } catch (_) {
      // Keep the original string when URL parsing fails.
    }

    path = path.replace(/index\.html$/, "");
    if (!path.endsWith("/")) {
      path += "/";
    }
    return path;
  }

  function parseSidebarFragment(html) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    const root = doc.querySelector("[data-lepus-shared-sidebar-root]");
    return (root && root.innerHTML) ? root.innerHTML : doc.body.innerHTML;
  }

  // ---------------------------------------------------------------------------
  // Versioned localStorage cache.
  //
  // The fragment is identical for every page of a report, so caching it lets us
  // inject the sidebar synchronously on subsequent navigations (before first
  // paint) without re-fetching. localStorage (not sessionStorage) is used so the
  // cache survives new tabs and browser restarts. The key embeds the version so
  // a regenerated report invalidates the old entry; stale versions for the same
  // report are evicted on write to bound the footprint.
  // ---------------------------------------------------------------------------
  function cacheBase() {
    try {
      const u = new URL(SIDEBAR_URL);
      u.hash = "";
      u.search = "";
      return "lepus-sidebar:" + u.origin + u.pathname;
    } catch (_) {
      return "lepus-sidebar:" + SIDEBAR_URL;
    }
  }

  function cacheKey() {
    return cacheBase() + ":" + VERSION;
  }

  function readCache() {
    try {
      return localStorage.getItem(cacheKey());
    } catch (_) {
      return null;
    }
  }

  function evictOtherVersions() {
    const keep = cacheKey();
    const prefix = cacheBase() + ":";
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i);
      if (k && k !== keep && k.indexOf(prefix) === 0) {
        localStorage.removeItem(k);
      }
    }
  }

  function evictAllReports() {
    const keep = cacheKey();
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i);
      if (k && k !== keep && k.indexOf("lepus-sidebar:") === 0) {
        localStorage.removeItem(k);
      }
    }
  }

  function writeCache(value) {
    const stored = compactForStorage(value);
    try {
      evictOtherVersions();
      localStorage.setItem(cacheKey(), stored);
    } catch (_) {
      // Quota exceeded or storage unavailable. Drop sidebars of other reports
      // (which we no longer need) and retry once; otherwise fall back to
      // fetching on every load.
      try {
        evictAllReports();
        localStorage.setItem(cacheKey(), stored);
      } catch (_) {
        // Give up silently.
      }
    }
  }

  // ---------------------------------------------------------------------------
  // Fragment compaction for localStorage.
  //
  // For very large reports (tens of thousands of passes) the sidebar fragment
  // can exceed the localStorage quota (~5M UTF-16 chars), so setItem throws
  // QuotaExceededError and every navigation falls back to an async fetch -> a
  // visible "Loading sidebar..." flash. The fragment is dominated by a handful
  // of long, identical Tailwind class / style attribute values repeated on
  // every item, so we tokenize those values before storing and expand them back
  // on read. This shrinks a multi-megabyte fragment to comfortably under quota
  // while keeping the injected DOM byte-for-byte identical.
  //
  // Tokens use C0 control characters (U+0001 + U+0002.. ) that never occur in
  // valid HTML text; if any appear in the source we skip compaction and store
  // raw (lossless). The stored form is self-describing: a header line lets read
  // distinguish compacted from legacy/raw entries and recover safely.
  // ---------------------------------------------------------------------------
  const COMPACT_HEADER = "LSB1\n";
  const COMPACT_SENTINEL = "\u0001";
  const COMPACT_MIN_LEN = 20;
  const COMPACT_MIN_FREQ = 8;
  const COMPACT_MAX_TOKENS = 250;

  function compactToken(i) {
    return COMPACT_SENTINEL + String.fromCharCode(2 + i);
  }

  function compactForStorage(html) {
    if (typeof html !== "string" || html.length === 0) return html;
    // Sentinel collision -> cannot tokenize losslessly; store raw.
    if (html.indexOf(COMPACT_SENTINEL) !== -1) return html;
    const attrRe = /\b(?:class|style)="([^"]*)"/g;
    const freq = Object.create(null);
    let m;
    while ((m = attrRe.exec(html)) !== null) {
      const v = m[1];
      if (v.length >= COMPACT_MIN_LEN) freq[v] = (freq[v] || 0) + 1;
    }
    let dict = [];
    for (const v in freq) {
      if (freq[v] >= COMPACT_MIN_FREQ) dict.push(v);
    }
    if (!dict.length) return html;
    // Longest first: tokens give the biggest savings; cap the table so indices
    // stay within a safe control-character range.
    dict.sort((a, b) => b.length - a.length);
    if (dict.length > COMPACT_MAX_TOKENS) dict.length = COMPACT_MAX_TOKENS;
    const index = Object.create(null);
    for (let i = 0; i < dict.length; i++) index[dict[i]] = compactToken(i);
    // Replace only inside matched class/style attribute value spans.
    const body = html.replace(/\b(class|style)="([^"]*)"/g, function (full, name, val) {
      const t = index[val];
      return t ? name + '="' + t + '"' : full;
    });
    return COMPACT_HEADER + JSON.stringify(dict) + "\n" + body;
  }

  function expandFromStorage(stored) {
    if (stored == null) return null;
    // Legacy / raw entries (no header) are already valid HTML.
    if (stored.lastIndexOf(COMPACT_HEADER, 0) !== 0) return stored;
    const nl = stored.indexOf("\n", COMPACT_HEADER.length);
    if (nl === -1) return null; // malformed -> caller treats as cache miss
    let dict;
    try {
      dict = JSON.parse(stored.slice(COMPACT_HEADER.length, nl));
    } catch (_) {
      return null;
    }
    if (!Array.isArray(dict)) return null;
    let body = stored.slice(nl + 1);
    for (let i = 0; i < dict.length; i++) {
      if (typeof dict[i] !== "string") return null;
      body = body.split(compactToken(i)).join(dict[i]);
    }
    return body;
  }

  // ---------------------------------------------------------------------------
  // Sidebar scroll position (in-place feel across full-page navigation).
  //
  // Each report page is a real document load, so the sidebar is a fresh DOM node
  // that starts scrolled to the top. To make the sidebar feel like it never
  // moves, the visible scroller's scrollTop is persisted to sessionStorage when
  // leaving a page and restored
  // synchronously (pre-paint) on the next page. The sidebar fragment is byte-for
  // -byte identical on every page, so a raw scrollTop maps to the same visual
  // position. Result: clicking a pass leaves the sidebar visually frozen and
  // only moves the highlight, instead of recentering on the newly active item.
  //
  // On a cold entry (deep link / fresh tab) there is no saved position, so we
  // fall back to centering the active item once so the user can see where they
  // are within the list.
  // ---------------------------------------------------------------------------
  const SCROLL_KEY = cacheBase() + ":scroll";

  let userInteracted = false;
  ["wheel", "touchstart", "pointerdown", "keydown"].forEach((evt) => {
    window.addEventListener(evt, () => { userInteracted = true; }, { passive: true });
  });

  // hextra's own bundled JS scrolls the active sidebar item into view on
  // DOMContentLoaded (it targets `.sidebar-active-item`, a class this loader
  // adds). That fires *after* our pre-paint restore and clobbers the frozen
  // scroll position, so the sidebar paints at the top for a frame or two and
  // then jumps to the restored position -> a visible "internal layout" flash.
  // We can't reorder hextra's listener, so instead we guard the scroller: while
  // the guard is armed (a short window right after navigation) and the user has
  // not interacted, any external scroll that moves the scroller away from the
  // saved position is snapped back synchronously inside the scroll event, so the
  // wrong position never paints.
  let scrollGuardSaved = null;
  let scrollGuardUntil = 0;
  document.addEventListener("scroll", (e) => {
    if (scrollGuardSaved == null) return;
    if (userInteracted || performance.now() > scrollGuardUntil) {
      scrollGuardSaved = null;
      return;
    }
    const scroller = visibleScroller();
    if (!scroller || e.target !== scroller) return;
    if (Math.abs(scroller.scrollTop - scrollGuardSaved) > 1) {
      scroller.scrollTop = scrollGuardSaved;
    }
  }, true);

  function visibleScroller() {
    const scrollers = document.querySelectorAll(
      "aside.hextra-sidebar-container .hextra-scrollbar"
    );
    for (let i = 0; i < scrollers.length; i++) {
      if (scrollers[i].clientHeight > 0) {
        return scrollers[i];
      }
    }
    return scrollers[0] || null;
  }

  function readSavedScroll() {
    try {
      const v = sessionStorage.getItem(SCROLL_KEY);
      if (v == null) {
        return null;
      }
      const n = parseInt(v, 10);
      return Number.isNaN(n) ? null : n;
    } catch (_) {
      return null;
    }
  }

  function saveScroll() {
    const scroller = visibleScroller();
    if (!scroller) {
      return;
    }
    try {
      sessionStorage.setItem(SCROLL_KEY, String(scroller.scrollTop));
    } catch (_) {
      // Ignore storage errors (quota / disabled storage).
    }
  }

  // Persist the sidebar scroll position before navigating away. pagehide fires
  // on real navigations and is bfcache-safe, so the next document can restore it.
  window.addEventListener("pagehide", saveScroll);

  function centerActive(active, scroller) {
    const activeTop =
      active.getBoundingClientRect().top -
      scroller.getBoundingClientRect().top +
      scroller.scrollTop;
    scroller.scrollTop = activeTop - scroller.clientHeight / 2 + active.offsetHeight / 2;
  }

  // Minimally nudge the scroller so the active item stays inside the viewport.
  //
  // The saved scroll position is an *absolute* scrollTop that is restored on
  // every navigation to make the sidebar feel frozen. But absolute scroll is
  // decoupled from which item is active: when the user manually wheels the
  // sidebar (especially while rapidly clicking through passes), the restored
  // position can leave the newly-active pass off-screen, and a wheel toward the
  // top can drive the saved value to 0 and latch the sidebar at the very top.
  //
  // Clamping keeps the "frozen list, moving highlight" feel for ordinary
  // adjacent navigation (the active item is already in view, so nothing moves)
  // while guaranteeing the active pass is never scrolled out of sight. It does
  // NOT re-center: it moves by the least amount needed, only when the item is
  // out of (or hugging the edge of) the viewport.
  function clampActiveIntoView(active, scroller) {
    const rowH = active.offsetHeight || 0;
    const margin = rowH; // keep one row of breathing room from each edge
    const activeTop =
      active.getBoundingClientRect().top -
      scroller.getBoundingClientRect().top +
      scroller.scrollTop;
    const activeBottom = activeTop + rowH;
    const viewTop = scroller.scrollTop;
    const viewBottom = viewTop + scroller.clientHeight;
    if (activeTop < viewTop + margin) {
      scroller.scrollTop = Math.max(0, activeTop - margin);
    } else if (activeBottom > viewBottom - margin) {
      scroller.scrollTop = activeBottom - scroller.clientHeight + margin;
    }
  }

  function positionSidebar(active) {
    const scroller = active.closest(".hextra-scrollbar");
    if (!scroller) {
      active.scrollIntoView({ block: "center" });
      return;
    }
    const saved = readSavedScroll();
    if (saved != null) {
      // Restore the previous scroll position -> sidebar appears frozen.
      scroller.scrollTop = saved;
      // Keep the active pass on-screen so manual wheeling can't drift it out of
      // view or latch the sidebar at the top. Self-healing: the clamped value
      // is what the next pagehide persists, so a previously latched 0 recovers.
      clampActiveIntoView(active, scroller);
      // Arm the guard so hextra's DOMContentLoaded scroll-into-view (and the
      // browser's post-load scroll restoration) cannot clobber this before the
      // first paint. Released early on real user interaction.
      scrollGuardSaved = scroller.scrollTop;
      scrollGuardUntil = performance.now() + 1500;
    } else {
      // Cold entry: center the active item once.
      centerActive(active, scroller);
    }
  }

  function scheduleScrollActive(active) {
    if (active.getClientRects().length === 0) {
      return;
    }
    // Position synchronously first. On the warm (cache-hit) path this runs while
    // the parser is still in <body>, before first paint, so the sidebar paints
    // already positioned instead of visibly jumping after paint.
    positionSidebar(active);
    // Re-apply once layout settles.
    requestAnimationFrame(() => {
      requestAnimationFrame(() => positionSidebar(active));
    });
    // Re-apply after full load to beat the browser's post-navigation scroll
    // restoration, which can otherwise clobber the early scroll on the cached
    // (synchronous) path. Skip if the user already scrolled the sidebar.
    if (document.readyState !== "complete") {
      window.addEventListener("load", () => {
        if (!userInteracted) {
          requestAnimationFrame(() => positionSidebar(active));
        }
      }, { once: true });
    }
  }

  const ACTIVE_CLASSES = [
    "sidebar-active-item",
    "hx:bg-primary-100",
    "hx:font-semibold",
    "hx:text-primary-800",
    "hx:contrast-more:border",
    "hx:contrast-more:border-primary-500",
    "hx:dark:bg-primary-400/10",
    "hx:dark:text-primary-600",
    "hx:contrast-more:dark:border-primary-500"
  ];
  const INACTIVE_CLASSES = [
    "hx:text-gray-500",
    "hx:dark:text-neutral-400"
  ];

  function clearActive(root) {
    root.querySelectorAll(".sidebar-active-item").forEach((el) => {
      el.classList.remove(...ACTIVE_CLASSES);
      el.classList.add(...INACTIVE_CLASSES);
    });
  }

  function markActive(root, options) {
    const opts = options || {};
    const scroll = opts.scroll !== false;
    clearActive(root);

    const current = normalizePath(window.location.pathname);
    const links = Array.from(root.querySelectorAll("a[href]"));

    // The sidebar renders two trees inside one container: a mobile tree
    // (hx:md:hidden, first in DOM) and a desktop tree (hx:max-md:hidden). Mark
    // the active item in *both* so the visible one always gets the highlight.
    const matches = links.filter(
      (link) => normalizePath(link.getAttribute("href")) === current
    );
    if (!matches.length) {
      return;
    }

    matches.forEach((active) => {
      active.classList.add(...ACTIVE_CLASSES);
      active.classList.remove(...INACTIVE_CLASSES);
      let node = active.parentElement;
      while (node && node !== root) {
        if (node.tagName === "LI") {
          node.classList.add("open");
        }
        node = node.parentElement;
      }
    });

    if (scroll) {
      // Scroll the currently visible copy into view.
      const visible = matches.find((a) => a.getClientRects().length > 0) || matches[0];
      scheduleScrollActive(visible);
    }
  }

  // Re-mark the active item across all rendered sidebar roots.
  function markActiveAll(options) {
    const roots = Array.from(document.querySelectorAll("aside.hextra-sidebar-container"));
    roots.forEach((root) => markActive(root, options));
  }
  window.__lepusSidebarMarkActive = markActiveAll;

  // ---------------------------------------------------------------------------
  // Collapsible arrows.
  //
  // hextra binds .hextra-sidebar-collapsible-button click handlers in its own
  // DOMContentLoaded handler (enableCollapsibles). On the synchronous cache-hit
  // path the sidebar is injected *during* parsing (before DOMContentLoaded), so
  // hextra picks it up natively and we do nothing. On the asynchronous cache-miss
  // path the sidebar is injected after DOMContentLoaded has already fired, so we
  // bind the arrows ourselves with the same behaviour.
  // ---------------------------------------------------------------------------
  function bindCollapsibles(root) {
    root.querySelectorAll(".hextra-sidebar-collapsible-button").forEach((btn) => {
      if (btn.__lepusCollapsibleBound) {
        return;
      }
      btn.__lepusCollapsibleBound = true;
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        const li = btn.parentElement && btn.parentElement.parentElement;
        if (li) {
          li.classList.toggle("open");
        }
      });
    });
  }

  // ---------------------------------------------------------------------------
  // Content-adaptive sidebar width.
  //
  // Titles render on a single line and are neither truncated nor wrapped, so a
  // fixed default width cannot fit reports with longer item labels. Instead the
  // default width is computed from the report's own content: the widest item
  // label is measured (via canvas, so even collapsed/hidden items count) and the
  // sidebar is sized to fit it, clamped to [AUTO_MIN, AUTO_MAX]. Labels longer
  // than AUTO_MAX remain reachable through the scroller's horizontal scroll.
  //
  // Resolution order: a user-set width (from dragging the resize handle) always
  // wins; otherwise the cached auto-fit width for this report+generation; the
  // auto-fit value is computed once (after the first injection) and cached, so
  // every later navigation applies it synchronously, pre-paint, with no visible
  // width "grow".
  // ---------------------------------------------------------------------------
  const WIDTH_MANUAL_KEY = "hextra.sidebar.width";
  const WIDTH_AUTO_KEY = cacheBase() + ":autowidth:" + VERSION;
  const WIDTH_AUTO_MIN = 256;
  const WIDTH_AUTO_MAX = 480;

  function sidebarAside() {
    return document.querySelector("aside.hextra-sidebar-container[data-resizable]");
  }

  function resolveWidth() {
    try {
      const manual = localStorage.getItem(WIDTH_MANUAL_KEY);
      if (manual) {
        const n = parseInt(manual, 10);
        if (!Number.isNaN(n)) return n;
      }
      const auto = localStorage.getItem(WIDTH_AUTO_KEY);
      if (auto) {
        const n = parseInt(auto, 10);
        if (!Number.isNaN(n)) return n;
      }
    } catch (_) {}
    return null;
  }

  // Apply the resolved width synchronously. Called at the very start of run()
  // (pre-paint on every navigation) so the sidebar paints at its final width.
  function applyWidth() {
    const aside = sidebarAside();
    if (!aside) return;
    const w = resolveWidth();
    if (w != null) {
      aside.style.width = w + "px";
    }
  }

  function computeAutoWidth(aside) {
    const scroller = visibleScroller() ||
      aside.querySelector(".hextra-scrollbar");
    if (!scroller) return null;

    // The widest item can be a deeply-nested pass that is collapsed (no layout)
    // on first paint. Expand every item once so all labels are laid out, then
    // measure how much each label overflows its current box. Widening the aside
    // grows each label's available width 1:1, so the extra width the widest
    // label needs is exactly its current overflow. This is box-model agnostic
    // (no padding/scrollbar reconstruction). The whole pass is synchronous (no
    // intermediate paint) and runs once per report+generation (cached).
    const current = aside.getBoundingClientRect().width;
    if (!current) return null;

    const lis = aside.querySelectorAll("li");
    const wasOpen = new Array(lis.length);
    for (let i = 0; i < lis.length; i++) {
      wasOpen[i] = lis[i].classList.contains("open");
      lis[i].classList.add("open");
    }

    let maxOver = 0;
    const links = scroller.querySelectorAll("a");
    for (let i = 0; i < links.length; i++) {
      const span = links[i].querySelector("span") || links[i];
      const over = span.scrollWidth - span.clientWidth;
      if (over > maxOver) maxOver = over;
    }

    for (let i = 0; i < lis.length; i++) {
      if (!wasOpen[i]) lis[i].classList.remove("open");
    }

    if (maxOver <= 0) return null;
    const safety = 6;
    const desired = Math.ceil(current + maxOver + safety);
    return Math.max(WIDTH_AUTO_MIN, Math.min(WIDTH_AUTO_MAX, desired));
  }

  // Compute and cache the auto-fit width once per report+generation, unless the
  // user has set their own width.
  function ensureAutoWidth(aside) {
    try {
      if (localStorage.getItem(WIDTH_MANUAL_KEY)) return;
      if (localStorage.getItem(WIDTH_AUTO_KEY)) {
        // Already cached: applyWidth() handled it pre-paint.
        return;
      }
      const w = computeAutoWidth(aside);
      if (w != null) {
        try { localStorage.setItem(WIDTH_AUTO_KEY, String(w)); } catch (_) {}
        aside.style.width = w + "px";
      }
    } catch (_) {}
  }

  function inject(sidebarHtml) {
    const placeholders = Array.from(document.querySelectorAll("[data-lepus-sidebar-loader]"));
    if (!placeholders.length) {
      return false;
    }
    placeholders.forEach((ph) => { ph.outerHTML = sidebarHtml; });

    window.__LEPUS_SIDEBAR_READY = true;
    const roots = Array.from(document.querySelectorAll("aside.hextra-sidebar-container"));
    roots.forEach((a) => { a.dataset.sidebarReady = "true"; });

    markActiveAll({ scroll: true });

    // Compute the content-adaptive width once (cached thereafter).
    const aside = sidebarAside();
    if (aside) {
      ensureAutoWidth(aside);
    }

    // Only bind arrows ourselves when injecting after DOMContentLoaded; before
    // it, hextra's own handler will bind them.
    if (document.readyState !== "loading") {
      roots.forEach(bindCollapsibles);
    }
    return true;
  }

  function run() {
    if (window.__LEPUS_SIDEBAR_READY) {
      return;
    }

    // Apply the resolved sidebar width synchronously, before first paint, on
    // every navigation (the aside element exists in the static HTML; this
    // script runs right after </aside> during parsing).
    applyWidth();

    const cached = readCache();
    if (cached != null) {
      // Synchronous, pre-paint injection on the cache-hit path: this script is a
      // classic (non-deferred) script positioned right after </aside>, so it
      // executes while the parser is still inside <body>, before first paint and
      // before DOMContentLoaded. No "Loading sidebar..." flash.
      const expanded = expandFromStorage(cached);
      if (expanded != null) {
        inject(expanded);
        return;
      }
      // Corrupted / unreadable cache entry: drop it and fall through to fetch.
      try {
        localStorage.removeItem(cacheKey());
      } catch (_) {}
    }

    // Cache miss (first visit / new version): fetch, store, then inject.
    const fetchUrl = sidebarFetchUrl();
    fetch(fetchUrl, { credentials: "same-origin" })
      .then((resp) => {
        if (!resp.ok) {
          throw new Error("Failed to fetch " + fetchUrl + ": " + resp.status);
        }
        return resp.text();
      })
      .then((html) => {
        const fragment = parseSidebarFragment(html);
        writeCache(fragment);
        if (!window.__LEPUS_SIDEBAR_READY) {
          inject(fragment);
        }
      })
      .catch((err) => {
        console.error("[lepus-sidebar] failed to load shared sidebar:", err);
      });
  }

  run();
})();
