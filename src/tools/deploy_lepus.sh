#!/bin/bash
set -e

declare -A archives=(
    ["vktrace"]="https://artifactory.arm.com:443/artifactory/ce-pa.releases/lepus/archives/vktrace-4.3-dev-5b52fb9-lepus.tar.xz"
    ["gfxreconstruct"]="https://artifactory.arm.com:443/artifactory/ce-pa.releases/gfxreconstruct/archives/gfxreconstruct-r4p3-rc2.tar.gz"
)

optimizer="https://artifactory.geo.arm.com:443/artifactory/ce-pa.releases/lepus/archives/gfxrecon-optimze-dev"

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

declare -A targets=(
    ["android32"]="lib/android32"
    ["arm32"]="lib/arm32 bin/arm32"
    ["x86"]="lib/x86 bin/x86"
    ["android"]="lib/android"
    ["arm64"]="lib/arm64 bin/arm64"
    ["x64"]="lib/x64 bin/x64"
)

while [[ "$#" -gt 0 ]]; do
    case $1 in
        --release-dir)
            if [[ -n "$2" && "$2" != --* ]]; then
                RELEASE_DIR="$2"
                shift 2
            else
                echo -e "\e[31mParameter --release-dir requires a value.\e[0m"
                exit 1
            fi
            ;;
        --build) 
            TARGETS=()
            shift
            while [[ "$#" -gt 0 && $1 != --* ]]; do
                found=false
                for target in "${!targets[@]}"; do
                    if [ "$target" == "$1" ]; then
                        found=true
                        break
                    fi
                done
                if [ "$found" == true ]; then
                    TARGETS+=("$1")
                else
                    echo -e "\e[31mParameter target $1 should be in android32 arm32 x86 android arm64 x64.\e[0m";
                    exit 1
                fi
                shift
            done
            ;;
        --lepus-revision|--revision|--commit-id)
            if [[ -n "$2" && "$2" != --* ]]; then
                LEPUS_REVISION="$2"
                shift 2
            else
                echo -e "\e[31mParameter $1 requires a value.\e[0m"
                exit 1
            fi
            ;;
        --gfxreconstruct-url)
            if [[ -n "$2" && "$2" != --* ]]; then
                GFXRECONSTRUCT_URL="$2"
                shift 2
            else
                echo -e "\e[31mParameter --gfxreconstruct-url requires a value.\e[0m"
                exit 1
            fi
            ;;
        --gfxreconstruct-optimizer-url)
            if [[ -n "$2" && "$2" != --* ]]; then
                GFXRECONSTRUCT_OPTIMIZER_URL="$2"
                shift 2
            else
                echo -e "\e[31mParameter --gfxreconstruct-optimizer-url requires a value.\e[0m"
                exit 1
            fi
            ;;
        --lepus-prebuilt-url)
            if [[ -n "$2" && "$2" != --* ]]; then
                LEPUS_PREBUILT_URL="$2"
                shift 2
            else
                echo -e "\e[31mParameter --lepus-prebuilt-url requires a value.\e[0m"
                exit 1
            fi
            ;;
        --distcc-hosts)
            if [[ -n "$2" && "$2" != --* ]]; then
                DISTCC_HOSTS="$2"
                shift 2
            else
                echo -e "\e[31mParameter --distcc-hosts requires a value.\e[0m"
                exit 1
            fi
            ;;
        *) 
            echo -e "\e[31mUnknown parameter passed: $1.\e[0m"; 
            exit 1 
        ;;
    esac
done

SERVICE_DIR=$(dirname $(dirname $(dirname $(realpath "$0"))))
RELEASE_DIR=${RELEASE_DIR:-$SERVICE_DIR/release}
LEPUS_PATH=$SERVICE_DIR/lepus
LEPUS_REVISION=$(normalize_optional_arg "$LEPUS_REVISION")
LEPUS_PREBUILT_URL=$(normalize_optional_arg "$LEPUS_PREBUILT_URL")
GFXRECONSTRUCT_URL=$(normalize_optional_arg "$GFXRECONSTRUCT_URL")
GFXRECONSTRUCT_OPTIMIZER_URL=$(normalize_optional_arg "$GFXRECONSTRUCT_OPTIMIZER_URL")

if [[ -n "$LEPUS_REVISION" && -n "$LEPUS_PREBUILT_URL" ]]; then
    echo -e "\e[31mParameters --lepus-revision and --lepus-prebuilt-url are mutually exclusive. Choose either a Lepus source revision or a pre-built Lepus package.\e[0m"
    exit 1
fi

HOST_UID=$(id -u)
HOST_GID=$(id -g)

echo "Cleaning up and creating necessary directories..."
rm -rf $RELEASE_DIR
mkdir -p $RELEASE_DIR/external $RELEASE_DIR/tools $RELEASE_DIR/config

determine_revision_type() {
    local revision="$1"
    case "$revision" in
        refs/changes/*)
            echo "gerrit_patch"
            ;;
        *)
            if [[ "$revision" =~ ^[0-9a-fA-F]{7,40}$ ]]; then
                echo "specific_commit"
            else
                echo "branch"
            fi
            ;;
    esac
}

checkout_lepus_revision() {
    local revision="$1"
    local revision_type

    revision="${revision:-$(git rev-parse HEAD)}"

    revision_type=$(determine_revision_type "$revision")

    case "$revision_type" in
        gerrit_patch)
            echo "Checking out Lepus Gerrit ref: ${revision}"
            git fetch origin "$revision"
            git checkout -f FETCH_HEAD
            ;;
        specific_commit)
            echo "Checking out Lepus commit: ${revision}"
            if [[ "${#revision}" -eq 40 ]]; then
                git fetch origin "$revision" || git fetch origin
            else
                git fetch --unshallow origin || git fetch origin
            fi
            git checkout -f "$revision"
            ;;
        branch)
            echo "Checking out Lepus branch: ${revision}"
            git fetch origin "$revision"
            git checkout -f FETCH_HEAD
            ;;
        *)
            echo -e "\e[31mUnknown Lepus revision type: ${revision_type}.\e[0m"
            exit 1
            ;;
    esac
    echo "Checked out Lepus revision ${revision}: $(git rev-parse HEAD)"
}

if [[ -z "$LEPUS_PREBUILT_URL" ]]; then
    # Clone or use existing repo
    if [ ! -d "$LEPUS_PATH" ]; then
        echo "No lepus directory found. Cloning repo..."
        cd "$SERVICE_DIR"
        git clone "ssh://eu-gerrit-1.euhpc.arm.com:29418/GPU-PET/Lepus/lepus"
        cd -
    else
        echo "Using existing lepus directory."
    fi

    # Update repo to requested revision
    cd "$LEPUS_PATH"
    checkout_lepus_revision "$LEPUS_REVISION"
    git submodule update --init --recursive
    cd -
else
    echo "Using pre-built lepus package; skipping Lepus source checkout."
fi

if [[ -n "$GFXRECONSTRUCT_URL" ]]; then
    echo "Using gfxreconstruct URL: ${GFXRECONSTRUCT_URL}"
    archives["gfxreconstruct"]="$GFXRECONSTRUCT_URL"
fi

if [[ -n "$GFXRECONSTRUCT_OPTIMIZER_URL" ]]; then
    echo "Using gfxreconstruct optimizer URL: ${GFXRECONSTRUCT_OPTIMIZER_URL}"
    optimizer="$GFXRECONSTRUCT_OPTIMIZER_URL"
fi

if [[ "${#TARGETS[@]}" -gt 0 ]]; then
    TARGETS_TO_BUILD=("${TARGETS[@]}")
else
    TARGETS_TO_BUILD=("${!targets[@]}")
fi

target_exist(){
    for target in "${TARGETS_TO_BUILD[@]}"; do
        if [[ $1 == $target ]]; then
            return 0
        fi
    done
    return 1
}

for archive in "${!archives[@]}"; do
    echo "Downloading and extracting ${archive}..."
    curl -sS -L -o $RELEASE_DIR/${archive}.tar.xz ${archives[$archive]}
    tar -xvf $RELEASE_DIR/${archive}.tar.xz -C $RELEASE_DIR/external > /dev/null 2>&1
    rm -f $RELEASE_DIR/${archive}.tar.xz
done
echo "Third-party binaries have been successfully downloaded and extracted."

# Clone/build Lepus from source, or use a pre-built package
if [[ -n "$LEPUS_PREBUILT_URL" ]]; then
    echo "Using pre-built lepus package: ${LEPUS_PREBUILT_URL}"
    PREBUILT_TMP="$RELEASE_DIR/_prebuilt"
    mkdir -p "$PREBUILT_TMP"
    curl -sS -L -o "$PREBUILT_TMP/lepus-prebuilt.tar.gz" "$LEPUS_PREBUILT_URL"
    tar -xzf "$PREBUILT_TMP/lepus-prebuilt.tar.gz" -C "$PREBUILT_TMP"
    rm -f "$PREBUILT_TMP/lepus-prebuilt.tar.gz"
    for target in "${TARGETS_TO_BUILD[@]}"; do
        if [ -d "$PREBUILT_TMP/lib/$target" ]; then
            mkdir -p "$RELEASE_DIR/lib/$target"
            cp -r "$PREBUILT_TMP/lib/$target/." "$RELEASE_DIR/lib/$target/"
        fi
        if [ -d "$PREBUILT_TMP/bin/$target" ]; then
            mkdir -p "$RELEASE_DIR/bin/$target"
            cp -r "$PREBUILT_TMP/bin/$target/." "$RELEASE_DIR/bin/$target/"
        fi
    done
    mkdir -p "$RELEASE_DIR/config"
    cp -r "$PREBUILT_TMP/config/." "$RELEASE_DIR/config/"
    rm -rf "$PREBUILT_TMP"
    LEPUS_PREBUILT_USED=true
else
    LEPUS_PREBUILT_USED=false

# 1. Parallel build for all targets, with container id tracking
cd $LEPUS_PATH
normal_container_id=1
crossbuild_container_id=1
pids=()

./prebuild.sh
echo "Prebuild complete. Starting parallel builds for targets: ${TARGETS_TO_BUILD[*]}..."

for target in "${TARGETS_TO_BUILD[@]}"; do
    BUILD_DIR="build.${target}"
    echo "Building target ${target}..."
    DISTCC_ARG=""
    if [[ -n "$DISTCC_HOSTS" ]]; then
        DISTCC_ARG="--distcc-hosts '$DISTCC_HOSTS'"
    fi
    if [[ "$target" == "x64" || "$target" == "x86" ]]; then
        $LEPUS_PATH/lepus_build_docker.sh --id ${normal_container_id} run --command "time $LEPUS_PATH/build.sh --build-target $target --build-dir $BUILD_DIR $DISTCC_ARG" &
        ((normal_container_id++))
    else
        $LEPUS_PATH/lepus_build_docker.sh --cross-build --id ${crossbuild_container_id} run --command "time $LEPUS_PATH/build.sh --build-target $target --build-dir $BUILD_DIR $DISTCC_ARG" &
        ((crossbuild_container_id++))
    fi
    pids+=("$!")
done
# 2. Wait for all builds to finish
for pid in "${pids[@]}"; do
    wait $pid
done
# 3. Copy build artifacts serially
for target in "${TARGETS_TO_BUILD[@]}"; do
    BUILD_DIR="build.${target}"
    for dir in ${targets[$target]}; do
        mkdir -p $RELEASE_DIR/$dir
        for file in $LEPUS_PATH/$BUILD_DIR/${dir%/*}/*; do
            filename=$(basename "$file")
            cp "$file" "$RELEASE_DIR/$dir/"
        done
    done
done
fi

lepus_lib=("libplugin_*.so" "liblepus_*.so" "libVkLayer_arm_lepus.so")
echo "Copying vktrace layer libraries..."
declare -A vktrace_libs=(
    ["$RELEASE_DIR/lib/android"]="$RELEASE_DIR/external/vktrace/android/trace_layer/arm64-v8a"
    ["$RELEASE_DIR/lib/arm64"]="$RELEASE_DIR/external/vktrace/arm_64/bin"
    ["$RELEASE_DIR/lib/x86"]="$RELEASE_DIR/external/vktrace/x86/bin"
    ["$RELEASE_DIR/lib/arm32"]="$RELEASE_DIR/external/vktrace/arm_32/bin"
    ["$RELEASE_DIR/lib/android32"]="$RELEASE_DIR/external/vktrace/android/trace_layer/armeabi-v7a"
    ["$RELEASE_DIR/lib/x64"]="$RELEASE_DIR/external/vktrace/x64/bin"
)
for dest in "${!vktrace_libs[@]}"; do
    src=${vktrace_libs[$dest]}
    for target in "${TARGETS_TO_BUILD[@]}"; do
        if [[ $dest == */$target ]]; then
            mkdir -p "$dest"
            find "$src" -name "*VkLayer_vktrace_layer*" -exec cp {} "$dest/" \;
            find "$src" -name "*display_xcb*" -exec cp {} "$dest/" \;
            find "$src" -name "*display_wayland*" -exec cp {} "$dest/" \;
        fi
    done
done

VKREPLAY_APK_KEY_PATH=$SERVICE_DIR/src/tools/vkreplay-keystore
# Repack vkreplay apk
echo "Build lepus vkreplay apk..."

# Function with return 1 will interrupt the script
set +e
target_exist "android"
if [[ "$?" -eq 0 ]]; then
    set -e
    mkdir -p "$RELEASE_DIR/external/vktrace/android/retracer/lib/arm64-v8a"
    for lib_file in "${lepus_lib[@]}"; do
        find "$RELEASE_DIR/lib/android" -name ${lib_file} -exec cp {} "$RELEASE_DIR/external/vktrace/android/retracer/lib/arm64-v8a" \;
    done
    cd "$RELEASE_DIR/external/vktrace/android/retracer"
    zip -q -r vkreplay.apk lib
    zipalign -v -p 4 vkreplay.apk vkreplay_unsigned.apk
    cd $SERVICE_DIR
    apksigner sign --ks $VKREPLAY_APK_KEY_PATH --ks-key-alias androiddebugkey --key-pass pass:android --ks-pass pass:android --out $RELEASE_DIR/external/vktrace/android/retracer/vkreplay_lepus.apk $RELEASE_DIR/external/vktrace/android/retracer/vkreplay_unsigned.apk
    rm -r "$RELEASE_DIR/external/vktrace/android/retracer/lib/arm64-v8a"
fi

set +e
target_exist "android32"
if [[ "$?" -eq 0 ]]; then
    set -e
    mkdir -p "$RELEASE_DIR/external/vktrace/android/retracer/lib/armeabi-v7a"
    for lib_file in "${lepus_lib[@]}"; do
        find "$RELEASE_DIR/lib/android32" -name ${lib_file} -exec cp {} "$RELEASE_DIR/external/vktrace/android/retracer/lib/armeabi-v7a" \;
    done
    cd "$RELEASE_DIR/external/vktrace/android/retracer"
    zip -q -r vkreplay32.apk lib
    zipalign -v -p 4 vkreplay32.apk vkreplay32_unsigned.apk
    cd $SERVICE_DIR
    apksigner sign --ks $VKREPLAY_APK_KEY_PATH --ks-key-alias androiddebugkey --key-pass pass:android --ks-pass pass:android --out $RELEASE_DIR/external/vktrace/android/retracer/vkreplay32_lepus.apk $RELEASE_DIR/external/vktrace/android/retracer/vkreplay32_unsigned.apk
    rm -r "$RELEASE_DIR/external/vktrace/android/retracer/lib/armeabi-v7a"
fi
set -e

echo "Copying vktrace replayer..."
declare -A vktrace_replayers=(
    ["$RELEASE_DIR/bin/android"]="$RELEASE_DIR/external/vktrace/android/retracer/vkreplay_lepus.apk"
    ["$RELEASE_DIR/bin/arm64"]="$RELEASE_DIR/external/vktrace/arm_64/bin/vkreplay"
    ["$RELEASE_DIR/bin/x86"]="$RELEASE_DIR/external/vktrace/x86/bin/vkreplay"
    ["$RELEASE_DIR/bin/arm32"]="$RELEASE_DIR/external/vktrace/arm_32/bin/vkreplay"
    ["$RELEASE_DIR/bin/android32"]="$RELEASE_DIR/external/vktrace/android/retracer/vkreplay32_lepus.apk"
    ["$RELEASE_DIR/bin/x64"]="$RELEASE_DIR/external/vktrace/x64/bin/vkreplay"
)
for dest in "${!vktrace_replayers[@]}"; do
    src=${vktrace_replayers[$dest]}
    for target in "${TARGETS_TO_BUILD[@]}"; do
        if [[ $dest == */$target ]]; then
            mkdir -p $dest
            cp -r $src $dest/
        fi
    done
done

echo "Copying gfxr layer libraries..."
declare -A gfxr_libs=(
    ["$RELEASE_DIR/lib/android"]="$RELEASE_DIR/external/gfxreconstruct/android/layer/arm64-v8a"
    ["$RELEASE_DIR/lib/arm64"]="$RELEASE_DIR/external/gfxreconstruct/arm64"
    ["$RELEASE_DIR/lib/x86"]="$RELEASE_DIR/external/gfxreconstruct/x86"
    ["$RELEASE_DIR/lib/arm32"]="$RELEASE_DIR/external/gfxreconstruct/arm"
    ["$RELEASE_DIR/lib/android32"]="$RELEASE_DIR/external/gfxreconstruct/android/layer/armeabi-v7a"
    ["$RELEASE_DIR/lib/x64"]="$RELEASE_DIR/external/gfxreconstruct/x64"
)
for dest in "${!gfxr_libs[@]}"; do
    src=${gfxr_libs[$dest]}
    for target in "${TARGETS_TO_BUILD[@]}"; do
        if [[ $dest == */$target ]]; then
            mkdir -p "$dest"
            find "$src" -name "*VkLayer_gfxreconstruct*" -exec cp {} "$dest/" \;
        fi
    done
done

# Repack gfxr apk
echo "Build lepus gfxr apk..."
GFXR_APK_KEY_PATH=$SERVICE_DIR/src/tools/gfxr-keystore
cp $"$RELEASE_DIR/external/gfxreconstruct/android/replay-debug.apk" "$RELEASE_DIR/external/gfxreconstruct/android/replay-debug32.apk"
set +e
target_exist "android"
if [[ "$?" -eq 0 ]]; then
    set -e
    mkdir -p "$RELEASE_DIR/external/gfxreconstruct/android/lib/arm64-v8a"
    for lib_file in "${lepus_lib[@]}"; do
        find "$RELEASE_DIR/lib/android" -name ${lib_file} -exec cp {} "$RELEASE_DIR/external/gfxreconstruct/android/lib/arm64-v8a" \;
    done
    cd "$RELEASE_DIR/external/gfxreconstruct/android"
    zip -q -r replay-debug.apk lib
    zipalign -v -p 4 replay-debug.apk replay-debug_unsigned.apk
    cd $SERVICE_DIR
    apksigner sign --ks $GFXR_APK_KEY_PATH --ks-key-alias key-gfxrecon --ks-pass pass:GfxReconKey --key-pass pass:GfxReconKey --out "$RELEASE_DIR/external/gfxreconstruct/android/gfxrecon-replay-lepus.apk" "$RELEASE_DIR/external/gfxreconstruct/android/replay-debug_unsigned.apk"
    rm -r "$RELEASE_DIR/external/gfxreconstruct/android/lib/arm64-v8a"
fi

set +e
target_exist "android32"
if [[ "$?" -eq 0 ]]; then
    set -e
    mkdir -p "$RELEASE_DIR/external/gfxreconstruct/android/lib/armeabi-v7a"
    for lib_file in "${lepus_lib[@]}"; do
        find "$RELEASE_DIR/lib/android32" -name ${lib_file} -exec cp {} "$RELEASE_DIR/external/gfxreconstruct/android/lib/armeabi-v7a" \;
    done
    cd "$RELEASE_DIR/external/gfxreconstruct/android"
    zip -q -r replay-debug32.apk lib
    zipalign -v -p 4 replay-debug32.apk replay-debug32_unsigned.apk
    echo $?
    cd $SERVICE_DIR
    apksigner sign --ks $GFXR_APK_KEY_PATH --ks-key-alias key-gfxrecon --ks-pass pass:GfxReconKey --key-pass pass:GfxReconKey --out "$RELEASE_DIR/external/gfxreconstruct/android/gfxrecon-replay32-lepus.apk" "$RELEASE_DIR/external/gfxreconstruct/android/replay-debug32_unsigned.apk"
    rm -r "$RELEASE_DIR/external/gfxreconstruct/android/lib/armeabi-v7a"
fi
set -e

echo "Copying gfxr replayer..."
declare -A gfxr_replayers=(
    ["$RELEASE_DIR/bin/android"]="$RELEASE_DIR/external/gfxreconstruct/android/gfxrecon-replay-lepus.apk"
    ["$RELEASE_DIR/bin/arm64"]="$RELEASE_DIR/external/gfxreconstruct/arm64/gfxrecon-replay"
    ["$RELEASE_DIR/bin/x86"]="$RELEASE_DIR/external/gfxreconstruct/x86/gfxrecon-replay"
    ["$RELEASE_DIR/bin/arm32"]="$RELEASE_DIR/external/gfxreconstruct/arm/gfxrecon-replay"
    ["$RELEASE_DIR/bin/android32"]="$RELEASE_DIR/external/gfxreconstruct/android/gfxrecon-replay32-lepus.apk"
    ["$RELEASE_DIR/bin/x64"]="$RELEASE_DIR/external/gfxreconstruct/x64/gfxrecon-replay"
)
for dest in "${!gfxr_replayers[@]}"; do
    src=${gfxr_replayers[$dest]}
    for target in "${TARGETS_TO_BUILD[@]}"; do
        if [[ $dest == */$target ]]; then
            mkdir -p $dest
            cp -r $src $dest/
        fi
    done
done

echo "Downloading gfxr optimizer from ${optimizer}..."
curl -sS -L -o $RELEASE_DIR/tools/gfxrecon-optimize $optimizer
chmod +x $RELEASE_DIR/tools/gfxrecon-optimize

rm -rf $RELEASE_DIR/external

if [[ "$LEPUS_PREBUILT_USED" == false ]]; then
    echo "Copying config files..."
    cp $LEPUS_PATH/configs/lepus_plugin_*.json $RELEASE_DIR/config/
    cp $LEPUS_PATH/configs/config_*.json $RELEASE_DIR/config/
fi

echo "Packaging complete."
