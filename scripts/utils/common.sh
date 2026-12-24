#!/usr/bin/env bash

# Colors for terminal output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m' # No Color

# These would send a script to another database or Vercel project than the one it names
unset ${!PG*} VERCEL_ORG_ID VERCEL_PROJECT_ID NOW_ORG_ID NOW_PROJECT_ID

# Function to print success messages
echo_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

# Function to print error messages
echo_error() {
    echo -e "${RED}✗ $1${NC}"
}

echo_warning() {
    echo -e "${YELLOW}⚠ $1${NC}"
}

# Function to print section headers
print_header() {
  echo "====================================="
  echo "  $1"
  echo "====================================="
}

# Function to check if a command exists
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# Check if required commands are available
for cmd in python; do
    if ! command_exists "$cmd"; then
        echo_error "Required command '$cmd' not found"
        exit 1
    fi
done 