const orb = document.getElementById('orb');
const stateLabel = document.getElementById('state-label');
let previousEventId = '';
let pulseTimer;
let activePointer = null;
let dragStart = null;
let lastDragPoint = null;
let dragging = false;
let dragFrame = 0;
let suppressClick = false;
let speaking = false;
let stopInFlight = false;
let refreshInFlight = false;

function updateLabel(text) {
  if (stateLabel.textContent !== text) stateLabel.textContent = text;
}

async function refreshState() {
  if (refreshInFlight) return;
  refreshInFlight = true;
  try {
    const state = await window.secretaryDesktop.getState();
    speaking = Boolean(state.online && state.status?.speech?.active && !stopInFlight);
    orb.classList.toggle('speaking', speaking);
    orb.classList.toggle('offline', !state.online);
    if (!state.online) {
      updateLabel('离线');
      const description = '本地服务离线，单击尝试启动并打开控制台，方向键移动悬浮球';
      orb.setAttribute('aria-label', description);
      orb.title = description;
      return;
    }
    const latest = state.latest;
    if (speaking || stopInFlight) {
      updateLabel(stopInFlight ? '正在停止' : '正在播报');
      const description = `${latest?.source_name || '秘书台'}正在播报，单击停止本次播报，方向键移动悬浮球`;
      orb.setAttribute('aria-label', description);
      orb.title = description;
      return;
    }
    updateLabel(latest ? latest.source_name.replace(' Code', '').replace(' / MiniMax Code', '') : '运行中');
    const description = latest ? `${latest.source_name}：${latest.title}。单击打开控制台，方向键移动悬浮球` : '本地监听运行中，单击打开控制台，方向键移动悬浮球';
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
  } finally {
    refreshInFlight = false;
  }
}

function pointerPoint(event) {
  return { screenX: event.screenX, screenY: event.screenY, clientX: event.clientX, clientY: event.clientY };
}
orb.addEventListener('pointerdown', (event) => {
  if (event.button !== 0 || !event.isPrimary || activePointer !== null) return;
  activePointer = event.pointerId;
  dragStart = pointerPoint(event);
  lastDragPoint = dragStart;
  orb.setPointerCapture(event.pointerId);
  window.secretaryDesktop.startBallDrag(dragStart);
});
function moveDrag(event) {
  if (activePointer === null || !dragStart) return;
  lastDragPoint = pointerPoint(event);
  const screenDistance = Math.hypot(event.screenX - dragStart.screenX, event.screenY - dragStart.screenY);
  const localDistance = Math.hypot(event.clientX - dragStart.clientX, event.clientY - dragStart.clientY);
  if (!dragging && Math.max(screenDistance, localDistance) < 6) return;
  if (!dragging) {
    dragging = true;
    orb.classList.add('dragging');
  }
  if (!dragFrame) {
    dragFrame = requestAnimationFrame(() => {
      dragFrame = 0;
      if (dragging && lastDragPoint) window.secretaryDesktop.moveBallDrag(lastDragPoint);
    });
  }
}
orb.addEventListener('pointermove', moveDrag);
orb.addEventListener('mousemove', moveDrag);
function finishDrag(event) {
  if (event.pointerId !== activePointer) return;
  const moved = dragging;
  activePointer = null;
  dragStart = null;
  dragging = false;
  if (dragFrame) {
    cancelAnimationFrame(dragFrame);
    dragFrame = 0;
  }
  if (moved && lastDragPoint) window.secretaryDesktop.moveBallDrag(lastDragPoint);
  lastDragPoint = null;
  orb.classList.remove('dragging');
  window.secretaryDesktop.endBallDrag();
  if (moved) {
    suppressClick = true;
    updateLabel('悬浮球已移动');
    setTimeout(() => { suppressClick = false; }, 0);
  }
}
orb.addEventListener('pointerup', finishDrag);
orb.addEventListener('pointercancel', finishDrag);
orb.addEventListener('lostpointercapture', finishDrag);
orb.addEventListener('mouseup', () => {
  if (activePointer !== null) finishDrag({ pointerId: activePointer });
});
orb.addEventListener('keydown', (event) => {
  const directions = {
    ArrowLeft: [-15, 0, '左'], ArrowRight: [15, 0, '右'],
    ArrowUp: [0, -15, '上'], ArrowDown: [0, 15, '下'],
  };
  const direction = directions[event.key];
  if (!direction) return;
  event.preventDefault();
  window.secretaryDesktop.nudgeBall(direction[0], direction[1]);
  updateLabel(`悬浮球已向${direction[2]}移动`);
});
async function stopCurrentSpeech() {
  if (stopInFlight) return;
  stopInFlight = true;
  speaking = false;
  orb.classList.remove('speaking');
  updateLabel('正在停止');
  try {
    await window.secretaryDesktop.stopSpeech();
    updateLabel('已停止本次播报');
  } catch {
    updateLabel('停止失败，请重试');
  } finally {
    stopInFlight = false;
    await refreshState();
  }
}
orb.addEventListener('click', (event) => {
  if (suppressClick) {
    event.preventDefault();
    return;
  }
  if (speaking || stopInFlight) {
    void stopCurrentSpeech();
    return;
  }
  window.secretaryDesktop.openConsole();
});
document.addEventListener('contextmenu', (event) => {
  event.preventDefault();
  window.secretaryDesktop.showBallMenu();
});
refreshState();
setInterval(refreshState, 1000);
