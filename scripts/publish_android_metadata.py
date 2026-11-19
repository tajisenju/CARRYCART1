#!/usr/bin/env python3
"""Describe the APK only after its instrumentation checks have passed in CI."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--aapt', required=True)
    parser.add_argument('--source-commit', required=True)
    parser.add_argument('--tested-api', type=int, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    badging = subprocess.check_output([args.aapt, 'dump', 'badging', str(args.apk)], text=True)
    package = re.search(r"package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging)
    minimum = re.search(r"sdkVersion:'(\d+)'", badging)
    if not package or not minimum or package[1] != 'com.carrycart.mobile':
        raise SystemExit('Unexpected APK package metadata')
    if not re.fullmatch(r'[0-9a-f]{40}', args.source_commit):
        raise SystemExit('Expected the exact compiled source commit')
    value = {
        'version_code': int(package[2]), 'version_name': package[3],
        'apk_url': '/static/RPF-EATS-Android-Test.apk',
        'sha256': hashlib.sha256(args.apk.read_bytes()).hexdigest(),
        'source_commit': args.source_commit, 'min_sdk': int(minimum[1]),
        'tested_android_api': sorted(set(args.tested_api)), 'channel': 'test',
    }
    args.output.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(value))


if __name__ == '__main__':
    main()
