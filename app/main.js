'use strict';

const { app, BrowserWindow, Tray, Menu, dialog, ipcMain, shell, nativeImage } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const http = require('http');

// ── electron-store: ES module wrapper ──────────────────────────────────────────
// electron-store v8 is ESM-only; we use a dynamic import shim at startup.
let Store;
let store;

// ── Config ─────────────────────────────────────────────────────────────────────
const CONFIG_PATH = path.join(__dirname, 'config.json');
let config = {};
try {
  config = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
} catch (e) {
  config = {
    mode: 'local',
    localBotPath: 'D:/claude/polybot',
    localPython: 'python',
    localFrontendPort: 3000,
    localBackendPort: 8000,
    remoteUrl: '',
    autoStartBot: true,
    autoRestartBot: true,
    restartDelayMs: 5000,
  };
}

// ── State ──────────────────────────────────────────────────────────────────────
let mainWindow = null;
let loadingWindow = null;
let tray = null;
let botProcess = null;
let frontendProcess = null;
let restartTimer = null;
let botStatus = 'stopped'; // 'stopped' | 'starting' | 'running' | 'crashed'
let logBuffer = [];
const MAX_LOG = 500;

// ── Helpers ────────────────────────────────────────────────────────────────────
function log(msg) {
  const line = `[${new Date().toISOString()}] ${msg}`;
  console.log(line);
  logBuffer.push(line);
  if (logBuffer.length > MAX_LOG) logBuffer.shift();
  // Forward to renderer if alive
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('log-line', line);
  }
}

function saveConfig() {
  try {
    fs.writeFileSync(CONFIG_PATH, JSON.stringify(config, null, 2), 'utf8');
  } catch (e) {
    log(`Failed to save config: ${e.message}`);
  }
}

function getTrayIcon() {
  const icoPath = path.join(__dirname, 'assets', 'icon.ico');
  const pngPath = path.join(__dirname, 'assets', 'icon.png');
  if (fs.existsSync(icoPath)) return icoPath;
  if (fs.existsSync(pngPath)) return pngPath;
  // Fallback: create a tiny in-memory image
  return nativeImage.createFromDataURL(
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABHNCSVQICAgIfAhkiAAAAAlwSFlzAAAA7AAAAOwBeShxvQAAABl0RVh0U29mdHdhcmUAd3d3Lmlua3NjYXBlLm9yZ5vuPBoAAAIkSURBVFiF7ZY9axRBGMd/szO7m7u93EUTxSQgBiIiCIJgIYKFhZ2FhYWFhYWFhYWFhY2FhYWFhYWFhYWNhY2FhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWNjY2NjY0NISEhIQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB' +
    'AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB'
  );
}

// ── Bot process management ─────────────────────────────────────────────────────
function startBot() {
  if (botProcess) {
    log('Bot already running, skipping startBot()');
    return;
  }
  botStatus = 'starting';
  updateTrayMenu();

  const botPath = config.localBotPath || 'D:/claude/polybot';
  const python = config.localPython || 'python';

  log(`Starting bot: ${python} -m engine.main in ${botPath}`);

  try {
    botProcess = spawn(python, ['-m', 'engine.main'], {
      cwd: botPath,
      env: { ...process.env },
      shell: false,
    });
  } catch (e) {
    log(`Failed to spawn bot: ${e.message}`);
    botStatus = 'crashed';
    scheduleRestart();
    return;
  }

  botProcess.stdout.on('data', (data) => {
    const text = data.toString().trim();
    if (text) log(`[BOT] ${text}`);
    if (botStatus === 'starting') {
      botStatus = 'running';
      updateTrayMenu();
    }
  });

  botProcess.stderr.on('data', (data) => {
    const text = data.toString().trim();
    if (text) log(`[BOT ERR] ${text}`);
    if (botStatus === 'starting') {
      // stderr output means it started (Python prints to stderr too)
      botStatus = 'running';
      updateTrayMenu();
    }
  });

  botProcess.on('close', (code) => {
    log(`Bot exited with code ${code}`);
    botProcess = null;
    botStatus = 'crashed';
    updateTrayMenu();
    if (config.autoRestartBot) {
      scheduleRestart();
    }
  });

  botProcess.on('error', (err) => {
    log(`Bot process error: ${err.message}`);
    botProcess = null;
    botStatus = 'crashed';
    updateTrayMenu();
    if (config.autoRestartBot) {
      scheduleRestart();
    }
  });
}

function stopBot() {
  if (restartTimer) {
    clearTimeout(restartTimer);
    restartTimer = null;
  }
  if (botProcess) {
    log('Stopping bot...');
    botProcess.kill('SIGTERM');
    setTimeout(() => {
      if (botProcess) {
        botProcess.kill('SIGKILL');
      }
    }, 3000);
    botProcess = null;
  }
  botStatus = 'stopped';
  updateTrayMenu();
}

function scheduleRestart() {
  const delay = config.restartDelayMs || 5000;
  log(`Auto-restart in ${delay}ms...`);
  restartTimer = setTimeout(() => {
    restartTimer = null;
    startBot();
  }, delay);
}

function restartBot() {
  stopBot();
  setTimeout(() => startBot(), 500);
}

// ── Frontend (Next.js) ─────────────────────────────────────────────────────────
function startFrontend() {
  const frontendPath = path.join(config.localBotPath, 'dashboard', 'frontend');
  if (!fs.existsSync(frontendPath)) {
    log(`Frontend path not found: ${frontendPath} — skipping frontend spawn`);
    return;
  }

  log(`Starting Next.js frontend in ${frontendPath}`);

  // Prefer `npm run start` (production) — fallback to `npm run dev`
  const args = ['run', 'start'];
  frontendProcess = spawn('npm', args, {
    cwd: frontendPath,
    env: { ...process.env },
    shell: true,
  });

  frontendProcess.stdout.on('data', (d) => log(`[NEXT] ${d.toString().trim()}`));
  frontendProcess.stderr.on('data', (d) => log(`[NEXT ERR] ${d.toString().trim()}`));
  frontendProcess.on('close', (code) => log(`Frontend exited with code ${code}`));
  frontendProcess.on('error', (err) => log(`Frontend error: ${err.message}`));
}

function stopFrontend() {
  if (frontendProcess) {
    frontendProcess.kill();
    frontendProcess = null;
  }
}

// ── Wait for port ──────────────────────────────────────────────────────────────
function waitForPort(port, timeout, interval) {
  return new Promise((resolve, reject) => {
    const deadline = Date.now() + timeout;
    const check = () => {
      const req = http.request({ host: '127.0.0.1', port, method: 'GET', path: '/' }, (res) => {
        resolve();
      });
      req.on('error', () => {
        if (Date.now() < deadline) {
          setTimeout(check, interval);
        } else {
          reject(new Error(`Port ${port} not ready after ${timeout}ms`));
        }
      });
      req.end();
    };
    check();
  });
}

// ── Loading window ─────────────────────────────────────────────────────────────
function createLoadingWindow() {
  loadingWindow = new BrowserWindow({
    width: 700,
    height: 420,
    frame: false,
    resizable: false,
    transparent: false,
    alwaysOnTop: true,
    webPreferences: { nodeIntegration: false, contextIsolation: true },
  });
  loadingWindow.loadFile(path.join(__dirname, 'renderer', 'loading.html'));
}

function closeLoadingWindow() {
  if (loadingWindow && !loadingWindow.isDestroyed()) {
    loadingWindow.close();
    loadingWindow = null;
  }
}

// ── Main window ────────────────────────────────────────────────────────────────
function createMainWindow(url) {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    titleBarStyle: 'default',
    title: 'GENGAR OS',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
    },
  });

  mainWindow.loadURL(url);

  mainWindow.webContents.on('did-finish-load', () => {
    mainWindow.show();
    closeLoadingWindow();
  });

  mainWindow.webContents.on('did-fail-load', (event, errorCode, errorDescription) => {
    log(`Page failed to load: ${errorDescription} (${errorCode})`);
    // Show retry dialog inside the window
    mainWindow.loadFile(path.join(__dirname, 'renderer', 'error.html'));
    mainWindow.show();
    closeLoadingWindow();
  });

  mainWindow.on('close', (e) => {
    // Minimize to tray instead of closing
    e.preventDefault();
    mainWindow.hide();
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// ── System Tray ────────────────────────────────────────────────────────────────
function updateTrayMenu() {
  if (!tray) return;

  const statusLabel = {
    stopped: 'Status: STOPPED',
    starting: 'Status: STARTING...',
    running: 'Status: RUNNING',
    crashed: 'Status: CRASHED',
  }[botStatus] || 'Status: UNKNOWN';

  const menu = Menu.buildFromTemplate([
    { label: 'GENGAR OS v9.3', enabled: false },
    { label: statusLabel, enabled: false },
    { type: 'separator' },
    {
      label: 'Open Dashboard',
      click: () => {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.show();
          mainWindow.focus();
        }
      },
    },
    { type: 'separator' },
    {
      label: 'Start Bot',
      enabled: botStatus === 'stopped' || botStatus === 'crashed',
      click: () => startBot(),
    },
    {
      label: 'Stop Bot',
      enabled: botStatus === 'running' || botStatus === 'starting',
      click: () => stopBot(),
    },
    {
      label: 'Restart Bot',
      click: () => restartBot(),
    },
    { type: 'separator' },
    {
      label: 'Open Logs Folder',
      click: () => {
        const logsPath = path.join(config.localBotPath, 'logs');
        shell.openPath(logsPath);
      },
    },
    { type: 'separator' },
    {
      label: 'Quit GENGAR OS',
      click: () => {
        stopBot();
        stopFrontend();
        app.exit(0);
      },
    },
  ]);

  tray.setContextMenu(menu);
  tray.setToolTip(`GENGAR OS — Bot ${botStatus}`);
}

function createTray() {
  const icon = getTrayIcon();
  if (typeof icon === 'string') {
    tray = new Tray(icon);
  } else {
    tray = new Tray(icon);
  }
  tray.setToolTip('GENGAR OS');
  tray.on('double-click', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.show();
      mainWindow.focus();
    }
  });
  updateTrayMenu();
}

// ── IPC handlers ───────────────────────────────────────────────────────────────
function registerIPC() {
  ipcMain.handle('get-bot-status', () => botStatus);

  ipcMain.handle('start-bot', () => {
    if (config.mode === 'local') startBot();
    return botStatus;
  });

  ipcMain.handle('stop-bot', () => {
    stopBot();
    return botStatus;
  });

  ipcMain.handle('restart-bot', () => {
    if (config.mode === 'local') restartBot();
    return botStatus;
  });

  ipcMain.handle('get-config', () => config);

  ipcMain.handle('set-config', (event, newConfig) => {
    Object.assign(config, newConfig);
    saveConfig();
    return config;
  });

  ipcMain.handle('open-logs', () => {
    const logsPath = path.join(config.localBotPath, 'logs');
    shell.openPath(logsPath);
  });

  ipcMain.handle('get-logs', () => logBuffer.slice());

  ipcMain.handle('retry-load', () => {
    const url = config.mode === 'local'
      ? `http://localhost:${config.localFrontendPort || 3000}`
      : config.remoteUrl;
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.loadURL(url);
    }
  });
}

// ── App lifecycle ──────────────────────────────────────────────────────────────
app.whenReady().then(async () => {
  // Try to load electron-store (ESM)
  try {
    const ESMStore = await import('electron-store');
    Store = ESMStore.default;
    store = new Store();
    // Merge persisted config overrides
    const persisted = store.get('config');
    if (persisted) Object.assign(config, persisted);
  } catch (e) {
    log(`electron-store not available: ${e.message}`);
  }

  registerIPC();
  createTray();

  if (config.mode === 'local') {
    // Show loading screen immediately
    createLoadingWindow();

    // Start bot
    if (config.autoStartBot !== false) {
      startBot();
    }

    // Start frontend (Next.js) — only if not already running
    const port = config.localFrontendPort || 3000;
    const frontendUrl = `http://localhost:${port}`;

    // Check if Next.js is already running
    const alreadyRunning = await waitForPort(port, 2000, 500).then(() => true).catch(() => false);
    if (!alreadyRunning) {
      startFrontend();
    } else {
      log('Next.js already running on port ' + port);
    }

    // Wait up to 30s for Next.js to be ready, then open main window
    log(`Waiting for Next.js on port ${port}...`);
    try {
      await waitForPort(port, 30000, 1000);
      log('Next.js is ready');
    } catch (e) {
      log(`Next.js not ready after 30s: ${e.message} — opening anyway`);
    }

    createMainWindow(frontendUrl);
  } else {
    // Remote mode — just open the configured URL
    const url = config.remoteUrl;
    if (!url) {
      dialog.showErrorBox(
        'GENGAR OS — Config Error',
        'Mode is "remote" but remoteUrl is empty.\nEdit config.json or run set_remote.bat'
      );
      app.exit(1);
      return;
    }
    log(`Remote mode: opening ${url}`);
    createMainWindow(url);
  }
});

app.on('window-all-closed', (e) => {
  // Keep app alive in tray
  e.preventDefault();
});

app.on('before-quit', () => {
  stopBot();
  stopFrontend();
});

app.on('activate', () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.show();
  }
});
