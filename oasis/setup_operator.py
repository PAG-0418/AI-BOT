"""Generate a separate local operator credential, never print it."""
import json
import secrets
from .control import PRIVATE


def main():
    path=PRIVATE/'operator.private.json'
    if path.exists():print('Existing operator credential preserved.');return
    # PRIVATE was ACL-restricted by the original bootstrap. Refuse unprovisioned setup.
    if not (PRIVATE/'services.private.json').is_file():raise RuntimeError('Approved local bootstrap required')
    with path.open('x',encoding='utf-8') as f:json.dump({'operator_key':secrets.token_urlsafe(48)},f)
    print('Separate operator key created in owner-only private folder. No schema/data changes.')


if __name__=='__main__':main()
