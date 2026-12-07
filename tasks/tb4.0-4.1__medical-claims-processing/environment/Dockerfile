FROM python:3.13-slim
RUN mkdir -p /proofs /task/v1
SHELL ["/bin/bash", "-c"]
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y curl bash nodejs npm ripgrep
RUN set -euo pipefail; export NVM_NODEJS_ORG_MIRROR=https://nodejs.org/dist; \
    curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.2/install.sh | bash && \
    export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && \
    nvm install 22 && nvm alias default 22 && \
    npm install -g @openai/codex@0.173.0 && \
    codex --version | grep -F "0.173.0"
CMD ["sleep", "infinity"]
