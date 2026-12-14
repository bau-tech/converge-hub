# Converge Hub

**This is a fork of [Speckle Server](https://github.com/specklesystems/speckle-server)**, maintained independently by [bau-tech](https://github.com/bau-tech). It is not affiliated with, endorsed by or supported by Speckle (AEC Systems Ltd.). For the original project, its documentation and its community, go to the upstream repository.

The fork is based on upstream commit [`51d43b91c`](https://github.com/specklesystems/speckle-server/commit/51d43b91c) (15 June 2026).

## What this fork changes

A side-by-side comparison of the two deployments, including what is not compatible, is in [`COMPARISON.md`](COMPARISON.md). In short:

- **More file types can be uploaded** (`packages/fileimport-service`):
  - Revit `.rvt`, experimental, read with [rvt-rs](https://github.com/DrunkOnJava/rvt-rs) without Revit;
  - SketchUp `.skp`, read with [OpenSKP](https://github.com/iamahsanmehmood/openskp);
  - Rhino `.3dm`, read with [rhino3dm](https://github.com/mcneel/rhino3dm);
  - `.ifczip`.
- **IFC uploads use Speckle's current IFC converter**, `speckleifc` as shipped in specklepy 2026.8.1, through the legacy file import path.
- **BCF**: viewer comments are stored as BCF 3.0 topics, comments and viewpoints, with editing in the viewer, assignment notifications, and import and export of `.bcf` / `.bcfzip` archives.
- **Deployment**: `install.sh` builds and runs everything on a single host with Docker Compose; see [Run it](#run-it).

The importers are listed, with what each one reads and produces, under [Importers in `packages/fileimport-service/README.md`](packages/fileimport-service/README.md#importers).

## Run it

No Docker images are published for this fork; `install.sh` builds them on your machine and starts the server.

You need a Linux machine with [Docker Engine](https://docs.docker.com/engine/install/) and its Compose plugin (2.24 or newer), about 8 GB of memory and 30 GB of free disk.

```bash
git clone https://github.com/bau-tech/converge-hub.git
cd converge-hub
./install.sh
```

The script asks for the address people will open in their browser and for the port to listen on, writes an `.env` file with freshly generated secrets, builds the images, starts the services and waits until the server answers. The first build takes a long time, 30 minutes or more, because the Revit reader and the web frontend are compiled from source. When it finishes, open the address and register: the first account becomes the server administrator.

To run it without questions: `./install.sh --url http://192.168.1.20:8080 --port 8080 --yes`.

| Command | What it does |
| --- | --- |
| `./install.sh` | First install. Run it again after updating the code to rebuild and restart; the existing `.env` and all data are kept. |
| `./install.sh status` | Shows the services. |
| `./install.sh logs [service]` | Follows the logs, of one service if you name it. |
| `./install.sh stop` / `start` | Stops or starts everything. Data is kept. |

Things to know:

- **HTTPS.** The server itself speaks plain HTTP. For an `https://` address, put a reverse proxy that handles TLS in front of it and let it forward to the port you chose, websockets included.
- **Data** lives in three Docker volumes: `xspeckle_postgres-data`, `xspeckle_minio-data` and `xspeckle_redis-data`. Back up the first two.
- **Only the web port is open.** The database, cache and object storage are reachable from the other containers only.
- **Object storage** is MinIO, pulled as `cgr.dev/chainguard/minio`. To use another MinIO image, set `MINIO_IMAGE` in `.env`.
- **Your own changes** to the Compose setup go in a `docker-compose.local.yml` next to the other files; the script picks it up and git ignores it.
- **Email** is not configured, so the server sends no invitations or password resets until you add the `EMAIL_*` settings described in Speckle's documentation.

## Licence

The licensing is that of upstream and is set out in [`LICENSE`](LICENSE): Apache License 2.0, except for `packages/server/modules/workspaces` and `packages/server/modules/gatekeeper`, which are under the Speckle Enterprise Edition licence. This fork does not modify those two directories. The fork's own changes are published under the Apache License 2.0.

Third-party material added by the fork is listed in [`packages/fileimport-service/src/rvt/steel/THIRD_PARTY_NOTICES.md`](packages/fileimport-service/src/rvt/steel/THIRD_PARTY_NOTICES.md) and [`packages/frontend-2/THIRD_PARTY_NOTICES.md`](packages/frontend-2/THIRD_PARTY_NOTICES.md).

Speckle is a trademark of AEC Systems Ltd.; Revit, SketchUp, Rhino and BCF are trademarks of their respective owners.

The upstream README follows.

---

<h1 align="center">
  <img src="https://user-images.githubusercontent.com/2679513/131189167-18ea5fe1-c578-47f6-9785-3748178e4312.png" width="150px"/><br/>
  Speckle | Server
</h1>

<p align="center"><a href="https://twitter.com/SpeckleSystems"><img src="https://img.shields.io/twitter/follow/SpeckleSystems?style=social" alt="Twitter Follow"></a> <a href="https://speckle.community"><img src="https://img.shields.io/discourse/users?server=https%3A%2F%2Fspeckle.community&amp;style=flat-square&amp;logo=discourse&amp;logoColor=white" alt="Community forum users"></a> <a href="https://speckle.systems"><img src="https://img.shields.io/badge/https://-speckle.systems-royalblue?style=flat-square" alt="website"></a> <a href="https://docs.speckle.systems/developers/server/introduction"><img src="https://img.shields.io/badge/docs-docs.speckle.systems-orange?style=flat-square&amp;logo=read-the-docs&amp;logoColor=white" alt="docs"></a></p>

> Speckle is the first AEC data hub that connects with your favorite AEC tools. Speckle exists to overcome the challenges of working in a fragmented industry where communication, creative workflows, and the exchange of data are often hindered by siloed software and processes. It is here to make the industry better.

<h3 align="center">
    Server and Web packages
</h3>

<p align="center">
<a href="https://codecov.io/gh/specklesystems/speckle-server">
<img src="https://codecov.io/gh/specklesystems/speckle-server/branch/master/graph/badge.svg" alt="codecov">
</a>
<a href="https://dl.circleci.com/status-badge/redirect/gh/specklesystems/speckle-server/tree/main">
<img src="https://dl.circleci.com/status-badge/img/gh/specklesystems/speckle-server/tree/main.svg?style=svg" alt="CircleCI">
</a>
</p>

# Repo structure

This monorepo is the home of the Speckle v2 web packages:

- [`packages/server`](https://github.com/specklesystems/speckle-server/blob/main/packages/server): the Server, a nodejs app.
- [`packages/frontend-2`](https://github.com/specklesystems/speckle-server/blob/main/packages/frontend-2): the Frontend, a Nuxt/Vue app.
- [`packages/viewer`](https://github.com/specklesystems/speckle-server/blob/main/packages/viewer): a threejs extension that allows you to display 3D data [![npm version](https://camo.githubusercontent.com/dc69232cc57b77de6554e752dd6dfc60ca0ecdfbe91bdfcbf7c7531a511ec200/68747470733a2f2f62616467652e667572792e696f2f6a732f253430737065636b6c652532467669657765722e737667)](https://www.npmjs.com/package/@speckle/viewer)
- [`packages/objectloader`](https://github.com/specklesystems/speckle-server/blob/main/packages/objectloader): a small js utility class that helps you stream an object and all its sub-components from the Speckle Server API. [![npm version](https://camo.githubusercontent.com/4d4f1e38ce50aaf11b4a3ad8e01ce3eaaa561dc5fd08febbae556f52f1d41097/68747470733a2f2f62616467652e667572792e696f2f6a732f253430737065636b6c652532466f626a6563746c6f616465722e737667)](https://www.npmjs.com/package/@speckle/objectloader)
- [`packages/preview-service`](https://github.com/specklesystems/speckle-server/blob/main/packages/preview-service): generates object previews for Speckle Objects headlessly. This package is meant to be called on by the server.
- [`packages/webhook-service`](https://github.com/specklesystems/speckle-server/tree/main/packages/webhook-service): making external webhook calls
- [`packages/fileimport-service`](https://github.com/specklesystems/speckle-server/tree/main/packages/fileimport-service): parsing and importing files

## Other repos

Make sure to also check and ⭐️ these other Speckle repositories:

- [`speckle-sharp-connectors`](https://github.com/specklesystems/speckle-sharp-connectors): .NET connectors and desktop UI
- [`speckle-sharp-sdk`](https://github.com/specklesystems/speckle-sharp-sdk): .NET SDK, tests, and Objects
- [`specklepy`](https://github.com/specklesystems/specklepy): Python SDK 🐍
- [`speckle-sketchup`](https://github.com/specklesystems/speckle-sketchup): Sketchup connector
- [`speckle-excel`](https://github.com/specklesystems/speckle-excel): Excel connector
- [`speckle-unity`](https://github.com/specklesystems/speckle-unity): Unity 3D connector
- [`speckle-blender`](https://github.com/specklesystems/speckle-blender): Blender connector
- [`speckle-unreal`](https://github.com/specklesystems/speckle-unreal): Unreal Engine connector
- [`speckle-qgis`](https://github.com/specklesystems/speckle-qgis): QGIS connector
- [`speckle-powerbi`](https://github.com/specklesystems/speckle-powerbi): PowerBi connector
- and more [connectors & tooling](https://github.com/specklesystems/)!

# Developing and Debugging

Have you checked our [dev docs](https://docs.speckle.systems/developers/server/introduction)?

We have a detailed section on [deploying a Speckle server](https://docs.speckle.systems/developers/server/deployment-options). To get started with local development, see the [Local development environment](https://docs.speckle.systems/developers/server/development/setup) page.

## TL;DR;

We're using yarn and its workspaces functionalities to manage the monorepo.
Make sure you are using [Node](https://nodejs.org/en) version 22.
To get started, run:

1. `corepack enable`
1. `yarn`
1. `yarn build:public`
1. `yarn build`

After this, you can use the scripts in the individual packages or run them all in dev mode:

- `yarn dev`

For development you'll also want to run `yarn dev:docker:up` which will start up the docker containers you will need
to be able to run the apps on your machine.

## IDE

The suggested IDE for working in this repo is VSCode, because the repo has special configs to improve the DX there (auto-format & auto-lint, recommended extensions etc.).

This repository relies on [VSCode multi-root workspaces](https://code.visualstudio.com/docs/editor/multi-root-workspaces), so for the best DX and proper formatting/linting make sure you open the project using the `workspace.code-workspace` file instead of just opening the folder in VSCode.

### Proper TypeScript Support

To get proper TS support in standard TS files as well as Vue files, we rely on the **Volar** VSCode extension - not **Vetur**! When you open the workspace for the very first time, VSCode should already prompt you to install this extension.
The default Volar setup can be quite resource intensive, however, because there end up being standard TS Language Server instances running as well as Vue TS Language server instances. To resolve this issue we rely on Volar's [Take Over Mode](https://github.com/johnsoncodehk/volar/discussions/471).

Essentially, ensure you have **Volar** enabled, and the built in **TypeScript and JavaScript Language Features** extension disabled (for this workspace)!

## Useful containers

### Maildev

We have a [Maildev](https://github.com/maildev/maildev) container available that you can use to see all e-mails sent out from the app. Make sure your `server` .env file is configured properly to use it:

```bash
EMAIL=true
EMAIL_FROM="no-reply@example.org"
EMAIL_HOST="localhost"
EMAIL_PORT="1025"
```

The web portal is available at `localhost:1080` and it's listening for mail on port `1025`.

### Minio (S3 storage)

Default credentials are: `minioadmin:minioadmin`
Main storage Web UI: [http://localhost:9001/](http://localhost:9001/)
Region1 storage Web UI: [http://localhost:9021/](http://localhost:9021/)

You can use the web UI to validate uploaded blobs

# Contributing

Please make sure you read the [contribution guidelines](https://github.com/specklesystems/speckle-server/blob/main/CONTRIBUTING.md) for an overview of the best practices we try to follow.

When pushing commits to this repo, please follow the following guidelines:

- When ready to commit, run `$ yarn cz` & follow the prompts.

When committing to git, an automated script will run. This will check that your commit conforms to Speckle's guidelines.

- To enable additional checks, you may wish to _optionally_ install the following:
  - [`pre-commit`](https://pre-commit.com/#install)
  - [`hadolint`](https://github.com/hadolint/hadolint#install)
  - [`shellcheck`](https://github.com/koalaman/shellcheck#installing)
  - [`helm`](https://helm.sh/docs/intro/install/)
  - [`circleci`](https://circleci.com/docs/local-cli)
  - [`ggshield`](https://github.com/GitGuardian/ggshield#installation)
- Please note that these additional checks will be run by Speckle's automated CI environment and non-conformances, if any, may prevent your Pull Request from being merged.
- Please use the name of the package as the scope of your commit.
- Note that `ggshield` requires you to [register an account](https://dashboard.gitguardian.com/auth/signup) and then [authorise with GitGuardian](https://github.com/GitGuardian/ggshield#initial-setup) before it can be used: `ggshield auth login`
- Then run to enable pre-commit. This will run on every commit you make:

  ```bash
  pre-commit install
  ```

# Security

For any security vulnerabilities or concerns, please contact us directly at security[at]speckle.systems.

# License

Unless otherwise described, the code in this repository is licensed under the Apache-2.0 License. Please note that some modules, extensions or code herein might be otherwise licensed. This is indicated either in the root of the containing folder under a different license file, or in the respective file's header. If you have any questions, don't hesitate to get in touch with us via [email](mailto:hello@speckle.systems).
