# Changelog

## [0.1.1](https://github.com/0x464e/360-export-server/compare/v0.1.0...v0.1.1) (2026-12-21)


### Continuous Integration

* Automate release builds and publication ([#4](https://github.com/0x464e/360-export-server/issues/4)) ([ca2f050](https://github.com/0x464e/360-export-server/commit/ca2f050925f398f3627e97cb02b8f29d80965eb5))
* Forward the protected SDK secret to release staging ([1a501f3](https://github.com/0x464e/360-export-server/commit/1a501f3bc048effa855064c664ea2fdf02290c22))

## 0.1.0 (2026-12-20)


### Features

* Add durable flat imports and authenticated workers ([600711a](https://github.com/0x464e/360-export-server/commit/600711a998fed92a2157acd24d71b7750c27735e))
* Add SDK stitching, media validation, and import recovery ([acd7f4f](https://github.com/0x464e/360-export-server/commit/acd7f4ff4085ca0cb37c5b6fd9c1a04bda5dc706))
* Add the import web interface and Compose deployment ([59eb346](https://github.com/0x464e/360-export-server/commit/59eb34604de9c86cd4c213ddbf238df5bd5134b2))
* Bundle the SDK in Linux and Windows packages ([4a13084](https://github.com/0x464e/360-export-server/commit/4a13084eb4f1e9fa64c84466149854993790e9ff))
* Ship a standalone portable Windows controller ([eaebe22](https://github.com/0x464e/360-export-server/commit/eaebe221b19a2b02bdbac0edd4397fdc27fc4f50))


### Bug Fixes

* **build:** Drain the portable controller after package validation ([8acf131](https://github.com/0x464e/360-export-server/commit/8acf131c751fc4b7038318361498038ebba84387))
* Bundle and verify Linux SDK models ([263e056](https://github.com/0x464e/360-export-server/commit/263e056aeedb005966eed38c76df3461069dea77))
* Isolate publication and protect manually managed outputs ([de693f9](https://github.com/0x464e/360-export-server/commit/de693f943b66f0a816fc2530f3924eea1d648469))
* Keep SDK probe failures visible in recording review ([2f988c9](https://github.com/0x464e/360-export-server/commit/2f988c9226904b04b39843528d71dbfa34e77bd5))
* Preserve the source manufacturer in panorama EXIF ([11b535f](https://github.com/0x464e/360-export-server/commit/11b535f008fb92100aa675fa83d9e6a46eb909a6))


### Performance Improvements

* **docker:** Reuse runtime layers and build caches ([8c3251e](https://github.com/0x464e/360-export-server/commit/8c3251e2498f169157d6342de5665c23c53b882e))


### Documentation

* Record Linux SDK rendering validation ([2fafb36](https://github.com/0x464e/360-export-server/commit/2fafb36a13caefee3def95c2ae18ab2078ddd898))
* Record Media SDK CPU rendering feasibility ([1369cdf](https://github.com/0x464e/360-export-server/commit/1369cdff8f0bff00a05331485cbc52730be99f95))
* Record playback and export quality observations ([e9c0d98](https://github.com/0x464e/360-export-server/commit/e9c0d98e5fe5120399343d996bc839930288206d))
* Record Windows and mixed worker validation ([5f25a52](https://github.com/0x464e/360-export-server/commit/5f25a529ad772450905aa77b48fd54818b2ab9e2))


### Miscellaneous Chores

* Bootstrap the project and exclude private development files ([6ec2246](https://github.com/0x464e/360-export-server/commit/6ec224608e7671f6f71e0c70fe586642ab5f29ef))


### Code Refactoring

* Remove legacy SDK setup and consolidate release docs ([2213b6c](https://github.com/0x464e/360-export-server/commit/2213b6c2aee62a19b9e95cdad3469b7c1a83a81a))


### Tests

* Validate slim controller packaging on Linux ARM64 ([1c26293](https://github.com/0x464e/360-export-server/commit/1c262930eb2128445a2b92551590f41ed7ef7a7c))


### Build System

* Compile the Windows bridge against the bundled SDK ([6eba122](https://github.com/0x464e/360-export-server/commit/6eba1225e9951376e054879c2bf1aba7a5866129))
* **docker:** Migrate slim controller to Alpine 3.23 ([0eed0ee](https://github.com/0x464e/360-export-server/commit/0eed0ee6d1966161685ec33dd67d5bdceccacd49))
* **docker:** Upgrade the controller to Alpine 3.25 ([083d71e](https://github.com/0x464e/360-export-server/commit/083d71e42426e4c7a9ec779a832cf34a2318c5b0))
* Package reviewed corresponding source for release assets ([fd7a7a4](https://github.com/0x464e/360-export-server/commit/fd7a7a492d83b2d6ad22090fbdc1ae5da9ea7e75))
* Pin SDK and Windows release inputs ([bfd3c22](https://github.com/0x464e/360-export-server/commit/bfd3c22f6538009b6a3a388870753bbd1dff904d))
* Use an Ubuntu runtime for GPU Compose deployments ([f9af9c7](https://github.com/0x464e/360-export-server/commit/f9af9c77d9bc0814f2a84155a42370ad7f49f2bf))


### Continuous Integration

* Configure Release Please for repository releases ([ed7b652](https://github.com/0x464e/360-export-server/commit/ed7b652be2af7f5e2ecf1d7cda8fca3b74953322))
* Register the manual release workflow on master ([681ec5e](https://github.com/0x464e/360-export-server/commit/681ec5e56199a929f669674b382a157108aa2326))
* Validate pull requests and stage reviewed releases ([e6ffa8c](https://github.com/0x464e/360-export-server/commit/e6ffa8c85163ef1663aeaadba06b93b0d5898fd7))
