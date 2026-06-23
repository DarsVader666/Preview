const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electron', {
    ipcRenderer: {
        send: (channel, ...args) => ipcRenderer.send(channel, ...args),
        on: (channel, listener) => ipcRenderer.on(channel, listener),
        invoke: (channel, ...args) => ipcRenderer.invoke(channel, ...args)
    },
    getHomePath: () => ipcRenderer.invoke('get-home-path'),
    getJobEntryPath: () => ipcRenderer.invoke('get-job-entry-path'),
});