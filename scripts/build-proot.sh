#!/usr/bin/env bash
# Build a static PRoot binary inside an Ubuntu 26.04 container.
#
# Examples:
#   ./scripts/build-proot.sh --arch x86_64 --version 5.5.0 \
#     --source upstream --ref v5.5.0 --out dist
#   ./scripts/build-proot.sh --arch riscv64 --version 5.5.0 \
#     --source riscv --ref 43b61ac308b41442cacd5eb045f0a06b47317e0d --out dist

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TALLOC_VERSION=2.6.0
TALLOC_URL="https://download.samba.org/pub/talloc/talloc-$TALLOC_VERSION.tar.gz"
TALLOC_SHA256=26e4cfaaf37ef924b453079fcc08ef5deb612caf6579b11fe29ebedd6f60d93d
LLVM_VERSION=23

die() {
	printf 'error: %s\n' "$*" >&2
	exit 1
}

usage() {
	cat <<'EOF'
Usage: build-proot.sh --arch ARCH --version VERSION --source SOURCE --ref REF [--out DIR]

  --arch     x86_64 | aarch64 | riscv64
  --version  Release version without the leading v (e.g. 5.5.0)
  --source   upstream | riscv
  --ref      Upstream tag (e.g. v5.5.0) or riscv fork commit SHA
  --out      Output directory (default: dist)
EOF
}

ARCH=
RELEASE_VERSION=
SOURCE=
REF=
OUT=dist

while [ $# -gt 0 ]; do
	case "$1" in
		--arch) ARCH=${2:-}; shift 2 ;;
		--version) RELEASE_VERSION=${2:-}; shift 2 ;;
		--source) SOURCE=${2:-}; shift 2 ;;
		--ref) REF=${2:-}; shift 2 ;;
		--out) OUT=${2:-}; shift 2 ;;
		-h|--help) usage; exit 0 ;;
		*) die "unknown argument: $1" ;;
	esac
done

[ -n "$ARCH" ] || die "--arch is required"
[ -n "$RELEASE_VERSION" ] || die "--version is required"
[ -n "$SOURCE" ] || die "--source is required"
[ -n "$REF" ] || die "--ref is required"
[ "$(id -u)" -eq 0 ] || die "must run as root (apt-get is required)"

case "$ARCH" in
	x86_64|aarch64)
		[ "$SOURCE" = upstream ] || die "$ARCH must use --source upstream"
		;;
	riscv64)
		[ "$SOURCE" = riscv ] || die "riscv64 must use --source riscv"
		;;
	*) die "unsupported arch: $ARCH" ;;
esac

case "$SOURCE" in
	upstream) REPO=https://github.com/proot-me/proot ;;
	riscv) REPO=https://github.com/Jer6y/proot ;;
esac

mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
	build-essential pkg-config git ca-certificates curl python3 file binutils >/dev/null

# apt.llvm.org publishes amd64 and arm64 packages only. Use the newest clang
# where it is available and Ubuntu's clang on riscv64.
if [ "$ARCH" = riscv64 ]; then
	apt-get install -y -qq --no-install-recommends clang >/dev/null
	CC=clang
else
	VERSION_CODENAME=$(sed -n 's/^VERSION_CODENAME=//p' /etc/os-release)
	case "${VERSION_CODENAME:-}" in
		resolute|noble) ;;
		*) die "unsupported Ubuntu release for apt.llvm.org: ${VERSION_CODENAME:-unknown}" ;;
	esac

	install -d -m 0755 /etc/apt/keyrings
	curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key \
		-o /etc/apt/keyrings/llvm.asc
	printf 'deb [signed-by=/etc/apt/keyrings/llvm.asc] https://apt.llvm.org/%s/ llvm-toolchain-%s-%s main\n' \
		"$VERSION_CODENAME" "$VERSION_CODENAME" "$LLVM_VERSION" \
		> /etc/apt/sources.list.d/llvm.list
	apt-get update -qq
	apt-get install -y -qq --no-install-recommends "clang-$LLVM_VERSION" >/dev/null
	CC="clang-$LLVM_VERSION"
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
SRC="$WORK/src"

# Ubuntu 26.04's libtalloc-dev no longer ships libtalloc.a, so build talloc
# statically from a pinned source tarball.
TALLOC_PREFIX="$WORK/talloc-prefix"
curl -fsSL "$TALLOC_URL" -o "$WORK/talloc.tar.gz"
printf '%s  %s\n' "$TALLOC_SHA256" "$WORK/talloc.tar.gz" | sha256sum -c - >/dev/null
tar -C "$WORK" -xzf "$WORK/talloc.tar.gz"

if ! (
	cd "$WORK/talloc-$TALLOC_VERSION"
	CC="$CC" ./configure --prefix="$TALLOC_PREFIX" --disable-python
	make -j"$(nproc)"
	make install
	rm -f "$TALLOC_PREFIX"/lib/libtalloc.so*
	cd bin/default
	"$CC" -O2 -g -D_GNU_SOURCE=1 -D_XOPEN_SOURCE_EXTENDED=1 \
		-D__STDC_WANT_LIB_EXT1__=1 \
		-I. -I../.. -I../../lib/replace \
		-c ../../talloc.c -o talloc-static.o
	ar rcs "$TALLOC_PREFIX/lib/libtalloc.a" talloc-static.o
) >"$WORK/talloc.log" 2>&1; then
	cat "$WORK/talloc.log" >&2
	die "talloc build failed"
fi

export PKG_CONFIG_PATH="$TALLOC_PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
# The riscv fork skips pkg-config --cflags talloc when ARCH=riscv64, so make
# the private talloc headers visible to every compiler invocation.
export CPATH="$TALLOC_PREFIX/include${CPATH:+:$CPATH}"

if [ "$SOURCE" = upstream ]; then
	git clone --quiet --depth 1 --branch "$REF" "$REPO" "$SRC"
else
	git clone --quiet --depth 1 "$REPO" "$SRC"
	if [ "$(git -C "$SRC" rev-parse HEAD)" != "$REF" ]; then
		git -C "$SRC" fetch --quiet --depth 1 origin "$REF"
		git -C "$SRC" checkout --quiet FETCH_HEAD
	fi
fi

COMMIT=$(git -C "$SRC" rev-parse HEAD)
SHORT_COMMIT=$(printf '%s' "$COMMIT" | cut -c 1-8)

PATCHES=
if [ "$SOURCE" = riscv ]; then
	# The fork dropped an include that current compilers require; without it
	# peek_word() is implicitly declared as returning int on 64-bit targets.
	patch_file="$SCRIPT_DIR/patches/riscv64-tracee-mem-include.patch"
	[ -f "$patch_file" ] || die "missing patch: $patch_file"
	git -C "$SRC" apply "$patch_file"
	PATCHES=riscv64-tracee-mem-include.patch
fi

if [ "$SOURCE" = upstream ]; then
	make -C "$SRC/src" clean loader.elf build.h WITHOUT_PYTHON=1 CC="$CC"
	if [ "$ARCH" = x86_64 ]; then
		make -C "$SRC/src" loader-m32.elf WITHOUT_PYTHON=1 CC="$CC"
	fi
	LDFLAGS=-static make -C "$SRC/src" proot WITHOUT_PYTHON=1 CC="$CC"
else
	make -C "$SRC/src" clean loader.elf build.h \
		HAS_SWIG= HAS_PYTHON_CONFIG= ARCH=riscv64 \
		GIT_VERSION="v$RELEASE_VERSION-riscv" GIT_COMMIT="$SHORT_COMMIT" CC="$CC"
	LDFLAGS=-static make -C "$SRC/src" proot \
		HAS_SWIG= HAS_PYTHON_CONFIG= ARCH=riscv64 \
		GIT_VERSION="v$RELEASE_VERSION-riscv" GIT_COMMIT="$SHORT_COMMIT" CC="$CC"
fi

strip "$SRC/src/proot"

case "$(file -b "$SRC/src/proot")" in
	*"statically linked"*|*"static-pie linked"*) ;;
	*) die "proot is not statically linked" ;;
esac

if readelf -d "$SRC/src/proot" 2>/dev/null | grep -q 'NEEDED'; then
	die "proot still has dynamic dependencies"
fi

VERSION_OUT=$("$SRC/src/proot" --version)
BUILT_VERSION=$(printf '%s\n' "$VERSION_OUT" \
	| grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+[^[:space:]]*' | head -n1 || true)
printf 'built version: %s\n' "$BUILT_VERSION"

case "$SOURCE" in
	upstream)
		case "$BUILT_VERSION" in
			"v$RELEASE_VERSION"|"v$RELEASE_VERSION"-*) ;;
			*) die "unexpected version: $BUILT_VERSION" ;;
		esac
		;;
	riscv)
		case "$BUILT_VERSION" in
			"v$RELEASE_VERSION-riscv-$SHORT_COMMIT") ;;
			*) die "unexpected version: $BUILT_VERSION (expected v$RELEASE_VERSION-riscv-$SHORT_COMMIT)" ;;
		esac
		;;
esac

CC_VERSION=$("$CC" --version | head -n1)

install -m 0755 "$SRC/src/proot" "$OUT/proot-$ARCH-static"
cat > "$OUT/proot-$ARCH-static.source" <<EOF
asset=proot-$ARCH-static
repo=$REPO
ref=$REF
commit=$COMMIT
compiler=$CC_VERSION
talloc=$TALLOC_VERSION
EOF
if [ -n "$PATCHES" ]; then
	printf 'patches=%s\n' "$PATCHES" >> "$OUT/proot-$ARCH-static.source"
fi

printf 'wrote %s\n' "$OUT/proot-$ARCH-static"
