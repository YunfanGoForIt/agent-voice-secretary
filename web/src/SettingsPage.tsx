import {useEffect, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Heading} from '@astryxdesign/core/Heading';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {TextArea} from '@astryxdesign/core/TextArea';
import {Selector} from '@astryxdesign/core/Selector';
import {Switch} from '@astryxdesign/core/Switch';
import {useToast} from '@astryxdesign/core/Toast';
import {api, friendlyError, type ProviderSettings, type Settings, type StatusData} from './api';

type Provider = 'stepfun' | 'minimax' | 'openai' | 'mimo';
type SecretMap = Record<string, string>;

const ttsLabels: Record<string, string> = {system: '系统语音', mimo: '小米 MiMo', stepfun: 'StepFun', minimax: 'MiniMax', openai: 'OpenAI'};
const sleep = (ms: number) => new Promise(resolve => window.setTimeout(resolve, ms));

interface DesktopBridge { restartService?: () => Promise<boolean>; }

function desktopBridge(): DesktopBridge | undefined {
  return (window as unknown as {secretaryDesktop?: DesktopBridge}).secretaryDesktop;
}

async function waitForServiceOnline(timeoutMs: number): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  await sleep(1500);
  while (Date.now() < deadline) {
    try {
      await api('/api/status', {}, 3000);
      return true;
    } catch {}
    await sleep(800);
  }
  return false;
}

export default function SettingsPage({onChanged, running}: {onChanged: () => Promise<void>; running?: StatusData | null}) {
  const toast = useToast();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [secrets, setSecrets] = useState<SecretMap>({});
  const [clearKeys, setClearKeys] = useState<Record<string, boolean>>({});
  const [dirty, setDirty] = useState(false);
  const [message, setMessage] = useState('正在读取设置…');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<Settings>('/api/settings').then(value => {setSettings(value); setMessage('已加载当前配置。修改后点击「保存并重启」即可生效。');}).catch(error => {setMessage(`设置读取失败：${friendlyError(error)}`);});
  }, []);

  function markDirty() {
    setDirty(true);
    setMessage('有未保存的修改，保存并重启后生效。');
  }

  function update(group: 'llm' | 'tts' | 'preferences', key: string, value: unknown) {
    setSettings(current => current ? {...current, [group]: {...current[group], [key]: value}} : current);
    markDirty();
  }
  function updateProvider(provider: Provider, key: string, value: unknown) {
    setSettings(current => current ? {...current, tts: {...current.tts, [provider]: {...current.tts[provider], [key]: value}}} : current);
    markDirty();
  }
  function secretPayload(name: string) {
    return {...(secrets[name] ? {api_key: secrets[name]} : {}), ...(clearKeys[name] ? {clear_api_key: true} : {})};
  }
  function providerPayload(provider: Provider) {
    if (!settings) return {};
    const value = settings.tts[provider];
    return {api_base: value.api_base, model: value.model, voice: value.voice, ...secretPayload(provider)};
  }

  async function save(restart: boolean) {
    if (!settings) return;
    setSaving(true); setMessage('正在保存设置…');
    const activeBeforeSave = settings;
    const provider = settings.tts.provider;
    const tts: Record<string, unknown> = {provider, fallback_system: settings.tts.fallback_system, system_voice: settings.tts.system_voice};
    if (provider === 'stepfun') tts.stepfun = {...providerPayload('stepfun'), instruction: settings.tts.stepfun.instruction || ''};
    if (provider === 'minimax') tts.minimax = {...providerPayload('minimax'), emotion: settings.tts.minimax.emotion || ''};
    if (provider === 'openai') tts.openai = {...providerPayload('openai'), instruction: settings.tts.openai.instruction || ''};
    if (provider === 'mimo') tts.mimo = {...providerPayload('mimo'), instruction: settings.tts.mimo.instruction || ''};
    const payload = {
      llm: {api_base: settings.llm.api_base, model: settings.llm.model, system_prompt: settings.llm.system_prompt, ...secretPayload('llm')},
      tts,
      preferences: settings.preferences,
    };
    try {
      const result = await api<{settings: Settings}>('/api/settings', {method: 'POST', body: JSON.stringify(payload)}, 30000);
      setSettings(result.settings); setSecrets({}); setClearKeys({}); setDirty(false);
      if (!restart) {
        setMessage('设置已写入配置文件，但当前运行的仍是旧配置；点击「保存并重启」后生效。');
        toast({body: '设置已保存。'});
        await onChanged();
        return;
      }
      setMessage('配置已写入文件，正在重启本地服务并等待就绪…');
    } catch (error) {
      setMessage(`保存失败，配置未写入：${friendlyError(error)}`);
      toast({body: `保存失败：${friendlyError(error)}`, type: 'error'});
      setSaving(false);
      return;
    }

    try {
      const bridge = desktopBridge();
      let restarted = false;
      if (bridge?.restartService) {
        try { restarted = await bridge.restartService(); } catch { restarted = false; }
      } else {
        try { await api('/api/service/restart', {method: 'POST', body: '{}'}, 15000); } catch {}
        restarted = await waitForServiceOnline(45000);
      }
      let active = activeBeforeSave;
      try {
        const latest = await api<Settings>('/api/settings', {}, 15000);
        active = latest; setSettings(latest);
      } catch {}
      await onChanged();
      if (restarted) {
        setMessage(`重启完成，新配置已生效（当前语音：${ttsLabels[active.tts.provider] || active.tts.provider} · 文本模型：${active.llm.model}）。`);
        toast({body: '设置已生效，服务已重启完成。'});
      } else {
        setMessage('配置已写入文件，但服务重启超时未确认恢复。请手动退出并重新打开应用，新配置会在启动时加载。');
        toast({body: '服务重启超时，配置已保存但需手动重启确认。', type: 'error'});
      }
    } catch (error) {
      setMessage(`配置已写入文件，但重启过程异常：${friendlyError(error)}`);
      toast({body: `重启异常：${friendlyError(error)}`, type: 'error'});
    } finally {
      setSaving(false);
    }
  }

  if (!settings) return <Card><Text type="supporting">{message}</Text></Card>;
  const provider = settings.tts.provider;
  const selected: Provider | null = provider === 'system' ? null : provider as Provider;

  function keyField(name: string, label: string, configured: boolean, hint?: string) {
    return <div className="key-field"><TextInput label={label} type="password" placeholder="留空表示保持现有密钥" value={secrets[name] || ''} onChange={value => {setSecrets(current => ({...current, [name]: value})); markDirty();}} description={`${configured ? '✓ 已配置。' : '尚未配置。'}${hint || ''}`} autoComplete="new-password" /><Switch label={`清除${label}`} size="sm" value={Boolean(clearKeys[name])} onChange={value => {setClearKeys(current => ({...current, [name]: value})); markDirty();}} /></div>;
  }

  function providerFields(name: Provider, value: ProviderSettings) {
    const brand = name === 'stepfun' ? 'StepFun' : name === 'minimax' ? 'MiniMax' : name === 'mimo' ? '小米 MiMo' : 'OpenAI';
    const keyHint = name === 'minimax' ? ' 同域文字模型 Key 可自动复用。' : name === 'mimo' ? ' 留空自动读取 macOS 钥匙串 mimo-api-key；当前模型限时免费。' : '';
    return <div className="provider-fields"><TextInput label="接口地址" type="url" value={value.api_base} onChange={text => updateProvider(name, 'api_base', text)} isRequired /><div className="form-row">{name === 'mimo' ? <Selector label="模型" options={[{value: 'mimo-v2.5-tts', label: '预置音色 (mimo-v2.5-tts)'}, {value: 'mimo-v2.5-tts-voiceclone', label: '声音克隆 (voiceclone)'}, {value: 'mimo-v2.5-tts-voicedesign', label: '音色设计 (voicedesign)'}]} value={value.model} onChange={text => updateProvider(name, 'model', text)} /> : <TextInput label="模型" value={value.model} onChange={text => updateProvider(name, 'model', text)} isRequired />}{value.model.endsWith('voicedesign') ? <TextInput label="音色（设计模式无需填写）" value={value.voice} onChange={text => updateProvider(name, 'voice', text)} /> : <TextInput label={name === 'mimo' && value.model.endsWith('voiceclone') ? '克隆样本音频路径' : name === 'mimo' ? '音色（预置名）' : '音色 ID'} value={value.voice} onChange={text => updateProvider(name, 'voice', text)} isRequired={name !== 'mimo'} />}</div>{name === 'mimo' && !value.model.endsWith('voiceclone') && !value.model.endsWith('voicedesign') && <Text type="supporting">预置音色：mimo_default、冰糖、茉莉、苏打、白桦、Mia、Chloe、Milo、Dean</Text>}{name === 'mimo' && value.model.endsWith('voiceclone') && <Text type="supporting">填本机 mp3 / wav 参考音频路径（建议几秒到十几秒清晰人声），会自动转为 Data URL 上传。</Text>}<TextArea label={name === 'mimo' ? '语气与风格指令' : '表达指令'} rows={2} value={value.instruction || ''} onChange={text => updateProvider(name, 'instruction', text)} />{keyField(name, `${brand} API Key`, value.configured, keyHint)}</div>;
  }

  const runningTts = running?.config.tts_provider || settings.tts.provider;
  return <form className="settings-page" onSubmit={event => {event.preventDefault(); void save(false);}}>
    <Card variant={dirty ? 'orange' : 'green'}><Text type="label">当前运行中的配置</Text><Text type="supporting">语音：{ttsLabels[runningTts] || runningTts} · 文本模型：{running?.config.llm_configured ? running.config.llm_model : '本地降级摘要'} · {dirty ? '有未保存的修改' : '表单与已保存配置一致'}</Text></Card>
    {settings.environment_overrides.length > 0 && <Card variant="orange"><Text type="label">以下配置由进程环境变量设置，文件修改可能不会覆盖：{settings.environment_overrides.join('、')}</Text></Card>}
    <div className="settings-grid">
      <Card className="settings-card"><div className="section-heading"><div><Text type="supporting">文字总结</Text><Heading level={2}>秘书大语言模型</Heading></div></div><Text as="p" color="secondary">理解任务上下文，生成简短、适合口头播报的结论。</Text><div className="settings-fields"><TextInput label="接口地址" type="url" value={settings.llm.api_base} onChange={value => update('llm', 'api_base', value)} isRequired /><TextInput label="模型名称" value={settings.llm.model} onChange={value => update('llm', 'model', value)} isRequired /><TextArea label="秘书提示词" description="控制汇报口吻、详略和侧重点。" rows={7} value={settings.llm.system_prompt} onChange={value => update('llm', 'system_prompt', value)} /><Button label="恢复默认提示词" size="sm" onClick={() => update('llm', 'system_prompt', settings.llm.default_prompt)} />{keyField('llm', 'API Key', settings.llm.configured)}</div></Card>
      <Card className="settings-card"><div className="section-heading"><div><Text type="supporting">语音合成</Text><Heading level={2}>TTS 语音模型</Heading></div></div><div className="settings-fields"><Selector label="语音提供方" options={[{value: 'system', label: 'macOS / Windows 系统语音'}, {value: 'mimo', label: '小米 MiMo TTS（限时免费）'}, {value: 'stepfun', label: 'StepFun StepAudio'}, {value: 'minimax', label: 'MiniMax Speech'}, {value: 'openai', label: 'OpenAI Speech'}]} value={provider} onChange={value => update('tts', 'provider', value)} /><TextInput label="系统语音与离线回退音色" placeholder="留空自动选择中文声音" value={settings.tts.system_voice} onChange={value => update('tts', 'system_voice', value)} /><Switch label="允许系统语音回退" description="云端调用失败时仍然听到汇报" value={settings.tts.fallback_system} onChange={value => update('tts', 'fallback_system', value)} />{selected && providerFields(selected, settings.tts[selected])}</div></Card>
    </div>
    <Card className="preferences-card"><div className="section-heading"><div><Text type="supporting">通知与注意力</Text><Heading level={2}>播报偏好</Heading></div></div><div className="preferences-grid"><Switch label="系统通知" description="完成时弹出通知" value={settings.preferences.notify_enabled} onChange={value => update('preferences', 'notify_enabled', value)} /><Switch label="语音播报" description="允许 TTS 朗读汇报" value={settings.preferences.speech_enabled} onChange={value => update('preferences', 'speech_enabled', value)} /><Switch label="播报时暂停音乐" description="结束后只恢复由秘书台暂停的应用" value={settings.preferences.pause_other_media} onChange={value => update('preferences', 'pause_other_media', value)} /></div><div className="form-row"><Selector label="携带上下文轮数" options={Array.from({length: 10}, (_, index) => String(index + 1))} value={String(settings.preferences.context_turns)} onChange={value => update('preferences', 'context_turns', Number(value))} /><TextInput label="完成稳定等待（秒）" value={String(settings.preferences.settle_seconds)} onChange={value => update('preferences', 'settle_seconds', Number(value))} /></div><TextInput label="受控 macOS 应用标识" description="使用逗号分隔" value={settings.preferences.macos_media_apps.join(',')} onChange={value => update('preferences', 'macos_media_apps', value.split(',').map(item => item.trim()).filter(Boolean))} /></Card>
    <div className="settings-actions"><Text type="supporting" role="status">{message}</Text><div><Button label="仅保存" type="submit" isDisabled={saving} /><Button label="保存并重启" type="button" variant="primary" isLoading={saving} onClick={() => void save(true)} /></div></div>
  </form>;
}
