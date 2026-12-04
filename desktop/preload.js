const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('secretaryDesktop', {
  openConsole: () => ipcRenderer.invoke('desktop:open-console'),
  getState: () => ipcRenderer.invoke('desktop:get-state'),
  showBallMenu: () => ipcRenderer.invoke('desktop:show-ball-menu'),
});
