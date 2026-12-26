#!/bin/bash
cd "$(dirname "$0")/../.."
export NODE_PATH="${NODE_PATH:-$(npm root -g)}"
part=1
parts=1
if [ "$1" = "--part" ]; then
    part="${2%/*}"
    parts="${2#*/}"
    shift 2
fi
status=0
number=0
for test in tests/e2e/${1:-*}.e2e.js; do
    number=$((number + 1))
    [ $((number % parts)) -eq $((part % parts)) ] || continue
    echo "== $test"
    timeout 300 node "$test" || { echo "FAILED $test"; status=1; }
done
exit $status
