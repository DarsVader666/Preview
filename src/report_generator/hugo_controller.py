
"""
Hugo project controller for managing config, theme, CSS, and saving markdown pages blocks.

This module provides HugoController, which handles Hugo project setup, configuration, theme cloning, CSS management, and saving markdown pages generated from blocks.
"""
import copy
import json
import os
import shutil
import subprocess
import uuid
from report_generator.blocks import HeadingBlock, PageBlock
from report_generator.hugo_exporter import HugoExporter
from typing import List
from util.basic_utils import logger

hugo_json_template = {
    "baseURL": "https://localhost:1313/lepus/report/",
    "languageCode": "en",
    "title": "Lepus Analysis Report",
    "theme": "hextra",
    "markup": {
        "goldmark": {"renderer": {"unsafe": True}},
        "tableOfContents": {"startLevel": 2},
        "highlight": {"style": "github", "lineNos": True, "lineNumbersInTable": False, "tabWidth": 4}
    },
    "menu": {
        "main": [
            {
                "name": "Search",
                "weight": 100,
                "params": {
                    "type": "search"
                }
            }
        ]
    },
    "params": {
        "theme": {"default": "light", "displayToggle": False},
        "navbar": {"displayTitle": True, "displayLogo": False, "width": "full"},
        "page": {"width": "full"},
        "search": {"enable": True, "type": "flexsearch", "flexsearch": {"index": "heading", "tokenize": "forward"}},
        "debug": {"enableMarkerNav": True, "enableExternalSidebar": True, "enableSidebarResize": True}
    }
}

gallery_css = """/* grid layout */
.image-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
  margin: 20px 0;
}

.image-gallery img {
  width: 100%;
  height: auto;
  border-radius: 4px;
  transition: transform 0.3s ease;
}

.image-gallery img:hover {
  transform: scale(1.05);
}

/* scroll layout */
.image-gallery-row {
  display: flex;
  overflow-x: auto;
  gap: 10px;
  padding: 2px 0 18px 0; /* top right bottom left: adds 18px bottom padding */
  scroll-behavior: smooth;
  align-items: flex-end; /* Align images to the bottom */
}

.image-gallery-row img {
  min-width: 200px;
  max-width: 300px;
  /* height: auto; */
  min-height: 200px;
  max-height: 300px;
  border-radius: 4px;
  transition: transform 0.3s ease;
}

.image-gallery-row img:hover {
  transform: scale(1.05);
}

/* customized column num */
.image-gallery[data-columns="2"] { grid-template-columns: repeat(2, 1fr); }
.image-gallery[data-columns="3"] { grid-template-columns: repeat(3, 1fr); }
.image-gallery[data-columns="4"] { grid-template-columns: repeat(4, 1fr); }
.image-gallery[data-columns="5"] { grid-template-columns: repeat(5, 1fr); } 
"""

details_css = """/* Hextra theme native details styles, theme controlled */
[data-theme="light"] .custom-details {
  border-radius: 0.5rem;
  background-color: #fafaf9;
  color: #222;
  margin-top: 1rem;
  padding: 0.5rem;
  box-shadow: 0 1px 2px 0 rgb(0 0 0 / 0.05);
}
[data-theme="dark"] .custom-details {
  border-radius: 0.5rem;
  background-color: #262626;
  color: #fafaf9;
  margin-top: 1rem;
  padding: 0.5rem;
  box-shadow: 0 1px 2px 0 rgb(0 0 0 / 0.2);
}
.custom-details > summary {
  display: flex;
  align-items: center;
  cursor: pointer;
    -webkit-user-select: text;
    user-select: text;
  list-style: none;
  padding: 0.25rem;
  border-radius: 0.25rem;
  transition: background 0.2s;
  font-weight: 500;
}
[data-theme="light"] .custom-details > summary:hover {
  background: #f3f4f6;
}
[data-theme="dark"] .custom-details > summary:hover {
  background: #262626;
}
.custom-details > summary::before {
  content: '';
  display: inline-block;
  vertical-align: -4px;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' class='hx:h-5 hx:w-5' viewBox='0 0 20 20' fill='currentColor'%3E%3Cpath fill-rule='evenodd' d='M7.293 14.707a1 1 0 010-1.414L10.586 10 7.293 6.707a1 1 0 011.414-1.414l4 4a1 1 0 010 1.414l-4 4a1 1 0 01-1.414 0z' clip-rule='evenodd' /%3E%3C/svg%3E");
  width: 1.2em;
  height: 1.2em;
  margin-right: 0.5em;
  transition: transform 0.2s;
}
[data-theme="dark"] .custom-details > summary::before {
  filter: invert(1);
}
.custom-details[open] > summary::before {
  transform: rotate(90deg);
}
.custom-details > summary strong {
  font-size: 1.125rem;
  font-weight: 600;
}
"""

toc_css="""/* Hide the right TOC sidebar if it's empty */
nav.hextra-toc:empty {
  display: none !important;
}

/* Alternatively, hide the TOC sidebar if it contains no headings */
nav.hextra-toc:not(:has(ul, ol)) {
  display: none !important;
}

article > main.hx\\:max-w-6xl {
  max-width: none !important;
}
"""

colfilter_css = """/* column filter controls */
.colfilter-controls {
    margin: 0.75rem 0;
    padding: 0.5rem 0.75rem;
    border: 1px solid rgba(0,0,0,0.12);
    border-radius: 0.5rem;
    background: rgba(0,0,0,0.02);
    font-size: 0.875rem;
}

/* checkbox styling */
.colfilter input[type="checkbox"] {
    accent-color: #3b82f6;
    cursor: pointer;
}
[data-theme="dark"] .colfilter-controls {
    border-color: rgba(255,255,255,0.16);
    background: rgba(255,255,255,0.04);
}

/* Make tables horizontally scrollable in-place */
.colfilter table {
    display: block;
    max-width: 100%;
    overflow-x: auto;
    overflow-y: hidden;

    /* Hide the table's native scrollbar to avoid double bars (we provide a
         sticky mirrored scrollbar instead). */
    scrollbar-width: none;        /* Firefox */
    -ms-overflow-style: none;     /* IE/Edge Legacy */
}

.colfilter table::-webkit-scrollbar {
    height: 0;                    /* WebKit */
}

/* Reserve space so sticky bar doesn't cover last lines */
.colfilter {
    padding-bottom: calc(14px + env(safe-area-inset-bottom));
}

/* sticky horizontal scrollbar (mirror) */
.colfilter .sticky-xbar {
    position: sticky;
    bottom: 0;

    height: 14px;
    overflow-x: auto;
    overflow-y: hidden;
    z-index: 50;

    background: var(--hx-color-white, #fff);
    border-top: 1px solid rgba(0,0,0,.08);
    padding-bottom: env(safe-area-inset-bottom);
}

[data-theme="dark"] .colfilter .sticky-xbar {
    background: var(--hx-color-dark, #111);
    border-top-color: rgba(255,255,255,.12);
}

.colfilter .sticky-xbar__inner {
    height: 1px;
}
"""

anchor_offset_css = """/* Offset in-page anchors for sticky navbar.
     Used by AnchorBlock (<span class=\"lepus-anchor-offset\" id=...>). */
.lepus-anchor-offset {
    display: block;
    height: var(--navbar-height, 5rem);
    margin-top: calc(var(--navbar-height, 5rem) * -1);
}
"""

nav_title_font_size_css = """
nav.hextra-max-navbar-width > a:first-child {
  min-width: 0;
}

nav.hextra-max-navbar-width > a:first-child > span {
  font-size: clamp(1rem, 2.6vw, 1.8rem);
  line-height: 2rem;

  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
"""

sidebar_overflow_css = """/* Let an expanded sidebar section overflow horizontally so the outer
   scroller (overflow-x:auto) shows a horizontal scrollbar when a label (e.g. a
   long debug marker name) is wider than the current sidebar width, instead of
   the label being clipped. Hextra collapses a section via
   `li:not(.open) > div { height:0; overflow:hidden }`; scoping this override to
   `li.open` preserves that collapse clip while only releasing the horizontal
   clip on sections that are actually expanded (height:auto). */
.sidebar-container li.open > div {
    overflow: visible;
}
"""

colfilter_shortcode = """{{ $selected := .Get \"selected\" | default \"\" }}
<div class=\"colfilter\" data-selected=\"{{ $selected }}\">\n  {{ .Inner | markdownify }}\n</div>\n"""

colfilter_js = r"""(() => {
    function parseSelected(container) {
        const raw = (container && container.dataset && container.dataset.selected) ? container.dataset.selected : "";
        const s = (raw || "").trim();
        if (!s) return null;

        const set = new Set();
        s.split(",").map(x => x.trim()).filter(Boolean).forEach(tok => {
            if (/^\d+$/.test(tok)) {
                const n = parseInt(tok, 10);
                if (Number.isFinite(n) && n >= 1) set.add(n); // 1-based
            }
        });
        return set.size ? set : null;
    }

    function getHeaderCells(table) {
        // Prefer thead; fallback to first row
        const thead = table.querySelector("thead tr");
        if (thead) return Array.from(thead.children);

        const firstRow = table.querySelector("tr");
        return firstRow ? Array.from(firstRow.children) : [];
    }

    function setColVisible(table, colIndex1Based, visible) {
        const rows = table.querySelectorAll("tr");
        rows.forEach(tr => {
            const cell = tr.querySelector(`:scope > *:nth-child(${colIndex1Based})`);
            if (cell) cell.style.display = visible ? "" : "none";
        });
    }

    function getBodyRows(table) {
        const tbody = table.querySelector("tbody");
        if (tbody) return Array.from(tbody.querySelectorAll(":scope > tr"));

        // Fallback: all rows except the first header row.
        const rows = Array.from(table.querySelectorAll("tr"));
        return rows.length > 1 ? rows.slice(1) : [];
    }

    function isEmptyCell(cell) {
        if (!cell) return true;

        // Cells can contain non-textual content (e.g. <img>) where textContent is empty.
        // Treat common embedded content as non-empty.
        if (cell.querySelector("img, svg, video, canvas, iframe, object, embed")) return false;
        if (cell.querySelector("details, pre, code")) return false;

        const link = cell.querySelector("a[href]");
        if (link) {
            const linkText = (link.textContent || "").replace(/\u00A0/g, " ").trim();
            if (linkText) return false;
            if (link.querySelector("img, svg")) return false;
        }

        // Normalize non-breaking spaces.
        const text = (cell.textContent || "").replace(/\u00A0/g, " ").trim();
        if (!text) return true;

        // Common "no data" placeholders in our generated tables.
        const lowered = text.toLowerCase();
        if (lowered === "none" || lowered === "null") return true;

        return false;
    }

    function columnHasData(table, colIndex1Based) {
        const rows = getBodyRows(table);
        for (const tr of rows) {
            const cell = tr.querySelector(`:scope > *:nth-child(${colIndex1Based})`);
            if (cell && !isEmptyCell(cell)) return true;
        }
        return false;
    }

    function buildControls(container, table) {
        const headers = getHeaderCells(table);
        if (!headers.length) return;

        const selectedSet = parseSelected(container);

        const controls = document.createElement("div");
        controls.className = "colfilter-controls";
        controls.innerHTML = `<strong style="margin-right:8px;">Display Column: </strong>`;

        headers.forEach((th, i) => {
            const colIndex = i + 1;
            const labelText = (th.textContent || `Col ${colIndex}`).trim() || `Col ${colIndex}`;

            const hasData = columnHasData(table, colIndex);

            const label = document.createElement("label");
            label.style.cssText = "margin-right:12px; white-space:nowrap; user-select:none;";

            const cb = document.createElement("input");
            cb.type = "checkbox";
            // If the column is entirely empty, disable the toggle and keep it unchecked.
            // Otherwise, use selection state (if provided) or default to checked.
            cb.checked = hasData ? (selectedSet ? selectedSet.has(colIndex) : true) : false;
            cb.disabled = !hasData;
            cb.dataset.col = String(colIndex);

            cb.addEventListener("change", () => {
                setColVisible(table, colIndex, cb.checked);
            });

            // Initialize visibility to match initial checked state.
            setColVisible(table, colIndex, cb.checked);

            if (!hasData) {
                label.style.opacity = "0.55";
                label.style.cursor = "not-allowed";
            }

            label.appendChild(cb);
            label.appendChild(document.createTextNode(" " + labelText));
            controls.appendChild(label);
        });

        container.insertBefore(controls, table);
    }

    function ensureStickyXBar(container, table) {
        // The table itself is the scroll container (CSS forces overflow-x).
        const scrollEl = table;

        // Avoid duplicating on hot reload / repeated init.
        const existing = table.nextElementSibling;
        let bar = (existing && existing.classList && existing.classList.contains("sticky-xbar")) ? existing : null;
        if (!bar) {
            bar = document.createElement("div");
            bar.className = "sticky-xbar";
            bar.setAttribute("aria-hidden", "true");

            const inner = document.createElement("div");
            inner.className = "sticky-xbar__inner";
            bar.appendChild(inner);

            table.insertAdjacentElement("afterend", bar);
        }

        const inner = bar.querySelector(":scope > .sticky-xbar__inner");
        if (!inner) return;

        let syncing = false;

        function update() {
            // Only show the mirror bar when horizontal overflow exists.
            const needs = scrollEl.scrollWidth > scrollEl.clientWidth + 1;
            bar.style.display = needs ? "block" : "none";
            if (!needs) return;

            inner.style.width = scrollEl.scrollWidth + "px";
            if (!syncing) {
                syncing = true;
                bar.scrollLeft = scrollEl.scrollLeft;
                syncing = false;
            }
        }

        // Initial sizing after layout.
        requestAnimationFrame(update);

        scrollEl.addEventListener("scroll", () => {
            if (syncing) return;
            syncing = true;
            bar.scrollLeft = scrollEl.scrollLeft;
            syncing = false;
        }, { passive: true });

        bar.addEventListener("scroll", () => {
            if (syncing) return;
            syncing = true;
            scrollEl.scrollLeft = bar.scrollLeft;
            syncing = false;
        }, { passive: true });

        // Keep width in sync when table resizes (sidebar resize, window resize, etc).
        if ("ResizeObserver" in window) {
            const ro = new ResizeObserver(() => update());
            ro.observe(scrollEl);
        } else {
            window.addEventListener("resize", update, { passive: true });
        }
    }

    function initColfilter(root) {
        const scope = root || document;
        scope.querySelectorAll(".colfilter table").forEach(table => {
            const container = table.closest(".colfilter");
            if (!container) return;
            if (container.dataset.colfilterReady === "1") return;
            container.dataset.colfilterReady = "1";
            buildControls(container, table);
            ensureStickyXBar(container, table);
        });
    }

    window.__lepusColfilterInit = initColfilter;

    document.addEventListener("DOMContentLoaded", () => {
        initColfilter(document);
    });
})();
"""

gallery_shortcode = """{{ $layout := .Get "layout" | default "grid" }}
{{ $columns := .Get "columns" | default "3" }}
{{ $images := split (.Get "images") "," }}
{{ $captions := split (.Get "captions") "," }}
{{ $links := split (.Get "links") "," }}

<link rel="stylesheet">
{{ if eq $layout "grid" }}
  <div class="image-gallery" data-columns="{{ $columns }}">
{{ else }}
  <div class="image-gallery-row">
{{ end }}
  {{ range $i, $img := $images }}
    <div class="image-container">
      {{ if and $links (gt (len $links) $i) (ne (index $links $i) "") }}
        <a href="{{ index $links $i | relURL }}">
          <img src="{{ $img | relURL }}" alt="{{ index $captions $i }}">
          <div class="caption">{{ index $captions $i }}</div>
        </a>
      {{ else }}
        <img src="{{ $img | relURL }}" alt="{{ index $captions $i }}">
        <div class="caption">{{ index $captions $i }}</div>
      {{ end }}
    </div>
  {{ end }}
</div>"""


class HugoController():
    def __init__(self, hugo_root: str):
        """
        Initializes HugoController.

        Args:
            hugo_root (str): Path to the Hugo project root directory.

        Returns:
            None
        """
        self.hugo_root = hugo_root
        if not os.path.exists(self.hugo_root):
            os.makedirs(self.hugo_root, exist_ok=True)
        self._configure_git_safe_directory()
        self._clone_theme()
        self._apply_hextra_overrides_and_patch()
        # Build a per-generation config so the externalized sidebar fragment can
        # be cached client-side and invalidated exactly once per regeneration.
        config = copy.deepcopy(hugo_json_template)
        config.setdefault("params", {})["sidebarVersion"] = uuid.uuid4().hex[:12]
        self._save_config(config)
        self.append_custom_css_to_theme(gallery_css)
        self.append_custom_css_to_theme(details_css)
        self.append_custom_css_to_theme(toc_css)
        self.append_custom_css_to_theme(colfilter_css)
        self.append_custom_css_to_theme(anchor_offset_css)
        self.append_custom_css_to_theme(nav_title_font_size_css)
        self.append_custom_css_to_theme(sidebar_overflow_css)
        self._create_gallery_shortcode()
        self._create_colfilter_shortcode()
        self._create_colfilter_js()
        self._inject_colfilter_js_into_theme()
        self._create_shared_sidebar_page()

    @classmethod
    def static_open(cls, hugo_root: str) -> "HugoController":
        """Wrap an existing Hugo project without re-initialising it.

        Use this when the target directory already contains a complete Hugo
        project (config, theme, content) and you only want to save additional
        pages or append CSS — without resetting the config or re-cloning the
        theme.

        Args:
            hugo_root: Path to an existing Hugo project directory.

        Returns:
            HugoController instance pointing at hugo_root.
        """
        instance = object.__new__(cls)
        instance.hugo_root = hugo_root
        instance._configure_git_safe_directory()
        return instance

    def _configure_git_safe_directory(self):
        """
        Configures git to treat all directories as safe to avoid permission issues.
        
        Returns:
            None
        """
        try:
            subprocess.run([
                "git", "config", "--global", "--add", "safe.directory", "*"
            ], check=True, capture_output=True, text=True)
            logger.info("Git safe.directory configured.")
        except subprocess.CalledProcessError as e:
            logger.warning(f"Failed to configure git safe.directory: {e.stderr.strip() if e.stderr else str(e)}")
        except FileNotFoundError:
            logger.warning("git is not installed, skipping safe.directory configuration.")

    def _load_config(self) -> dict:
        """
        Loads Hugo config from hugo.json, or returns default template if not present.

        Returns:
            dict: Hugo configuration.
        """
        config_path = os.path.join(self.hugo_root, "hugo.json")
        if os.path.exists(config_path):
            with open(config_path, "r") as f:
                return json.load(f)
        return hugo_json_template.copy()

    def _save_config(self, config: dict):
        """
        Saves Hugo config to hugo.json.

        Args:
            config (dict): Hugo configuration to save.

        Returns:
            None
        """
        self._write_file(os.path.join(self.hugo_root, "hugo.json"), json.dumps(config, indent=2))

    def _section_title(self, name: str) -> str:
        """
        Generates a section title from a directory name.

        Args:
            name (str): Directory name.

        Returns:
            str: Section title.
        """
        """Generate a section title from a directory name."""
        if not name:
            return "Home"
        return name.replace('_', ' ').replace('-', ' ').capitalize()

    def _update_menu(self, config: dict, identifier: str, name: str, page_ref: str, weight: int = None, first: bool = False):
        """
        Adds or updates a menu item in menu.main.

        Args:
            config (dict): Hugo config.
            identifier (str): Menu item identifier.
            name (str): Menu item name.
            page_ref (str): Page reference.
            weight (int, optional): Menu weight.
            first (bool, optional): Insert as first item.

        Returns:
            None
        """
        """Add or update a menu item in menu.main."""
        menu_item = {
            "identifier": identifier,
            "name": name,
            "pageRef": page_ref,
        }
        if weight is not None:
            menu_item["weight"] = weight
        exists = any(item.get("pageRef") == page_ref for item in config["menu"]["main"])
        if not exists:
            if first:
                config["menu"]["main"].insert(0, menu_item)
            else:
                menu_item["weight"] = menu_item.get("weight", len(config["menu"]["main"]) + 1)
                config["menu"]["main"].append(menu_item)

    def _clone_theme(self):
        """
        Clones the hextra theme into the Hugo project if not present, with error handling and git availability check.

        Returns:
            None
        """
        themes_dir = os.path.join(self.hugo_root, "themes")
        hextra_dir = os.path.join(themes_dir, "hextra")
        # Check if git is available
        if shutil.which("git") is None:
            logger.error("Error: git is not installed or not found in PATH. Please install git to use themes.")
            return
        if not os.path.exists(hextra_dir):
            if not os.path.exists(themes_dir):
                os.makedirs(themes_dir, exist_ok=True)
            try:
                result = subprocess.run([
                    "git", "clone", "https://github.com/imfing/hextra", hextra_dir
                ], check=True, capture_output=True, text=True)
                if result.stdout and result.stdout.strip():
                    logger.info(result.stdout)
                # Checkout specific commit
                result_checkout = subprocess.run([
                    "git", "checkout", "7610118"
                ], cwd=hextra_dir, check=True, capture_output=True, text=True)
                if result_checkout.stdout and result_checkout.stdout.strip():
                    logger.info(result_checkout.stdout)
            except subprocess.CalledProcessError as e:
                logger.error(f"Error cloning hextra theme: {e.stderr.strip() if e.stderr else str(e)}")
                logger.error("You may need to manually install the theme or check your network connection.")

    def _apply_hextra_overrides_and_patch(self):
        """Copy overlay files (layouts, static) and apply sidebar.patch into cloned hextra theme repository.

        Behavior per requirements:
        - Directly writes into themes/hextra (no use of project root override precedence)
        - Uses git apply for patch (no commit/add, continue on failure)
        - Logs errors but does not raise exceptions to stop execution
        - Assumes write permission; skips if overlay directory missing
        """
        overlay_root = os.path.join(os.path.dirname(__file__), "hextra")
        if not os.path.isdir(overlay_root):
            logger.info("Hextra overlay directory not found, skipping overrides.")
            return

        theme_root = os.path.join(self.hugo_root, "themes", "hextra")
        if not os.path.isdir(theme_root):
            logger.error("Hextra theme directory not found; clone may have failed. Skipping overrides & patch.")
            return

        # Copy overlay subdirectories
        for sub in ("layouts", "static"):
            src_dir = os.path.join(overlay_root, sub)
            if not os.path.isdir(src_dir):
                continue
            dst_dir = os.path.join(theme_root, sub)
            for dirpath, dirnames, filenames in os.walk(src_dir):
                rel = os.path.relpath(dirpath, src_dir)
                target_dir = os.path.join(dst_dir, rel) if rel != "." else dst_dir
                os.makedirs(target_dir, exist_ok=True)
                for filename in filenames:
                    src_file = os.path.join(dirpath, filename)
                    dst_file = os.path.join(target_dir, filename)
                    try:
                        shutil.copy2(src_file, dst_file)
                        logger.info(f"Copied override file to theme: {os.path.relpath(dst_file, theme_root)}")
                    except Exception as e:
                        logger.error(f"Error copying {src_file} -> {dst_file}: {e}")

        # Apply patch (sidebar.patch)
        patch_file = os.path.join(overlay_root, "patch", "sidebar.patch")
        if os.path.isfile(patch_file):
            if shutil.which("git") is None:
                logger.error("git not available; skipping patch application.")
            else:
                try:
                    result = subprocess.run(["git", "apply", "--recount", patch_file], cwd=theme_root, capture_output=True, text=True)
                    if result.returncode != 0:
                        stderr = (result.stderr or '').strip()
                        stdout = (result.stdout or '').strip()
                        msg = stderr or stdout or "Unknown error applying patch"
                        logger.error(f"Failed to apply sidebar.patch: {msg}")
                    else:
                        logger.info("Applied sidebar.patch to hextra theme.")
                except Exception as e:
                    logger.error(f"Exception while applying sidebar.patch: {e}")
        else:
            logger.debug("sidebar.patch not found; skipping patch application.")

    def save_page_block(self, page_block: PageBlock):
        """
        Saves a single PageBlock as a markdown file in the Hugo project.
        Automatically handles section index creation and menu updates for the home page.

        Args:
            page_block (PageBlock): The page block to save.

        Returns:
            None
        """
        if page_block.path is None:
            logger.warning("Warning: PageBlock path is None, skipping save.")
            return

        rel_path = page_block.path
        output_dir = os.path.join(self.hugo_root, "content", *rel_path.split("/")[:-1])
        if not os.path.exists(output_dir):
            os.makedirs(output_dir, exist_ok=True)
        filename = rel_path.split("/")[-1]
        output_file = os.path.join(output_dir, filename)
        content = HugoExporter().serialize(page_block)
        with open(output_file, "w") as f:
            f.write(content)

        # Update menu for this page
        def get_top_section(path: str) -> str:
            path = path.lstrip("/")
            parts = path.split("/")
            if not parts or parts[0] == "_index.md":
                return "Home"
            return parts[0]

        if page_block.path:
            section = get_top_section(page_block.path)
            is_home = section == "Home"
            config = self._load_config()
            self._update_menu(
                config,
                identifier=self._section_title(section).lower(),
                name=self._section_title(section),
                page_ref="/" if is_home else f"/{section.lower()}/",
                first=is_home,
                weight=1 if is_home else None
            )
            self._save_config(config)

    def save_pages(self, page_blocks: List[PageBlock]):
        """
        Batch saves multiple PageBlock objects and updates Hugo menu for top-level sections.

        Args:
            page_blocks (List[PageBlock]): List of page blocks to save.

        Returns:
            None
        """
        index_pages = self._create_default_index_pages(page_blocks)
        for page_block in page_blocks + index_pages:
            self.save_page_block(page_block)
    
    def _create_default_index_pages(self, page_blocks: List[PageBlock]):
        """
        Creates default index pages for each section based on the provided page blocks.
        Args:
            page_blocks (List[PageBlock]): List of page blocks to analyze for section paths.
        Returns:
            List[PageBlock]: List of index pages for each section.
        """
        path_without_name = set([os.path.dirname(page_block.path) for page_block in page_blocks if page_block.path])
        path_with_name = [page_block.path for page_block in page_blocks if page_block.path]
        index_pages = []
        for section_path in path_without_name:
            index_path = os.path.join(section_path, "_index.md")
            if index_path in path_with_name:
                continue
            section_title = self._section_title(os.path.basename(section_path))
            index_page = PageBlock(
                title=section_title,
                path=index_path,
                content_blocks=[HeadingBlock(section_title, level=1)]
            )
            index_pages.append(index_page)
        return index_pages

    def append_custom_css_to_theme(self, style_content: str):
        """
        Appends custom CSS styles to the theme's custom.css file.

        Args:
            style_content (str): CSS content to write.

        Returns:
            None
        """
        custom_css_path = os.path.join(self.hugo_root, "themes", "hextra", "assets", "css", "custom.css")
        with open(custom_css_path, 'a') as f:
            f.write("\n" + style_content)

    def _create_gallery_shortcode(self):
        """
        Creates the gallery shortcode in layouts/shortcodes/gallery.html.

        Returns:
            None
        """
        shortcodes_dir = os.path.join(self.hugo_root, "layouts", "shortcodes")
        self._write_file(os.path.join(shortcodes_dir, "gallery.html"), gallery_shortcode)

    def _create_colfilter_shortcode(self):
        """Creates the colfilter shortcode in layouts/shortcodes/colfilter.html."""
        shortcodes_dir = os.path.join(self.hugo_root, "layouts", "shortcodes")
        self._write_file(os.path.join(shortcodes_dir, "colfilter.html"), colfilter_shortcode)

    def _create_colfilter_js(self):
        """Creates static/js/colfilter.js in the Hugo project."""
        js_dir = os.path.join(self.hugo_root, "static", "js")
        self._write_file(os.path.join(js_dir, "colfilter.js"), colfilter_js)

    def _inject_colfilter_js_into_theme(self):
        """Injects <script src=".../js/colfilter.js"> into hextra theme templates.

        The hextra theme doesn't expose a stable custom hook across all versions.
        We patch a small set of known partials/base templates for the pinned commit.
        Fails soft (log + continue) if none found.
        """
        theme_root = os.path.join(self.hugo_root, "themes", "hextra")
        if not os.path.isdir(theme_root):
            logger.warning("Hextra theme directory not found; skipping colfilter.js injection.")
            return

        # Hextra has a single, stable scripts entrypoint included once per page:
        # baseof.html -> {{ partial "scripts.html" . }}
        # In the pinned theme, that file lives at layouts/_partials/scripts.html.
        script_tag = '<script src="{{ "js/colfilter.js" | relURL }}"></script>'
        primary = os.path.join(theme_root, "layouts", "_partials", "scripts.html")
        fallback = os.path.join(theme_root, "layouts", "_partials", "head.html")

        target = primary if os.path.isfile(primary) else (fallback if os.path.isfile(fallback) else None)
        if not target:
            logger.warning("No suitable theme template found for colfilter.js injection; colfilter UI may not work.")
            return

        try:
            with open(target, "r", encoding="utf-8") as f:
                content = f.read()
            if "colfilter.js" in content:
                logger.info(f"colfilter.js already injected in theme: {os.path.relpath(target, theme_root)}")
                return

            # scripts.html is usually a partial (no </head>/<body>), so append is safest.
            content = content.rstrip() + "\n" + script_tag + "\n"

            with open(target, "w", encoding="utf-8") as f:
                f.write(content)
            logger.info(f"Injected colfilter.js into theme template: {os.path.relpath(target, theme_root)}")
        except Exception as e:
            logger.warning(f"Failed to inject colfilter.js into {target}: {e}")

    def _create_shared_sidebar_page(self):
        """Creates the hidden Hugo page that renders the shared sidebar fragment."""
        sidebar_page = """---
title: "Sidebar"
layout: "shared-sidebar"
url: "/sidebar.html"
build:
  list: never
  render: always
sidebar:
  hide: true
  exclude: true
---
"""
        self._write_file(os.path.join(self.hugo_root, "content", "_sidebar.md"), sidebar_page)

    def update_base_url(self, base_url: str):
        """
        Updates the baseURL in hugo.json config.

        Args:
            base_url (str): New base URL to set.

        Returns:
            None
        """
        config = self._load_config()
        config["baseURL"] = base_url
        self._save_config(config)
    
    def _write_file(self, file_path: str, content: str):
        """
        Writes content to a file, creating directories as needed.

        Args:
            file_path (str): Path to the file.
            content (str): Content to write.

        Returns:
            None
        """
        if not os.path.exists(os.path.dirname(file_path)):
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, 'w') as f:
            f.write(content)