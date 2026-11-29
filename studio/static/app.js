/* Content Studio - plain browser JS, no build step. */

const state = {
  overview: null,
  videos: [],
  schedule: null,
  analytics: null,
  catalog: null,
  system: null,
  jobs: null,
  filters: { category: '', kind: '', status: '' },
  draft: { category: 'gaming', format: 'gaming-top5', topic: 'random', count: 5, cadence: 120, note: '' },
  nextSlot: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function num(value) {
  return value == null ? '--' : Number(value).toLocaleString();
}

function fmtLocal(iso) {
  if (!iso) return '--';
  const d = new Date(iso);
  if (isNaN(d)) return '--';
  return d.toLocaleString(undefined, {
    weekday: 'short', day: '2-digit', month: 'short',
    hour: '2-digit', minute: '2-digit',
  });
}

function fmtUtc(iso) {
  if (!iso) return '--';
  const d = new Date(iso);
  if (isNaN(d)) return '--';
  return d.toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
}

function fmtGap(minutes) {
  if (minutes == null) return '--';
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return (h ? h + ' h ' : '') + (m ? m + ' min' : h ? '' : minutes + ' min');
}

function shortId(id) {
  return id ? String(id).replace(/^job-/, '').slice(0, 34) : '--';
}

function toast(message, tone) {
  const el = $('#toast');
  el.textContent = message;
  el.className = 'toast' + (tone ? ' ' + tone : '');
  el.hidden = false;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => { el.hidden = true; }, 6000);
}

async function api(path, options) {
  const res = await fetch(path, options);
  const text = await res.text();
  let body = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = { detail: text }; }
  if (!res.ok) {
    const detail = (body && (body.detail || body.error)) || res.statusText;
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return body;
}

function pill(text, tone) {
  return '<span class="pill pill-' + tone + '">' + esc(text) + '</span>';
}

function statusPill(status) {
  const map = {
    published: ['published', 'ok'], part_published: ['part published', 'warn'],
    unpublished: ['not published', 'mute'], queued: ['queued', 'warn'],
    scheduled: ['scheduled', 'ok'],
    done: ['done', 'ok'], producing: ['producing', 'warn'],
    needs_review: ['needs review', 'warn'], failed: ['failed', 'bad'],
    cancelled: ['cancelled', 'mute'], ready: ['ready', 'ok'],
    posted: ['posted', 'ok'], pending: ['pending', 'warn'],
    enforced: ['enforced', 'ok'], advisory: ['advisory', 'warn'],
    unstated_in_code: ['unstated in code', 'mute'], conflicting: ['conflicting', 'bad'],
    active: ['active', 'ok'], planned: ['planned', 'warn'],
  };
  const row = map[status] || [String(status || 'unknown').replace(/_/g, ' '), 'mute'];
  return pill(row[0], row[1]);
}

/* ---------- navigation ---------- */

function show(view) {
  $$('.nav-item').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.view === view));
  $$('.view').forEach((section) => section.classList.toggle('is-active', section.id === 'view-' + view));
  if (view === 'analytics') loadAnalytics();
  if (view === 'schedule') loadSchedule();
  if (view === 'create') loadJobs();
  if (view === 'system') loadSystem();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

$$('.nav-item').forEach((btn) => btn.addEventListener('click', () => show(btn.dataset.view)));
$$('[data-jump]').forEach((btn) => btn.addEventListener('click', () => show(btn.dataset.jump)));

/* ---------- overview ---------- */

function renderOverview() {
  const data = state.overview;
  if (!data) return;
  const videos = data.videos || {};
  const jobs = data.jobs || {};

  $('#workerPill').className = 'pill ' + (data.worker && data.worker.running ? 'pill-ok' : 'pill-bad');
  $('#workerPill').textContent = data.worker && data.worker.running
    ? 'worker live' + (data.worker.pid ? ' · pid ' + data.worker.pid : '')
    : 'worker stopped';
  $('#accounts').textContent = 'YouTube ' + ((data.accounts || {}).youtube || '--')
    + ' · Instagram @' + ((data.accounts || {}).instagram || '--');

  $('#nextSlotLocal').textContent = fmtLocal(data.next_slot);
  $('#nextSlotUtc').textContent = fmtUtc(data.next_slot);
  state.nextSlot = data.next_slot;
  tickCountdown();

  $('#statGrid').innerHTML = [
    stat('Videos on disk', num(videos.total), videos.published + ' fully published'),
    stat('Published', num(videos.published), videos.part_published + ' part published', 'accent'),
    stat('Waiting on a slot', num(videos.unpublished), 'built or in progress'),
    stat('Release gap', fmtGap(data.cadence_minutes), data.schedule_only ? 'schedule-only is ON' : 'schedule-only is OFF'),
    stat('Production jobs', num((jobs.by_status || {}).queued || 0), jobs.created_videos + ' / ' + jobs.planned_videos + ' videos created'),
  ].join('');

  renderUpcoming();
  renderLatest();
}

function stat(label, value, sub, extra) {
  return '<div class="stat ' + (extra || '') + '">'
    + '<span class="label">' + esc(label) + '</span>'
    + '<span class="value">' + esc(value) + '</span>'
    + '<span class="sub">' + esc(sub || '') + '</span></div>';
}

function renderUpcoming() {
  const box = $('#upcoming');
  const entries = (state.schedule && state.schedule.entries) || [];
  const open = entries.filter((e) => ['queued', 'pending', 'scheduled'].includes(e.status));
  if (!open.length) {
    box.innerHTML = '<div class="empty">No slot is queued. Open Schedule and queue a reviewed export.</div>';
    return;
  }
  box.innerHTML = open.map((entry) => (
    '<div class="row"><div class="info"><div class="title">' + esc(entry.label || shortId(entry.id))
    + '</div><div class="sub">' + esc(entry.platform || '') + ' · ' + esc(fmtLocal(entry.run_at))
    + ' · ' + esc(fmtUtc(entry.run_at)) + '</div></div>'
    + statusPill(entry.status) + '</div>'
  )).join('');
}

function renderLatest() {
  const box = $('#latestVideos');
  const rows = state.videos.slice(0, 6);
  if (!rows.length) {
    box.innerHTML = '<div class="empty">No episode has been built yet.</div>';
    return;
  }
  box.innerHTML = rows.map((video) => (
    '<div class="row"><div class="info"><div class="title">' + esc(video.title)
    + '</div><div class="sub">' + esc(video.kind) + ' · ' + esc(video.published_at ? fmtLocal(video.published_at) : 'not published')
    + '</div></div>' + statusPill(video.status) + '</div>'
  )).join('');
}

function tickCountdown() {
  const el = $('#nextSlotCountdown');
  if (!el || !state.nextSlot) return;
  const diff = new Date(state.nextSlot) - new Date();
  if (isNaN(diff)) { el.textContent = '--'; return; }
  if (diff <= 0) { el.textContent = 'slot is due now'; return; }
  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  const s = Math.floor((diff % 60000) / 1000);
  el.textContent = 'in ' + h + 'h ' + String(m).padStart(2, '0') + 'm ' + String(s).padStart(2, '0') + 's';
}
setInterval(tickCountdown, 1000);

/* ---------- schedule ---------- */

async function loadSchedule() {
  try {
    state.schedule = await api('/api/schedule');
    $('#scheduleSlot').textContent = 'next slot ' + fmtLocal(state.schedule.next_slot);
    const worker = state.schedule.worker || {};
    $('#scheduleWorker').className = 'pill ' + (worker.running ? 'pill-ok' : 'pill-bad');
    $('#scheduleWorker').textContent = worker.running
      ? 'worker live' + (worker.pending != null ? ' · ' + worker.pending + ' pending' : '')
      : 'worker stopped';

    const body = $('#scheduleTable tbody');
    const entries = state.schedule.entries || [];
    body.innerHTML = entries.length ? entries.map((entry) => (
      '<tr><td class="num">' + esc(fmtLocal(entry.run_at)) + '<br><span class="muted small">'
      + esc(fmtUtc(entry.run_at)) + '</span></td>'
      + '<td>' + esc(entry.platform || '--') + '</td>'
      + '<td class="wrap">' + esc(entry.label || shortId(entry.id)) + '</td>'
      + '<td>' + statusPill(entry.status) + '</td>'
      + '<td>' + (entry.url ? '<a href="' + esc(entry.url) + '" target="_blank" rel="noopener">open</a>' : '<span class="muted">--</span>') + '</td></tr>'
    )).join('') : '<tr><td colspan="5" class="empty">The ledger is empty. Nothing has been queued in schedule-only mode yet.</td></tr>';

    renderReady();
  } catch (error) {
    toast('Schedule failed: ' + error.message, 'bad');
  }
}

function renderReady() {
  const box = $('#readyList');
  const ready = state.videos.filter((v) => v.has_export && (!v.platforms || !Object.keys(v.platforms).length));
  if (!ready.length) {
    box.innerHTML = '<div class="empty">Every export on disk already has a post, or no reviewed export exists yet.</div>';
    return;
  }
  box.innerHTML = ready.map((video) => (
    '<div class="row"><div class="info"><div class="title">' + esc(video.title)
    + '</div><div class="sub">' + esc(video.kind) + ' · ' + esc(video.id) + '</div></div>'
    + '<button class="btn btn-ghost btn-small" data-queue="' + esc(video.id) + '">Queue slot</button></div>'
  )).join('');
  box.querySelectorAll('[data-queue]').forEach((btn) => {
    btn.addEventListener('click', () => openQueue(btn.dataset.queue));
  });
}

async function openQueue(videoId) {
  let plan;
  try {
    plan = await api('/api/schedule/plan/' + encodeURIComponent(videoId));
  } catch (error) {
    toast(error.message, 'bad');
    return;
  }
  const back = document.createElement('div');
  back.className = 'modal-back';
  back.innerHTML = '<form class="modal"><h3>Queue this video</h3>'
    + '<p><strong>' + esc(plan.video) + '</strong><br>Slot: ' + esc(fmtLocal(plan.slot))
    + ' (' + esc(fmtUtc(plan.slot)) + ')<br>Gap: ' + esc(fmtGap(plan.cadence_minutes))
    + '</p><p>Type <code>' + esc(plan.confirm_token) + '</code> to confirm. This queues the slot; the worker posts it when the time comes.</p>'
    + '<input class="input" name="confirm" autocomplete="off" placeholder="' + esc(plan.confirm_token) + '">'
    + '<div class="modal-foot"><button type="button" class="btn btn-ghost" data-close>Cancel</button>'
    + '<button type="submit" class="btn btn-primary">Queue slot</button></div></form>';
  document.body.appendChild(back);
  const close = () => back.remove();
  back.querySelector('[data-close]').addEventListener('click', close);
  back.addEventListener('click', (event) => { if (event.target === back) close(); });
  back.querySelector('form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const confirm = back.querySelector('input').value;
    try {
      await api('/api/schedule/queue/' + encodeURIComponent(videoId), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm }),
      });
      close();
      toast('Queued ' + videoId + ' for ' + fmtLocal(plan.slot), 'ok');
      await Promise.all([loadAll(), loadSchedule()]);
    } catch (error) {
      toast('Not queued: ' + error.message, 'bad');
    }
  });
}

/* ---------- library ---------- */

function renderLibrary() {
  const body = $('#libraryTable tbody');
  const rows = state.videos.filter((video) => {
    if (state.filters.category && video.category !== state.filters.category) return false;
    if (state.filters.kind && videoFormatId(video) !== state.filters.kind) return false;
    if (state.filters.status && video.status !== state.filters.status) return false;
    return true;
  });
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="7" class="empty">No video matches these filters.</td></tr>';
    return;
  }
  body.innerHTML = rows.map((video) => {
    const links = Object.entries(video.platforms || {}).map(([platform, post]) => (
      post.url ? '<a href="' + esc(post.url) + '" target="_blank" rel="noopener">' + esc(platform) + '</a>' : ''
    )).filter(Boolean).join(' · ');
    const views = video.measured_views == null ? '<span class="muted">no sample</span>' : num(video.measured_views);
    return '<tr><td class="wrap"><strong>' + esc(video.title) + '</strong><br><span class="muted small">'
      + esc(video.id) + '</span></td>'
      + '<td>' + esc(categoryLabel(video.category)) + '</td>'
      + '<td>' + esc(formatLabel(video.format) || video.kind) + '</td>'
      + '<td>' + statusPill(video.status) + '</td>'
      + '<td class="num">' + views + '</td>'
      + '<td class="num">' + esc(fmtLocal(video.created_at)) + '</td>'
      + '<td>' + (links || '<span class="muted">--</span>') + '</td></tr>';
  }).join('');
}

function categoryLabel(id) {
  const rows = (state.catalog && state.catalog.categories) || [];
  const found = rows.find((row) => row.id === id);
  return found ? found.label : (id || 'gaming');
}

const LEGACY_FORMATS = {
  top5: 'gaming-top5', listicle: 'gaming-listicle',
  standalone: 'gaming-standalone', explainer: 'gaming-explainer',
};

function videoFormatId(video) {
  return video.format || LEGACY_FORMATS[video.kind] || video.kind || '';
}

function formatLabel(id) {
  const rows = (state.catalog && state.catalog.formats) || [];
  const wanted = LEGACY_FORMATS[id] || id;
  const found = rows.find((row) => row.id === wanted);
  return found ? found.label : id;
}

function renderFormatFilter() {
  const select = $('#kindFilter');
  const rows = (state.catalog && state.catalog.formats) || [];
  const byCategory = {};
  rows.forEach((row) => {
    (byCategory[row.category] = byCategory[row.category] || []).push(row);
  });
  const groups = Object.keys(byCategory).map((category) => (
    '<optgroup label="' + esc(categoryLabel(category)) + '">'
    + byCategory[category].map((row) => (
      '<option value="' + esc(row.id) + '">' + esc(row.label)
      + (row.available ? '' : ' (planned)') + '</option>'
    )).join('')
    + '</optgroup>'
  )).join('');
  select.innerHTML = '<option value="">All formats</option>' + groups;
  select.value = state.filters.kind;
}

function renderCategoryFilter() {
  const select = $('#categoryFilter');
  const rows = (state.catalog && state.catalog.categories) || [];
  const current = state.filters.category;
  select.innerHTML = '<option value="">All categories</option>' + rows.map((row) => (
    '<option value="' + esc(row.id) + '">' + esc(row.label) + '</option>'
  )).join('');
  select.value = current;
}

$('#categoryFilter').addEventListener('change', (event) => {
  state.filters.category = event.target.value;
  renderLibrary();
});
$('#kindFilter').addEventListener('change', (event) => {
  state.filters.kind = event.target.value;
  renderLibrary();
});
$('#statusFilter').addEventListener('change', (event) => {
  state.filters.status = event.target.value;
  renderLibrary();
});

/* ---------- analytics ---------- */

async function loadAnalytics() {
  try {
    state.analytics = await api('/api/analytics');
    renderAnalytics();
  } catch (error) {
    toast('Analytics failed: ' + error.message, 'bad');
  }
}

function renderAnalytics() {
  const data = state.analytics;
  if (!data) return;
  const over = data.overview || {};
  $('#analyticsStats').innerHTML = [
    stat('Measured posts', num(over.sampled_posts), 'of ' + (over.posts || 0) + ' platform posts', 'accent'),
    stat('Views', over.totals ? num(over.totals.views) : 'no data', over.totals ? 'sum of latest samples' : 'no sample recorded'),
    stat('Likes', over.totals ? num(over.totals.likes) : 'no data', 'latest samples'),
    stat('Comments', over.totals ? num(over.totals.comments) : 'no data', 'latest samples'),
    stat('Published videos', num(over.published_videos), 'from ' + num(over.videos) + ' on disk'),
  ].join('');

  $('#wentWell').innerHTML = (data.went_well || []).map((line) => '<li>' + esc(line) + '</li>').join('');
  $('#wentBadly').innerHTML = (data.did_not || []).map((line) => '<li>' + esc(line) + '</li>').join('');
  $('#dataNotes').innerHTML = (data.notes || []).map((line) => '<li>' + esc(line) + '</li>').join('');

  const formatBody = $('#formatTable tbody');
  const formats = Object.entries(over.by_format || {});
  formatBody.innerHTML = formats.length ? formats.map(([kind, row]) => (
    '<tr><td>' + esc(kind) + '</td><td class="num">' + num(row.videos) + '</td>'
    + '<td class="num">' + num(row.measured) + '</td><td class="num">' + num(row.views) + '</td></tr>'
  )).join('') : '<tr><td colspan="4" class="empty">No video on disk yet.</td></tr>';

  const metricBody = $('#metricTable tbody');
  const metrics = data.metrics || [];
  metricBody.innerHTML = metrics.length ? metrics.map((row) => (
    '<tr><td class="wrap"><strong>' + esc(row.label) + '</strong><br><span class="muted small">'
    + esc(row.id) + '</span></td>'
    + '<td class="wrap"><code>' + esc(row.formula) + '</code></td>'
    + '<td class="wrap">' + esc(row.why) + '</td>'
    + '<td>' + esc(row.source) + '</td></tr>'
  )).join('') : '<tr><td colspan="4" class="empty">No metric vocabulary reported.</td></tr>';

  const growthBody = $('#growthTable tbody');
  const rows = [];
  state.videos.forEach((video) => {
    Object.entries(video.performance || {}).forEach(([platform, detail]) => {
      if (!detail.samples) return;
      rows.push({ video, platform, detail });
    });
  });
  growthBody.innerHTML = rows.length ? rows.map(({ video, platform, detail }) => {
    const growth = detail.growth
      ? (detail.growth.views >= 0 ? '+' : '') + num(detail.growth.views) + ' views'
        + (detail.growth.views_per_hour != null ? ' · ' + detail.growth.views_per_hour + '/h' : '')
      : '<span class="muted">needs a second sample</span>';
    return '<tr><td class="wrap">' + esc(video.title) + '</td><td>' + esc(platform) + '</td>'
      + '<td class="num">' + num(detail.samples) + '</td>'
      + '<td class="num">' + (detail.latest ? num(detail.latest.views) : '--') + '</td>'
      + '<td class="num">' + growth + '</td>'
      + '<td class="num">' + (detail.hours != null ? detail.hours + ' h' : '--') + '</td></tr>';
  }).join('') : '<tr><td colspan="6" class="empty">No sample has been recorded. Run <code>top5.py social sample</code> first.</td></tr>';
}

$('#refreshAnalytics').addEventListener('click', loadAnalytics);

/* ---------- create ---------- */

function currentFormat() {
  const formats = (state.catalog && state.catalog.formats) || [];
  return formats.find((row) => row.id === state.draft.format) || null;
}

function currentCategory() {
  const rows = (state.catalog && state.catalog.categories) || [];
  return rows.find((row) => row.id === state.draft.category) || null;
}

function categoryTopics(category) {
  const rows = (state.catalog && state.catalog.categories) || [];
  const found = rows.find((row) => row.id === category);
  return (found && found.topics) || [];
}

function renderCategoryChoices() {
  const rows = (state.catalog && state.catalog.categories) || [];
  $('#categoryChoices').innerHTML = rows.map((row) => {
    const active = (row.active_formats || []).length;
    const sub = row.available
      ? active + ' active format' + (active === 1 ? '' : 's')
      : 'planned: adapter not installed';
    return '<button class="choice' + (row.available ? '' : ' is-blocked') + '" data-category="'
      + esc(row.id) + '" title="' + esc(row.summary || '') + '"><strong>' + esc(row.label)
      + '</strong><span>' + esc(sub) + '</span></button>';
  }).join('');
  $$('[data-category]').forEach((btn) => btn.addEventListener('click', () => {
    state.draft.category = btn.dataset.category;
    const cat = currentCategory();
    const active = ((cat && cat.formats) || []).filter((fmt) => fmt.available);
    if (!active.some((fmt) => fmt.id === state.draft.format)) {
      state.draft.format = active.length ? active[0].id : null;
      state.draft.topic = 'random';
    }
    renderFormatChoices();
    renderTopicChoices();
    renderDraft();
  }));
}

function renderFormatChoices() {
  const rows = ((state.catalog && state.catalog.formats) || [])
    .filter((fmt) => fmt.category === state.draft.category);
  $('#formatChoices').innerHTML = rows.map((fmt) => {
    const blocked = !fmt.available;
    const note = blocked
      ? 'planned: ' + (fmt.blocked_reason || 'source adapter pending')
      : fmt.seconds + ' s · ' + fmt.detail;
    return '<button class="choice' + (blocked ? ' is-blocked' : '') + '" data-format="' + esc(fmt.id)
      + '"' + (blocked ? ' disabled' : '') + ' title="' + esc(note) + '"><strong>' + esc(fmt.label)
      + '</strong><span>' + esc(note) + '</span></button>';
  }).join('') || '<div class="empty">This category has no format yet. Its source adapter is still planned.</div>';
  $$('[data-format]').forEach((btn) => btn.addEventListener('click', () => {
    state.draft.format = btn.dataset.format;
    const fmt = currentFormat();
    if ((fmt && fmt.content_type === 'five_things') || state.draft.topic === 'five-things') {
      state.draft.topic = 'random';
    }
    renderTopicChoices();
    renderDraft();
  }));
}

function loadCatalog() {
  renderCategoryChoices();
  renderFormatChoices();
  renderTopicChoices();
  $('#topicSearch').addEventListener('input', renderTopicChoices);
  $$('[data-count]').forEach((btn) => btn.addEventListener('click', () => {
    state.draft.count = Number(btn.dataset.count);
    $('#countInput').value = state.draft.count;
    renderDraft();
  }));
  $$('[data-cadence]').forEach((btn) => btn.addEventListener('click', () => {
    state.draft.cadence = Number(btn.dataset.cadence);
    $('#cadenceInput').value = state.draft.cadence;
    renderDraft();
  }));
  $('#countInput').addEventListener('input', (event) => {
    state.draft.count = Number(event.target.value);
    renderDraft();
  });
  $('#cadenceInput').addEventListener('input', (event) => {
    state.draft.cadence = Number(event.target.value);
    renderDraft();
  });
  $('#noteInput').addEventListener('input', (event) => { state.draft.note = event.target.value; });
  $('#queueJob').addEventListener('click', queueJob);
  renderDraft();
}

function renderTopicChoices() {
  const query = ($('#topicSearch').value || '').trim().toLowerCase();
  const fmt = currentFormat();
  const listicle = !!(fmt && fmt.content_type === 'five_things');
  const topics = categoryTopics(state.draft.category).filter((topic) => {
    if (!query && topic.id === 'five-things') return false;
    return !query || topic.label.toLowerCase().includes(query) || topic.id.toLowerCase().includes(query);
  });
  $('#topicChoices').innerHTML = topics.map((topic) => (
    '<button class="choice" data-topic="' + esc(topic.id) + '" title="' + esc(topic.test || '') + '">'
    + '<strong>' + esc(topic.label) + '</strong><span>' + esc(topic.id) + '</span></button>'
  )).join('') || '<div class="empty">No topic matches that search. Try "random".</div>';
  $$('[data-topic]').forEach((btn) => btn.addEventListener('click', () => {
    state.draft.topic = btn.dataset.topic;
    renderDraft();
  }));
  if (listicle && state.draft.topic !== 'random') {
    state.draft.topic = 'random';
  }
}

function renderDraft() {
  $$('[data-category]').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.category === state.draft.category));
  $$('[data-format]').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.format === state.draft.format));
  $$('[data-topic]').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.topic === state.draft.topic));
  $$('[data-count]').forEach((btn) => btn.classList.toggle('is-active', Number(btn.dataset.count) === state.draft.count));
  $$('[data-cadence]').forEach((btn) => btn.classList.toggle('is-active', Number(btn.dataset.cadence) === state.draft.cadence));

  const fmt = currentFormat();
  const cat = currentCategory();
  const topics = categoryTopics(state.draft.category);
  const topic = topics.find((row) => row.id === state.draft.topic);
  $('#planCategory').textContent = cat ? cat.label : '--';
  $('#planFormat').textContent = fmt ? fmt.label : 'no active format yet';
  $('#planTopic').textContent = topic ? topic.label : (state.draft.topic || '--');
  $('#planCount').textContent = state.draft.count + ' video' + (state.draft.count === 1 ? '' : 's');
  $('#planCadence').textContent = fmtGap(state.draft.cadence);
  const base = state.nextSlot ? new Date(state.nextSlot) : new Date();
  const last = new Date(base.getTime() + Math.max(0, state.draft.count - 1) * state.draft.cadence * 60000);
  $('#planLast').textContent = fmtLocal(last.toISOString());

  const hint = $('#topicHint');
  if (!fmt) {
    hint.innerHTML = 'This category is visible so the expansion path is real, but its formats stay disabled until the source adapter and payoff gate exist.';
  } else if (fmt.content_type === 'five_things') {
    hint.innerHTML = 'The listicle format always uses the <code>five-things</code> theme; the topic field is ignored.';
  } else if (state.draft.category === 'gaming') {
    hint.innerHTML = 'Topics come from <code>top5/settings.json</code>. Free text is resolved through known aliases.';
  } else {
    hint.innerHTML = 'Topics are owned by the <code>' + esc(state.draft.category)
      + '</code> category in <code>formats/categories.json</code>.';
  }

  const blocked = !fmt || !fmt.available;
  const button = $('#queueJob');
  button.disabled = blocked;
  if (blocked) {
    $('#jobMessage').textContent = 'Pick an active format. Planned categories cannot be queued.';
  } else if ($('#jobMessage').textContent.startsWith('Pick an active format')) {
    $('#jobMessage').textContent = '';
  }
}

async function queueJob() {
  const message = $('#jobMessage');
  const draft = state.draft;
  const fmt = currentFormat();
  if (!fmt || !fmt.available) {
    message.textContent = 'Pick an active format. Planned categories cannot be queued.';
    return;
  }
  if (!Number.isInteger(draft.count) || draft.count < 1 || draft.count > 10) {
    message.textContent = 'Count must be a whole number from 1 to 10.';
    return;
  }
  if (!Number.isInteger(draft.cadence) || draft.cadence < 30 || draft.cadence > 1440) {
    message.textContent = 'Gap must be 30 to 1440 minutes.';
    return;
  }
  message.textContent = 'Queueing...';
  try {
    const res = await api('/api/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        format: draft.format,
        category: draft.category,
        topic: fmt.content_type === 'five_things' ? 'random' : draft.topic,
        count: draft.count,
        cadence_minutes: draft.cadence,
        note: draft.note,
      }),
    });
    message.textContent = 'Queued ' + res.job.id;
    toast('Job queued: ' + res.job.count + ' × ' + res.job.format + ' / ' + res.job.topic, 'ok');
    await loadJobs();
  } catch (error) {
    message.textContent = error.message;
    toast(error.message, 'bad');
  }
}

async function loadJobs() {
  try {
    state.jobs = await api('/api/jobs');
    const summary = state.jobs.summary || {};
    $('#jobSummary').textContent = summary.jobs + ' jobs · '
      + (summary.created_videos || 0) + '/' + (summary.planned_videos || 0) + ' created';
    const box = $('#jobList');
    const rows = (state.jobs.jobs || []).slice().reverse();
    box.innerHTML = rows.length ? rows.map((job) => {
      const progress = job.progress || { created: 0, planned: job.count, percent: 0 };
      const canCancel = !['done', 'cancelled', 'failed'].includes(job.status);
      return '<div class="row"><div class="info"><div class="title">' + esc(formatLabel(job.format)) + ' · ' + esc(job.topic)
        + '</div><div class="sub">' + esc(categoryLabel(job.category)) + ' · ' + progress.created + '/' + progress.planned + ' videos · '
        + esc(fmtGap(job.cadence_minutes)) + ' gap · ' + esc(shortId(job.id)) + '</div></div>'
        + statusPill(job.status)
        + (canCancel ? ' <button class="btn btn-danger btn-small" data-cancel="' + esc(job.id) + '">Cancel</button>' : '')
        + '</div>';
    }).join('') : '<div class="empty">No production job yet. Fill the wizard and queue one.</div>';
    box.querySelectorAll('[data-cancel]').forEach((btn) => btn.addEventListener('click', async () => {
      try {
        await api('/api/jobs/' + encodeURIComponent(btn.dataset.cancel) + '/cancel', { method: 'POST' });
        toast('Job cancelled', 'ok');
        await loadJobs();
      } catch (error) {
        toast(error.message, 'bad');
      }
    }));
  } catch (error) {
    toast('Jobs failed: ' + error.message, 'bad');
  }
}

/* ---------- system ---------- */

async function loadSystem() {
  try {
    state.system = await api('/api/system');
    renderSystem();
  } catch (error) {
    toast('System failed: ' + error.message, 'bad');
    $('#systemLedgerTag').textContent = 'ledger unavailable';
  }
}

function gateChips(gates) {
  return (gates || []).map((gate) => '<code>' + esc(gate) + '</code>').join(' ')
    || '<span class="muted">none</span>';
}

function renderSystem() {
  const data = state.system;
  if (!data) return;
  const summary = data.summary || {};
  const ledger = data.ledger || {};
  const counts = ledger.counts || {};

  $('#systemLedgerTag').textContent = 'ledger v' + (ledger.version || '?')
    + ' · ' + (ledger.updated || '--');
  $('#systemStats').innerHTML = [
    stat('Categories', num(summary.categories), num(summary.active_categories) + ' active'),
    stat('Formats', num(summary.formats),
      num(summary.active_formats) + ' active · ' + num(summary.planned_formats) + ' planned', 'accent'),
    stat('Hard gates', num(summary.gates), 'required by at least one format'),
    stat('Enforced rules', num(summary.enforced_rules),
      num(summary.advisory_rules) + ' advisory · ' + num(summary.unstated_rules) + ' unstated'),
    stat('Narrated formats', num(summary.narrated_formats), 'script gates apply here'),
  ].join('');

  const categories = data.categories || [];
  $('#systemCategories tbody').innerHTML = categories.map((cat) => {
    const active = (cat.active_formats || []).map((id) => formatLabel(id));
    return '<tr><td><strong>' + esc(cat.label) + '</strong><br><span class="muted small">'
      + esc(cat.id) + ' · ' + esc(cat.summary || '') + '</span></td>'
      + '<td>' + statusPill(cat.state) + '</td>'
      + '<td>' + (active.length ? esc(active.join(', ')) : '<span class="muted">no active format</span>')
      + '<br><span class="muted small">' + num(cat.format_count) + ' registered</span></td>'
      + '<td><code>' + esc(cat.adapter || '--') + '</code></td></tr>';
  }).join('') || '<tr><td colspan="4" class="empty">No category is registered.</td></tr>';

  $('#systemPipeline').innerHTML = (data.pipeline || []).map((row) => (
    '<li><strong>' + esc(row.stage) + '.</strong> ' + esc(row.detail) + '</li>'
  )).join('');

  const formats = data.formats || [];
  $('#systemFormats tbody').innerHTML = formats.map((fmt) => {
    const span = fmt.duration_seconds || [];
    const duration = span.length === 2 ? span[0] + '-' + span[1] + ' s' : '--';
    const status = statusPill(fmt.status)
      + (fmt.blocked_reason ? '<br><span class="muted small">' + esc(fmt.blocked_reason) + '</span>' : '');
    return '<tr><td><strong>' + esc(fmt.label) + '</strong><br><span class="muted small">'
      + esc(fmt.id) + (fmt.archetype ? ' · ' + esc(fmt.archetype) : '') + '</span></td>'
      + '<td>' + esc(categoryLabel(fmt.category)) + '</td>'
      + '<td>' + status + '</td>'
      + '<td><code>' + esc(fmt.engine) + '</code></td>'
      + '<td class="num">' + esc(duration) + '</td>'
      + '<td>' + (fmt.narration ? 'scripted' : 'native audio') + '</td>'
      + '<td>' + gateChips(fmt.required_gates)
      + (fmt.advisory_checks && fmt.advisory_checks.length
        ? '<br><span class="muted small">advisory: ' + esc(fmt.advisory_checks.join(', ')) + '</span>' : '')
      + '</td></tr>';
  }).join('') || '<tr><td colspan="7" class="empty">No format is registered.</td></tr>';

  const gates = data.gates || {};
  $('#systemGates').innerHTML = Object.keys(gates).map((key) => {
    const gate = gates[key];
    const defaults = gate.defaults
      ? Object.keys(gate.defaults).map((name) => name + ' ' + gate.defaults[name]).join(' · ')
      : '';
    return '<div class="row"><div class="info">'
      + '<div class="title">' + esc(gate.title) + ' <span class="muted small">'
      + esc(gate.module) + '</span></div>'
      + '<div class="sub">' + esc(gate.enforces) + '</div>'
      + (gate.fields ? '<div class="sub">fields: ' + gateChips(gate.fields) + '</div>' : '')
      + (defaults ? '<div class="sub">' + esc(defaults) + '</div>' : '')
      + '<div class="sub">applies to: ' + esc((gate.applies_to || []).join(', ') || 'none') + '</div>'
      + '<div class="sub muted">' + esc(gate.note || '') + '</div>'
      + '</div></div>';
  }).join('') || '<div class="empty">No gate definitions reported.</div>';

  $('#systemLedgerUpdated').textContent = ledger.updated ? 'updated ' + ledger.updated : '';
  $('#systemLedgerCounts').innerHTML = [
    ['Enforced', counts.enforced, 'ok'],
    ['Advisory', counts.advisory, 'warn'],
    ['Unstated in code', counts.unstated_in_code, 'mute'],
    ['Conflicting', counts.conflicting, 'bad'],
  ].map(([label, value, tone]) => (
    '<div class="row"><div class="info"><div class="title">' + esc(label) + '</div></div>'
    + pill(num(value || 0), tone) + '</div>'
  )).join('');

  const rules = (ledger.rules || []);
  $('#systemLedgerTable tbody').innerHTML = rules.map((rule) => (
    '<tr><td>' + esc(rule.group || '--') + '</td>'
    + '<td>' + esc(rule.rule || '') + '<br><span class="muted small">'
    + esc(rule.source || '') + '</span></td>'
    + '<td><code>' + esc(rule.enforcement || '--') + '</code>'
    + (rule.gap ? '<br><span class="muted small">' + esc(rule.gap) + '</span>' : '') + '</td>'
    + '<td>' + statusPill(rule.status) + '</td></tr>'
  )).join('') || '<tr><td colspan="4" class="empty">No rule ledger is present.</td></tr>';

  const gameRows = data.games || [];
  $('#systemGames tbody').innerHTML = gameRows.map((game) => (
    '<tr><td><strong>' + esc(game.label) + '</strong><br><span class="muted small">'
    + esc(game.id) + '</span></td>'
    + '<td>' + esc(game.publisher || '--') + '</td>'
    + '<td>' + esc((game.aliases || []).join(', ')) + '</td>'
    + '<td>' + esc((game.legacy || []).join(', ') || 'none') + '</td></tr>'
  )).join('') || '<tr><td colspan="4" class="empty">No game is registered.</td></tr>';
}

/* ---------- boot ---------- */

async function loadAll() {
  try {
    const [overview, videos] = await Promise.all([api('/api/overview'), api('/api/videos')]);
    state.overview = overview;
    state.videos = videos.videos || [];
    state.nextSlot = overview.next_slot;
    renderOverview();
    renderLibrary();
    renderReady();
  } catch (error) {
    toast('Cannot reach the Studio API: ' + error.message, 'bad');
  }
}

async function boot() {
  await loadAll();
  try {
    state.catalog = await api('/api/catalog');
    renderCategoryFilter();
    renderFormatFilter();
    loadCatalog();
    renderLibrary();
  } catch (error) {
    toast('Catalog failed: ' + error.message, 'bad');
  }
  await loadSchedule();
  await loadJobs();
}

boot();
