const { app, BrowserWindow, Menu, ipcMain, screen } = require('electron');
const path = require('node:path');
const http = require('node:http');
const { spawn } = require('node:child_process');

const projectRoot = app.isPackaged ? process.resourcesPath : path.resolve(__dirname, '..');
const consoleOrigin = process.env.SECRETARY_CONSOLE_URL || 'http://127.0.0.1:8765';
const consoleUrl = `${consoleOrigin}/?design=2`;
let ballWindow = null;
let consoleWindow = null;
let openingConsole = null;
let backendProcess = null;
let ownsBackend = false;
let stoppingBackend = null;
let quitReady = false;

function apiJson(route) {
  return new Promise((resolve, reject) => {
    const request = http.get(new URL(route, consoleOrigin), {
      headers: { 'X-Secretary-Client': '1', Accept: 'application/json' },
      timeout: 1800,
    }, (response) => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', (chunk) => {
        body += chunk;
        if (body.length > 4 * 1024 * 1024) request.destroy(new Error('response_too_large'));
      });
      response.on('end', () => {
        if (response.statusCode !== 200) return reject(new Error(`http_${response.statusCode}`));
        try { resolve(JSON.parse(body)); } catch { reject(new Error('invalid_json')); }
      });
    });
    request.on('timeout', () => request.destroy(new Error('timeout')));
    request.on('error', reject);
  });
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
  const child = spawn(pythonCommand(), [path.join(projectRoot, 'main.py'), 'run'], {
    cwd: projectRoot,
    env: backendEnvironment(),
    windowsHide: true,
    stdio: 'ignore',
  });
  backendProcess = child;
  ownsBackend = true;
  child.once('error', () => {
    if (backendProcess === child) backendProcess = null;
  });
  child.once('exit', () => {
    if (backendProcess === child) backendProcess = null;
  });
}

function stopBackend() {
  if (!ownsBackend) return Promise.resolve();
  if (stoppingBackend) return stoppingBackend;
  ownsBackend = false;
  stoppingBackend = new Promise((resolve) => {
    const child = spawn(pythonCommand(), [path.join(projectRoot, 'main.py'), 'stop'], {
      cwd: projectRoot,
      env: backendEnvironment(),
      windowsHide: true,
      stdio: 'ignore',
    });
    const finish = () => {
      if (backendProcess && backendProcess.exitCode === null && process.platform !== 'win32') {
        try { backendProcess.kill('SIGTERM'); } catch {}
      }
      backendProcess = null;
      resolve();
    };
    child.once('error', finish);
    child.once('exit', finish);
    setTimeout(finish, 8000).unref();
  });
  return stoppingBackend;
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
  if ((await desktopState()).online) return true;
  try { await startBackend(); } catch { return false; }
  return waitForBackend();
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
      consoleWindow.focus();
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

function createBall() {
  const workArea = screen.getPrimaryDisplay().workArea;
  ballWindow = new BrowserWindow({
    width: 82,
    height: 82,
    x: workArea.x + workArea.width - 104,
    y: workArea.y + 72,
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
  ballWindow.on('closed', () => { ballWindow = null; });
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
    ipcMain.handle('desktop:open-console', () => openConsole());
    ipcMain.handle('desktop:get-state', () => desktopState());
    ipcMain.handle('desktop:show-ball-menu', () => showBallMenu());
    createBall();
    void ensureBackend();
    app.on('activate', () => {
      if (!ballWindow) createBall();
      else ballWindow.show();
    });
  });
  app.on('window-all-closed', () => app.quit());
}
