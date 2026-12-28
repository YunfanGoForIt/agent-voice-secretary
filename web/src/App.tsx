import {useCallback, useEffect, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Badge} from '@astryxdesign/core/Badge';
import {Heading} from '@astryxdesign/core/Heading';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Selector} from '@astryxdesign/core/Selector';
import {Dialog} from '@astryxdesign/core/Dialog';
import {useToast} from '@astryxdesign/core/Toast';
import {api, friendlyError, type AgentEvent, type Page, type StatsData, type StatusData} from './api';
import SettingsPage from './SettingsPage';

const pages: Array<{id: Page; label: string; eyebrow: string; title: string; copy: string}> = [
  {id: 'overview', label: '今日总览', eyebrow: 'YOUR AGENTS, AT A GLANCE', title: '任务结果，及时抵达。', copy: '最终结论、关键结果和待办，清晰抵达。'},
  {id: 'events', label: '播报记录', eyebrow: 'COMPLETION HISTORY', title: '每一次完成，都有记录。', copy: '查看秘书汇报、原始总结和最近几轮任务上下文。'},
  {id: 'usage', label: '用量统计', eyebrow: 'MODEL CONSUMPTION', title: '每一份用量，清晰可见。', copy: '秘书模型 Token 与语音字符分开统计。'},
  {id: 'settings', label: '模型设置', eyebrow: 'MODEL CONFIGURATION', title: '让秘书按你的方式工作。', copy: '统一配置模型、音色和播报偏好，密钥只保存在本机。'},
];
const sourceNames: Record<string, string> = {kimi: 'Kimi Code', dsh: 'DSH', stepcode: 'StepCode', antigravity: 'Antigravity', workbuddy: 'WorkBuddy', mcode: 'MiniMax Code', codex: 'Codex', claude: 'Claude Code'};
const statusNames: Record<string, string> = {queued: '等待处理', briefing: '正在改写', ready: '等待播报', speaking: '正在播报', done: '已完成', cancelled: '已停止', error: '需关注'};
const number = (value: unknown) => new Intl.NumberFormat('zh-CN').format(Number(value) || 0);
const timeText = (value: string) => new Intl.DateTimeFormat('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}).format(new Date(value));

function Metric({label, value, note, variant}: {label: string; value: string; note: string; variant: 'green' | 'blue' | 'orange' | 'purple'}) {
  return <Card variant={variant} className="metric-card"><Text type="label" color="secondary">{label}</Text><strong className="metric-value">{value}</strong><Text type="supporting">{note}</Text></Card>;
}

function Overview({status, stats}: {status: StatusData | null; stats: StatsData | null}) {
  const today = stats?.today || {};
  const daily = stats?.daily || [];
  const sources = status?.config.sources || [];
  const maxEvents = Math.max(1, ...daily.map(item => Number(item.events) || 0));
  return <>
    <section className="metrics" aria-label="今日处理统计">
      <Metric label="今日完成" value={number(today.events)} note={`${number(today.notified)} 次系统通知`} variant="green" />
      <Metric label="秘书 Token" value={number(today.total_tokens)} note={`${number(today.prompt_tokens)} 输入 · ${number(today.completion_tokens)} 输出`} variant="blue" />
      <Metric label="语音字符" value={number(today.tts_chars)} note={`当前 ${status?.config.tts_provider || '—'}`} variant="orange" />
      <Metric label="等待处理" value={number(status?.pipeline.queue_size)} note={`累计 ${number(stats?.all_time.total_tokens)} Token`} variant="purple" />
    </section>
    <div className="overview-grid">
      <Card className="panel">
        <div className="section-heading"><div><Text type="supporting">最近 7 天</Text><Heading level={2}>处理动态</Heading></div><Badge label="完成消息" /></div>
        <div className="chart" role="img" aria-label={daily.map(day => `${day.day} 完成 ${day.events} 条`).join('；') || '暂无数据'}>
          {daily.map(day => <div className="chart-day" key={String(day.day)}><div className="chart-bar" style={{height: `${Math.max(4, (Number(day.events) / maxEvents) * 150)}px`}} /><Text type="supporting">{String(day.day).slice(5)}</Text></div>)}
          {!daily.length && <Text type="supporting">完成一次任务后，这里会出现趋势。</Text>}
        </div>
      </Card>
      <Card className="panel">
        <div className="section-heading"><div><Text type="supporting">只读监听</Text><Heading level={2}>Agent 覆盖</Heading></div><Badge label={`${number(status?.monitor.tracked_files)} 个文件`} /></div>
        <ul className="source-list">
          {sources.map(source => <li key={source}><span className="source-mark">{sourceNames[source]?.charAt(0) || source.charAt(0)}</span><div><Text type="label">{sourceNames[source] || source}</Text><Text type="supporting">{number(status?.monitor.by_source[source])} 个会话文件</Text></div></li>)}
        </ul>
      </Card>
    </div>
  </>;
}

function EventCard({event}: {event: AgentEvent}) {
  const variant = event.status === 'done' ? 'success' : event.status === 'error' ? 'error' : event.status === 'cancelled' ? 'neutral' : 'info';
  const error = friendlyError(event.error);
  return <Card className="event-card">
    <div className="event-top"><Badge label={event.source_name || sourceNames[event.source] || event.source} /><Badge variant={variant} label={statusNames[event.status] || event.status} />{event.fallback_used && <Badge variant="warning" label="已降级" />}<time>{timeText(event.created_at_iso)}</time></div>
    <Heading level={3}>{event.title || 'Agent 任务'}</Heading>
    <Text as="p" type="body">{event.briefing || '完成消息已捕获，正在整理秘书汇报。'}</Text>
    <div className="event-meta"><span>{number(event.total_tokens)} Token{event.tokens_estimated ? '（估算）' : ''}</span><span>{number(event.tts_chars)} 语音字符</span><span>{event.context?.length || 0} 轮上下文</span>{error && <span className="error-text" title={event.error}>{error}</span>}</div>
    <details><summary>查看原始总结与对话上下文</summary><div className="original-summary">{event.summary}</div>{event.context?.map((turn, index) => <div className="context-turn" key={index}><Text type="label">第 {index + 1} 轮 · 用户</Text><p>{turn.user}</p><Text type="label">助手结论</Text><p>{turn.assistant}</p></div>)}</details>
  </Card>;
}

function Usage({stats}: {stats: StatsData | null}) {
  return <Card className="panel"><div className="section-heading"><div><Text type="supporting">按模型归集</Text><Heading level={2}>Token 用量</Heading></div><Badge label={`累计 ${number(stats?.all_time.total_tokens)} Token`} /></div><div className="table-wrap"><table><caption>秘书模型调用与 Token 消耗</caption><thead><tr><th>模型</th><th>调用</th><th>输入</th><th>输出</th><th>合计</th></tr></thead><tbody>{stats?.by_model.map(model => <tr key={String(model.llm_model)}><th>{String(model.llm_model)}</th><td>{number(model.calls)}</td><td>{number(model.prompt_tokens)}</td><td>{number(model.completion_tokens)}</td><td>{number(model.total_tokens)}</td></tr>)}{!stats?.by_model.length && <tr><td colSpan={5}>暂无模型调用</td></tr>}</tbody></table></div><Text type="supporting">Token 优先采用 API 返回值；语音按字符单独统计。</Text></Card>;
}

export default function App() {
  const toast = useToast();
  const [page, setPage] = useState<Page>(() => pages.some(item => item.id === location.hash.slice(1)) ? location.hash.slice(1) as Page : 'overview');
  const [status, setStatus] = useState<StatusData | null>(null);
  const [stats, setStats] = useState<StatsData | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [source, setSource] = useState('');
  const [query, setQuery] = useState('');
  const [testOpen, setTestOpen] = useState(false);
  const [testing, setTesting] = useState(false);
  const [updatedAt, setUpdatedAt] = useState('');
  const meta = pages.find(item => item.id === page)!;

  const refresh = useCallback(async () => {
    try {
      const filters = new URLSearchParams({limit: '60'});
      if (source) filters.set('source', source);
      if (query) filters.set('query', query);
      const [nextStatus, nextStats, eventData] = await Promise.all([
        api<StatusData>('/api/status'), api<StatsData>('/api/stats'), api<{events: AgentEvent[]}>(`/api/events?${filters}`),
      ]);
      setStatus(nextStatus); setStats(nextStats); setEvents(eventData.events);
      setUpdatedAt(new Intl.DateTimeFormat('zh-CN', {hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false}).format(new Date()));
    } catch (error) {
      setStatus(null);
    }
  }, [source, query]);

  useEffect(() => {
    const onHash = () => setPage(pages.some(item => item.id === location.hash.slice(1)) ? location.hash.slice(1) as Page : 'overview');
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  useEffect(() => {void refresh(); const timer = window.setInterval(refresh, 5000); return () => clearInterval(timer);}, [refresh]);
  useEffect(() => {document.title = `${meta.label} · Agent 秘书台`;}, [meta.label]);

  async function runTest() {
    setTestOpen(false); setTesting(true);
    toast({body: '正在测试通知与完整语音播报…', uniqueID: 'test'});
    try {
      const result = await api<{cancelled: boolean; speech_provider: string; speech_chars: number; fallback_used: boolean}>('/api/test', {method: 'POST', body: '{}'}, 180000);
      toast({body: result.cancelled ? '已停止本次测试播报。' : `测试完成：${result.speech_provider} 已完整播放 ${result.speech_chars} 个字符${result.fallback_used ? '，已回退系统语音' : ''}。`, uniqueID: 'test'});
    } catch (error) {toast({body: `测试失败：${friendlyError(error)}`, type: 'error', uniqueID: 'test'});}
    finally {setTesting(false); await refresh();}
  }
  async function stopPlayback() {
    try {await api('/api/speech/stop', {method: 'POST', body: '{}'}); toast({body: '已停止本次播报。'}); await refresh();}
    catch (error) {toast({body: `停止失败：${friendlyError(error)}`, type: 'error'});}
  }

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark">秘</span><div><strong>秘书台</strong><span>Agent Voice Secretary</span></div></div>
      <nav aria-label="主导航">{pages.map(item => <Button key={item.id} label={item.label} variant={page === item.id ? 'primary' : 'ghost'} width="100%" onClick={() => {location.hash = item.id;}} />)}</nav>
      <div className="sidebar-status"><div><span className={`status-dot ${status?.monitor.running ? 'online' : ''}`} /><Text type="label">{status?.monitor.running ? '监听服务运行中' : '控制台连接失败'}</Text></div><Text type="supporting">秘书模型 · {status?.config.llm_configured ? status.config.llm_model : '本地降级摘要'}</Text><Text type="supporting">密钥只保存在本机，接口不会返回完整密钥。</Text></div>
    </aside>
    <main className="main-content">
      <header className="hero"><div><Text type="supporting" className="eyebrow">{meta.eyebrow}</Text><Heading level={1}>{meta.title}</Heading><Text as="p" color="secondary">{meta.copy}</Text></div><div className="hero-actions">{status?.speech.active && <Button label="停止播报" variant="destructive" onClick={stopPlayback} />}<Button label="刷新数据" clickAction={refresh} /><Button label="测试播报" variant="primary" isLoading={testing} onClick={() => setTestOpen(true)} /></div></header>
      {page === 'overview' && <Overview status={status} stats={stats} />}
      {page === 'events' && <section className="events-page"><Card className="filter-card"><form onSubmit={event => {event.preventDefault(); void refresh();}}><Selector label="按 Agent 筛选" isLabelHidden options={[{value: '', label: '全部 Agent'}, ...(status?.config.sources || []).map(item => ({value: item, label: sourceNames[item] || item}))]} value={source} onChange={setSource} /><TextInput label="搜索播报内容" isLabelHidden type="search" placeholder="搜索任务或结论" value={query} onChange={setQuery} /><Button label="筛选" type="submit" variant="primary" /></form></Card><div className="event-list">{events.map(event => <EventCard key={event.id} event={event} />)}{!events.length && <Card><Text type="supporting">还没有符合条件的播报记录。</Text></Card>}</div></section>}
      {page === 'usage' && <Usage stats={stats} />}
      <div style={{display: page === 'settings' ? 'block' : 'none'}}><SettingsPage onChanged={refresh} running={status} /></div>
      <footer><Text type="supporting">Agent 秘书台 · 本地运行</Text><Text type="supporting">{updatedAt ? `更新于 ${updatedAt}` : '尚未刷新'}</Text></footer>
    </main>
    <Dialog isOpen={testOpen} onOpenChange={setTestOpen} aria-label="测试通知与语音" width={460}><div className="test-dialog"><Heading level={2}>测试通知与语音</Heading><Text as="p" color="secondary">将发送一条系统通知，并使用当前运行中的 TTS 完整朗读测试文本。云端合成会产生少量用量；播放中可点击悬浮球随时停止。</Text><div className="dialog-actions"><Button label="取消" onClick={() => setTestOpen(false)} /><Button label="开始测试" variant="primary" clickAction={runTest} /></div></div></Dialog>
  </div>;
}
