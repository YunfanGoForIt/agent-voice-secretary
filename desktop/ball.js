const orb = document.getElementById('orb');
const stateLabel = document.getElementById('state-label');
let previousEventId = '';
let pulseTimer;

function updateLabel(text) {
  if (stateLabel.textContent !== text) stateLabel.textContent = text;
}

async function refreshState() {
  const state = await window.secretaryDesktop.getState();
  orb.classList.toggle('offline', !state.online);
  if (!state.online) {
    updateLabel('离线');
    orb.setAttribute('aria-label', '本地服务离线，单击尝试启动并打开控制台');
    return;
  }
  const latest = state.latest;
  updateLabel(latest ? latest.source_name.replace(' Code', '').replace(' / MiniMax Code', '') : '运行中');
  const description = latest ? `${latest.source_name}：${latest.title}。单击打开控制台` : '本地监听运行中，单击打开控制台';
  orb.setAttribute('aria-label', description);
  orb.title = description;
  if (latest && previousEventId && latest.id !== previousEventId) {
    orb.classList.remove('fresh');
    void orb.offsetWidth;
    orb.classList.add('fresh');
    clearTimeout(pulseTimer);
    pulseTimer = setTimeout(() => orb.classList.remove('fresh'), 1500);
  }
  if (latest) previousEventId = latest.id;
}

orb.addEventListener('click', () => window.secretaryDesktop.openConsole());
document.addEventListener('contextmenu', (event) => {
  event.preventDefault();
  window.secretaryDesktop.showBallMenu();
});
refreshState();
setInterval(refreshState, 5000);
