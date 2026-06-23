#!/bin/bash
set -e

# Lepus Docker Utility Script
# Provides unified Docker image and container management

show_help() {
    echo "Usage: $0 <command> [OPTIONS]"
    echo ""
    echo "Commands:"
    echo "  run       Create and start a new container (auto-builds image if needed)"
    echo "  exec      Execute a command in a running container (opens new shell/process)"
    echo "  status    Show image and container status"
    echo "  help      Show this help message"
    echo ""
    echo "Global Options:"
    echo "  --image-name <name>  Docker image name (default: lepus_runtime)"
    echo "  --interactive        Enable interactive mode (-it flags) for Docker (default: disabled in CI/CD)"
    echo ""
    echo "Command Options:"
    echo "  --command <cmd>      Command to run inside the container (default: bash)"
    echo "  --volumes <dir...>   Directories to mount into the container"
    echo "  --help               Show this help message"
    echo ""
    echo "Examples:"
    echo "  $0 run --volumes \"/path1 /path2\" --command \"bash\""
    echo "  $0 --interactive run --command \"bash\""
    echo "  $0 exec --command \"python src/service/lepus_service_entry.py\""
    echo "  $0 status"
}

docker_cmd() {
    if docker info > /dev/null 2>&1; then
        docker "$@"
    elif [ -n "$PASSWORD" ]; then
        echo "$PASSWORD" | sudo -S docker "$@"
    else
        sudo docker "$@"
    fi
}

# Constants
SERVICE_DIR=$(dirname $(realpath "$0"))
IMAGE_NAME="lepus_runtime"
DOCKER_FILE=$SERVICE_DIR/src/tools/Dockerfile
INTERACTIVE=0  # Default: non-interactive mode (suitable for CI/CD)
HASH_LABEL="dockerfile.md5"


# Parse global options (only --image-name, --interactive before command)
ORIG_ARGS=("$@")
NEW_ARGS=()
while [[ "$#" -gt 0 ]]; do
    case $1 in
        --image-name)
            if [[ "$#" -gt 1 && $2 != --* ]]; then
                IMAGE_NAME="$2"
                shift 2
            else
                echo -e "\e[31mParameter --image-name needs a value.\e[0m"
                exit 1
            fi
            ;;
        --interactive)
            INTERACTIVE=1
            shift
            ;;
        run|exec|status|help|--help)
            # Command found, stop parsing global options
            NEW_ARGS+=("$1")
            shift
            while [[ "$#" -gt 0 ]]; do
                NEW_ARGS+=("$1")
                shift
            done
            break
            ;;
        *)
            NEW_ARGS+=("$1")
            shift
            ;;
    esac
done

set -- "${NEW_ARGS[@]}"

CONTAINER_NAME="${IMAGE_NAME}_container"

# Build image if needed (using MD5 hash comparison)
build_image() {
    local IMAGE_EXISTS=$(docker_cmd images -q $IMAGE_NAME)
    
    # Calculate MD5 hash of the Dockerfile
    local DOCKERFILE_MD5=$(md5sum $DOCKER_FILE | awk '{print $1}')
    
    # Get current user info for Docker build
    local BUILD_USERNAME=$(id -un)
    local BUILD_UID=$(id -u)
    local BUILD_GID=$(id -g)
    
    if [ -z "$IMAGE_EXISTS" ]; then
        echo -e "\e[32mThe specified Docker image does not exist. Initiating build...\e[0m"
        echo -e "Dockerfile MD5: \e[32m${DOCKERFILE_MD5:0:16}...\e[0m"
        
        docker_cmd build --rm -f $DOCKER_FILE -t $IMAGE_NAME \
            --build-arg USERNAME=$BUILD_USERNAME \
            --build-arg USER_UID=$BUILD_UID \
            --build-arg USER_GID=$BUILD_GID \
            --label "${HASH_LABEL}=${DOCKERFILE_MD5}" \
            $SERVICE_DIR
        
        echo -e "\e[32mDocker image build completed.\e[0m"
    else
        # Get the MD5 hash stored in the image label
        local IMAGE_MD5=$(docker_cmd inspect --format='{{index .Config.Labels "'${HASH_LABEL}'"}}' $IMAGE_NAME 2>/dev/null || echo "")
        
        echo -e "Current Dockerfile MD5: \e[32m${DOCKERFILE_MD5:0:16}...\e[0m"
        echo -e "Image stored MD5:       \e[32m${IMAGE_MD5:0:16}...\e[0m"

        # Compare MD5 hashes instead of timestamps
        if [[ "$DOCKERFILE_MD5" != "$IMAGE_MD5" ]]; then
            echo -e "\e[32mDockerfile content has changed. Starting rebuild...\e[0m"
            docker_cmd rmi -f $IMAGE_NAME > /dev/null
            docker_cmd build --rm -f $DOCKER_FILE -t $IMAGE_NAME \
                --build-arg USERNAME=$BUILD_USERNAME \
                --build-arg USER_UID=$BUILD_UID \
                --build-arg USER_GID=$BUILD_GID \
                --label "${HASH_LABEL}=${DOCKERFILE_MD5}" \
                $SERVICE_DIR
            echo -e "\e[32mDocker image rebuild completed.\e[0m"
        else
            echo -e "\e[32mThe existing Docker image is up-to-date (MD5 hash matches). Proceeding with the current image.\e[0m"
        fi
    fi
}

# Check if container exists
container_exists() {
    set +e
    local CONTAINER_EXIST=$(docker_cmd ps -a | grep $CONTAINER_NAME)
    set -e
    [ ! -z "$CONTAINER_EXIST" ]
}

# Check if container is running
container_running() {
    set +e
    local CONTAINER_RUNNING=$(docker_cmd ps | grep $CONTAINER_NAME)
    set -e
    [ ! -z "$CONTAINER_RUNNING" ]
}

# Run command - create and start new container
cmd_run() {
    local RUN_COMMAND="bash"
    local VOLUME_MOUNTS=""
    
    # Parse arguments
    while [[ "$#" -gt 0 ]]; do
        case $1 in
            --command)
                if [[ "$#" -gt 1 && $2 != --* ]]; then
                    RUN_COMMAND="$2"
                    shift 2
                else
                    echo -e "\e[31mParameter --command needs a value.\e[0m"
                    exit 1
                fi
                ;;
            --volumes)
                shift
                while [[ "$#" -gt 0 && $1 != --* ]]; do
                    VOLUME_MOUNTS+="-v $1:$1 "
                    shift
                done
                ;;
            *)
                echo -e "\e[31mUnknown parameter: $1\e[0m"
                exit 1
                ;;
        esac
    done
    
    # Build image if needed
    build_image
    
    # Remove existing container if present
    if container_exists; then
        echo -e "\e[33mRemoving existing container...\e[0m"
        docker_cmd rm -f $CONTAINER_NAME > /dev/null
    fi
    
    # Determine IT flags based on INTERACTIVE setting
    local IT_FLAGS=""
    if [[ "$INTERACTIVE" == "1" ]]; then
        IT_FLAGS="-it"
        echo -e "\e[32mInteractive mode enabled (-it).\e[0m"
    else
        echo -e "\e[32mRunning in non-interactive mode (suitable for CI/CD).\e[0m"
    fi
    
    echo -e "\e[32mStarting new container...\e[0m"
    docker_cmd run -v $SERVICE_DIR:$SERVICE_DIR \
                 $VOLUME_MOUNTS \
                 -w $SERVICE_DIR \
                 --user $(id -u):$(id -g) \
                 -e DISPLAY=$DISPLAY \
                 -v /tmp/.X11-unix:/tmp/.X11-unix \
                 $IT_FLAGS --network host --device /dev/bus/usb:/dev/bus/usb \
                 --name $CONTAINER_NAME $IMAGE_NAME \
                 bash -c "$RUN_COMMAND"
}

# Exec command - execute command in running container
cmd_exec() {
    local EXEC_COMMAND="bash"
    
    # Parse arguments
    while [[ "$#" -gt 0 ]]; do
        case $1 in
            --command)
                if [[ "$#" -gt 1 && $2 != --* ]]; then
                    EXEC_COMMAND="$2"
                    shift 2
                else
                    echo -e "\e[31mParameter --command needs a value.\e[0m"
                    exit 1
                fi
                ;;
            *)
                echo -e "\e[31mUnknown parameter: $1\e[0m"
                exit 1
                ;;
        esac
    done
    
    if container_exists && ! container_running; then
        echo -e "\e[33mContainer is stopped. Restarting...\e[0m"
        docker_cmd start $CONTAINER_NAME
    fi

    if container_running; then
        # Determine IT flags based on INTERACTIVE setting
        local IT_FLAGS=""
        if [[ "$INTERACTIVE" == "1" ]]; then
            IT_FLAGS="-it"
        fi
        
        echo -e "\e[32mExecuting command in container...\e[0m"
        docker_cmd exec $IT_FLAGS --user $(id -u):$(id -g) $CONTAINER_NAME bash -c "$EXEC_COMMAND"
    else
        echo -e "\e[31mError: No container found to exec into. Please use '$0 run' first.\e[0m"
        exit 1
    fi
}



# Status command - show image and container status
cmd_status() {
    echo -e "\e[36m=== Docker Image Status ===\e[0m"
    local IMAGE_EXISTS=$(docker_cmd images -q $IMAGE_NAME)
    if [ -z "$IMAGE_EXISTS" ]; then
        echo -e "Image: \e[31mNot built\e[0m"
    else
        echo -e "Image: \e[32mExists\e[0m"
        docker_cmd images | grep -E "REPOSITORY|$IMAGE_NAME"
        
        # Show stored Dockerfile MD5
        local IMAGE_MD5=$(docker_cmd inspect --format='{{index .Config.Labels "'${HASH_LABEL}'"}}' $IMAGE_NAME 2>/dev/null || echo "")
        if [ ! -z "$IMAGE_MD5" ]; then
            echo -e "Stored Dockerfile MD5: \e[32m${IMAGE_MD5:0:16}...\e[0m"
        fi
    fi
    
    echo -e "\n\e[36m=== Container Status ===\e[0m"
    if ! container_exists; then
        echo -e "Container: \e[33mDoes not exist\e[0m"
    else
        if container_running; then
            echo -e "Container: \e[32mRunning\e[0m"
        else
            echo -e "Container: \e[33mStopped\e[0m"
        fi
        docker_cmd ps -a | grep -E "CONTAINER ID|$CONTAINER_NAME"
    fi
}

# Main command dispatcher
PASSWORD=${PASSWORD}

if [[ "$#" -eq 0 ]]; then
    show_help
    exit 0
fi

COMMAND=$1
shift

case $COMMAND in
    run)
        cmd_run "$@"
        ;;
    exec)
        cmd_exec "$@"
        ;;
    status)
        cmd_status "$@"
        ;;
    help|--help)
        show_help
        ;;
    *)
        echo -e "\e[31mUnknown command: $COMMAND\e[0m"
        echo ""
        show_help
        exit 1
        ;;
esac
