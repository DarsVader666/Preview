# Dockerfile for building Lepus Runtime Environment
# Multi-user support with pyenv, nvm, nginx, and Python virtual environment
FROM ubuntu:22.04

ARG USERNAME=user
ARG USER_UID=1000
ARG USER_GID=1000

# ========== STAGE 1: System dependencies installation (root) ==========
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    curl \
    build-essential \
    libssl-dev \
    zlib1g-dev \
    libbz2-dev \
    libreadline-dev \
    libsqlite3-dev \
    libffi-dev \
    liblzma-dev \
    libpcre2-dev \
    pciutils \
    mesa-utils \
    wget \
    unzip \
    libvulkan1 \
    libgl1 \
    libgtk-3-0 \
    libgbm1 \
    libcanberra-gtk-module \
    libcanberra-gtk3-module \
    libnss3 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    aapt \
    zipalign \
    apksigner \
    git \
    jq \
    graphviz && \
    rm -rf /var/lib/apt/lists/*

# ========== Create user and group for multi-user support ==========
RUN groupadd --gid ${USER_GID} ${USERNAME} && \
    useradd --uid ${USER_UID} --gid ${USER_GID} -m ${USERNAME}

# ========== STAGE 2: System-level environment installation ==========
# ========== CORE: Set environment variables and PATH ==========
# Virtual environment bin is placed at the beginning of PATH for automatic activation
# Note: ENV definitions in Dockerfile cannot reference variables defined in the same file,
# so we must use absolute paths instead of $LEPUS_ENV when setting PATH.
# However, after ENV is set, its variables (like $LEPUS_ENV) can be used in any subsequent RUN command.
ENV LEPUS_ENV=/usr/local/lepus_env
ENV PYENV_ROOT=/usr/local/lepus_env/pyenv
ENV NVM_DIR=/usr/local/lepus_env/nvm
ENV PLATFORM_TOOLS_DIR=/usr/local/lepus_env/platform-tools
ENV NGINX_PATH=/usr/local/lepus_env/nginx/install/sbin
ENV PATH=/usr/local/lepus_env/pyenv/versions/lepus_env/bin:/usr/local/lepus_env/pyenv/bin:/usr/local/lepus_env/nvm/versions/node/v20.17.0/bin:/usr/local/lepus_env/platform-tools/platform-tools:/usr/local/lepus_env/nginx/install/sbin:$PATH

RUN mkdir -p $LEPUS_ENV && chmod 755 $LEPUS_ENV

# ========== 1. Install pyenv ==========
RUN curl https://pyenv.run | bash 

# ========== 2. Initialize pyenv and create Python virtual environment ==========
RUN bash -c '\
    eval "$(pyenv init --path)" && \
    eval "$(pyenv init -)" && \
    eval "$(pyenv virtualenv-init -)" && \
    pyenv install 3.12.0 && \
    pyenv virtualenv 3.12.0 lepus_env \
    '

# ========== 3. Download and extract platform-tools ==========
RUN mkdir -p $PLATFORM_TOOLS_DIR && \
    wget -q -P $PLATFORM_TOOLS_DIR https://dl.google.com/android/repository/platform-tools_r33.0.3-linux.zip && \
    unzip -q -o $PLATFORM_TOOLS_DIR/platform-tools_r33.0.3-linux.zip -d $PLATFORM_TOOLS_DIR && \
    rm $PLATFORM_TOOLS_DIR/platform-tools_r33.0.3-linux.zip

# ========== 4. Install Python dependencies ==========
COPY src/tools/requirements.txt /tmp/requirements.txt
RUN pip install --upgrade pip setuptools wheel && \
    pip install -r /tmp/requirements.txt && \
    rm /tmp/requirements.txt

# ========== 5. Install nvm ==========
RUN mkdir -p $NVM_DIR && \
    curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.5/install.sh | NVM_DIR=$NVM_DIR bash 

# ========== 6. Initialize nvm and install Node.js ==========
RUN bash -c '\
    . $NVM_DIR/nvm.sh && \
    nvm install 20.17.0 && \
    nvm use 20.17.0 && \
    npm config set registry https://artifactory.arm.com/artifactory/api/npm/mirrors.npmjs_org \
    '

# ========== 7. Compile and install nginx ==========
RUN bash -c '\
    NGINX_VERSION=1.25.4 && \
    NGINX_SRC_DIR=$LEPUS_ENV/nginx && \
    NGINX_INSTALL_DIR=$NGINX_SRC_DIR/install && \
    mkdir -p $NGINX_SRC_DIR $NGINX_INSTALL_DIR && \
    cd $NGINX_SRC_DIR && \
    wget -q http://nginx.org/download/nginx-$NGINX_VERSION.tar.gz && \
    tar xf nginx-$NGINX_VERSION.tar.gz && \
    cd nginx-$NGINX_VERSION && \
    ./configure --prefix=$NGINX_INSTALL_DIR > /dev/null && \
    make -s > /dev/null && \
    make -s install > /dev/null && \
    cd $LEPUS_ENV && \
    rm -rf nginx-$NGINX_VERSION nginx-$NGINX_VERSION.tar.gz \
    '

# ========== Final working directory ==========
RUN mkdir -p /home/workspace && chmod 1777 /home/workspace
WORKDIR /home/workspace

# ========== Verification ==========
RUN python --version && \
    node --version && \
    npm --version && \
    pyenv --version
