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
