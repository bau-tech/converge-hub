ARG NODE_ENV=production

FROM mcr.microsoft.com/dotnet/sdk:8.0-noble@sha256:59d7b5f3bff2318735c6f2dd95bb6a05908665f72dd25bfaf934ba78b3c4eae9 AS dotnet-build-stage
WORKDIR /app
COPY packages/fileimport-service/src/ifc-dotnet .
RUN dotnet publish ifc-converter.csproj -c Release -o output/

# Builds RvtIO (github.com/IOExtend/RvtIO, MIT), the .NET command line tool
# src/rvt/import_file.py runs to read .rvt files without Revit and export
# them to IFC4. Built from a pinned upstream commit (tag v0.9.0) instead of
# downloading its release zip, so what runs is what the pinned source builds.
# RvtIO's global.json asks for the .NET 10 SDK; the CLI also targets net8.0,
# which is what the runtime stage below has, so that is the one published.
# Only the published output reaches the runtime image.
FROM mcr.microsoft.com/dotnet/sdk:10.0-noble AS rvtio-build-stage
WORKDIR /build

# hadolint ignore=DL3008
RUN apt-get update -y \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y \
     --no-install-recommends \
     ca-certificates \
     git \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

ARG RVTIO_GIT_URL=https://github.com/IOExtend/RvtIO.git
ARG RVTIO_REVISION=a713dbd9eefaefc68643c075d744333758d049cb
RUN git init -q . \
    && git remote add origin ${RVTIO_GIT_URL} \
    && git fetch -q --depth 1 origin ${RVTIO_REVISION} \
    && git checkout -q FETCH_HEAD
RUN dotnet publish src/RvtIO.Cli/RvtIO.Cli.csproj -c Release -f net8.0 -o /out \
    && test -f /out/RvtIO.Cli.dll

# Builds NwcIO (github.com/IOExtend/NwcIO, MIT), the .NET command line tool
# src/nwc/import_file.py runs to read Navisworks .nwc/.nwd/.nwf files without
# Navisworks. Pinned to a commit (tag v0.21.0), published for net8.0. Its
# global.json names an exact SDK feature band; we build with whichever .NET 10
# SDK the base image has, so it is dropped. Same shape as rvtio-build-stage.
FROM mcr.microsoft.com/dotnet/sdk:10.0-noble AS nwcio-build-stage
WORKDIR /build

# hadolint ignore=DL3008
RUN apt-get update -y \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y \
     --no-install-recommends \
     ca-certificates \
     git \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

ARG NWCIO_GIT_URL=https://github.com/IOExtend/NwcIO.git
ARG NWCIO_REVISION=421d248c1b3a3079d2a93604f07df0b0c8ee5155
RUN git init -q . \
    && git remote add origin ${NWCIO_GIT_URL} \
    && git fetch -q --depth 1 origin ${NWCIO_REVISION} \
    && git checkout -q FETCH_HEAD \
    && rm -f global.json
RUN dotnet publish src/NwcIO.Cli/NwcIO.Cli.csproj -c Release -f net8.0 -o /out \
    && test -f /out/NwcIO.Cli.dll

FROM mcr.microsoft.com/dotnet/runtime:8.0-noble AS runtime
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

WORKDIR /speckle-server

# configure tini
ARG TINI_VERSION=v0.19.0

# hadolint ignore=DL3008
RUN apt-get update -y \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y \
     --no-install-recommends \
     ca-certificates \
     curl \
     gosu \
    && curl -fsSL https://github.com/krallin/tini/releases/download/${TINI_VERSION}/tini -o /usr/bin/tini \
    && chmod +x /usr/bin/tini \
    && curl -fsSL https://deb.nodesource.com/setup_22.x -o nodesource_setup.sh \
    && gosu root:root bash nodesource_setup.sh \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y \
     --no-install-recommends \
     nodejs \
    && npm install -g corepack@0.30.0 \
    && corepack enable \
    && DEBIAN_FRONTEND=noninteractive apt-get remove curl -y \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# download yarn dependencies for building shared libraries
COPY .yarnrc.yml .
COPY .yarn ./.yarn
COPY package.json yarn.lock ./

COPY packages/frontend-2/type-augmentations/stubs packages/frontend-2/type-augmentations/stubs/
COPY packages/shared/package.json packages/shared/
COPY packages/fileimport-service/package.json packages/fileimport-service/

RUN PUPPETEER_SKIP_DOWNLOAD=true PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 yarn workspaces focus --all

# build shared libraries
COPY packages/shared packages/shared/
COPY packages/fileimport-service packages/fileimport-service/
RUN yarn workspaces foreach -Wt run build

# Install python virtual env and python dependencies
RUN apt-get update -y \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y \
     --no-install-recommends \
     python3.12 \
     python3-pip \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

COPY packages/fileimport-service/requirements.txt /speckle-server/
RUN pip install --break-system-packages --disable-pip-version-check --no-cache-dir --requirement /speckle-server/requirements.txt

# Consume the ARG from the global scope
ARG NODE_ENV
ENV NODE_ENV=${NODE_ENV}
ARG NODE_BINARY_PATH=/usr/bin/node
ENV NODE_BINARY_PATH=${NODE_BINARY_PATH}
ARG PYTHON_BINARY_PATH=/usr/bin/python3
ENV PYTHON_BINARY_PATH=${PYTHON_BINARY_PATH}
ARG DOTNET_BINARY_PATH=/usr/bin/dotnet
ENV DOTNET_BINARY_PATH=${DOTNET_BINARY_PATH}

# RvtIO, published in rvtio-build-stage above; run by src/rvt/import_file.py
COPY --link --from=rvtio-build-stage /out packages/fileimport-service/src/rvt/rvtio
ENV RVTIO_DLL_PATH='/speckle-server/packages/fileimport-service/src/rvt/rvtio/RvtIO.Cli.dll'

# NwcIO, published in nwcio-build-stage above; run by src/nwc/import_file.py
COPY --link --from=nwcio-build-stage /out packages/fileimport-service/src/nwc/nwcio
ENV NWCIO_DLL_PATH='/speckle-server/packages/fileimport-service/src/nwc/nwcio/NwcIO.Cli.dll'

COPY --link --from=dotnet-build-stage /app/output packages/fileimport-service/src/ifc-dotnet
ENV IFC_DOTNET_DLL_PATH='/speckle-server/packages/fileimport-service/src/ifc-dotnet/ifc-converter.dll'

WORKDIR /speckle-server/packages/fileimport-service

ENTRYPOINT [ "tini", "--", "node", "--loader=./dist/src/aliasLoader.js", "bin/www.js"]
