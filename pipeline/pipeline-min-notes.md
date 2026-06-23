# Pipeline Minimal Notes

这份笔记只覆盖看懂和修改当前 [pipeline.groovy](c:/PRE/lepus-services-preview-release-96d64c4/pipeline/pipeline.groovy) 需要的内容。

## 1. 这份文件在做什么

- `pipeline { ... }`：Jenkins 整个任务定义。
- `parameters { ... }`：定义 Jenkins 页面上让用户填写的参数。
- `stages { ... }`：定义执行步骤。
- `stage('Deploy')`：准备 Lepus 运行环境。
- `stage('Run feature')`：拼 Lepus 命令并执行。
- `post { always { ... } }`：任务结束后统一做归档。

一句话理解：

`pipeline.groovy = 把 Lepus 教程里的手动步骤自动化。`

## 2. 这份文件里最常见的 Groovy 写法

### `def`

定义变量。

```groovy
def execution_mode = ...
```

### `?.`

安全调用。左边是 `null` 时不报错。

```groovy
params.CONTENT_URL?.trim()
```

### `?:`

给默认值。

```groovy
params.CONTENT_URL?.trim() ?: ''
```

意思是：有值就用左边，没有就用右边。

### `"${...}"`

字符串插值。

```groovy
"${env.WORKSPACE}/lepus_runtime_docker.sh"
```

### `[]` 和 `<<`

列表和追加元素。

```groovy
def plugin_args = []
plugin_args << target_frame_arg
```

### `'''...'''` 和 `"""..."""`

多行字符串。

- 常用于 HTML 片段
- 常用于 shell 命令

## 3. Jenkins 里你最需要认的块

### `environment`

定义环境变量。

```groovy
environment {
    JENKIN_FILE_HOME = credentials('...')
    NODE = 'lepus_deploy'
}
```

### `parameters`

定义 Jenkins UI 参数。

例如：

- `CONTENT_URL`
- `SERVICE`
- `EXECUTION_MODE`
- `PLATFORM`
- `TARGET_FRAME`

### `script`

进入真正的 Groovy 逻辑区。

```groovy
script {
    def execution_mode = ...
}
```

### `sh`

执行 shell 命令。

```groovy
sh """
    set -e
    ./deploy_service.sh
"""
```

## 4. 当前 pipeline 的执行流程

### `Clean up`

清空 Jenkins workspace。

### `Deploy`

做部署准备：

- 下载服务包
- 解压
- 写入 `configs/deploy_config.json`
- 跑 `./deploy_service.sh`
- 再改 `configs/env_config.json`

### `Run feature`

把 Jenkins 参数翻译成 Lepus 命令，最终执行：

```groovy
python src/service/lepus_service_entry.py ...
```

### `post`

归档 `archives/*`。

## 5. Jenkins 参数和 Lepus 参数怎么对应

- `SERVICE` -> `--plugin-args` 里的插件名
- `CONTENT_URL` -> `--content-url`
- `EXECUTION_MODE=static` -> `--static`
- `EXECUTION_MODE=merged` -> `--merged`
- `PLATFORM` -> `--platform`
- `ANDROID_DEVICE_IP` -> `--devices`
- `TARGET_FRAME` -> `CoreAnalyzer --target-frames`
- `SLICE_CONFIG_JSON` -> `TraceSlice --config-json`
- `JQ_EXPRESSION` -> `CATProfiler --config-jq-expr`

一句话理解：

`Jenkins 表单参数 -> pipeline Groovy -> Lepus CLI 参数`

## 6. 你改这个文件时最该盯的地方

### 版本写死项

当前文件里有旧版写死值，例如：

- `lepus_service_0.3.1`
- `service_0.3.1_deploy_config.json`
- `lepus-services-0.3.1-release-907a631.tar.gz`
- `v0_3_1/report/`

如果要适配 preview，这些通常是第一批要检查的地方。

### Deploy 和 Run feature 是最关键的两段

- `Deploy` 决定环境怎么准备
- `Run feature` 决定最终传给 Lepus 的命令是不是对的

## 7. 只记住这几个结论就够了

- 这份文件主要是 Jenkins DSL，不是纯 Groovy 项目。
- 真正的 Lepus 入口是 `src/service/lepus_service_entry.py`。
- 不同分析器主要靠 `--plugin-args` 区分。
- `--static`、`--merged`、`--platform` 是服务级运行方式，不是插件名。
- 改 `deploy_config.json` 后，要重新跑 `./deploy_service.sh` 才生效。
- 跑 `lepus_runtime_docker.sh` 时，`--volumes` 要能覆盖输出目录。