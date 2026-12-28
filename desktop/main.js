const { app, BrowserWindow, Menu, ipcMain, screen } = require('electron');
const path = require('node:path');
const http = require('node:http');
const fs = require('node:fs');
const { spawn } = require('node:child_process');

const projectRoot = app.isPackaged ? process.resourcesPath : path.resolve(__dirname, '..');
const consoleOrigin = process.env.SECRETARY_CONSOLE_URL || 'http://127.0.0.1:8765';
const consoleUrl = `${consoleOrigin}/?design=2`;
const BALL_SIZE = 82;
let ballWindow = null;
let ballDrag = null;
let consoleWindow = null;
let openingConsole = null;
let backendProcess = null;
let ownsBackend = false;
let ensuringBackend = null;
let stoppingBackend = null;
let restartingBackend = null;
let quitReady = false;

function apiRequest(route, options = {}) {
  return new Promise((resolve, reject) => {
    const method = options.method || 'GET';
    const body = options.body || '';
    const headers = {
      'X-Secretary-Client': '1',
      Accept: options.accept || 'application/json',
    };
    if (options.token) headers['X-Secretary-Token'] = options.token;
    if (body) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = Buffer.byteLength(body);
    }
    const request = http.request(new URL(route, consoleOrigin), {
      method,
      headers,
      timeout: options.timeout || 1800,
    }, (response) => {
      let content = '';
      response.setEncoding('utf8');
      response.on('data', (chunk) => {
        content += chunk;
        if (content.length > 4 * 1024 * 1024) request.destroy(new Error('response_too_large'));
      });
      response.on('end', () => {
        if (response.statusCode !== 200) return reject(new Error(`http_${response.statusCode}`));
        resolve(content);
      });
    });
    request.on('timeout', () => request.destroy(new Error('timeout')));
    request.on('error', reject);
    request.end(body);
  });
}

async function apiJson(route) {
  const content = await apiRequest(route);
  try { return JSON.parse(content); } catch { throw new Error('invalid_json'); }
}

async function stopSpeech() {
  const html = await apiRequest('/', { accept: 'text/html', timeout: 5000 });
  const token = html.match(/<meta name="secretary-api-token" content="([^"]+)"/)?.[1];
  if (!token) throw new Error('api_token_unavailable');
  const content = await apiRequest('/api/speech/stop', {
    method: 'POST', body: '{}', token, timeout: 5000,
  });
  return JSON.parse(content);
}

async function desktopState() {
  try {
    const [status, events] = await Promise.all([
      apiJson('/api/status'),
      apiJson('/api/events?limit=1'),
    ]);
    return { online: true, status, latest: events.events[0] || null };
  } catch {
    return { online: false, status: null, latest: null };
  }
}

function backendEnvironment() {
  const env = { ...process.env, SECRETARY_SERVICE_MODE: 'background' };
  env.SECRETARY_RUNTIME_DIR = path.join(app.getPath('userData'), 'runtime');
  env.SECRETARY_CONFIG = path.join(app.getPath('userData'), 'config.json');
  env.SECRETARY_ENV_FILE = path.join(app.getPath('userData'), '.env');
  return env;
}

function pythonCommand() {
  return process.env.SECRETARY_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
}

function startBackend() {
  const runtimeDir = path.join(app.getPath('userData'), 'runtime');
  fs.mkdirSync(runtimeDir, { recursive: true });
  const stdout = fs.openSync(path.join(runtimeDir, 'service.log'), 'a');
  const stderr = fs.openSync(path.join(runtimeDir, 'service-error.log'), 'a');
  let child;
  try {
    child = spawn(pythonCommand(), [path.join(projectRoot, 'main.py'), 'run'], {
      cwd: projectRoot,
      env: backendEnvironment(),
      windowsHide: true,
      stdio: ['ignore', stdout, stderr],
    });
  } finally {
    fs.closeSync(stdout);
    fs.closeSync(stderr);
  }
  backendProcess = child;
  ownsBackend = true;
  child.once('error', () => {
    if (backendProcess === child) backendProcess = null;
  });
  child.once('exit', () => {
    if (backendProcess === child) backendProcess = null;
    if (ownsBackend && !quitReady) {
      setTimeout(() => {
        if (ownsBackend && !backendProcess) void ensureBackend();
      }, 2000).unref();
    }
  });
}

function stopBackend(force = false) {
  if (!ownsBackend && !force) return Promise.resolve();
  if (stoppingBackend) return stoppingBackend;
  const ownedChild = ownsBackend ? backendProcess : null;
  ownsBackend = false;
  stoppingBackend = new Promise((resolve) => {
    const child = spawn(pythonCommand(), [path.join(projectRoot, 'main.py'), 'stop'], {
      cwd: projectRoot,
      env: backendEnvironment(),
      windowsHide: true,
      stdio: 'ignore',
    });
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      if (ownedChild && ownedChild.exitCode === null && process.platform !== 'win32') {
        try { ownedChild.kill('SIGTERM'); } catch {}
      }
      if (backendProcess === ownedChild) backendProcess = null;
      resolve();
    };
    child.once('error', finish);
    child.once('exit', finish);
    setTimeout(finish, 8000).unref();
  }).finally(() => { stoppingBackend = null; });
  return stoppingBackend;
}

async function restartBackend() {
  if (restartingBackend) return restartingBackend;
  restartingBackend = (async () => {
    await stopBackend(true);
    if (quitReady) return false;
    startBackend();
    return waitForBackend();
  })().finally(() => { restartingBackend = null; });
  return restartingBackend;
}

async function waitForBackend() {
  for (let attempt = 0; attempt < 40; attempt += 1) {
    const state = await desktopState();
    if (state.online) return true;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  return false;
}

async function ensureBackend() {
  if (ensuringBackend) return ensuringBackend;
  ensuringBackend = (async () => {
    if ((await desktopState()).online) return true;
    try { startBackend(); } catch { return false; }
    return waitForBackend();
  })().finally(() => { ensuringBackend = null; });
  return ensuringBackend;
}

function protectWindow(window) {
  const allowedOrigin = new URL(consoleOrigin).origin;
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  window.webContents.on('will-navigate', (event, url) => {
    try {
      const target = new URL(url);
      if (target.origin === allowedOrigin || target.protocol === 'file:') return;
    } catch {}
    event.preventDefault();
  });
}

async function openConsole() {
  if (openingConsole) return openingConsole;
  openingConsole = (async () => {
    if (consoleWindow && !consoleWindow.isDestroyed()) {
      if (consoleWindow.isMinimized()) consoleWindow.restore();
      consoleWindow.show();
      consoleWindow.moveTop();
      consoleWindow.focus();
      if (process.platform === 'darwin') app.focus({steal: true});
      if (consoleWindow.webContents.getURL().startsWith(consoleOrigin)) return true;
      const online = await ensureBackend();
      if (online) {
        await consoleWindow.loadURL(consoleUrl);
      } else {
        await consoleWindow.loadFile(path.join(__dirname, 'offline.html'));
      }
      return online;
    }
    consoleWindow = new BrowserWindow({
      width: 1200,
      height: 820,
      minWidth: 900,
      minHeight: 620,
      show: false,
      title: 'Agent 秘书台',
      backgroundColor: '#f3f6f4',
      webPreferences: {
        preload: path.join(__dirname, 'preload.js'),
        nodeIntegration: false,
        contextIsolation: true,
        sandbox: true,
      },
    });
    protectWindow(consoleWindow);
    consoleWindow.on('closed', () => { consoleWindow = null; });
    consoleWindow.once('ready-to-show', () => consoleWindow?.show());
    await consoleWindow.loadFile(path.join(__dirname, 'loading.html'));
    const online = await ensureBackend();
    if (online) {
      await consoleWindow.loadURL(consoleUrl);
    } else {
      await consoleWindow.loadFile(path.join(__dirname, 'offline.html'));
    }
    return online;
  })().finally(() => { openingConsole = null; });
  return openingConsole;
}

function showBallMenu() {
  if (!ballWindow) return;
  const menu = Menu.buildFromTemplate([
    { label: '打开控制台', click: () => openConsole() },
    { type: 'separator' },
    {
      label: '始终置顶',
      type: 'checkbox',
      checked: ballWindow.isAlwaysOnTop(),
      click: (item) => ballWindow?.setAlwaysOnTop(item.checked, 'floating'),
    },
    { type: 'separator' },
    { label: '退出悬浮球', click: () => app.quit() },
  ]);
  menu.popup({ window: ballWindow });
}

function clampBallPosition(x, y, display = null) {
  const targetDisplay = display || screen.getDisplayNearestPoint({ x: Math.round(x), y: Math.round(y) });
  const area = targetDisplay.workArea;
  return {
    x: Math.round(Math.max(area.x, Math.min(x, area.x + area.width - BALL_SIZE))),
    y: Math.round(Math.max(area.y, Math.min(y, area.y + area.height - BALL_SIZE))),
  };
}

function ballPositionPath() {
  return path.join(app.getPath('userData'), 'ball-position.json');
}

function readBallPosition() {
  try {
    const value = JSON.parse(fs.readFileSync(ballPositionPath(), 'utf8'));
    if (!Number.isFinite(value.x) || !Number.isFinite(value.y)) return null;
    return clampBallPosition(
      value.x,
      value.y,
      screen.getDisplayMatching({ x: value.x, y: value.y, width: BALL_SIZE, height: BALL_SIZE }),
    );
  } catch {
    return null;
  }
}

function saveBallPosition() {
  if (!ballWindow || ballWindow.isDestroyed()) return;
  const [x, y] = ballWindow.getPosition();
  const destination = ballPositionPath();
  const temporary = `${destination}.tmp`;
  try {
    fs.writeFileSync(temporary, `${JSON.stringify({ x, y })}\n`, { mode: 0o600 });
    fs.renameSync(temporary, destination);
  } catch (error) {
    console.warn('ball_position_save_failed', error.code || error.message);
  }
}

function isBallSender(event) {
  return ballWindow && !ballWindow.isDestroyed() && event.sender === ballWindow.webContents;
}

function createBall() {
  const workArea = screen.getPrimaryDisplay().workArea;
  const initial = readBallPosition() || { x: workArea.x + workArea.width - 104, y: workArea.y + 72 };
  ballWindow = new BrowserWindow({
    width: BALL_SIZE,
    height: BALL_SIZE,
    x: initial.x,
    y: initial.y,
    frame: false,
    transparent: true,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    hasShadow: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    show: false,
    title: 'Agent 秘书台',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
    },
  });
  ballWindow.setAlwaysOnTop(true, 'floating');
  ballWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  protectWindow(ballWindow);
  ballWindow.on('closed', () => { ballWindow = null; ballDrag = null; });
  ballWindow.once('ready-to-show', () => ballWindow?.show());
  ballWindow.loadFile(path.join(__dirname, 'ball.html'), { search: 'design=2' });
}

app.on('before-quit', (event) => {
  if (quitReady) return;
  event.preventDefault();
  if (stoppingBackend) return;
  stopBackend().finally(() => {
    quitReady = true;
    app.quit();
  });
});
process.on('SIGINT', () => app.quit());
process.on('SIGTERM', () => app.quit());

const hasLock = app.requestSingleInstanceLock();
if (!hasLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (ballWindow) {
      ballWindow.show();
      ballWindow.focus();
    }
  });
  app.whenReady().then(() => {
    if (process.platform === 'darwin') {
      app.setActivationPolicy('regular');
      if (app.dock) app.dock.show();
    }
    ipcMain.handle('desktop:open-console', () => openConsole());
    ipcMain.handle('desktop:get-state', () => desktopState());
    ipcMain.handle('desktop:show-ball-menu', () => showBallMenu());
    ipcMain.handle('desktop:stop-speech', () => stopSpeech());
    ipcMain.handle('desktop:restart-service', () => restartBackend());
    if (process.platform === 'darwin' && app.dock) {
      const dockIcon = app.isPackaged ? path.join(process.resourcesPath, 'icon.png') : path.join(projectRoot, 'build', 'icon.png');
      if (fs.existsSync(dockIcon)) app.dock.setIcon(dockIcon);
    }
    ipcMain.on('desktop:ball-drag-start', (event, point) => {
      if (!isBallSender(event) || !point || !Number.isFinite(point.screenX) || !Number.isFinite(point.screenY) || !Number.isFinite(point.clientX) || !Number.isFinite(point.clientY)) return;
      ballDrag = {
        position: ballWindow.getPosition(),
        cursor: { x: point.screenX, y: point.screenY },
        local: { x: point.clientX, y: point.clientY },
      };
    });
    ipcMain.on('desktop:ball-drag-move', (event, point) => {
      if (!isBallSender(event) || !ballDrag || !point || !Number.isFinite(point.screenX) || !Number.isFinite(point.screenY) || !Number.isFinite(point.clientX) || !Number.isFinite(point.clientY)) return;
      const cursor = { x: point.screenX, y: point.screenY };
      let dx = cursor.x - ballDrag.cursor.x;
      let dy = cursor.y - ballDrag.cursor.y;
      if (dx === 0 && dy === 0) {
        dx = point.clientX - ballDrag.local.x;
        dy = point.clientY - ballDrag.local.y;
      }
      const next = clampBallPosition(
        ballDrag.position[0] + dx,
        ballDrag.position[1] + dy,
        screen.getDisplayNearestPoint(cursor),
      );
      ballWindow.setPosition(next.x, next.y, false);
    });
    ipcMain.on('desktop:ball-drag-end', (event) => {
      if (!isBallSender(event)) return;
      ballDrag = null;
      saveBallPosition();
    });
    ipcMain.on('desktop:ball-nudge', (event, dx, dy) => {
      if (!isBallSender(event) || !Number.isFinite(dx) || !Number.isFinite(dy)) return;
      const [x, y] = ballWindow.getPosition();
      const next = clampBallPosition(x + Math.max(-100, Math.min(100, dx)), y + Math.max(-100, Math.min(100, dy)));
      ballWindow.setPosition(next.x, next.y, false);
      saveBallPosition();
    });
    createBall();
    void ensureBackend();
    app.on('activate', () => {
      if (!ballWindow) createBall();
      else ballWindow.show();
      void openConsole();
    });
  });
  app.on('window-all-closed', () => app.quit());
}
