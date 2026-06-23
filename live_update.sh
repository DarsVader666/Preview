#!/bin/bash
set -e

UPDATE_SCRIPT="$(basename "$0")"

show_help() {
    echo "Usage: $0 [OPTIONS]"
    echo "Options:"
    echo "  --help                  Show this help message and exit"
    echo "  --lock-major-version    Whether to lock the major version."
    echo ""
    echo "Example:"
    echo "  $0 --lock-major-version"
}

LOCK_MAJOR_VERSION=false
while [[ "$#" -gt 0 ]]; do
    case $1 in
        --help)
            show_help
            exit 0
            ;;
        --lock-major-version) 
            LOCK_MAJOR_VERSION=true
            shift 1
            ;;
        *) 
            echo -e "\e[31mUnknown parameter passed: $1.\e[0m"; 
            exit 1 
        ;;
    esac
done

version_compare() {
    local IFS=.
    local i version_1=($1) version_2=($2)

    # Complete the short version number
    for ((i=${#version_1[@]}; i<${#version_2[@]}; i++)); do
        version_1[i]=0
    done
    for ((i=${#version_2[@]}; i<${#version_1[@]}; i++)); do
        version_2[i]=0
    done

    for ((i=0; i<${#version_1[@]}; i++)); do
        if ((10#${version_1[i]} > 10#${version_2[i]})); then
            return 1
        elif ((10#${version_1[i]} < 10#${version_2[i]})); then
            return 2
        fi
    done
    return 0
}

# Check version
SERVICE_DIR=$(dirname $(realpath "$0"))
VERSION_FILE=$SERVICE_DIR/version.txt

if [[ ! -f $VERSION_FILE ]]; then
    echo "$VERSION_FILE do not exist in $SERVICE_DIR. Won't check for live updates."
    exit 0
fi

CURRENT_VERSION=$(awk '/^[[:space:]]*Version:[[:space:]]*/ {print $2}' "$VERSION_FILE" | xargs)

ARCHIVE_URL="https://artifactory.arm.com:443/artifactory/ce-pa.releases/lepus/archives/"

SERVICES=()
while IFS= read -r line; do
    SERVICES+=("$line")
done < <(curl -s "$ARCHIVE_URL" | grep -oP 'lepus-services-\d+\.\d+(?:\.\d+)?-release-[^"]+\.tar\.gz' | sort -u)

LATEST_VERSION=$(printf "%s\n" "${SERVICES[@]}" | sed -E 's/lepus-services-([0-9.]+)-release-.*/\1/' | sort -V | tail -n 1)
LATEST_FILE=$(printf "%s\n" "${SERVICES[@]}" | grep "$LATEST_VERSION" | head -n 1)
LATEST_URL="${ARCHIVE_URL}${LATEST_FILE}"

CURRENT_MAJOR_MINOR=$(echo "$CURRENT_VERSION" | cut -d '.' -f1,2)
LATEST_MAJOR_MINOR=$(echo "$LATEST_VERSION" | cut -d '.' -f1,2)

if $LOCK_MAJOR_VERSION && [[ "$CURRENT_MAJOR_MINOR" != "$LATEST_MAJOR_MINOR" ]]; then
    echo "Locked to major version $CURRENT_MAJOR_MINOR. Skipping update to $LATEST_VERSION."
    exit 0
fi

set +e
version_compare $CURRENT_VERSION $LATEST_VERSION
result=$?
set -e
if [[ $result -eq 0 ]]; then
    echo "Current version is latest."
    exit 0
elif [[ $result -eq 1 ]]; then
    echo "The current version of the file is incorrect and is newer than the currently released version."
fi

HISTORY_FILE="$SERVICE_DIR/configs/version_update_history.json"
# Create version_update_history.json if not exist
if [[ ! -f "$HISTORY_FILE" ]]; then
    echo "{}" > "$HISTORY_FILE"
fi

DECISION=$(jq -r --arg ver "$LATEST_VERSION" '.[$ver] // empty' "$HISTORY_FILE")

if [[ "$DECISION" == "ignore" ]]; then
    echo "Skipping update to version $LATEST_VERSION"
    exit 0
else
    echo "A new version is available: $LATEST_VERSION (current version: $CURRENT_VERSION)"
    echo "Please choose your action for this version:"
    echo "1) Update now"
    echo "2) Remind me next time"
    echo "3) Ignore this version"
    read -p "Enter your choice [1-3]: " USER_CHOICE

    case "$USER_CHOICE" in
        1)
            jq --arg ver "$LATEST_VERSION" '.[$ver] = "update_now"' "$HISTORY_FILE" > "temp.json" && mv "temp.json" "$HISTORY_FILE"

            # Mv configuration file to tmp
            TMP_DIR=$SERVICE_DIR/tmp
            rm -rf $TMP_DIR
            mkdir -p $TMP_DIR
            configuration_files=(
                "configs"
                "version.txt"
            )

            echo "Moving old configuration files..."
            for file in "${configuration_files[@]}"; do
                if [[ -f $file || -d $file ]]; then
                    mv $file $TMP_DIR
                fi
            done

            # Download files from remote
            echo "Download the new version of the Lepus service file..."
            curl -sSL -o $SERVICE_DIR/temp.tar.gz $LATEST_URL
            
            # Check md5 to make sure file downloading is successful
            downloaded_md5=$(md5sum $SERVICE_DIR/temp.tar.gz | awk '{print $1}')
            expected_md5=$(curl -sSL $LATEST_URL.md5)
            if ! [[ "$expected_md5" =~ ^[a-fA-F0-9]{32}$ ]]; then
                echo "WARNING: Retrieved MD5 is missing or invalid. Skipping integrity check."
            else
                if [ "$downloaded_md5" != "$expected_md5" ]; then
                    echo "MD5 mismatch! Download may be corrupted."
                    rm -f "$SERVICE_DIR/temp.tar.gz"
                    exit 1
                fi
            fi
            tar --exclude $UPDATE_SCRIPT -xzf $SERVICE_DIR/temp.tar.gz -C $SERVICE_DIR
            rm -rf "$SERVICE_DIR/temp.tar.gz"

            # Copy deploy config
            DEPLOY_CONFIG=$TMP_DIR/configs/deploy_config.json
            if [[ -f $DEPLOY_CONFIG ]]; then
                cat $DEPLOY_CONFIG > $SERVICE_DIR/configs/deploy_config.json
            fi

            CUSTOM_CONTENT_LIST=$TMP_DIR/configs/custom_content_list.json
            if [[ -f $CUSTOM_CONTENT_LIST ]]; then
                cat $CUSTOM_CONTENT_LIST > $SERVICE_DIR/configs/custom_content_list.json
            fi

            VERSION_UPDATE_HISTORY="$TMP_DIR/configs/version_update_history.json"
            if [[ -f "$VERSION_UPDATE_HISTORY" ]]; then
                cp "$VERSION_UPDATE_HISTORY" "$SERVICE_DIR/configs/"
            fi

            echo "Start to redeploy the service."
            $SERVICE_DIR/deploy_service.sh

            rm -rf $TMP_DIR
            ;;
        2)
            jq --arg ver "$LATEST_VERSION" '.[$ver] = "remind_later"' "$HISTORY_FILE" > "temp.json" && mv "temp.json" "$HISTORY_FILE"
            exit 0
            ;;
        3)
            jq --arg ver "$LATEST_VERSION" '.[$ver] = "ignore"' "$HISTORY_FILE" > "temp.json" && mv "temp.json" "$HISTORY_FILE"
            exit 0
            ;;
        *)
            echo "Invalid choice. Skipping update."
            exit 0
            ;;
    esac
fi