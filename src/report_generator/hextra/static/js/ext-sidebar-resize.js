/**
 * Hextra Sidebar Resize Extension
 * Provides drag-to-resize functionality for the sidebar
 */
(function() {
  const STORAGE_KEY = 'hextra.sidebar.width';
  const MIN_WIDTH = 180;
  const MAX_WIDTH = 640;

  function getSidebar() {
    return document.querySelector('aside.hextra-sidebar-container[data-resizable]');
  }

  function applyStoredWidth(sidebar) {
    const storedWidth = localStorage.getItem(STORAGE_KEY);
    if (storedWidth) {
      sidebar.style.width = storedWidth + 'px';
    }
  }

  // Apply the stored width synchronously, before first paint. This script is a
  // classic (non-deferred) script placed right after </aside>, so it runs while
  // the parser is still in <body>: the sidebar element already exists and gets
  // its saved width as the initial painted width, instead of visibly growing
  // from the default width to the saved width on every navigation.
  (function applyEarly() {
    const sidebar = getSidebar();
    if (sidebar) {
      applyStoredWidth(sidebar);
    }
  })();

  function init() {
    const sidebar = getSidebar();
    if (!sidebar) return;

    const handle = sidebar.querySelector('[data-resize-handle]');
    if (!handle) return;

    // Width was applied pre-paint; reapply defensively in case layout settled
    // differently (cheap and idempotent).
    applyStoredWidth(sidebar);
    
    let startX = 0;
    let startWidth = 0;
    let isDragging = false;

    // Visual feedback for handle
    function updateHandleOpacity(highlight) {
      const indicator = handle.firstElementChild;
      if (indicator) {
        indicator.style.opacity = highlight ? '0.7' : '0.25';
      }
    }

    // Start dragging
    function handleMouseDown(e) {
      isDragging = true;
      startX = e.clientX;
      startWidth = parseInt(getComputedStyle(sidebar).width, 10);
      document.body.style.userSelect = 'none';
      updateHandleOpacity(true);
    }

    // Handle dragging
    function handleMouseMove(e) {
      if (!isDragging) return;
      
      const deltaX = e.clientX - startX;
      let newWidth = startWidth + deltaX;
      
      // Apply constraints
      if (newWidth < MIN_WIDTH) newWidth = MIN_WIDTH;
      if (newWidth > MAX_WIDTH) newWidth = MAX_WIDTH;
      
      sidebar.style.width = newWidth + 'px';
    }

    // End dragging
    function handleMouseUp() {
      if (!isDragging) return;
      
      isDragging = false;
      document.body.style.userSelect = '';
      
      const finalWidth = parseInt(getComputedStyle(sidebar).width, 10);
      localStorage.setItem(STORAGE_KEY, finalWidth);
      updateHandleOpacity(false);
    }

    // Keyboard nudging
    function nudgeWidth(delta) {
      let currentWidth = parseInt(getComputedStyle(sidebar).width, 10) + delta;
      
      if (currentWidth < MIN_WIDTH) currentWidth = MIN_WIDTH;
      if (currentWidth > MAX_WIDTH) currentWidth = MAX_WIDTH;
      
      sidebar.style.width = currentWidth + 'px';
      localStorage.setItem(STORAGE_KEY, currentWidth);
    }

    // Event listeners
    handle.addEventListener('mousedown', handleMouseDown);
    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    
    handle.addEventListener('mouseenter', () => {
      if (!isDragging) updateHandleOpacity(true);
    });
    
    handle.addEventListener('mouseleave', () => {
      if (!isDragging) updateHandleOpacity(false);
    });

    // Keyboard controls
    handle.addEventListener('keydown', (e) => {
      switch(e.key) {
        case 'ArrowLeft':
          e.preventDefault();
          nudgeWidth(-12);
          break;
        case 'ArrowRight':
          e.preventDefault();
          nudgeWidth(12);
          break;
        case 'Home':
          e.preventDefault();
          sidebar.style.width = MIN_WIDTH + 'px';
          localStorage.setItem(STORAGE_KEY, MIN_WIDTH);
          break;
        case 'End':
          e.preventDefault();
          sidebar.style.width = MAX_WIDTH + 'px';
          localStorage.setItem(STORAGE_KEY, MAX_WIDTH);
          break;
      }
    });
  }

  // Initialize when DOM is ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

