const $ = (id) => document.getElementById(id);
const sourceNames = {
  kimi: 'Kimi Code', dsh: 'DSH', stepcode: 'StepCode', antigravity: 'Antigravity',
  workbuddy: 'WorkBuddy', mcode: 'MiniMax Code', codex: 'Codex', claude: 'Claude Code',
};
const sourceLetters = { kimi: 'K', dsh: 'D', stepcode: 'S', antigravity: 'A', workbuddy: 'W', mcode: 'M', codex: 'C', claude: 'CC' };
const sourceColors = { kimi: '#e7f3df', dsh: '#e4edfb', stepcode: '#f3eafa', antigravity: '#fbe9e3', workbuddy: '#e2f2f0', mcode: '#f9eceb', codex: '#e9efed', claude: '#f5ebdc' };
const statusNames = { queued: '等待处理', briefing: '正在改写', ready: '等待播报', speaking: '正在播报', done: '已完成', error: '需关注' };
let currentStats = null;
let currentStatus = null;
let refreshTimer;
let lastEventSignature = '';

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = String(text);
  return element;
}

function number(value) {
  return new Intl.NumberFormat('zh-CN').format(Number(value) || 0);
}

function timeText(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(date);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'X-Secretary-Client': '1', ...(options.headers || {}) },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function renderMetrics() {
  const today = currentStats?.today || {};
  $('metric-events').textContent = number(today.events);
  $('metric-notified').textContent = number(today.notified);
  $('metric-tokens').textContent = number(today.total_tokens);
  const hasEstimate = (currentStats?.by_model || []).some((item) => item.estimated);
  $('metric-token-note').textContent = `${number(today.prompt_tokens)} 输入 · ${number(today.completion_tokens)} 输出${hasEstimate ? ' · 含估算' : ''}`;
  $('metric-chars').textContent = number(today.tts_chars);
  const provider = currentStatus?.config?.tts_provider || 'system';
  $('metric-tts').textContent = `当前 ${provider === 'system' ? 'macOS 系统语音' : provider}`;
  const total = Number(today.events) || 0;
  const failed = Number(today.failed) || 0;
  $('metric-success').textContent = total ? `${Math.max(0, Math.round((total - failed) / total * 100))}%` : '—';
  $('metric-queue').textContent = number(currentStatus?.pipeline?.queue_size);
  $('all-time-usage').textContent = `累计 ${number(currentStats?.all_time?.total_tokens)} Token`;
}

function renderSources() {
  const list = $('source-list');
  list.replaceChildren();
  const configured = currentStatus?.config?.sources || Object.keys(sourceNames);
  const tracked = currentStatus?.monitor?.by_source || {};
  const stats = Object.fromEntries((currentStats?.by_source || []).map((item) => [item.source, item]));
  $('tracked-total').textContent = `${number(currentStatus?.monitor?.tracked_files)} 个文件`;
  for (const source of configured) {
    const item = node('li', 'source-item');
    const avatar = node('span', 'source-avatar', sourceLetters[source] || source[0].toUpperCase());
    avatar.style.setProperty('--source-color', sourceColors[source] || '#eef4f0');
    const info = node('div');
    info.append(node('div', 'source-name', sourceNames[source] || source));
    info.append(node('div', 'source-meta', `${number(tracked[source])} 个会话文件 · 只读`));
    const count = node('span', 'source-count', `${number(stats[source]?.events)} 次`);
    item.append(avatar, info, count);
    list.append(item);
  }
  const select = $('source-filter');
  const selected = select.value;
  if (select.options.length <= 1) {
    for (const source of configured) select.append(new Option(sourceNames[source] || source, source));
    select.value = selected;
  }
}

function renderChart() {
  const daily = currentStats?.daily || [];
  const chart = $('activity-chart');
  const rows = $('daily-rows');
  chart.replaceChildren();
  rows.replaceChildren();
  const maxEvents = Math.max(1, ...daily.map((item) => item.events));
  const maxTokens = Math.max(1, ...daily.map((item) => item.tokens));
  if (!daily.length) {
    chart.append(node('p', 'empty-state', '完成一次任务后，这里会出现趋势。'));
  }
  for (const day of daily) {
    const wrapper = node('div', 'chart-day');
    const bars = node('div', 'chart-bars');
    const eventBar = node('span', 'bar events');
    eventBar.style.blockSize = `${Math.max(3, day.events / maxEvents * 140)}px`;
    const tokenBar = node('span', 'bar tokens');
    tokenBar.style.blockSize = `${Math.max(3, day.tokens / maxTokens * 140)}px`;
    bars.append(eventBar, tokenBar);
    wrapper.append(bars, node('span', 'chart-label', day.day.slice(5)));
    chart.append(wrapper);
    const row = node('tr');
    row.append(node('th', '', day.day));
    row.firstChild.scope = 'row';
    row.append(node('td', '', number(day.events)), node('td', '', number(day.tokens)), node('td', '', number(day.tts_chars)));
    rows.append(row);
  }
  chart.setAttribute('aria-label', daily.map((day) => `${day.day} 完成 ${day.events} 条，Token ${day.tokens}`).join('；') || '暂无数据');
}

function renderModels() {
  const rows = $('model-rows');
  rows.replaceChildren();
  const models = currentStats?.by_model || [];
  if (!models.length) {
    const row = node('tr');
    const cell = node('td', '', '暂无模型调用');
    cell.colSpan = 5;
    row.append(cell);
    rows.append(row);
    return;
  }
  for (const model of models) {
    const row = node('tr');
    row.append(node('th', '', model.llm_model));
    row.firstChild.scope = 'row';
    for (const value of [model.calls, model.prompt_tokens, model.completion_tokens, model.total_tokens]) row.append(node('td', '', number(value)));
    rows.append(row);
  }
}

function contextBlock(turn, index) {
  const wrapper = node('div', 'context-turn');
  wrapper.append(node('strong', '', `第 ${index + 1} 轮 · 用户`));
  wrapper.append(node('p', '', turn.user));
  wrapper.append(node('strong', '', '助手结论'));
  wrapper.append(node('p', 'assistant-context', turn.assistant));
  return wrapper;
}

function eventCard(event) {
  const card = node('article', 'event-card');
  card.dataset.eventId = event.id;
  const top = node('div', 'event-top');
  top.append(node('span', 'agent-badge', event.source_name || sourceNames[event.source] || event.source));
  top.append(node('span', `status-badge ${event.status}`, statusNames[event.status] || event.status));
  if (event.fallback_used) top.append(node('span', 'soft-badge', '已降级'));
  top.append(node('time', 'event-time', timeText(event.created_at_iso)));
  card.append(top);
  card.append(node('h3', '', event.title || 'Agent 任务'));
  card.append(node('p', 'briefing', event.briefing || '完成消息已捕获，正在整理秘书汇报。'));
  const meta = node('div', 'event-meta');
  meta.append(node('span', '', `${number(event.total_tokens)} Token${event.tokens_estimated ? '（估算）' : ''}`));
  meta.append(node('span', '', `${number(event.tts_chars)} 语音字符`));
  meta.append(node('span', '', `${event.context?.length || 0} 轮上下文`));
  if (event.error) meta.append(node('span', 'error-text', event.error));
  card.append(meta);
  const details = node('details');
  details.append(node('summary', '', '查看原始总结与对话上下文'));
  details.append(node('div', 'original-summary', event.summary));
  for (const [index, turn] of (event.context || []).entries()) details.append(contextBlock(turn, index));
  card.append(details);
  return card;
}

function renderEvents(events) {
  const signature = JSON.stringify(events.map((event) => [event.id, event.status, event.briefing, event.error]));
  if (signature === lastEventSignature) return;
  lastEventSignature = signature;
  const list = $('event-list');
  const openIds = new Set([...list.querySelectorAll('details[open]')].map((details) => details.closest('.event-card')?.dataset.eventId));
  const focusedId = list.contains(document.activeElement) ? document.activeElement.closest('.event-card')?.dataset.eventId : '';
  list.replaceChildren();
  for (const event of events) {
    const card = eventCard(event);
    if (openIds.has(event.id)) card.querySelector('details').open = true;
    list.append(card);
  }
  if (focusedId) {
    const target = [...list.children].find((card) => card.dataset.eventId === focusedId)?.querySelector('summary');
    target?.focus({ preventScroll: true });
  }
  $('empty-events').hidden = events.length > 0;
}

function renderStatus() {
  const online = Boolean(currentStatus?.monitor?.running);
  $('service-dot').className = `status-dot ${online ? 'online' : 'offline'}`;
  $('service-label').textContent = online ? '监听服务运行中' : '监听服务未运行';
  const llm = currentStatus?.config?.llm_configured ? currentStatus.config.llm_model : '本地降级摘要';
  $('service-detail').textContent = `秘书模型 · ${llm}`;
}

async function refresh() {
  const button = $('refresh-button');
  button.disabled = true;
  try {
    const filters = new URLSearchParams();
    if ($('source-filter').value) filters.set('source', $('source-filter').value);
    if ($('query-filter').value) filters.set('query', $('query-filter').value);
    const [status, stats, eventData] = await Promise.all([
      api('/api/status'), api('/api/stats'), api(`/api/events?limit=60&${filters}`),
    ]);
    currentStatus = status;
    currentStats = stats;
    renderStatus();
    renderMetrics();
    renderSources();
    renderChart();
    renderModels();
    renderEvents(eventData.events);
    $('last-updated').textContent = `更新于 ${new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date())}`;
  } catch (error) {
    $('service-dot').className = 'status-dot offline';
    $('service-label').textContent = '控制台连接失败';
    $('announcer').textContent = `刷新失败：${error.message}`;
  } finally {
    button.disabled = false;
  }
}

$('filter-form').addEventListener('submit', (event) => {
  event.preventDefault();
  refresh();
});
$('refresh-button').addEventListener('click', refresh);
$('test-button').addEventListener('click', () => $('test-dialog').showModal());
$('test-dialog').addEventListener('close', async () => {
  if ($('test-dialog').returnValue !== 'confirm') return;
  const button = $('test-button');
  button.disabled = true;
  try {
    const result = await api('/api/test', { method: 'POST', body: '{}' });
    $('announcer').textContent = `测试完成，语音提供方 ${result.speech_provider}`;
  } catch (error) {
    $('announcer').textContent = `测试失败：${error.message}`;
  } finally {
    button.disabled = false;
    $('test-dialog').returnValue = '';
  }
});
document.addEventListener('visibilitychange', () => {
  clearInterval(refreshTimer);
  if (!document.hidden) {
    refresh();
    refreshTimer = setInterval(refresh, 5000);
  }
});
refresh();
refreshTimer = setInterval(refresh, 5000);
