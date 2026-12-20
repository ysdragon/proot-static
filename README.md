# proot static builds

Static [PRoot](https://proot-me.github.io/) binaries built by GitHub Actions
for every release.

## Supported architectures

- x86_64 (amd64) — built from upstream [proot-me/proot](https://github.com/proot-me/proot)
- aarch64 (arm64) — built from upstream [proot-me/proot](https://github.com/proot-me/proot)
- riscv64 — built from the [Jer6y/proot](https://github.com/Jer6y/proot) fork
  at a pinned commit, because upstream riscv64 support
  ([PR #375](https://github.com/proot-me/proot/pull/375)) is not merged yet.
  The fork is based on an older PRoot revision, so its riscv64 binary is not
  from the same source revision as the other two assets. The build applies a
  small include fix required by current compilers, recorded in `SOURCES`.
  Once PR #375 merges, riscv64 will move to upstream.

## Release assets

Each release publishes:

| Asset | Description |
|---|---|
| `proot-x86_64-static` | statically linked x86_64 PRoot |
| `proot-aarch64-static` | statically linked aarch64 PRoot |
| `proot-riscv64-static` | statically linked riscv64 PRoot |
| `SHA256SUMS` | SHA-256 checksums for the three binaries |
| `SOURCES` | repository, ref, commit, compiler, and talloc version for each binary |

The release notes also include a **Build sources** section naming the exact
source and commit for each binary. x86_64 and aarch64 are built from the
upstream tag matching the release tag (for example release `v5.5.0` uses
`proot-me/proot` `v5.5.0`).

## Verify downloads

```sh
sha256sum -c SHA256SUMS
```

If you only downloaded one binary, verify that line alone:

```sh
grep 'proot-x86_64-static' SHA256SUMS | sha256sum -c -
```

Downloaded binaries may not keep their executable bit, so make sure to
`chmod +x proot-<arch>-static` before using them.

Example usage:

```sh
chmod +x proot-x86_64-static
./proot-x86_64-static -r / /bin/true
```

## Build locally

Docker is required. The build runs inside an Ubuntu 26.04 container, uses
clang-23 from apt.llvm.org on amd64/arm64 (Ubuntu's clang on riscv64), and
builds talloc 2.6.0 statically from a pinned, checksum-verified tarball.
Building riscv64 on a non-riscv host also needs QEMU binfmt support
(`docker run --privileged --rm tonistiigi/binfmt --install riscv64`).

```sh
docker run --rm --platform linux/amd64 \
  -v "$PWD:/workspace" -w /workspace \
  ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd \
  bash ./scripts/build-proot.sh \
    --arch x86_64 --version 5.5.0 --source upstream --ref v5.5.0 --out dist
```

For aarch64 use `--platform linux/arm64 --arch aarch64`; for riscv64 use
`--platform linux/riscv64 --arch riscv64 --source riscv --ref
43b61ac308b41442cacd5eb045f0a06b47317e0d` — see the exact command in
`.github/workflows/release.yml`. The script writes
`dist/proot-<arch>-static` and `dist/proot-<arch>-static.source`.

## License

The build scripts, workflow, and documentation in this repository are
licensed under the [MIT License](LICENSE), copyright © 2026 Youssef Saeed.

PRoot itself — and therefore the binaries published in releases — is licensed
under the [GNU General Public License, version 2 or later](LICENSE-GPL-2.0).
See the [upstream PRoot license](https://github.com/proot-me/proot/blob/master/COPYING)
for details. The riscv64 fork is distributed under the same GPL terms.
