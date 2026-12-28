export type Page = 'overview' | 'events' | 'usage' | 'settings';

export interface AgentEvent {
  id: string;
  source: string;
  source_name: string;
  title: string;
  summary: string;
  briefing: string;
  status: string;
  created_at_iso: string;
  total_tokens: number;
  tokens_estimated: boolean;
  tts_chars: number;
  fallback_used: boolean;
  error: string;
  context?: Array<{user: string; assistant: string}>;
}

export interface Settings {
  llm: {
    api_base: string;
    model: string;
    system_prompt: string;
    default_prompt: string;
    configured: boolean;
  };
  tts: {
    provider: string;
    fallback_system: boolean;
    system_voice: string;
    stepfun: ProviderSettings;
    minimax: ProviderSettings;
    openai: ProviderSettings;
    mimo: ProviderSettings;
  };
  preferences: {
    notify_enabled: boolean;
    speech_enabled: boolean;
    context_turns: number;
    settle_seconds: number;
    pause_other_media: boolean;
    macos_media_apps: string[];
  };
  environment_overrides: string[];
}

export interface ProviderSettings {
  api_base: string;
  model: string;
  voice: string;
  configured: boolean;
  instruction?: string;
  emotion?: string;
}

export interface StatusData {
  monitor: {
    running: boolean;
    tracked_files: number;
    delegated_files: number;
    by_source: Record<string, number>;
  };
  pipeline: {queue_size: number};
  speech: {active: boolean; playing: boolean; cancelling: boolean};
  config: {
    sources: string[];
    tts_provider: string;
    llm_configured: boolean;
    llm_model: string;
  };
}

export interface StatsData {
  today: Record<string, number>;
  all_time: Record<string, number>;
  by_source: Array<Record<string, string | number>>;
  by_model: Array<Record<string, string | number>>;
  daily: Array<Record<string, string | number>>;
}

export async function api<T>(path: string, options: RequestInit = {}, timeout = 8000): Promise<T> {
  const token = document.querySelector<HTMLMetaElement>('meta[name="secretary-api-token"]')?.content || '';
  const headers = {
    'X-Secretary-Client': '1',
    'X-Secretary-Token': token,
    ...(options.body ? {'Content-Type': 'application/json'} : {}),
    ...(options.headers || {}),
  };
  const response = await fetch(path, {...options, headers, signal: AbortSignal.timeout(timeout)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data as T;
}

export function friendlyError(value: unknown): string {
  const code = String(value || '');
  if (code.includes('service_interrupted')) return '服务重启时中断，未重复播报';
  if (code.includes('api_key_missing')) return 'API Key 未配置';
  if (code.includes('network_or_timeout')) return '模型服务网络异常或响应超时';
  if (code.includes('incomplete_response')) return '秘书模型返回不完整，已使用本地摘要';
  if (code.includes('invalid_audio_format') || code.includes('empty_audio')) return '语音服务未返回有效音频';
  if (code.includes('minimax_')) return `MiniMax 语音调用失败（${code}）`;
  if (code.includes('llm_not_configured')) return '秘书模型未配置，使用本地摘要';
  if (code.includes('notification_disabled')) return '';
  return code;
}
