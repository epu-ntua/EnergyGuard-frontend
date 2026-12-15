// "On this page" pane of the documentation guides (core/partials/doc-toc.html).
//
// The pane lists every element of the page with an id and a data-toc-label (and an
// optional data-toc-number). It stays hidden unless the page is long: more than
// MIN_SCREENS screens high, measured in the browser so that text, images and tables
// all count. It is only shown on xl screens, where the column beside the text is free.
(function () {
  var MIN_SCREENS = 2;

  var nav = document.querySelector('[data-doc-toc]');
  var column = document.querySelector('[data-doc-toc-column]');
  if (!nav || !column) return;
  var sections = Array.prototype.slice.call(document.querySelectorAll('[id][data-toc-label]'));
  if (sections.length < 2) return;  // one entry is no navigation

  var links = sections.map(function (section) {
    var link = document.createElement('a');
    link.href = '#' + section.id;
    // The heading of a part groups the steps listed after it
    if ('tocPart' in section.dataset) link.className = 'doc-toc-part';
    if (section.dataset.tocNumber) {
      var number = document.createElement('span');
      number.className = 'doc-toc-number';
      number.textContent = section.dataset.tocNumber;
      link.appendChild(number);
    }
    var label = document.createElement('span');
    label.textContent = section.dataset.tocLabel;
    link.appendChild(label);
    nav.appendChild(link);
    return link;
  });

  function navbarHeight() {
    var value = getComputedStyle(document.documentElement).getPropertyValue('--phoenix-navbar-top-height').trim();
    var size = parseFloat(value) || 4;
    if (value.slice(-2) === 'px') return size;
    return size * parseFloat(getComputedStyle(document.documentElement).fontSize);
  }

  // Shown only while the page is long. Lazy images change the height as they load,
  // so the height is watched rather than measured once.
  function toggle() {
    var long = document.documentElement.scrollHeight > MIN_SCREENS * window.innerHeight;
    column.classList.toggle('d-xl-block', long);
  }

  // Mark the section whose top was passed last, as the page scrolls.
  function markCurrent() {
    var offset = navbarHeight() + 40;
    var current = 0;
    sections.forEach(function (section, index) {
      if (section.getBoundingClientRect().top - offset <= 0) current = index;
    });
    // At the bottom of the page the last sections never reach the top: mark the last one.
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2) current = sections.length - 1;
    links.forEach(function (link, index) {
      link.classList.toggle('active', index === current);
      if (index === current) link.setAttribute('aria-current', 'true'); else link.removeAttribute('aria-current');
    });
  }

  var reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  // The page's layout makes a plain #anchor jump scroll the wrong element and push the
  // top navbar down, so the window is scrolled here, below the navbar.
  links.forEach(function (link, index) {
    link.addEventListener('click', function (event) {
      event.preventDefault();
      var section = sections[index];
      var top = window.scrollY + section.getBoundingClientRect().top - navbarHeight() - 24;
      window.scrollTo({ top: top, behavior: reducedMotion.matches ? 'auto' : 'smooth' });
      history.replaceState(null, '', link.getAttribute('href'));
      // The plain jump would also have moved the keyboard to the section: the next Tab
      // continues from there, and a screen reader reads it.
      if (!section.hasAttribute('tabindex')) section.setAttribute('tabindex', '-1');
      section.focus({ preventScroll: true });
    });
  });

  window.addEventListener('scroll', markCurrent, { passive: true });
  window.addEventListener('resize', function () { toggle(); markCurrent(); });
  if (window.ResizeObserver) new ResizeObserver(toggle).observe(document.body);
  else window.addEventListener('load', toggle);
  toggle();
  markCurrent();
})();
