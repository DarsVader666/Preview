var appSelect = document.getElementById('app_select');
var traceReplayControls = document.getElementById('trace_replay_controls');
var appControls= document.getElementById('vulkan_app_controls');
var platformSelect = document.getElementById('platform');
var startButton = document.getElementById('start_button');

appSelect.addEventListener('change', async function () {
    if (this.value === 'trace_replay') {
        traceReplayControls.classList.remove('hidden');
        appControls.classList.add('hidden');
        document.getElementById('static_analysis_option').classList.remove('hidden')
        document.getElementById('static_analysis').checked = false;
        document.getElementById('skip_archive_option').classList.remove('hidden')
        document.getElementById('skip_archive').checked = false;
        platformSelect.value = 'android'
    } else {
        traceReplayControls.classList.add('hidden');
        appControls.classList.remove('hidden');
        document.getElementById('static_analysis_option').classList.add('hidden')
        document.getElementById('static_analysis').checked = false;
        document.getElementById('skip_archive_option').classList.add('hidden')
        document.getElementById('skip_archive').checked = false;
        document.getElementById('trace_slice').disabled = false;
        const customPlugins = await readCustomPlugins();
        customPlugins.forEach(async pluginName => {
            const isStatic = await supportStaticRun(pluginName);
            if (!isStatic) {
                document.getElementById(pluginName).disabled = false;
            }
        });
        platformSelect.value = 'x64'
    }
});

async function generateCommandLine(homePath, jobId, parameters) {
    // Build up command line
    let command = `python3 ${homePath}/src/service/lepus_service_entry.py --build-number ${jobId}`;
    const services = parameters.services;
    if (parameters.vulkan_app && parameters.vulkan_app !== '') {
        command += ` --vulkan-app ${parameters.vulkan_app}`;
        if (parameters.app_args && parameters.app_args !== '') {
            command += ` --app-args ${parameters.app_args}`;
        }
        if (parameters.app_env && parameters.app_env !== '') {
            command += ` --app-env ${parameters.app_env}`;
        }
    } else {
        command += ` --content-url ${parameters.content_url}`;
    }
    command += ` --platform ${parameters.platform}`;
    if (parameters.static_analysis) {
        command += ' --static';
    }
    if (parameters.skip_archive) {
        command += ' --skip-archive';
    }

    let pluginArgs = "";
    if (services.renderpass_analysis) {
        pluginArgs += `CoreAnalyzer --target-frames ${services.renderpass_analysis.target_frames}`;
        if (services.renderpass_analysis.as_resource_footprint) {
            pluginArgs += ' --resource-footprint';
        }
        if (services.renderpass_analysis.ai) {
            command += ' --ai';
        }
    }

    if (services.trace_slice) {
        pluginArgs += `TraceSlice --target-frames ${services.trace_slice.target_frames}`;
        if (services.trace_slice.pass_id && services.trace_slice.pass_id !== '') {
            pluginArgs += ` --pass-id ${services.trace_slice.pass_id}`;
        }
        if (services.trace_slice.pass_count && services.trace_slice.pass_count !== '') {
            pluginArgs += ` --pass-count ${services.trace_slice.pass_count}`;
        }
        if (services.trace_slice.sequence) {
            pluginArgs += ' --sequence';
        }
        if (services.trace_slice.renderpass_report_path) {
            pluginArgs += ` --renderpass-report ${renderpass_report_path}`;
        }
    }

    if (services.memory_profiler) {
        pluginArgs += ` MemoryProfiler`;
    }

    const customPlugins = await readCustomPlugins();
    customPlugins.forEach(pluginName => {
        if (services[pluginName]) {
            pluginArgs += ` ${pluginName}`;
            if (services[pluginName].config_jq_expr) {
                pluginArgs += ` --config-jq-expr ${services[pluginName].config_jq_expr}`;
            }
        }
    });

    command += ` --plugin-args "${pluginArgs}"`;
    return command;
}

async function supportStaticRun(pluginName){
    return await window.electron.ipcRenderer.invoke('support-static-run', pluginName);
}

async function readCustomPlugins() {
    const plugins = await window.electron.ipcRenderer.invoke('read-release-plugins');
    const internalPlugins = ['CoreAnalyzer', 'ImageSnapshot', 'MemoryProfiler', 'TraceSlice', 'TraceSliceVktrace', 'TraceSliceGfxr'];
    const pluginFiles = plugins.filter(name => !internalPlugins.includes(name));
    const customPlugins = pluginFiles.map(name => (name.replace(/\.[^/.]+$/, "")));
    return customPlugins
}

async function queryRenderpassReport(homePath, jobId) {
    let content_url = document.getElementById('content_url').value
    const queryCommand = `python3 ${homePath}/src/tools/renderpass_report_query.py --build-number ${jobId} --content-url ${content_url}`;
    const queryJob = {
        command: queryCommand
    };
    const response = await window.electron.ipcRenderer.invoke('query-renderpass-report', queryJob);
    renderpass_report_path = ""
    if (response.stdout && response.success){
        renderpass_report_path = response.stdout;
    }
    return renderpass_report_path
}

async function createNewJob() {
    const homePath = await window.electron.getHomePath();
    const currentDate = new Date().toISOString().split('T')[0];
    const jobId = jobTable.length + 1;

    let parameters = {
        platform: document.getElementById('platform').value,
        static_analysis : document.getElementById('static_analysis').checked,
        skip_archive : document.getElementById('skip_archive').checked
    };

    if (document.getElementById('app_select').value === 'vulkan_app') {
        parameters.vulkan_app = document.getElementById('vulkan_app').value;
        parameters.app_args = document.getElementById('app_args').value;
        parameters.app_env = document.getElementById('app_env').value;
    } else {
        parameters.content_url = document.getElementById('content_url').value;
    }

    let services = {};

    if (document.getElementById('renderpass_analysis').checked) {
        services.renderpass_analysis = {
            target_frames: document.getElementById('target_frames_rp').value,
            as_resource_footprint: document.getElementById('as_resource_footprint').checked,
            ai: document.getElementById("ai").checked,
        };
    } 
    if (document.getElementById('trace_slice').checked) {
        let pass_id = document.getElementById('pass_id').value;
        let pass_count = document.getElementById('pass_count').value;
        let target_frames_ts = document.getElementById('target_frames_ts').value;
        let renderpass_report_path = await queryRenderpassReport(homePath, document.getElementById('renderpass_report_build_id').value);
        let sequence = document.getElementById('sequence').checked;
        services.trace_slice = {
            target_frames: target_frames_ts,
            pass_id: pass_id,
            pass_count: pass_count,
            renderpass_report_path : renderpass_report_path,
            sequence: sequence,
        };
    }
    if (document.getElementById('memory_profiler').checked) {
        services.memory_profiler = {
            
        }; 
    }

    const customPlugins = await readCustomPlugins();
    customPlugins.forEach(pluginName => {
        if (document.getElementById(pluginName).checked) {
            services[pluginName] = {
                config_jq_expr : document.getElementById(`config_jq_expr_${pluginName}`).value
            }
        }
    });
    
    parameters.services = services;

    const command = await generateCommandLine(homePath, jobId, parameters);

    const newJob = {
        date: currentDate,
        id: jobId,
        result: "Running",
        report: "",
        status: "running",
        parameters: parameters,
        command: command
    };

    return newJob;
}

document.getElementById('start_button').addEventListener('click', async () => {
    const customPlugins = await readCustomPlugins();
    if (false == document.getElementById('renderpass_analysis').checked && 
        false == document.getElementById('trace_slice').checked &&
        false == document.getElementById('memory_profiler').checked) {
        let hasChecked = false;
        customPlugins.forEach(pluginName => {
            if(document.getElementById(pluginName).checked){
                hasChecked = true
            }
        })
        if (false == hasChecked){
            showMessage('Please select at least one service to start.');
            return;
        }
    }

    if (document.getElementById('app_select').value === 'trace_replay' && document.getElementById('content_url').value === '') {
        showMessage('Please enter a content URL.');
        return;
    }

    if (document.getElementById('app_select').value === 'vulkan_app' && document.getElementById('vulkan_app').value === '') {
        showMessage('Please enter a vulkan app full path.');
        return;
    }
    
    if (document.getElementById('trace_slice').checked) {
        if (document.getElementById('target_frames_ts').value == '') {
            showMessage('Please enter a target frame for trace slice.');
            return;
        }
        if (false == document.getElementById('sequence').checked) {
            if (document.getElementById('pass_count').value == 0) {
                showMessage('Please enter a pass count.');
                return;
            }
        }
        if (document.getElementById('renderpass_report_build_id').value != 0) {
            const homePath = await window.electron.getHomePath();
            renderpass_report_path = await queryRenderpassReport(homePath, document.getElementById('renderpass_report_build_id').value,
                                                                    document.getElementById('content_url').value, 
                                                                    document.getElementById('target_frames_ts').value);
            if (renderpass_report_path == '') {
                showMessage('Can not found renderpass report.');
                return;
            }
        }
    }

    if (document.getElementById('renderpass_analysis').checked) {
        if (document.getElementById('target_frames_rp').value == '') {
            showMessage('Please enter a target frame for renderpass analysis.');
            return;
        }
    }

    startButton.disabled = true;

    try {
        const newJob = await createNewJob();
        if (terminal) {
            terminal.clear();
        }
        const response = await window.electron.ipcRenderer.invoke('save-new-job', newJob);
        if (response.success) {
            document.dispatchEvent(new CustomEvent('job-added', {}));
            window.electron.ipcRenderer.invoke('start-new-job', newJob);
        } else {
            startButton.disabled = false;
            console.error('Error writing job table.');
        }
    } catch (error) {
        startButton.disabled = false;
        console.error('Error invoking save-new-job');
    }
});

async function loadReadonlyJobDetails(job) {
    document.getElementById('content_url').value = job.parameters.content_url || '';
    document.getElementById('target_frames_rp').value = '';
    document.getElementById('target_frames_ts').value = '';
    if (job.parameters.services && job.parameters.services.renderpass_analysis) {
        document.getElementById('target_frames_rp').value = job.parameters.services.renderpass_analysis.target_frames || '';
    }
    if (job.parameters.services && job.parameters.services.trace_slice) {
        document.getElementById('target_frames_ts').value = job.parameters.services.trace_slice.target_frames || '';
    }
    document.getElementById('platform').value = job.parameters.platform || '';
    document.getElementById('static_analysis').value = job.parameters.static_analysis || '';
    document.getElementById('skip_archive').value = job.parameters.skip_archive || '';
    document.getElementById('vulkan_app').value = job.parameters.vulkan_app || '';
    document.getElementById('app_args').value = job.parameters.app_args || '';
    document.getElementById('app_env').value = job.parameters.app_env || '';

    if (document.getElementById('vulkan_app').value !== '') {
        document.getElementById('vulkan_app_controls').classList.remove('hidden');
        document.getElementById('trace_replay_controls').classList.add('hidden');
    } else {
        document.getElementById('vulkan_app_controls').classList.add('hidden');
        document.getElementById('trace_replay_controls').classList.remove('hidden');
    }

    document.getElementById('renderpass_analysis_child_options').classList.add('hidden');
    document.getElementById('trace_slice_child_options').classList.add('hidden');
    document.getElementById('memory_profiler_child_options').classList.add('hidden');
    const customPlugins = await readCustomPlugins();
    customPlugins.forEach(pluginName => {
        document.getElementById(pluginName).checked = false;
        document.getElementById(`${pluginName}_child_options`).classList.add('hidden');
    });
    document.getElementById('renderpass_analysis').checked = false;
    document.getElementById('trace_slice').checked = false;
    document.getElementById('memory_profiler').checked = false;

    for (const service in job.parameters.services) {
        if (service === 'renderpass_analysis') {
            document.getElementById('renderpass_analysis_child_options').classList.remove('hidden');
            document.getElementById('renderpass_analysis').checked = true;
            const renderpassAnalysis = job.parameters.services[service];
            if (renderpassAnalysis.as_resource_footprint !== undefined) {
                document.getElementById('as_resource_footprint').checked = renderpassAnalysis.as_resource_footprint;
            }
        } else if (service === 'trace_slice') {
            document.getElementById('trace_slice').checked = true;
            document.getElementById('trace_slice_child_options').classList.remove('hidden');
            const traceSlice = job.parameters.services[service];
            if (traceSlice.pass_id !== undefined) {
                document.getElementById('pass_id').value = traceSlice.pass_id;
            }
            if (traceSlice.pass_count !== undefined) {
                document.getElementById('pass_count').value = traceSlice.pass_count;
            }
            if (traceSlice.sequence !== undefined) {
                document.getElementById('sequence').checked = traceSlice.sequence;
            }
        } else if (service === 'memory_profiler') {
            document.getElementById('memory_profiler').checked = true;
            document.getElementById('memory_profiler_child_options').classList.remove('hidden');
        } else {
            customPlugins.forEach(pluginName => {
                if (service == pluginName){
                    document.getElementById(pluginName).checked = true;
                    document.getElementById(`${pluginName}_child_options`).classList.remove('hidden');
                    const customPlugin = job.parameters.services[pluginName];
                    if (customPlugin.config_jq_expr !== undefined) {
                        document.getElementById(`config_jq_expr_${pluginName}`).value = customPlugin.config_jq_expr;
                    }
                }
            });
        }
    }

    enableReadOnly('view_build', true);
    document.getElementById('start_button').style.display = 'none';
}

function enableReadOnly(containerId, enable) {
    const container = document.getElementById(containerId);
    const inputs = container.querySelectorAll('input, select, textarea');

    inputs.forEach(input => {
        if (input.tagName === 'INPUT') {
            if (input.type === 'checkbox' || input.type === 'radio') {
                input.disabled = enable;
            } else {
                input.readOnly = enable;
            }
        } else if (input.tagName === 'TEXTAREA') {
            input.readOnly = enable;
        } else if (input.tagName === 'SELECT') {
            input.disabled = enable;
        }
    });
}

async function reset() {
    document.getElementById('content_url').value = '';
    document.getElementById('target_frames_rp').value = '';
    document.getElementById('target_frames_ts').value = '';
    document.getElementById('vulkan_app').value = '';
    document.getElementById('app_args').value = '';
    document.getElementById('app_env').value = '';
    document.getElementById('platform').value = 'android';
    document.getElementById('platform').disabled = true;
    document.getElementById('static_analysis').checked = false;
    document.getElementById('skip_archive').checked = false;
    document.getElementById('renderpass_analysis').checked = false;
    document.getElementById('trace_slice').checked = false;
    document.getElementById('memory_profiler').checked = false;
    document.getElementById('as_resource_footprint').checked = false;
    document.getElementById('pass_id').value = 0;
    document.getElementById('pass_count').value = 0;
    document.getElementById('pass_id_div').classList.remove('hidden');
    document.getElementById('pass_count_div').classList.remove('hidden');
    document.getElementById('sequence').checked = false;
    document.getElementById('trace_slice_optional_args').checked = false;
    document.getElementById('renderpass_report_build_id').value = 0;

    document.getElementById('renderpass_analysis_child_options').classList.add('hidden');
    document.getElementById('trace_slice_child_options').classList.add('hidden');
    document.getElementById('memory_profiler_child_options').classList.add('hidden');
    const customPlugins = await readCustomPlugins();
    customPlugins.forEach(pluginName => {
        document.getElementById(pluginName).checked = false;
        document.getElementById(`config_jq_expr_${pluginName}`).value = '';
        document.getElementById(`${pluginName}_child_options`).classList.add('hidden');
    });

    enableReadOnly('view_build', false);
    document.getElementById('start_button').style.display = 'block';
}

appSelect.value = 'trace_replay';
traceReplayControls.classList.remove('hidden');

document.addEventListener('DOMContentLoaded', async () => {
    traceReplayControls.classList.remove('hidden');
    appControls.classList.add('hidden');

    document.addEventListener('view-loaded', async (event) => {
        if (event.detail.view === 'view_build') {
            if (event.detail.data) {
                await loadReadonlyJobDetails(event.detail.data);
            } else {
                await reset();
            }
        }
    });

    document.getElementById('renderpass_analysis').addEventListener('change', function() {
        const childOptions = document.getElementById('renderpass_analysis_child_options');
        if (this.checked) {
            childOptions.classList.remove('hidden');
            document.getElementById('trace_slice').checked = false;
            document.getElementById('trace_slice_child_options').classList.add('hidden');
            document.getElementById('trace_slice_optional_args').checked = false;
            document.getElementById('trace_slice_optional_args_div').classList.add('hidden');
            document.getElementById('renderpass_report_build_id').value = 0;
        } else {
            document.getElementById('target_frames_rp').value = '';
            document.getElementById('as_resource_footprint').checked = false;
            childOptions.classList.add('hidden');
        }
    });

    document.getElementById('static_analysis').addEventListener('change', function() {
        if (this.checked) {
            platformSelect.value = 'x64';
            document.getElementById('trace_slice').checked = false;
            document.getElementById('trace_slice').disabled = true;
            document.getElementById('trace_slice_child_options').classList.add('hidden');
            document.getElementById('trace_slice_optional_args').checked = false;
            document.getElementById('trace_slice_optional_args_div').classList.add('hidden');
            document.getElementById('renderpass_report_build_id').value = 0;
            customPlugins.forEach(async pluginName => {
                const isStatic = await supportStaticRun(pluginName);
                if (!isStatic) {
                    document.getElementById(pluginName).checked = false;
                    document.getElementById(pluginName).disabled = true;
                    document.getElementById(`${pluginName}_child_options`).classList.add('hidden');
                }
            });
        } else {
            platformSelect.value = 'android';
            document.getElementById('trace_slice').disabled = false;
            customPlugins.forEach(async pluginName => {
                const isStatic = await supportStaticRun(pluginName);
                if (!isStatic) {
                    document.getElementById(pluginName).disabled = false;
                }
            });   
        }
    });

    document.getElementById('trace_slice').addEventListener('change', function () {
        const childOptions = document.getElementById('trace_slice_child_options');
        platformSelect.value = 'android';
        if (this.checked) {
            childOptions.classList.remove('hidden');
            document.getElementById('memory_profiler').checked = false;
            document.getElementById('memory_profiler_child_options').classList.add('hidden');
            document.getElementById('renderpass_analysis').checked = false;
            customPlugins.forEach(pluginName => {
                document.getElementById(pluginName).checked = false;
                document.getElementById(`${pluginName}_child_options`).classList.add('hidden');
            });
        } else {
            document.getElementById('target_frames_ts').value = '';
            document.getElementById('pass_id').value = 0;
            document.getElementById('pass_count').value = 0;
            document.getElementById('sequence').checked = false;
            document.getElementById('trace_slice_optional_args').checked = false;
            document.getElementById('trace_slice_optional_args_div').classList.add('hidden');
            document.getElementById('renderpass_report_build_id').value = 0;
            childOptions.classList.add('hidden');
        }
    });

    document.getElementById('sequence').addEventListener('change', function () {
        if (this.checked) {
            document.getElementById('pass_id').value = -1;
            document.getElementById('pass_count').value = -1;
            document.getElementById('pass_id_div').classList.add('hidden');
            document.getElementById('pass_count_div').classList.add('hidden');
        } else {
            document.getElementById('pass_id_div').classList.remove('hidden');
            document.getElementById('pass_count_div').classList.remove('hidden');
        }
    });

    document.getElementById('trace_slice_optional_args').addEventListener('change', function() {
        if (this.checked) {
            document.getElementById('trace_slice_optional_args_div').classList.remove('hidden');
        } else {
            document.getElementById('trace_slice_optional_args_div').classList.add('hidden');
            document.getElementById('renderpass_report_build_id').value = 0;
        }
    });

    document.getElementById('memory_profiler').addEventListener('change', function () {
        const childOptions = document.getElementById('memory_profiler_child_options');
        if (this.checked) {
            childOptions.classList.remove('hidden');
            document.getElementById('trace_slice').checked = false;
            document.getElementById('trace_slice_child_options').classList.add('hidden');
            document.getElementById('trace_slice_optional_args').checked = false;
            document.getElementById('trace_slice_optional_args_div').classList.add('hidden');
            document.getElementById('renderpass_report_build_id').value = 0;
        } else {
            childOptions.classList.add('hidden');
        }
    });

    const customPlugins = await readCustomPlugins();
    customPlugins.forEach(pluginName => {
        const wrapper = document.createElement('div');
        wrapper.id = `${pluginName}_option`
        wrapper.innerHTML = `
            <div class="inline-control">
                <input type="checkbox" id="${pluginName}" name="${pluginName}">
                <label class="inline-label" for="${pluginName}">${pluginName.toUpperCase().replace('_', ' ')}</label>
            </div>
            <div id="${pluginName}_child_options" class="hidden">
                <div class="child-control">
                    <label class="inline-label" for="config_jq_expr_${pluginName}">config jq experssion</label>
                    <input type="text" id="config_jq_expr_${pluginName}" name="config_jq_expr_${pluginName}">
                </div>
            </div>
        `;
        document.getElementById('lepus_options').querySelector('br').insertAdjacentElement('beforeBegin', wrapper);
    });

    customPlugins.forEach(pluginName => {
        document.getElementById(pluginName).addEventListener('change', function () {
            const childOptions = document.getElementById(`${pluginName}_child_options`);
            if (this.checked) {
                platformSelect.value = 'android';
                childOptions.classList.remove('hidden');
                document.getElementById('trace_slice').checked = false;
                document.getElementById('trace_slice_child_options').classList.add('hidden');
                document.getElementById('trace_slice_optional_args').checked = false;
                document.getElementById('trace_slice_optional_args_div').classList.add('hidden');
                document.getElementById('renderpass_report_build_id').value = 0;
            } 
            else {
                document.getElementById(`config_jq_expr_${pluginName}`).value = '';
                childOptions.classList.add('hidden');
            }
        });
    });
});


