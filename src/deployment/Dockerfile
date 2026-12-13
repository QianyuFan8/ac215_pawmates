# Deployment toolbox: gcloud, ssh, Pulumi and kubectl in one container, so nobody installs them locally.
#   docker compose run --rm --service-ports deployment
# then inside:  gcloud auth login ; bash src/deployment/create_vm.sh <name> ; bash src/deployment/ssh_vm.sh <name>
#               Kubernetes: see DEPLOY_K8S.md (pulumi up in src/deployment/k8s)
# build context = repo root. Multi-arch (python:3.11-slim), so it runs natively on Apple-silicon Macs.
FROM python:3.11-slim
ARG GCLOUD_VERSION=589.0.0-0
# kubectl and the GKE auth plugin come from the same Google apt repository as gcloud, pinned to the same release
RUN apt-get update && apt-get install -y --no-install-recommends curl gnupg ca-certificates openssh-client git \
 && curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg | gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
      > /etc/apt/sources.list.d/google-cloud-sdk.list \
 && apt-get update && apt-get install -y --no-install-recommends google-cloud-cli=${GCLOUD_VERSION} \
      google-cloud-cli-gke-gcloud-auth-plugin=${GCLOUD_VERSION} kubectl \
 && rm -rf /var/lib/apt/lists/*
# Pulumi CLI, the same version as the Python SDK pinned in pyproject.toml (the two must agree)
ARG PULUMI_VERSION=3.280.0
ARG TARGETARCH
RUN case "${TARGETARCH:-amd64}" in arm64) a=arm64 ;; *) a=x64 ;; esac \
 && curl -fsSL "https://get.pulumi.com/releases/sdk/pulumi-v${PULUMI_VERSION}-linux-${a}.tar.gz" | tar -xz -C /opt \
 && ln -s /opt/pulumi/pulumi* /usr/local/bin/ && pulumi version
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /opt/deployment
COPY src/deployment/pyproject.toml src/deployment/uv.lock ./
RUN uv sync --frozen --no-dev
COPY src/deployment/*.sh ./
ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
# the repo is mounted at /app (scripts); ssh tunnels bind 0.0.0.0 so `--service-ports` reaches the laptop.
# USE_GKE_GCLOUD_AUTH_PLUGIN: kubectl authenticates to GKE through gcloud, with the signed-in account
ENV FORWARD_BIND=0.0.0.0 CLOUDSDK_CORE_DISABLE_PROMPTS=0 USE_GKE_GCLOUD_AUTH_PLUGIN=True
WORKDIR /app
CMD ["bash"]
