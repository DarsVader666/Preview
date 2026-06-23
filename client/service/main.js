const { app, BrowserWindow, ipcMain, dialog } = require('electron');
const path = require('path');
const fs = require('fs').promises;

require('./deploy_ipc_handler.js');
require('./main_ipc_handler.js');

function createWindow(file, options) {
    const window = new BrowserWindow({
        width: options.width,
        height: options.height,
        show: false,
        webPreferences: {
            preload: path.join(__dirname, 'preload.js'),
            contextIsolation: true,
            nodeIntegration: false
        },
        icon: path.join(__dirname, 'icon.jpeg')
    });

    window.loadFile(file);
    window.webContents.on('did-finish-load', () => {
        window.show();
    });
    return window;
}

app.whenReady().then(() => {
    mainWindow = createWindow('main_window.html', { width: 1920, height: 1080});
    // Launch nginx server via Python when Electron opens
    const { spawn } = require('child_process');
    const serverProcess = spawn('python', ['src/report_generator/deploy_report_server.py', 'serve'], {
        cwd: path.resolve(__dirname, '../../'),
        detached: true
    });
    serverProcess.stdout.on('data', (data) => {
        console.log(`[nginx server stdout]: ${data}`);
    });
    serverProcess.stderr.on('data', (data) => {
        console.error(`[nginx server stderr]: ${data}`);
    });
    serverProcess.on('close', (code) => {
        console.log(`[nginx server exited with code ${code}]`);
    });

    mainWindow.on('close', async (event) => {
        const filePath = path.join(__dirname, 'data', 'job_table.json');
        try {
            const data = await fs.readFile(filePath, 'utf8');
            const parsedData = JSON.parse(data);
            const jobTable = parsedData.jobTable;
            // The jobTable has caching issues and may be optimized away by the system
            console.log(jobTable)
            const lastIndex = jobTable.length - 1;
            if (jobTable[lastIndex].status == 'running') {
                jobTable[lastIndex].status = 'abort';
                jobTable[lastIndex].result = 'Abort';
                const updatedData = { jobTable, currentJobId: null};
                await fs.writeFile(filePath, JSON.stringify(updatedData, null, 2), 'utf8');
            }
        } catch (err) {
            console.error('Error updating job status:', err);
        }
    });

    // Ensure server is killed when app quits
    app.on('before-quit', () => {
        if (serverProcess && !serverProcess.killed) {
            serverProcess.kill();
        }
    });
});

app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
        app.quit();
    }
});

app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
        createWindow('deploy_wizard.html', { width: 600, height: 400 });
    }
});

