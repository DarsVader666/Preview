const { ipcMain, dialog, BrowserWindow, Menu, shell} = require('electron');
const fs = require('fs').promises;
const { exec, spawn } = require('child_process');
const { promisify } = require('util');
const path = require('path');
const pluginFileMap = {};

async function buildPluginFileMap() {
    const serviceHome = path.resolve(__dirname, '../../');
    const configHome = path.resolve(serviceHome, 'release', 'config');
    try {
        const files = await fs.readdir(configHome);
        for (const file of files) {
            if (file.includes('manifest') && file.endsWith('.json')) {
                const manifestPath = path.join(configHome, file);
                const manifestData = await fs.readFile(manifestPath, 'utf-8');
                const manifest = JSON.parse(manifestData);
                const pluginName = manifest.plugin_name;
                const configFile = manifest.config_file;
                if (pluginName && configFile) {
                    pluginFileMap[pluginName] = {
                        manifestFileName: file,
                        configFileName: configFile
                    };
                }
            }
        }
    } catch (err) {
        console.error('Error building plugin file map:', err);
    }
}

buildPluginFileMap();

async function ensureFileInitialized(filePath, initialData) {
    try {
        await fs.access(filePath);
        const data = await fs.readFile(filePath, 'utf8');
        if (!data.trim()) {
            console.warn(`File is empty, initializing with default data: ${filePath}`);
            await fs.writeFile(filePath, JSON.stringify(initialData, null, 2), 'utf8');
        }
    } catch (err) {
        console.warn(`File not found, creating with default data: ${filePath}`);
        await fs.writeFile(filePath, JSON.stringify(initialData, null, 2), 'utf8');
    }
}

ipcMain.handle('read-job-table', async () => {
    console.log('read-job-table event received');
    const dirPath = path.join(__dirname, 'data');
    const filePath = path.join(dirPath, 'job_table.json');
    const initialData = { jobTable: [], currentJobId: null };

    try {
        await fs.mkdir(dirPath, { recursive: true });
        await ensureFileInitialized(filePath, initialData);

        const data = await fs.readFile(filePath, 'utf8');
        const jobTable = JSON.parse(data);
        return { success: true, data: jobTable };
    } catch (err) {
        console.error('Error reading file:', err);
        return { success: false, error: err.message };
    }
});

ipcMain.handle('save-new-job', async (event, newJob) => {
    const filePath = path.join(__dirname, 'data', 'job_table.json');
    try {
        const data = await fs.readFile(filePath, 'utf8');
        const parsedData = JSON.parse(data);
        const jobTable = parsedData.jobTable;
        jobTable.push(newJob);
        const updatedData = { jobTable, currentJobId: newJob.id };
        await fs.writeFile(filePath, JSON.stringify(updatedData, null, 2), 'utf8');
        return { success: true };
    } catch (err) {
        console.error('Error writing file:', err);
        return { success: false, error: err.message };
    }
});

ipcMain.handle('start-new-job', (event, newJob) => {
    try {
        let result = false;
        const command = newJob.command;
        event.sender.send('job-log', { type: 'stdout', data: command + '\n' });

        const args = command.match(/(?:[^\s"]+|"[^"]*")+/g).map(arg => arg.replace(/"/g, ''));
        const cmd = args.shift();

        const child = spawn(cmd, args);

        child.stdout.on('data', (data) => {
            event.sender.send('job-log', { type: 'stdout', data: data.toString() });
        });

        child.stderr.on('data', (data) => {
            event.sender.send('job-log', { type: 'stderr', data: data.toString() });
        });

        child.on('close', (code) => {
            result = code === 0;
            event.sender.send('job-completed', { result: result });
        });

        return { success: result };
    } catch (err) {
        console.error('Error executing command:', err);
        return { success: false, error: err.message };
    }
});

ipcMain.handle('query-renderpass-report', async (event, queryJob) => {
    try {
        const command = queryJob.command;
        const args = command.match(/(?:[^\s"]+|"[^"]*")+/g).map(arg => arg.replace(/"/g, ''));
        const cmd = args.shift();

        return await new Promise((resolve, reject) => {
            let result = false;
            let stdout = "";
            const child = spawn(cmd, args);
            child.stdout.on('data', (data) => {
                stdout += data.toString();
            });
    
            child.stderr.on('data', (data) => {
                event.sender.send('job-log', { type: 'stderr', data: data.toString() });
            });
    
            child.on('close', (code) => {
                result = code === 0;
                resolve({ success: result, stdout: stdout});
            });

            child.on('error', (err) => {
                reject({ success: false, error: err.message });
            });
        })
    } catch (err) {
        console.error('Error executing command:', err);
        return { success: false, error: err.message };
    }
});

ipcMain.handle('read-release-plugins', async () => {
    const serviceHome = path.resolve(__dirname, '../../');
    const configHome = path.resolve(serviceHome, 'release', 'config');
    const pluginNames = [];
    try {
        const files = await fs.readdir(configHome);
        for (const file of files) {
            if (file.includes('manifest') && file.endsWith('.json')) {
                try {
                    const manifestPath = path.join(configHome, file);
                    const manifestData = await fs.readFile(manifestPath, 'utf-8');
                    const manifest = JSON.parse(manifestData);
                    const pluginName = manifest.plugin_name;
                    if (pluginName) {
                        pluginNames.push(pluginName);
                    }
                } catch (err) {
                    console.error(`Error reading or parsing manifest file ${file}:`, err);
                }
            }
        }
    } catch (err) {
        console.error('Error read release plugins:', err);
    }
    return pluginNames;
});

ipcMain.handle('support-static-run', async (event, pluginName) => {
    const entry = pluginFileMap[pluginName];
    if (!entry) {
        console.error(`No manifest found for plugin: ${pluginName}`);
        return false;
    }
    const serviceHome = path.resolve(__dirname, '../../');
    const manifestPath = path.resolve(serviceHome, 'release', 'config', entry.manifestFileName);
    try {
        const manifestData = await fs.readFile(manifestPath, 'utf-8');
        const manifest = JSON.parse(manifestData);
        const execution_mode = manifest.execution_mode;
        if (execution_mode === undefined) {
            throw new Error(`execution_mode is not defined in ${entry.manifestFileName}`);
        }
        return execution_mode.includes("static_analyzer");
    } catch (err) {
        console.error('Error read static plugins:', err);
        return false;
    }
});

async function getJobEntryPath() {
    try {
        const serviceHome = path.resolve(__dirname, '../../');
        const envConfigPath = path.resolve(serviceHome, 'configs', 'env_config.json');

        const envConfigData = await fs.readFile(envConfigPath, 'utf8');
        const envConfig = JSON.parse(envConfigData);

        const serviceOutputFileEntry = envConfig.output_file_entry;
        if (!serviceOutputFileEntry) {
            throw new Error('Service output_file_entry is not defined in env_config.json');
        }

        const jobEntryPath = path.join(serviceOutputFileEntry, 'service');
        return jobEntryPath;
    } catch (err) {
        console.error('Error reading env_config.json or constructing job entry path:', err);
        throw err;
    }
}

ipcMain.handle('update-job-status', async (event, newJob) => {
    const filePath = path.join(__dirname, 'data', 'job_table.json');
    try {
        const data = await fs.readFile(filePath, 'utf8');
        const parsedData = JSON.parse(data);
        const jobTable = parsedData.jobTable;
        const lastIndex = jobTable.length - 1;
        jobTable[lastIndex].status = newJob.status;
        jobTable[lastIndex].result = newJob.result;

        const jobEntryPath = await getJobEntryPath();
        const reportPath = path.join(jobEntryPath, `${newJob.id}`, 'report.html');
        try {
            await fs.access(reportPath);
            jobTable[lastIndex].report = reportPath;
        } catch (err) {
            console.warn(`Report file not found at: ${reportPath}`);
        }

        const updatedData = { jobTable, currentJobId: null };
        await fs.writeFile(filePath, JSON.stringify(updatedData, null, 2), 'utf8');
        return { success: true };
    } catch (err) {
        console.error('Error writing file:', err);
        return { success: false, error: err.message };
    }
});

ipcMain.handle('get-home-path', () => {
    const serviceHome = path.resolve(__dirname, '../../');
    return serviceHome;
});

ipcMain.handle('get-job-entry-path', async () => {
    try {
        return await getJobEntryPath();
    } catch (err) {
        return { success: false, error: err.message };
    }
});

ipcMain.on('open-report', (event, reportPath) => {
    try {
        const encodedPath = encodeURI(`file://${reportPath}`);
        shell.openExternal(encodedPath)
            .catch(err => console.error('Error opening external file:', err));
    } catch (err) {
        console.error('Error in open-report handler:', err);
    }
});
