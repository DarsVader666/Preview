#!/bin/bash
set -e

normalize_optional_arg() {
    local value="${1:-}"
    value="${value#"${value%%[![:space:]]*}"}"
    value="${value%"${value##*[![:space:]]}"}"
    while [[ "$value" == *, ]]; do
        value="${value%,}"
        value="${value%"${value##*[![:space:]]}"}"
    done
    echo "$value"
}

while [[ "$#" -gt 0 ]]; do
    case $1 in
        --build) 
            BUILD_TARGETS=()
            shift
            if [ "$1" == "all" ]; then
                BUILD_TARGETS=(android32 x86 arm32 android x64 arm64)
                shift
            else
                while [[ "$#" -gt 0 && $1 != --* ]]; do
                    BUILD_TARGETS+=("$1")
                    shift
                done
            fi
            ;;
        --distcc-hosts)
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                DISTCC_HOSTS="$2"
                shift 2
            else
                echo -e "\e[31mParameter need a value: $1.\e[0m";
                exit 1
            fi
            ;;
        --config) 
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                DEPLOY_CONFIG="$2"
                shift 2
            else
                echo -e "\e[31mParameter need a value: $1.\e[0m";
                exit 1
            fi
            ;;
        --lepus-revision|--lepus-commit-id)
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                LEPUS_REVISION="$2"
                shift 2
            else
                echo -e "\e[31mParameter need a value: $1.\e[0m";
                exit 1
            fi
            ;;
        --gfxreconstruct-url)
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                GFXRECONSTRUCT_URL="$2"
                shift 2
            else
                echo -e "\e[31mParameter need a value: $1.\e[0m";
                exit 1
            fi
            ;;
        --gfxreconstruct-optimizer-url)
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                GFXRECONSTRUCT_OPTIMIZER_URL="$2"
                shift 2
            else
                echo -e "\e[31mParameter need a value: $1.\e[0m";
                exit 1
            fi
            ;;
        --lepus-prebuilt-url)
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                LEPUS_PREBUILT_URL="$2"
                shift 2
            else
                echo -e "\e[31mParameter need a value: $1.\e[0m";
                exit 1
            fi
            ;;
        *) 
            echo -e "\e[31mUnknown parameter passed: $1.\e[0m"; 
            exit 1 
        ;;
    esac
done

: ${DEPLOY_CONFIG:=""}
LEPUS_REVISION=$(normalize_optional_arg "$LEPUS_REVISION")
LEPUS_PREBUILT_URL=$(normalize_optional_arg "$LEPUS_PREBUILT_URL")
GFXRECONSTRUCT_URL=$(normalize_optional_arg "$GFXRECONSTRUCT_URL")
GFXRECONSTRUCT_OPTIMIZER_URL=$(normalize_optional_arg "$GFXRECONSTRUCT_OPTIMIZER_URL")

if [ -n "$LEPUS_REVISION" ] && [ -n "$LEPUS_PREBUILT_URL" ]; then
    echo -e "\e[31mParameters --lepus-revision and --lepus-prebuilt-url are mutually exclusive. Choose either a Lepus source revision or a pre-built Lepus package.\e[0m"
    exit 1
fi

SERVICE_DIR=$(dirname $(realpath "$0"))

if [ -z "$DEPLOY_CONFIG" ]; then
    DEPLOY_CONFIG=$SERVICE_DIR/configs/service_preview_deploy_config.json
fi

if [ ! -f $DEPLOY_CONFIG ]; then
    echo -e "\e[31mdeploy_config.json is not existed in ${DEPLOY_CONFIG}.\e[0m"
    exit -1
fi

OUTPUT_ENTRY_PATH=$(jq -r '.output_entry_path' $DEPLOY_CONFIG)
CONTENT_ENTRY_PATH=$(jq -r '.custom_content_repo' $DEPLOY_CONFIG)

get_latest_version_info() {
    local version_file="$1"
    local version commit_id
    version=$(awk '/^[[:space:]]*Version:[[:space:]]*/ {print $2}' "$version_file" | xargs)
    commit_id=$(awk '/^[[:space:]]*-[[:space:]]*Lepus Repo Commit Id:[[:space:]]*/ {print $NF}' "$version_file" | xargs)
    echo "$version|$commit_id"
}

if [ "${#BUILD_TARGETS[@]}" -gt 0 ] || [ -n "$LEPUS_REVISION" ] || [ -n "$LEPUS_PREBUILT_URL" ] || [ -n "$GFXRECONSTRUCT_URL" ] || [ -n "$GFXRECONSTRUCT_OPTIMIZER_URL" ]; then
    # Clone Lepus repo here and build with Docker
    echo "Ready to establish Lepus code workspace and build Lepus with Docker..."
    args=(--build)
    if [ "${#BUILD_TARGETS[@]}" -gt 0 ]; then
        for t in "${BUILD_TARGETS[@]}"; do
            args+=("$t")
        done
    fi
    if [ -n "$LEPUS_REVISION" ]; then
        args+=(--lepus-revision "$LEPUS_REVISION")
    fi
    if [ -n "$LEPUS_PREBUILT_URL" ]; then
        args+=(--lepus-prebuilt-url "$LEPUS_PREBUILT_URL")
    fi
    if [ -n "$GFXRECONSTRUCT_URL" ]; then
        args+=(--gfxreconstruct-url "$GFXRECONSTRUCT_URL")
    fi
    if [ -n "$GFXRECONSTRUCT_OPTIMIZER_URL" ]; then
        args+=(--gfxreconstruct-optimizer-url "$GFXRECONSTRUCT_OPTIMIZER_URL")
    fi
    if [ -n "$DISTCC_HOSTS" ]; then
        args+=(--distcc-hosts "$DISTCC_HOSTS")
    fi
    $SERVICE_DIR/src/tools/deploy_lepus.sh "${args[@]}"
else
    # Directly download the Lepus archive and extract it
    if [ ! -f "$SERVICE_DIR/version.txt" ]; then
        # If version.txt is not found, download the lepus-weekly build by default.
        # This typically happens when users fetch services from Gerrit instead of from a release package.
        LEPUS_ARCHIVE="https://artifactory.arm.com:443/artifactory/ce-pa.releases/lepus/archives/lepus-weekly.tar.gz"
    else
        # If version.txt is found, this means the user is fetching services directly from a release package.
        # Retrieve the latest version and commit ID from version.txt to download the compatible Lepus archive.
        IFS='|' read -r VERSION LEPUS_COMMIT_ID <<< "$(get_latest_version_info "$SERVICE_DIR/version.txt")"
        echo "checking latest Lepus version: $VERSION, commit id: $LEPUS_COMMIT_ID"
        LEPUS_SHORT_COMMIT_ID="${LEPUS_COMMIT_ID:0:7}"
        LEPUS_ARCHIVE="https://artifactory.arm.com:443/artifactory/ce-pa.releases/lepus/archives/lepus-${VERSION}-release-${LEPUS_SHORT_COMMIT_ID}.tar.gz"
    fi
    
    echo "Downloading Lepus archive from $LEPUS_ARCHIVE..."
    curl -sSL -o $SERVICE_DIR/temp.tar.gz $LEPUS_ARCHIVE
    echo "Extracting Lepus binaries..."
    if [ -d "$SERVICE_DIR/release" ]; then
        rm -rf $SERVICE_DIR/release
    fi
    mkdir -p $SERVICE_DIR/release
    tar -xzf $SERVICE_DIR/temp.tar.gz -C $SERVICE_DIR/release
    rm -f $SERVICE_DIR/temp.tar.gz
fi

# Download and extract Hugo binary
HUGO_URL="https://github.com/gohugoio/hugo/releases/download/v0.148.2/hugo_extended_0.148.2_linux-amd64.tar.gz"
HUGO_BIN_DIR="$SERVICE_DIR/release/bin/x64"
mkdir -p "$HUGO_BIN_DIR"
echo "Downloading Hugo binary from $HUGO_URL... to $SERVICE_DIR"
curl -sSL -o "$SERVICE_DIR/temp_hugo.tar.gz" "$HUGO_URL"
echo "Extracting Hugo binary to $HUGO_BIN_DIR..."
tar -xzf "$SERVICE_DIR/temp_hugo.tar.gz" -C "$HUGO_BIN_DIR"
rm -f "$SERVICE_DIR/temp_hugo.tar.gz"
ANDROID_BIN_DIR="$SERVICE_DIR/release/bin/android"

if [ -d "$ANDROID_BIN_DIR" ]; then
    curl -sSL -o "$ANDROID_BIN_DIR/vulkaninfo" https://artifactory.arm.com:443/artifactory/ce-pa.releases/lepus/archives/vulkaninfo
else
    echo "Android bin directory does not exist, skipping vulkaninfo download."
fi

SERVICE_CONFIG=$SERVICE_DIR/configs/env_config.json
CONFIG_UPDATER_SCRIPT=$SERVICE_DIR/src/tools/config_updater.py
python3 $CONFIG_UPDATER_SCRIPT $DEPLOY_CONFIG $SERVICE_CONFIG

echo "Check content release directory..."
if [ ! -d "${CONTENT_ENTRY_PATH}" ]; then
    mkdir -p "${CONTENT_ENTRY_PATH}"
else
    echo -e "\e[33mContent entry '${CONTENT_ENTRY_PATH}' already exists.\e[0m"
fi
echo "Current content entry path: '${CONTENT_ENTRY_PATH}'."

echo "Check output entry..."
if [ ! -d "${OUTPUT_ENTRY_PATH}" ]; then
    mkdir -p "${OUTPUT_ENTRY_PATH}"
else
    echo -e "\e[33mOutput entry '${OUTPUT_ENTRY_PATH}' already exists.\e[0m"
fi
echo "Current output entry path: '${OUTPUT_ENTRY_PATH}'."

echo "Update content list..."

curl -s "https://eu-gerrit-1.euhpc.arm.com/plugins/gitiles/GPU-PET/ppa/scripts/+/refs/heads/master/packages/content_selection/src/content_selection/selection.json?format=TEXT" | base64 --decode > $SERVICE_DIR/configs/content_list.json

# Automatically enable X11 access for Docker GUI apps
if command -v xhost >/dev/null 2>&1 && [ -n "$DISPLAY" ]; then
    xhost +local:docker
    echo -e "\e[33m[INFO] X11 access for Docker GUI apps enabled.\nIf you want to use GUI windows in Docker, please ensure you are using an X11 session (not Wayland) on your host for best compatibility.\e[0m"
fi

echo -e "\e[32mService deploying finished.\e[0m"
