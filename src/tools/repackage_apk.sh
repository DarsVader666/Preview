#!/bin/bash
set -e

show_help() {
    echo "Usage: $0 [OPTIONS]"
    echo "Options:"
    echo "  --help          Show this help message and exit"
    echo "  --apk-path      Path to the APK file to be repacked."
    echo "  --type          Specifies the APK type. Valid values are 'gfxr' and 'vkreplay'".
    echo "Repackage the libplugin_*.so liblepus_*.so libVkLayer_arm_lepus.so files from the release directory into the specified APK. The APK will be overwritten."
    echo "Example:"
    echo "  $0 --apk-path /path/to/apk --type gfxr"
}

while [[ "$#" -gt 0 ]]; do
    case $1 in
        --help )
            show_help
            exit 0
            ;;
        --apk-path) 
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                APK_PATH="$2"
                shift 2
            else
                echo -e "\e[31mParameter need a value: $1.\e[0m";
                exit 1
            fi
            ;;
        --type) 
            if [[ "$#" -gt 0 && $2 != --* ]]; then
                APK_TYPE="$2"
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

if [[ -z "$APK_PATH" ]]; then
    echo -e "\e[31mError: --apk-path is required.\e[0m"
    show_help
    exit 1
fi

if [[ "$APK_TYPE" != "gfxr" && "$APK_TYPE" != "vkreplay" ]]; then
    echo "APK type $APK_TYPE is currently not supported for repackaging."
    show_help
    exit 1
fi

BUILD_TARGETS=(android32 android)
SERVICE_DIR=$(dirname $(dirname $(dirname $(realpath "$0"))))
APK_NAME=$(basename "$APK_PATH")
VKTRACE_APK_KEY_PATH=$SERVICE_DIR/src/tools/vkreplay-keystore
GFXR_APK_KEY_PATH=$SERVICE_DIR/src/tools/gfxr-keystore
lepus_lib=("libplugin_*.so" "liblepus_*.so" "libVkLayer_arm_lepus.so")

echo "Start to repackage apk by $APK_PATH..."
mkdir -p "$SERVICE_DIR/tmp/lib"
cp $APK_PATH "$SERVICE_DIR/tmp/${APK_NAME%.*}_org.apk"

for target in "${BUILD_TARGETS[@]}"; do
    if [ "$target" == "android" ]; then
        mkdir -p "$SERVICE_DIR/tmp/lib/arm64-v8a"
        for lib_file in "${lepus_lib[@]}"; do
            if [ -d "$SERVICE_DIR/release/lib/android" ]; then
                find "$SERVICE_DIR/release/lib/android" -name ${lib_file} -exec cp {} "$SERVICE_DIR/tmp/lib/arm64-v8a" \;
            fi
        done
    elif [ "$target" == "android32" ]; then
        mkdir -p "$SERVICE_DIR/tmp/lib/armeabi-v7a"
        for lib_file in "${lepus_lib[@]}"; do
            if [ -d "$SERVICE_DIR/release/lib/android32" ]; then
                find "$SERVICE_DIR/release/lib/android32" -name ${lib_file} -exec cp {} "$SERVICE_DIR/tmp/lib/armeabi-v7a" \;
            fi
        done
    fi
done

cd "$SERVICE_DIR/tmp/"
zip -q -r ${APK_NAME%.*}_org.apk lib
zipalign -v -p 4 ${APK_NAME%.*}_org.apk ${APK_NAME%.*}_unsigned.apk

if [ "$APK_TYPE" == "gfxr" ]; then
    apksigner sign --ks $GFXR_APK_KEY_PATH --ks-key-alias key-gfxrecon --ks-pass pass:GfxReconKey --key-pass pass:GfxReconKey --out "$SERVICE_DIR/tmp/$APK_NAME" "$SERVICE_DIR/tmp/${APK_NAME%.*}_unsigned.apk"
elif [ "$APK_TYPE" == "vkreplay" ]; then
    apksigner sign --ks $VKTRACE_APK_KEY_PATH --ks-key-alias androiddebugkey --ks-pass pass:android --ks-pass pass:android --out "$SERVICE_DIR/tmp/$APK_NAME" "$SERVICE_DIR/tmp/${APK_NAME%.*}_unsigned.apk"
fi

cp "$SERVICE_DIR/tmp/$APK_NAME" "$SERVICE_DIR/release/bin/android/$APK_NAME"
rm -r "$SERVICE_DIR/tmp"
echo -e "\e[32mRepack successfully.\e[0m"