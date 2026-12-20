# 360-export-server

A self-hosted application for turning Insta360 X5 and X6 recordings into validated viewing copies for Immich and other media libraries. Scan a recordings folder, choose what to export, and assign the work to a local or remote worker.

| Artifact | Release platforms | Use it for |
| --- | --- | --- |
| Full Linux image | `linux/amd64` | Controller with a local GPU worker, mixed operation, or an external Linux worker. Includes the SDK, models, and media tools. |
| Slim Linux controller image | `linux/amd64`, `linux/arm64` | Controller with external workers. Includes the tools to validate, repair, and publish returned results. |
| Standalone Windows ZIP | Windows x64 | Native controller, web UI, and built-in GPU worker. Extract the ZIP and open **Start 360-export-server.cmd**. |
| Worker-only Windows ZIP | Windows x64 | External Windows GPU worker. Extract the ZIP and open **Start worker.cmd**. |

Get the [Compose and portable Windows downloads](https://github.com/0x464e/360-export-server/releases/latest) when the release is available. The [deployment guide](docs/deployment.md) covers prebuilt packages. See [building](docs/building.md) for builds from vendor SDK downloads and [releasing](docs/releasing.md) for maintainership.

## Configure an isolated library

Point the controller at a recordings folder and a destination with separate `library` and `staging` directories. Open the controller, sign in, and save setup. Select a ready recording and choose a worker. For a slim controller, first enroll a Linux or Windows worker under **Workers**.

The controller owns the catalog and final publication. Keep the recordings read-only and expose only the output `library` to Immich. See [media and operations](docs/operations.md) for eligible recordings, validation, profiles, and recovery.

## Project

- [Implementation status](docs/implementation-status.md) records tested paths and hardware.
- [Contributor guidance](AGENTS.md) covers repository conventions and private development notes.
- [MIT license](LICENSE) covers the project code. [Third-party notices](THIRD_PARTY_NOTICES.md) cover bundled dependencies.
