#!/bin/bash
set -e

# Name of the image
IMAGE_NAME="lepus-jupyterhub-singleuser"
DATA_DIR="data"
MYUID=$(id -u)
MYGID=$(id -g)
DOCKER_ENV="--user root -e NB_UID=${MYUID} -e NB_GID=${MYGID}"

# Warning if execute with root
if [ "$MYUID" -eq 0 ] || [ "$MYGID" -eq 0 ]; then
    echo "Warning: Either UID or GID is 0, this may raise some permission issues when read/write files in docker."
    DOCKER_ENV=""
fi

# Check if "docker ps" works
if ! sudo docker ps &>/dev/null; then
    echo "Error: Failed to execute docker command. Please check your docker installation"
    exit 1
fi

# Create data directory
mkdir -p "${DATA_DIR}"

# Build the Docker image by the Dockerfile
pushd base
sudo docker build -t $IMAGE_NAME .
popd

# Run the Docker image in detached mode and remove it after exit
sudo docker run -d --rm \
    -p 8888:8888 \
    ${DOCKER_ENV} \
    -e CHOWN_HOME=yes \
    -e CHOWN_HOME_OPTS="-R" \
    -v "${PWD}":/home/jovyan/work/mem_profiler \
    $IMAGE_NAME jupyter lab /home/jovyan/work/mem_profiler/base/lepus_mem_prof_viz.ipynb --ip=0.0.0.0

DOCKER_HASH=$(sudo docker ps -q -l)
until [ "`sudo docker inspect -f {{.State.Running}} $DOCKER_HASH`" == "true" ]; do
    sleep 0.1
done
sleep 2

copied_file=""
# Check if the script has any parameters
if [[ -n "$1" ]]; then
    filename=$(basename -- "$1")
    if [[ "$filename" == *.json.gz ]]; then
        extension="json.gz"
    elif [[ "$filename" == *.json ]]; then
        extension="json"
    else
        echo -e "\033[0;31mError: The input file must be a JSON or JSON.gz file.\033[0m"
    fi 
    if [[ -n "$extension" ]]; then
        echo ""
        if cmp -s "$1" "${DATA_DIR}/memory_footprint.${extension}"; then
            echo "Source file and target file are the same. No copy needed."
        else
            echo -e "\033[0;34mCopying the input file to ${DATA_DIR}/memory_footprint.${extension}...\033[0m"
            cp "$1" "${DATA_DIR}/memory_footprint.${extension}"
            copied_file="${DATA_DIR}/memory_footprint.${extension}"
        fi
    fi
else
    echo ""
    echo -e "\033[0;34mInfo: Put your memory footprint JSON file in ${PWD}/data.\033[0m"
fi

# Echo the URL to access JupyterLab
echo ""
echo -e "\033[0;32;4mURL: http://127.0.0.1:8888/doc/workspaces/auto-M/tree/lepus_mem_prof_viz.ipynb\033[0m"
echo ""
echo -e "\033[0;34mInfo: Use Ctrl+C to stop docker\033[0m"

# Define the function to stop the lepus container
stop_container() {
    echo "Info: Stopping the lepus container..."
    sudo docker stop "${DOCKER_HASH}"
    if [[ -n "$copied_file" ]]; then
        echo "Info: Removing the copied file..."
        rm -f "${copied_file}"
    fi
    exit 0
}

# Trap the SIGINT signal (Ctrl+C) and call the stop_container function
trap stop_container SIGINT

# Waits indefinitely
while true; do
    sleep 1
done


