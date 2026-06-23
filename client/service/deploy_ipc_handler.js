const { ipcMain, dialog, BrowserWindow, Menu} = require('electron');
const fs = require('fs').promises;
const { spawn } = require('child_process');
const path = require('path');

ipcMain.on('launch-main-window', (event) => {
    const mainAppWindow = new BrowserWindow({
        width: 1200,
        height: 800,
        webPreferences: {
            preload: path.join(__dirname, 'preload.js')
        }
    });

    mainAppWindow.loadFile('main_window.html'); 
    const menu = Menu.buildFromTemplate([
        {
            label: 'File',
            submenu: [
                { label: 'Open', click: () => {  } },
                { label: 'Save', click: () => {  } },
                { type: 'separator' },
                { label: 'Exit', click: () => { app.quit(); } }
            ]
        },
        {
            label: 'Edit',
            submenu: [
                { label: 'Undo', role: 'undo' },
                { label: 'Redo', role: 'redo' },
                { type: 'separator' },
                { label: 'Cut', role: 'cut' },
                { label: 'Copy', role: 'copy' },
                { label: 'Paste', role: 'paste' }
            ]
        },
        {
            label: 'View',
            submenu: [
                { label: 'Reload', role: 'reload' },
                { label: 'Toggle Full Screen', role: 'togglefullscreen' },
                { label: 'Developer Tools', role: 'toggleDevTools' }
            ]
        }
    ]);

    mainAppWindow.setMenu(menu);
})

ipcMain.on('restart-deploy', () => {
    createWindow('deploy_wizard.html', { width: 600, height: 400 });
});

ipcMain.handle('show-dialog', async (event, type, options) => {
    if (type === 'message') {
        return dialog.showMessageBox(options);
    } else if (type === 'open') {
        return dialog.showOpenDialog(options);
    }
});

ipcMain.handle('write-file', async (event, filePath, content) => {
    try {
        await fs.writeFile(filePath, content, 'utf8');
        return true;
    } catch (error) {
        console.error('Failed to write file:', error);
        throw error;
    }
});

ipcMain.handle('read-file', async (event, filePath) => {
    try {
        const content = await fs.readFile(filePath, 'utf8');
        return content;
    } catch (error) {
        console.error('Failed to read file:', error);
        throw error;
    }
});

ipcMain.handle('run-deploy-script', async (event, command) => {
    return new Promise((resolve, reject) => {
        const deployProcess = spawn(command, { shell: true });

        deployProcess.stdout.on('data', (data) => {
            event.sender.send('deploy-log', data.toString());
        });

        deployProcess.stderr.on('data', (data) => {
            event.sender.send('deploy-log', data.toString());
        });

        deployProcess.on('close', (code) => {
            if (code === 0) {
                resolve({ success: true });
            } else {
                resolve({ success: false });
            }
        });

        deployProcess.on('error', (error) => {
            reject(error);
        });
    });
});