const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('secretaryDesktop', {
  openConsole: () => ipcRenderer.invoke('desktop:open-console'),
  getState: () => ipcRenderer.invoke('desktop:get-state'),
  showBallMenu: () => ipcRenderer.invoke('desktop:show-ball-menu'),
  stopSpeech: () => ipcRenderer.invoke('desktop:stop-speech'),
  restartService: () => ipcRenderer.invoke('desktop:restart-service'),
  startBallDrag: (point) => ipcRenderer.send('desktop:ball-drag-start', point),
  moveBallDrag: (point) => ipcRenderer.send('desktop:ball-drag-move', point),
  endBallDrag: () => ipcRenderer.send('desktop:ball-drag-end'),
  nudgeBall: (dx, dy) => ipcRenderer.send('desktop:ball-nudge', dx, dy),
});
