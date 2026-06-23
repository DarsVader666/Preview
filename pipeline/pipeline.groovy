pipeline {
    // Set options
    options {
        skipDefaultCheckout() // Skip checking out code from source control by default in the agent directive
        lock(resource: 'lepus_service_0.3.1') // Prevent concurrent builds from clobbering shared workspace
    }
    // Set global agent none, set agent per stage
    agent none
    // Get ppa_test password from jenkins server
    environment {
        JENKIN_FILE_HOME = credentials('6e4a5868-1ab6-427c-8be4-8302c977e3ca')
        NODE = 'lepus_deploy'
    }
    parameters {
        string(
            name: 'CONTENT_URL',
            defaultValue: '',
            description: '''Specify the content URL. For standard content, use the URL provided in the Content Selection list (e.g., GFXBench50_pc2/1920x1080/aztec_normal_100ms).<br/>
        If you want to use a custom trace (not listed in Content Selection), click <a href="http://a015834.arm.com:9877/" target="_blank" rel="noopener noreferrer">here</a> to upload your trace first. After uploading, you'll receive a URL—enter that URL here as your custom content.<br/>
        <b>Note</b>: This server does not support RayTracingPipeline content; only RQ content is supported. Please do not attempt to run RayTracingPipeline content.'''
        )
        choice(name: 'SERVICE', choices: ['CoreAnalyzer', 'MemoryProfiler', 'TraceSlice', 'CATProfiler'], description: 'Select the service')
        activeChoiceHtml(name: 'EXECUTION_MODE',
        description: 'Select execution mode.<br/>' +
                     '<b>merged</b>: Builds on static analysis results and enriches them with data from layer replay (e.g., image snapshots). <b>Recommended for most use cases.</b><br/>' +
                     '<b>static</b>: The static analyzer parses and analyzes the trace directly — no device replay or runtime analysis required.<br/>' +
                     '<b>layer</b>: Inserts Vulkan layers and replays the trace on a connected device.',
        omitValueField: false, choiceType: 'ET_FORMATTED_HTML', referencedParameters: 'SERVICE',
        script: groovyScript(script: [
                sandbox: false,
                script:
                '''
                    if (SERVICE == "CoreAnalyzer") {
                        return """<select name='value' id='exec_mode' class='jenkins-input'>
                                    <option value='merged'>merged</option>
                                    <option value='static'>static</option>
                                    <option value='layer'>layer</option>
                                  </select>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("exec_mode").closest(".jenkins-form-item").style.display=""'>
                               """
                    } else if (SERVICE == "MemoryProfiler") {
                        return """<select name='value' id='exec_mode' class='jenkins-input'>
                                    <option value='static'>static</option>
                                    <option value='layer'>layer</option>
                                  </select>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("exec_mode").closest(".jenkins-form-item").style.display=""'>
                               """
                    } else {
                        return """<input name='value' type='hidden' id='exec_mode' value=''>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("exec_mode").closest(".jenkins-form-item").style.display="none"'>
                               """
                    }
                '''
            ])
        )
        activeChoiceHtml(name: 'PLATFORM',
        description: 'The Jenkins service currently provides Android as the runtime device for trace replay. For replay on FPGA, refer to the <a href="https://confluence.arm.com/display/PICT/Lepus+User+Guide#fpga-run" target="_blank" rel="noopener noreferrer">User Guide</a> and run the service manually.',
        omitValueField: false, choiceType: 'ET_FORMATTED_HTML', referencedParameters: 'SERVICE,EXECUTION_MODE',
        script: groovyScript(script: [
                sandbox: false,
                script:
                '''
                    def svc      = SERVICE?.replaceAll(/,$/, '')?.trim() ?: ""
                    def execMode = EXECUTION_MODE?.replaceAll(/,$/, '')?.trim() ?: ""
                    // Default to "merged" for CoreAnalyzer when EXECUTION_MODE hasn't been populated yet (page-load race)
                    if (svc == "CoreAnalyzer" && execMode.isEmpty()) execMode = "merged"
                    boolean show = false
                    if (svc == "TraceSlice" || svc == "CATProfiler") {
                        show = true
                    } else if (svc == "CoreAnalyzer") {
                        show = (execMode == "merged" || execMode == "layer")
                    } else if (svc == "MemoryProfiler") {
                        show = (execMode == "layer")
                    }
                    if (show) {
                        return """<select name='value' id='platform_el' class='jenkins-input'>
                                    <option value='android'>android</option>
                                  </select>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("platform_el").closest(".jenkins-form-item").style.display=""'>
                               """
                    } else {
                        return """<input name='value' type='hidden' id='platform_el' value=''>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("platform_el").closest(".jenkins-form-item").style.display="none"'>
                               """
                    }
                '''
            ])
        )
        activeChoiceHtml(name: 'USE_CUSTOM_ANDROID_DEVICE',
        description: '',
        omitValueField: false, choiceType: 'ET_FORMATTED_HTML', referencedParameters: 'SERVICE,EXECUTION_MODE',
        script: groovyScript(script: [
                sandbox: false,
                script:
                '''
                    def svc      = SERVICE?.replaceAll(/,$/, '')?.trim() ?: ""
                    def execMode = EXECUTION_MODE?.replaceAll(/,$/, '')?.trim() ?: ""
                    // Default to "merged" for CoreAnalyzer when EXECUTION_MODE hasn't been populated yet (page-load race)
                    if (svc == "CoreAnalyzer" && execMode.isEmpty()) execMode = "merged"
                    boolean show = false
                    if (svc == "TraceSlice" || svc == "CATProfiler") {
                        show = true
                    } else if (svc == "CoreAnalyzer") {
                        show = (execMode == "merged" || execMode == "layer")
                    } else if (svc == "MemoryProfiler") {
                        show = (execMode == "layer")
                    }
                    if (show) {
                        return """<label style="display:inline-flex;align-items:center;gap:8px;cursor:pointer;">
                                    <input name="value" id="use_custom_device" type="checkbox" value="true">
                                    <span>Specify a custom Android device IP address (optional)</span>
                                  </label>
                                  <img src="force/failed/load/image" style="display:none;" onerror="var i=document.getElementById('use_custom_device'),item=i.closest('.jenkins-form-item');item.style.display='';item.style.setProperty('--jenkins-form-label-width','0');var l=item.querySelector('.jenkins-form-label');if(l)l.style.display='none';var d=item.querySelector('.jenkins-form-description');if(d)d.style.display='none';">
                               """
                    } else {
                        return """<input name="value" id="use_custom_device" type="checkbox" value="true" style="display:none;">
                                  <img src="force/failed/load/image" style="display:none;" onerror="document.getElementById('use_custom_device').closest('.jenkins-form-item').style.display='none';">
                               """
                    }
                '''
            ])
        )
        activeChoiceHtml(name: 'ANDROID_DEVICE_IP',
        description: 'Specify Android device IP address to connect to a specific device (e.g., 10.168.20.45:5555).<br/>' +
                     '<b>Notes</b>:<br/>' +
                     '1. Ensure the device is accessible via <code>adb connect &lt;ip&gt;:&lt;port&gt;</code><br/>' +
                     '2. Run <code>adb tcpip &lt;port&gt;</code> on the device to enable network connection.<br/>' +
                     '3. You may need to confirm a permission prompt on first connection.',
        omitValueField: false, choiceType: 'ET_FORMATTED_HTML', referencedParameters: 'SERVICE,EXECUTION_MODE,USE_CUSTOM_ANDROID_DEVICE',
        script: groovyScript(script: [
                sandbox: false,
                script:
                '''
                    def svc        = SERVICE?.replaceAll(/,$/, '')?.trim() ?: ""
                    def execMode   = EXECUTION_MODE?.replaceAll(/,$/, '')?.trim() ?: ""
                    // Default to "merged" for CoreAnalyzer when EXECUTION_MODE hasn't been populated yet (page-load race)
                    if (svc == "CoreAnalyzer" && execMode.isEmpty()) execMode = "merged"
                    def useCustom  = USE_CUSTOM_ANDROID_DEVICE?.replaceAll(/,$/, '')?.trim() ?: ""
                    boolean showPlatform = false
                    if (svc == "TraceSlice" || svc == "CATProfiler") {
                        showPlatform = true
                    } else if (svc == "CoreAnalyzer") {
                        showPlatform = (execMode == "merged" || execMode == "layer")
                    } else if (svc == "MemoryProfiler") {
                        showPlatform = (execMode == "layer")
                    }
                    boolean show = showPlatform && (useCustom == "true")
                    if (show) {
                        return """<input name='value' type='text' id='android_ip' class='jenkins-input' value=''>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("android_ip").closest(".jenkins-form-item").style.display=""'>
                               """
                    } else {
                        return """<input name='value' type='hidden' id='android_ip' value=''>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("android_ip").closest(".jenkins-form-item").style.display="none"'>
                               """
                    }
                '''
            ])
        )
        activeChoiceHtml(name: "TARGET_FRAME", description: 'Specify target frame', omitValueField: false, choiceType: 'ET_FORMATTED_HTML', referencedParameters: 'SERVICE',
        script: groovyScript(script: [
                sandbox: false,
                script:
                '''
                    if (SERVICE == "CoreAnalyzer") {
                        return """<input name='value' type='text' id='target_frame' class='jenkins-input' value='-1'>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("target_frame").closest(".jenkins-form-item").style.display=""'>
                        """
                    } else {
                        return """<input name='value' type='text' id='target_frame' class='jenkins-input' value='-1'>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("target_frame").closest(".jenkins-form-item").style.display="none"'>
                        """
                    }
                '''
            ])
        )
        activeChoiceHtml(name: "SLICE_CONFIG_JSON",
        description: 'Paste the slice configuration JSON from the CoreAnalyzer report link.<br/>' +
                     'Example:<br/><code>{"trace_type":"gfxr","target_frames":[1],"slice_cmd_buf_begin_id":125,"slice_pass_start_id":7,"slice_pass_count":1}</code>',
        omitValueField: false, choiceType: 'ET_FORMATTED_HTML', referencedParameters: 'SERVICE',
        script: groovyScript(script: [
                sandbox: false,
                script:
                '''
                    if (SERVICE == "TraceSlice") {
                        return """<textarea name='value' id='slice_config_json' class='jenkins-input' rows='4' cols='80' placeholder='Paste slice config JSON here...'></textarea>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("slice_config_json").closest(".jenkins-form-item").style.display=""'>
                        """
                    } else {
                        return """<textarea name='value' id='slice_config_json' class='jenkins-input' rows='4' cols='80'></textarea>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("slice_config_json").closest(".jenkins-form-item").style.display="none"'>
                        """
                    }
                '''
            ])
        )
        activeChoiceHtml(name: "JQ_EXPRESSION", description: 'Specify a jq expression to extract values from the configuration schema. Refer to this<a href="https://confluence.arm.com/display/PICT/Plugin+CATProfiler#PluginCATProfiler-Config" target="_blank" rel="noopener noreferrer">here</a> for available fields and structure.<br/>Example: $.target_frames[106] $.output_entry_path \${remote_workspace} $.output_filename cat_profiler.json', omitValueField: false, choiceType: 'ET_FORMATTED_HTML', referencedParameters: 'SERVICE',
        script: groovyScript(script: [
                sandbox: false,
                script:
                '''
                    if (SERVICE == "CATProfiler") {
                        return """<input name='value' type='text' id='jq_expression' class='jenkins-input' value=''>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("jq_expression").closest(".jenkins-form-item").style.display=""'>
                        """
                    } else {
                        return """<input name='value' type='text' id='jq_expression' class='jenkins-input' value=''>
                                  <img src="force/failed/load/image" style="display: none;" onerror='document.getElementById("jq_expression").closest(".jenkins-form-item").style.display="none"'>
                        """
                    }
                '''
            ])
        )
    }
    // Stages
    stages {
        stage('Clean up') {
            agent { label "${env.NODE}" }
            steps {
                // Add timestamps to console output
                timestamps {
                    // Clean up workspace
                    sh """
                        rm -rf ${env.WORKSPACE}/* ${env.WORKSPACE}/.[!.]* ${env.WORKSPACE}/..?* || true
                    """
                }
            }
        }
        stage('Deploy') {
            agent { label "${env.NODE}" }
            steps {
                // Add timestamps to console output
                timestamps {
                    script {
                        // Set build name
                        def configFile = "$JENKIN_FILE_HOME/configs/service_0.3.1_deploy_config.json"
                        def hostname = "a015834"
                        def username = 'unknown'
                        for (c in currentBuild.rawBuild.getCauses()) {
                            if (c.userName) {
                                username = c.userName
                                break
                            }
                        }
                        def content_url = params.CONTENT_URL?.trim() ?: ''
                        def content_name = content_url.tokenize('/').last()
                        def target_frame = params.TARGET_FRAME.replaceAll(/,$/, '')
                        def service_name = params.SERVICE.replaceAll(/([A-Z])/, '_$1').toLowerCase().replaceAll(/^_/, '')
                        buildName "#${BUILD_NUMBER}|${username}|${content_name}|f${target_frame}|${service_name}"

                        def url = "https://artifactory.arm.com/artifactory/ce-pa.releases/lepus/archives/lepus-services-0.3.1-release-907a631.tar.gz"

                        def filename = url.tokenize('/')[-1]
                        sh """
                            set -e
                            echo "Downloading ${url} ..."
                            curl -O ${url}
                            echo "Extracting ${filename} ..."
                            tar -xzf ${filename}
                            cp ${configFile} ${env.WORKSPACE}/configs/deploy_config.json
                            jq --arg uploads "${env.JENKIN_FILE_HOME}/uploader/data/uploads" '.custom_content_repo = \$uploads' configs/deploy_config.json > temp.json && mv temp.json configs/deploy_config.json
                            ./deploy_service.sh
                            jq '.archive_file_entry = "archives/"' configs/env_config.json > temp.json && mv temp.json configs/env_config.json
                            jq '.report_deployment_mode = "remote" | .report_baseurl = "http://a015834.arm.com:9876/lepus/v0_3_1/report/"' configs/env_config.json > temp.json && mv temp.json configs/env_config.json
                            jq --arg custom_list "${env.JENKIN_FILE_HOME}/uploader/data/custom_content_list.json" '.custom_content_list_file_path = \$custom_list' configs/env_config.json > temp.json && mv temp.json configs/env_config.json
                        """
                    }
                }
            }
        }
        stage('Run feature') {
            agent { label "${env.NODE}" }
            steps {
                timestamps {
                    script {
                        // Determine execution mode and effective platform
                        def execution_mode = params.EXECUTION_MODE?.replaceAll(/,$/, '')?.trim() ?: ""
                        def platform_raw   = params.PLATFORM?.replaceAll(/,$/, '')?.trim() ?: ""
                        // For static analysis, use x64 (hardcoded, PLATFORM is hidden); otherwise use the UI-selected platform
                        def effective_platform = (execution_mode == "static") ? "x64" : (platform_raw ?: "android")

                        // Currently, we only support one service for every job
                        def target_frame_param = params.TARGET_FRAME.replaceAll(/,$/, '')
                        def target_frame_arg = target_frame_param == "-1" ? "" : "--target-frames ${target_frame_param}"
                        def static_arg  = (execution_mode == "static") ? "--static" : ""
                        def merged_arg  = (execution_mode == "merged") ? "--merged" : ""
                        def jq_expr_param = params.JQ_EXPRESSION.replaceAll(/,$/, '').replace('\\\\', '\\')
                        // Escape ${...} so bash inside --command "..." doesn't expand Lepus template vars like ${remote_workspace}
                        def jq_expr_shell_safe = jq_expr_param.replace('${', '\\${')
                        def jq_expr_arg = jq_expr_shell_safe ? "--config-jq-expr ${jq_expr_shell_safe}" : ""
                        def slice_config_json_raw = params.SLICE_CONFIG_JSON?.replaceAll(/,$/, '')?.trim() ?: ""
                        // Jenkins UI escapes double-quotes as \" in textarea params; unescape before parsing.
                        slice_config_json_raw = slice_config_json_raw.replace('\\"', '"')
                        def slice_config_json_compact = ""
                        if (params.SERVICE == "TraceSlice") {
                            if (!slice_config_json_raw) {
                                error("[ERROR] SLICE_CONFIG_JSON is required when SERVICE is TraceSlice. Please paste compact JSON from the CoreAnalyzer report.")
                            }
                            try {
                                def parsed = new groovy.json.JsonSlurperClassic().parseText(slice_config_json_raw)
                                slice_config_json_compact = groovy.json.JsonOutput.toJson(parsed)
                            } catch (Exception e) {
                                error("[ERROR] Invalid SLICE_CONFIG_JSON. Please paste valid JSON from the CoreAnalyzer report.")
                            }
                        }
                        def plugin_args = []
                        if (params.SERVICE == "CoreAnalyzer") {
                            plugin_args << target_frame_arg
                            plugin_args << "--resource-footprint"
                        }
                        if (params.SERVICE == "TraceSlice") {
                            // Escape double quotes so the JSON survives shell embedding inside --command "..."
                            plugin_args << "--config-json ${slice_config_json_compact.replace('"', '\\"')}"
                        }
                        if (params.SERVICE == "CATProfiler"){
                            plugin_args << jq_expr_arg
                        }
                        // Device allocation: only for android platform
                        def devices_arg = ""
                        if (effective_platform == "android") {
                            def android_device_ip = params.ANDROID_DEVICE_IP?.replaceAll(/,$/, '')?.trim() ?: ""
                            if (android_device_ip) {
                                devices_arg = "--devices ${android_device_ip}"
                                echo "[INFO] Using user-specified Android device IP: ${android_device_ip}"
                            }
                        } else {
                            echo "[INFO] Platform is ${effective_platform}, skipping device allocation"
                        }

                        // CoreAnalyzer won't archive
                        def skip_archive_arg = (params.SERVICE == "CoreAnalyzer") ? "--skip-archive" : ""

                        sh """
                                set -e
                                ${env.WORKSPACE}/lepus_runtime_docker.sh --image-name lepus_runtime_service run --volumes '${env.JENKIN_FILE_HOME}'  --command "python src/service/lepus_service_entry.py \
                                --build-number ${BUILD_NUMBER} \
                                --content-url ${params.CONTENT_URL} \
                                --platform ${effective_platform} \
                                --plugin-args '${params.SERVICE} ${plugin_args.join(' ')}' \
                                ${merged_arg} \
                                ${static_arg} \
                                ${devices_arg} \
                                ${skip_archive_arg}"
                            """
                    }
                }
            }
        }
    }
    post {
        always {
            node ("${env.NODE}") {
                script {
                    if (params.SERVICE != "CoreAnalyzer") {
                        archiveArtifacts artifacts: 'archives/*', fingerprint: true, allowEmptyArchive: true
                    } else {
                        echo "[INFO] Archive step skipped for SERVICE==${params.SERVICE}"
                    }
                }
            }
        }
    }
}
