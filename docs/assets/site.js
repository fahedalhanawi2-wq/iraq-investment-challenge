/*
 * Behaviour for the generated leaderboard page. The page is complete without
 * this file: every team's breakdown is in the HTML. The script adds the
 * language switch, sorting, the school filter and collapsible breakdowns.
 */
(function () {
  'use strict';

  var doc = document;
  var board = doc.getElementById('board');
  var source = doc.getElementById('iic-messages');
  if (!board || !source || !window.Daad) {
    doc.documentElement.setAttribute('data-daad-ready', '');
    return;
  }

  var daad = window.Daad.createDaad({
    messages: JSON.parse(source.textContent),
    default: 'en',
    locales: { en: 'en-GB', ar: 'ar-IQ' },
  });

  var body = board.tBodies[0];
  var teams = Array.prototype.slice.call(body.querySelectorAll('tr.team'));
  var filter = doc.getElementById('school-filter');
  var sortBy = doc.getElementById('sort-by');
  var count = doc.getElementById('board-count');
  var empty = doc.getElementById('board-empty');
  var TEXT_KEYS = { team: true, school: true };
  var METRICS = { return: true, sharpe: true, drawdown: true, thesis: true };
  var state = { key: 'rank', direction: 'asc' };

  function detailOf(row) {
    return doc.getElementById(row.id.replace('team-', 'detail-'));
  }

  function toggleOf(row) {
    return row.querySelector('.team-toggle');
  }

  // ---------- breakdown panels ----------

  function setOpen(row, open) {
    var detail = detailOf(row);
    var toggle = toggleOf(row);
    if (!detail || !toggle) return;
    detail.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    row.classList.toggle('is-open', open);
  }

  teams.forEach(function (row) {
    setOpen(row, false);
    var toggle = toggleOf(row);
    if (toggle) {
      toggle.addEventListener('click', function () {
        setOpen(row, toggle.getAttribute('aria-expanded') !== 'true');
      });
    }
    var detail = detailOf(row);
    var close = detail && detail.querySelector('.panel-close');
    if (close) {
      close.addEventListener('click', function () {
        setOpen(row, false);
        if (toggle) toggle.focus();
      });
    }
  });

  // A link such as #team-T03 opens that team's breakdown.
  function openFromHash() {
    var match = /^#(?:team|detail)-(.+)$/.exec(window.location.hash);
    var row = match && doc.getElementById('team-' + match[1]);
    if (row && !row.hidden) {
      setOpen(row, true);
      row.scrollIntoView({ block: 'start' });
    }
  }

  // ---------- sorting ----------

  function valueOf(row, key) {
    var raw = row.getAttribute('data-' + key);
    if (key === 'school') {
      // Sort by the school's displayed name, which changes with the language.
      var cell = row.querySelector('[data-col="school"]');
      return cell ? cell.textContent : raw;
    }
    return TEXT_KEYS[key] ? raw : Number(raw);
  }

  function compare(key, direction) {
    var sign = direction === 'asc' ? 1 : -1;
    var collator = new Intl.Collator(daad.lang, { numeric: true, sensitivity: 'base' });
    return function (a, b) {
      var x = valueOf(a, key);
      var y = valueOf(b, key);
      var result = TEXT_KEYS[key] ? collator.compare(x, y) : x - y;
      // Ties keep the official order, so the table never shuffles at random.
      return result * sign || Number(a.getAttribute('data-order')) - Number(b.getAttribute('data-order'));
    };
  }

  function sort(key, direction) {
    state = { key: key, direction: direction };
    teams.slice().sort(compare(key, direction)).forEach(function (row) {
      body.appendChild(row);
      var detail = detailOf(row);
      if (detail) body.appendChild(detail);
    });

    Array.prototype.forEach.call(board.tHead.querySelectorAll('th'), function (cell) {
      var button = cell.querySelector('.sort');
      if (!button) return;
      if (button.getAttribute('data-sort') === key) {
        cell.setAttribute('aria-sort', direction === 'asc' ? 'ascending' : 'descending');
      } else {
        cell.removeAttribute('aria-sort');
      }
    });

    if (sortBy && sortBy.value !== key) sortBy.value = key;
    // On a phone only one metric column fits; show the one being sorted.
    if (METRICS[key]) board.setAttribute('data-metric', key);
  }

  Array.prototype.forEach.call(board.tHead.querySelectorAll('.sort'), function (button) {
    button.addEventListener('click', function () {
      var key = button.getAttribute('data-sort');
      var first = button.getAttribute('data-first') || 'asc';
      var direction = state.key === key ? (state.direction === 'asc' ? 'desc' : 'asc') : first;
      sort(key, direction);
    });
  });

  if (sortBy) {
    sortBy.addEventListener('change', function () {
      var button = board.tHead.querySelector('.sort[data-sort="' + sortBy.value + '"]');
      sort(sortBy.value, (button && button.getAttribute('data-first')) || 'asc');
    });
  }

  // ---------- school filter ----------

  function applyFilter() {
    var school = filter ? filter.value : '';
    var shown = 0;
    teams.forEach(function (row) {
      var visible = !school || row.getAttribute('data-school') === school;
      row.hidden = !visible;
      if (visible) shown += 1;
      else setOpen(row, false);
    });
    if (empty) empty.hidden = shown > 0;
    if (count) {
      count.setAttribute('data-i18n-vars', JSON.stringify({ shown: String(shown), total: String(teams.length) }));
      daad.apply(count);
    }
  }

  if (filter) filter.addEventListener('change', applyFilter);

  // Text sorts depend on the language, so redo them when it changes.
  daad.on(function () {
    if (TEXT_KEYS[state.key]) sort(state.key, state.direction);
  });

  window.addEventListener('hashchange', openFromHash);
  openFromHash();
})();
