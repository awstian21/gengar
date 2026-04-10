'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('gengarAPI', {
  getBotStatus: () => ipcRenderer.invoke('get-bot-status'),
  startBot:     () => ipcRenderer.invoke('start-bot'),
  stopBot:      () => ipcRenderer.invoke('stop-bot'),
  restartBot:   () => ipcRenderer.invoke('restart-bot'),
  getConfig:    () => ipcRenderer.invoke('get-config'),
  setConfig:    (cfg) => ipcRenderer.invoke('set-config', cfg),
  openLogs:     () => ipcRenderer.invoke('open-logs'),
  getLogs:      () => ipcRenderer.invoke('get-logs'),
  retryLoad:    () => ipcRenderer.invoke('retry-load'),
  onLogLine:    (cb) => {
    ipcRenderer.on('log-line', (event, line) => cb(line));
  },
});
