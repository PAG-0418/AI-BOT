"""Local operator HTTP client. Loads key privately; never prints credentials.

python -m oasis.operator_client METHOD /operator/path [--json request.json]
"""
import argparse
import json
from pathlib import Path
import httpx
from .control import PRIVATE


def main():
    p=argparse.ArgumentParser();p.add_argument('method',choices=['GET','POST','PUT']);p.add_argument('path')
    p.add_argument('--json',dest='body');args=p.parse_args()
    if not args.path.startswith('/operator/') or '?' in args.path or '#' in args.path or '..' in args.path:
        raise SystemExit('Only local operator routes allowed')
    key=json.loads((PRIVATE/'operator.private.json').read_text(encoding='utf-8'))['operator_key']
    body=json.loads(Path(args.body).read_text(encoding='utf-8-sig')) if args.body else None
    with httpx.Client(base_url='http://127.0.0.1:8009',headers={'X-Oasis-Operator-Key':key},timeout=90,trust_env=False) as client:
        r=client.request(args.method,args.path,json=body)
        print(json.dumps({'http':r.status_code,'response':r.json()},ensure_ascii=False,indent=2))
        if r.status_code>=400:raise SystemExit(1)


if __name__=='__main__':main()
