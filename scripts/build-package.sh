#!/usr/bin/env bash
#
# Build a deployable function package: proxy source + vendored dependencies.
#
# Neither AWS Lambda nor Azure Functions (with SCM_DO_BUILD_DURING_DEPLOYMENT=0)
# installs requirements.txt for us, so dependencies have to be in the zip. Only
# GCP's buildpack installs them at deploy time, which is why the GCP module does
# not call this script.
#
# Usage:
#   build-package.sh SOURCE_DIR BUILD_DIR REQUIREMENTS PYTHON_VERSION [DEPS_SUBDIR]
#
#   SOURCE_DIR     directory holding the proxy source
#   BUILD_DIR      staging directory to (re)create; becomes the zip contents
#   REQUIREMENTS   requirements file to install, relative to SOURCE_DIR, or the
#                  literal "none" to stage the source without vendoring deps
#                  (GCP's buildpack installs them at deploy time)
#   PYTHON_VERSION target interpreter version, e.g. 3.12
#   DEPS_SUBDIR    where to install packages inside BUILD_DIR (default: root)

set -euo pipefail

SOURCE_DIR="${1:?source dir required}"
BUILD_DIR="${2:?build dir required}"
REQUIREMENTS="${3:?requirements file required, or \"none\"}"
PYTHON_VERSION="${4:?python version required}"
DEPS_SUBDIR="${5:-.}"

PYTHON_BIN="${PYTHON_BIN:-python3}"

rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}/${DEPS_SUBDIR}"

# Copy source, then strip build artefacts so the zip hash is a function of the
# source alone and does not flap because someone ran the tests locally.
cp -R "${SOURCE_DIR}/." "${BUILD_DIR}/"
find "${BUILD_DIR}" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "${BUILD_DIR}" -name '*.py[co]' -type f -delete

if [[ "${REQUIREMENTS}" == "none" ]]; then
  echo "Staged ${BUILD_DIR} (source only, deps installed at deploy time)"
  exit 0
fi

# --platform/--only-binary keeps the package correct when building on macOS for
# a Linux runtime; pure-Python wheels still resolve.
"${PYTHON_BIN}" -m pip install \
  --requirement "${SOURCE_DIR}/${REQUIREMENTS}" \
  --target "${BUILD_DIR}/${DEPS_SUBDIR}" \
  --python-version "${PYTHON_VERSION}" \
  --platform manylinux2014_x86_64 \
  --only-binary=:all: \
  --implementation cp \
  --upgrade \
  --quiet

find "${BUILD_DIR}" -name '__pycache__' -type d -prune -exec rm -rf {} +

echo "Built ${BUILD_DIR} (python ${PYTHON_VERSION}, deps in ${DEPS_SUBDIR})"
